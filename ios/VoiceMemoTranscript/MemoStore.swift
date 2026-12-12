import AVFoundation
import UIKit

@MainActor
final class MemoStore: ObservableObject {
    @Published private(set) var memos: [Memo] = []
    @Published var lastError: String?
    @Published var appGroupWarning: String?
    @Published private(set) var uploadNotes: [UUID: String] = [:]
    @Published private(set) var uploadProgress: [UUID: Double] = [:]

    private let fileManager = FileManager.default
    private let root: URL
    private let uploads = BackgroundUploadCenter.shared
    private var tasks: [UUID: Task<Void, Never>] = [:]
    private var retryTasks: [UUID: Task<Void, Never>] = [:]
    private var attemptCounts: [UUID: Int] = [:]
    private var activeTokens: [UUID: String] = [:]
    private var consumedTokens: Set<String> = []
    private var backendConfig: BackendConfig?
    private var didResume = false
    private var didOpenResumeGate = false
    private var isDrainingInbox = false

    init(root: URL? = nil) {
        if let root {
            self.root = root
        } else {
            let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            self.root = base.appendingPathComponent("VoiceMemoTranscript", isDirectory: true)
        }
        try? fileManager.createDirectory(at: self.root, withIntermediateDirectories: true)
        try? fileManager.createDirectory(at: audioDirectory, withIntermediateDirectories: true)
        try? fileManager.createDirectory(at: uploadDirectory, withIntermediateDirectories: true)
        allowReadWhileLocked(self.root)
        allowReadWhileLocked(audioDirectory)
        allowReadWhileLocked(uploadDirectory)
        load()
        loadAttemptCounts()
    }

    func resumeInFlight(config: BackendConfig) {
        guard !didResume else { return }
        didResume = true
        remember(config)
        cleanupFinishedBodies()
        uploads.activate()
        uploads.setHandlers(
            onEvent: { [weak self] event in
                // BackgroundUploadCenter calls this on the main queue.
                self?.handleUploadEvent(event)
            },
            onProgress: { [weak self] identity, fraction in
                Task { @MainActor in
                    self?.handleProgress(identity, fraction)
                }
            }
        )
        for memo in memos where memo.status == .processing {
            if let jobID = memo.remoteJobID {
                poll(memo.id, jobID: jobID, config: config)
            } else {
                update(memo.id) {
                    $0.status = .failed
                    $0.errorMessage = "任务已中断，请重试。"
                }
            }
        }
        Task { [weak self] in
            await self?.uploads.waitUntilPendingEventsDelivered(timeout: 2)
            self?.didOpenResumeGate = true
            await self?.recoverInterruptedUploads()
        }
    }

    /// Called when the scene becomes active again. An upload that died while
    /// the app was away is started again if attempts remain. A background
    /// transfer that is still running is left alone.
    func applicationBecameActive(config: BackendConfig) {
        remember(config)
        guard didResume else { return }
        for memo in memos where memo.status == .processing {
            if tasks[memo.id] == nil, let jobID = memo.remoteJobID {
                poll(memo.id, jobID: jobID, config: config)
            }
        }
        guard didOpenResumeGate else { return }
        Task { [weak self] in
            await self?.recoverInterruptedUploads()
        }
    }

    func activityLine(for memo: Memo) -> String {
        if memo.status == .uploading || memo.status == .processing,
           let note = uploadNotes[memo.id], !note.isEmpty {
            return note
        }
        if memo.status == .uploading {
            if let fraction = uploadProgress[memo.id], fraction >= 0.01 {
                let percent = min(99, Int((fraction * 100).rounded(.down)))
                return "正在上传… \(percent)%"
            }
            return "正在上传…"
        }
        if memo.status == .processing {
            return "正在转写并生成摘要…"
        }
        return ""
    }

