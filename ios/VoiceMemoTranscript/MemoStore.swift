import AVFoundation
import Foundation

@MainActor
final class MemoStore: ObservableObject {
    @Published private(set) var memos: [Memo] = []
    @Published var lastError: String?
    @Published var appGroupWarning: String?

    private let fileManager = FileManager.default
    private let root: URL
    private var tasks: [UUID: Task<Void, Never>] = [:]
    private var didResume = false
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
        load()
    }

    func resumeInFlight(config: BackendConfig) {
        guard !didResume else { return }
        didResume = true
        for memo in memos {
            switch memo.status {
            case .uploading:
                update(memo.id) {
                    $0.status = .failed
                    $0.errorMessage = "上传未完成，请重试。"
                }
            case .processing:
                if let jobID = memo.remoteJobID {
                    poll(memo.id, jobID: jobID, config: config)
                } else {
                    update(memo.id) {
                        $0.status = .failed
                        $0.errorMessage = "任务已中断，请重试。"
                    }
                }
            case .ready, .completed, .failed, .noSpeech:
                break
            }
        }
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
        tasks[id]?.cancel()
        tasks[id] = Task { [weak self] in
            await self?.uploadAndPoll(id: id, config: config)
        }
    }

    func delete(_ id: UUID) {
        tasks[id]?.cancel()
        tasks[id] = nil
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

    private func uploadAndPoll(id: UUID, config: BackendConfig) async {
        guard let memo = memos.first(where: { $0.id == id }) else { return }
        let audio = audioURL(for: memo)
        guard fileManager.fileExists(atPath: audio.path) else {
            update(id) {
                $0.status = .failed
                $0.errorMessage = "找不到本地录音文件。"
            }
            return
        }
        update(id) {
            $0.status = .uploading
            $0.errorMessage = nil
        }
        let client = TranscriptionClient()
        do {
            let created = try await client.create(audioURL: audio, filename: memo.audioFilename, config: config)
            if Task.isCancelled { return }
            update(id) {
                $0.remoteJobID = created.id
                $0.status = .processing
            }
            let finished = try await client.wait(id: created.id, config: config)
            if Task.isCancelled { return }
            apply(finished, to: id)
        } catch is CancellationError {
            return
        } catch {
            if Task.isCancelled { return }
            recordRequestFailure(id, error: error)
        }
    }

    private func poll(_ id: UUID, jobID: String, config: BackendConfig) {
        tasks[id]?.cancel()
        tasks[id] = Task { [weak self] in
            guard let self else { return }
            let client = TranscriptionClient()
            do {
                let finished = try await client.wait(id: jobID, config: config)
                if Task.isCancelled { return }
                self.apply(finished, to: id)
            } catch is CancellationError {
                return
            } catch {
                if Task.isCancelled { return }
                self.recordRequestFailure(id, error: error)
            }
        }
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

    private func recordRequestFailure(_ id: UUID, error: Error) {
        let message = error.localizedDescription
        if DisplayText.isNoSpeech(jobStatus: "failed", errorCode: nil, message: message) {
            markNoSpeech(id, job: nil)
            return
        }
        update(id) {
            $0.status = .failed
            $0.errorMessage = message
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