    func drainInbox(config: BackendConfig) async {
        guard !isDrainingInbox else { return }
        isDrainingInbox = true
        defer { isDrainingInbox = false }
        refreshAppGroupStatus()
        guard AppGroup.containerURL() != nil else { return }
        do {
            let items = try SharedInbox.pending()
            for item in items {
                if memos.contains(where: { $0.id == item.id }) {
                    try? SharedInbox.remove(item)
                    continue
                }
                let source = try SharedInbox.fileURL(for: item)
                guard fileManager.fileExists(atPath: source.path) else {
                    try? SharedInbox.remove(item)
                    continue
                }
                try await importAudio(
                    from: source,
                    title: DisplayText.title(from: item.originalFilename),
                    source: .share,
                    preferredID: item.id,
                    config: config
                )
                try? SharedInbox.remove(item)
            }
        } catch {
            lastError = error.localizedDescription
        }
    }

    func importFile(from url: URL, config: BackendConfig) async {
        do {
            try await importAudio(
                from: url,
                title: DisplayText.title(from: url.lastPathComponent),
                source: .files,
                preferredID: nil,
                config: config
            )
        } catch {
            lastError = error.localizedDescription
        }
    }

    func transcribe(_ id: UUID, config: BackendConfig) {
        guard memos.contains(where: { $0.id == id }) else { return }
        remember(config)
        tasks[id]?.cancel()
        tasks[id] = nil
        retryTasks[id]?.cancel()
        retryTasks[id] = nil
        uploadNotes[id] = nil
        uploadProgress[id] = nil
        let pending = "pending-\(UUID().uuidString)"
        activeTokens[id] = pending
        Task { [weak self] in
            await self?.uploads.cancel(memoID: id)
            guard let self, self.activeTokens[id] == pending else { return }
            self.startUpload(id: id, config: config, resetAttempts: true)
        }
    }

    func delete(_ id: UUID) {
        tasks[id]?.cancel()
        tasks[id] = nil
        retryTasks[id]?.cancel()
        retryTasks[id] = nil
        activeTokens[id] = nil
        uploadNotes[id] = nil
        uploadProgress[id] = nil
        clearAttempt(id)
        cleanupBodies(memoID: id)
        Task { [weak self] in
            await self?.uploads.cancel(memoID: id)
        }
        if let memo = memos.first(where: { $0.id == id }) {
            try? fileManager.removeItem(at: audioURL(for: memo))
        }
        memos.removeAll { $0.id == id }
        save()
    }

    func refreshAppGroupStatus() {
        if AppGroup.containerURL() == nil {
            appGroupWarning = "当前签名下找不到 App Group 容器。真机需要在开发者门户为主 App 和分享扩展启用 \(AppGroup.identifier)。"
        } else {
            appGroupWarning = nil
        }
    }

    private func importAudio(
        from url: URL,
        title: String,
        source: MemoSource,
        preferredID: UUID?,
        config: BackendConfig
    ) async throws {
        let id = preferredID ?? UUID()
        let ext = url.pathExtension.isEmpty ? "m4a" : url.pathExtension.lowercased()
        let filename = "\(id.uuidString).\(ext)"
        let destination = audioDirectory.appendingPathComponent(filename)
        if fileManager.fileExists(atPath: destination.path) {
            try fileManager.removeItem(at: destination)
        }
        try fileManager.copyItem(at: url, to: destination)
        allowReadWhileLocked(destination)
        let duration = await localDuration(of: destination)
        let memo = Memo(
            id: id,
            title: title,
            createdAt: Date(),
            source: source,
            audioFilename: filename,
            durationSeconds: duration,
            status: .ready,
            remoteJobID: nil,
            asrModel: nil,
            summary: nil,
            sentences: [],
            transcriptText: nil,
            errorMessage: nil,
            diarizationWarning: nil
        )
        memos.insert(memo, at: 0)
        save()
        transcribe(id, config: config)
    }

    private func startUpload(id: UUID, config: BackendConfig, resetAttempts: Bool) {
        guard let memo = memos.first(where: { $0.id == id }) else { return }
        let audio = audioURL(for: memo)
        guard fileManager.fileExists(atPath: audio.path) else {
            clearAttempt(id)
            activeTokens[id] = nil
            cleanupBodies(memoID: id)
            update(id) {
                $0.status = .failed
                $0.errorMessage = "找不到本地录音文件。"
            }
            return
        }
        guard let next = UploadRetry.nextAttempt(saved: attemptCounts[id] ?? 0, reset: resetAttempts) else {
            failUpload(id, error: URLError(.networkConnectionLost), attempts: attemptCounts[id] ?? UploadRetry.maxAttempts)
            return
        }
        let token = UUID().uuidString
        activeTokens[id] = token
        attemptCounts[id] = next
        saveAttemptCounts()
        uploadProgress[id] = nil
        uploadNotes[id] = next > 1 ? "网络中断，正在重新上传…" : nil
        update(id) {
            $0.status = .uploading
            $0.errorMessage = nil
        }
        let identity = UploadTaskIdentity(memoID: id, attempt: next, token: token)
        let filename = memo.audioFilename
        tasks[id]?.cancel()
        tasks[id] = Task { [weak self] in
            await self?.performUpload(identity: identity, audio: audio, filename: filename, config: config)
        }
    }

    private func performUpload(
        identity: UploadTaskIdentity,
        audio: URL,
        filename: String,
        config: BackendConfig
    ) async {
        await Task.yield()
        let lease = BackgroundLease()
        lease.begin("voice-memo-upload")
        defer { lease.end() }
        let bodyURL = uploadBodyURL(memoID: identity.memoID, token: identity.token)
        // Copying an hour-long recording is synchronous. Do it off the main actor
        // so the list stays responsive, then hop back before touching the session.
        let copy = Task.detached {
            try Self.prepareMultipartBody(
                audio: audio,
                filename: filename,
                config: config,
                bodyURL: bodyURL
            )
        }
        do {
            let request = try await withTaskCancellationHandler {
                try await copy.value
            } onCancel: {
                copy.cancel()
            }
            guard !Task.isCancelled, activeTokens[identity.memoID] == identity.token else {
                try? FileManager.default.removeItem(at: bodyURL)
                return
            }
            uploads.enqueue(request: request, fromFile: bodyURL, identity: identity)
        } catch is CancellationError {
            try? FileManager.default.removeItem(at: bodyURL)
        } catch {
            try? FileManager.default.removeItem(at: bodyURL)
            guard activeTokens[identity.memoID] == identity.token else { return }
            handleUploadFailure(id: identity.memoID, attempt: identity.attempt, error: error, config: config)
        }
    }

    /// Builds the multipart file away from the main actor. Safe to call from a detached task.
    nonisolated private static func prepareMultipartBody(
        audio: URL,
        filename: String,
        config: BackendConfig,
        bodyURL: URL
    ) throws -> URLRequest {
        try? FileManager.default.removeItem(at: bodyURL)
        protectForBackgroundRead(audio)
        let request = try TranscriptionClient().prepareUpload(
            audioURL: audio,
            filename: filename,
            config: config,
            bodyURL: bodyURL
        )
        protectForBackgroundRead(bodyURL)
        return request
    }

    nonisolated private static func protectForBackgroundRead(_ url: URL) {
        // Default Complete protection cannot be read by nsurlsessiond after the
        // phone locks. Complete-until-first-unlock stays readable after the
        // first unlock since boot.
        try? FileManager.default.setAttributes(
            [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication],
            ofItemAtPath: url.path
        )
    }

    private func recoverInterruptedUploads() async {
        guard let config = backendConfig else { return }
        let running = await uploads.runningIdentities()
        // Let a completion that arrived while we were listing tasks update
        // status before a second upload is started.
        await Task.yield()
        var runningIDs = Set<UUID>()
        for identity in running {
            runningIDs.insert(identity.memoID)
            if activeTokens[identity.memoID] == nil {
                activeTokens[identity.memoID] = identity.token
            }
        }
        for memo in memos where memo.status == .uploading {
            if runningIDs.contains(memo.id) { continue }
            if activeTokens[memo.id] != nil { continue }
            if retryTasks[memo.id] != nil { continue }
            startUpload(id: memo.id, config: config, resetAttempts: false)
        }
    }

    private func handleUploadEvent(_ event: UploadEvent) {
        let id = event.identity.memoID
        guard memos.contains(where: { $0.id == id }) else {
            uploads.dropPersisted(token: event.identity.token)
            cleanupBodies(memoID: id)
            return
        }
        guard let config = backendConfig else { return }
        uploads.dropPersisted(token: event.identity.token)
        let statusIsUploading = memos.first(where: { $0.id == id })?.status == .uploading
        guard UploadRetry.shouldAcceptUploadResult(
            activeToken: activeTokens[id],
            eventToken: event.identity.token,
            statusIsUploading: statusIsUploading,
            savedAttempt: attemptCounts[id],
            eventAttempt: event.identity.attempt
        ) else { return }
        guard consumedTokens.insert(event.identity.token).inserted else { return }

        switch event.result {
        case .response(let status, let data):
            guard let url = URL(string: "https://upload.invalid/v1/transcriptions"),
                  let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil) else {
                handleUploadFailure(
                    id: id,
                    attempt: event.identity.attempt,
                    error: TranscriptionClientError.server("没有收到 HTTP 响应。"),
                    config: config
                )
                return
            }
            do {
                let job = try TranscriptionClient().interpret(data: data, response: response)
                acceptJob(job, id: id, config: config)
            } catch {
                handleUploadFailure(id: id, attempt: event.identity.attempt, error: error, config: config)
            }
        case .transport(let code):
            handleUploadFailure(
                id: id,
                attempt: event.identity.attempt,
                error: URLError(URLError.Code(rawValue: code)),
                config: config
            )
        case .message(let text):
            handleUploadFailure(
                id: id,
                attempt: event.identity.attempt,
                error: TranscriptionClientError.server(text),
                config: config
            )
        }
    }

    private func handleProgress(_ identity: UploadTaskIdentity, _ fraction: Double) {
        let id = identity.memoID
        let statusIsUploading = memos.first(where: { $0.id == id })?.status == .uploading
        guard UploadRetry.shouldAcceptUploadResult(
            activeToken: activeTokens[id],
            eventToken: identity.token,
            statusIsUploading: statusIsUploading,
            savedAttempt: attemptCounts[id],
            eventAttempt: identity.attempt
        ) else { return }
        if fraction >= 0.01 {
            uploadNotes[id] = nil
        }
        let previous = uploadProgress[id] ?? -1
        guard Int((previous * 100).rounded(.down)) != Int((fraction * 100).rounded(.down)) else { return }
        uploadProgress[id] = fraction
    }

    private func acceptJob(_ job: RemoteJob, id: UUID, config: BackendConfig) {
        activeTokens[id] = nil
        uploadNotes[id] = nil
        uploadProgress[id] = nil
        retryTasks[id]?.cancel()
        retryTasks[id] = nil
        clearAttempt(id)
        cleanupBodies(memoID: id)
        update(id) {
            $0.remoteJobID = job.id
            $0.status = .processing
            $0.errorMessage = nil
        }
        poll(id, jobID: job.id, config: config)
    }

    private func handleUploadFailure(id: UUID, attempt: Int, error: Error, config: BackendConfig) {
        guard memos.contains(where: { $0.id == id }) else { return }
        switch UploadRetry.decision(failedAttempt: attempt, error: error) {
        case .fail:
            failUpload(id, error: error, attempts: attempt)
        case .retry(let delay):
            uploadProgress[id] = nil
            uploadNotes[id] = "网络中断，正在重新上传…"
            cleanupBodies(memoID: id)
            scheduleRetry(id: id, after: delay, config: config)
        }
    }

    private func scheduleRetry(id: UUID, after delay: TimeInterval, config: BackendConfig) {
        retryTasks[id]?.cancel()
        activeTokens[id] = nil
        retryTasks[id] = Task { [weak self] in
            let lease = BackgroundLease()
            lease.begin("voice-memo-retry")
            defer { lease.end() }
            do {
                try await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            } catch {
                return
            }
            guard let self else { return }
            guard self.memos.first(where: { $0.id == id })?.status == .uploading else {
                self.retryTasks[id] = nil
                return
            }
            let configNow = self.backendConfig ?? config
            self.startUpload(id: id, config: configNow, resetAttempts: false)
            self.retryTasks[id] = nil
        }
    }

    private func failUpload(_ id: UUID, error: Error, attempts: Int) {
        activeTokens[id] = nil
        uploadNotes[id] = nil
        uploadProgress[id] = nil
        retryTasks[id]?.cancel()
        retryTasks[id] = nil
        clearAttempt(id)
        cleanupBodies(memoID: id)
        if DisplayText.isNoSpeech(jobStatus: "failed", errorCode: nil, message: error.localizedDescription) {
            markNoSpeech(id, job: nil)
            return
        }
        update(id) {
            $0.status = .failed
            $0.errorMessage = UploadRetry.message(for: error, failedAttempts: attempts)
        }
    }

    private func poll(_ id: UUID, jobID: String, config: BackendConfig) {
        tasks[id]?.cancel()
        tasks[id] = Task { [weak self] in
            guard let self else { return }
            let client = TranscriptionClient()
            var failedAttempts = 0
            while !Task.isCancelled {
                do {
                    let finished = try await client.wait(id: jobID, config: config)
                    if Task.isCancelled { return }
                    self.uploadNotes[id] = nil
                    self.apply(finished, to: id)
                    return
                } catch is CancellationError {
                    return
                } catch {
                    if Task.isCancelled { return }
                    let active = UIApplication.shared.applicationState == .active
                    if !UploadRetry.shouldCountFailure(isApplicationActive: active, error: error) {
                        self.uploadNotes[id] = "网络中断，正在重新连接…"
                        await self.waitUntilForeground()
                        if Task.isCancelled { return }
                        continue
                    }
                    failedAttempts += 1
                    switch UploadRetry.decision(failedAttempt: failedAttempts, error: error) {
                    case .fail:
                        self.uploadNotes[id] = nil
                        if DisplayText.isNoSpeech(
                            jobStatus: "failed",
                            errorCode: nil,
                            message: error.localizedDescription
                        ) {
                            self.markNoSpeech(id, job: nil)
                        } else {
                            self.update(id) {
                                $0.status = .failed
                                $0.errorMessage = UploadRetry.message(for: error, failedAttempts: failedAttempts)
                            }
                        }
                        return
                    case .retry(let delay):
                        self.uploadNotes[id] = "网络中断，正在重新连接…"
                        do {
                            try await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
                        } catch {
                            return
                        }
                    }
                }
            }
        }
    }

    private func waitUntilForeground() async {
        while UIApplication.shared.applicationState != .active {
            if Task.isCancelled { return }
            do {
                try await Task.sleep(nanoseconds: 500_000_000)
            } catch {
                return
            }
        }
    }

    private func remember(_ config: BackendConfig) {
        backendConfig = config
    }

    private func apply(_ job: RemoteJob, to id: UUID) {
        if DisplayText.isNoSpeech(jobStatus: job.status, errorCode: job.errorCode, message: job.error) {
            markNoSpeech(id, job: job)
            return
        }
        if job.status == "failed" {
            update(id) {
                $0.status = .failed
                $0.errorMessage = job.error ?? "转写失败。"
            }
            return
        }
        update(id) { memo in
            memo.status = .completed
            memo.summary = job.summary
            memo.transcriptText = job.transcript?.text
            memo.sentences = job.transcript?.sentences ?? []
            memo.asrModel = job.asrModel
            memo.diarizationWarning = job.diarizationWarning
            memo.errorMessage = nil
            if let duration = job.durationSeconds {
                memo.durationSeconds = duration
            }
        }
    }

    private func markNoSpeech(_ id: UUID, job: RemoteJob?) {
        update(id) { memo in
            memo.status = .noSpeech
            memo.errorMessage = nil
            memo.summary = nil
            memo.transcriptText = nil
            memo.sentences = []
            memo.asrModel = nil
            if let warning = job?.diarizationWarning {
                memo.diarizationWarning = warning
            }
            if let duration = job?.durationSeconds {
                memo.durationSeconds = duration
            }
        }
    }

    private func update(_ id: UUID, _ body: (inout Memo) -> Void) {
        guard let index = memos.firstIndex(where: { $0.id == id }) else { return }
        body(&memos[index])
        save()
    }

    private func localDuration(of url: URL) async -> Double? {
        let asset = AVURLAsset(url: url)
        guard let time = try? await asset.load(.duration), time.isNumeric else { return nil }
        let seconds = CMTimeGetSeconds(time)
        guard seconds.isFinite, seconds > 0 else { return nil }
        return seconds
    }

    private func allowReadWhileLocked(_ url: URL) {
        Self.protectForBackgroundRead(url)
    }

    private var uploadDirectory: URL {
        root.appendingPathComponent("Uploads", isDirectory: true)
    }

    private func uploadBodyURL(memoID: UUID, token: String) -> URL {
        uploadDirectory.appendingPathComponent("\(memoID.uuidString)-\(token).multipart")
    }

    private var attemptURL: URL {
        root.appendingPathComponent("upload-attempts.json")
    }

    private func loadAttemptCounts() {
        guard let data = try? Data(contentsOf: attemptURL),
              let decoded = try? JSONCoding.decoder.decode([String: Int].self, from: data) else {
            return
        }
        let uploading = Set(memos.filter { $0.status == .uploading }.map(\.id))
        var kept: [UUID: Int] = [:]
        for (key, value) in decoded {
            guard let id = UUID(uuidString: key), value > 0, uploading.contains(id) else { continue }
            kept[id] = value
        }
        attemptCounts = kept
    }

    private func saveAttemptCounts() {
        var raw: [String: Int] = [:]
        for (id, count) in attemptCounts where count > 0 {
            raw[id.uuidString] = count
        }
        guard let data = try? JSONCoding.encoder.encode(raw) else { return }
        try? data.write(to: attemptURL, options: .atomic)
    }

    private func clearAttempt(_ id: UUID) {
        guard attemptCounts.removeValue(forKey: id) != nil else { return }
        saveAttemptCounts()
    }

    private func cleanupFinishedBodies() {
        let uploading = Set(memos.filter { $0.status == .uploading }.map(\.id.uuidString))
        guard let files = try? fileManager.contentsOfDirectory(
            at: uploadDirectory,
            includingPropertiesForKeys: nil
        ) else { return }
        for file in files where file.lastPathComponent.hasSuffix(".multipart") {
            let keep = uploading.contains { file.lastPathComponent.hasPrefix($0) }
            if !keep {
                try? fileManager.removeItem(at: file)
            }
        }
    }

    private func cleanupBodies(memoID: UUID) {
        guard let files = try? fileManager.contentsOfDirectory(
            at: uploadDirectory,
            includingPropertiesForKeys: nil
        ) else { return }
        let prefix = memoID.uuidString
        for file in files where file.lastPathComponent.hasPrefix(prefix) {
            try? fileManager.removeItem(at: file)
        }
    }

    private var audioDirectory: URL {
        root.appendingPathComponent("Audio", isDirectory: true)
    }

    private func audioURL(for memo: Memo) -> URL {
        audioDirectory.appendingPathComponent(memo.audioFilename)
    }

    private var indexURL: URL {
        root.appendingPathComponent("memos.json")
    }

    private func load() {
        guard let data = try? Data(contentsOf: indexURL),
              let decoded = try? JSONCoding.decoder.decode([Memo].self, from: data) else {
            return
        }
        memos = decoded.sorted { $0.createdAt > $1.createdAt }
        normalizeStoredNoSpeech()
    }

    /// Recordings already saved as failed, with the upstream no-speech code, become the neutral state.
    private func normalizeStoredNoSpeech() {
        var changed = false
        for index in memos.indices where memos[index].status == .failed {
            guard DisplayText.isNoSpeech(jobStatus: "failed", errorCode: nil, message: memos[index].errorMessage) else {
                continue
            }
            memos[index].status = .noSpeech
            memos[index].errorMessage = nil
            changed = true
        }
        if changed {
            save()
        }
    }

    private func save() {
        do {
            let data = try JSONCoding.encoder.encode(memos)
            try data.write(to: indexURL, options: .atomic)
        } catch {
            lastError = "无法保存列表。"
        }
    }
}

/// Keeps the process awake long enough to hand the next file to nsurlsessiond.
/// Call `begin` and `end` on the main thread. The expiration handler is also
/// delivered there.
private final class BackgroundLease {
    private var id: UIBackgroundTaskIdentifier = .invalid

    func begin(_ name: String) {
        guard id == .invalid else { return }
        id = UIApplication.shared.beginBackgroundTask(withName: name) { [weak self] in
            self?.end()
        }
    }

    func end() {
        let current = id
        guard current != .invalid else { return }
        id = .invalid
        UIApplication.shared.endBackgroundTask(current)
    }
}
