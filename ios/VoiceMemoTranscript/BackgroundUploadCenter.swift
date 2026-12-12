import Foundation

struct UploadTaskIdentity: Equatable, Sendable {
    var memoID: UUID
    var attempt: Int
    var token: String
}

enum UploadEventResult: Sendable {
    /// The transfer finished and an HTTP status came back. `data` is the body.
    case response(status: Int, data: Data)
    /// NSURLErrorDomain. The code is enough to rebuild URLError on the main actor.
    case transport(urlCode: Int)
    case message(String)
}

struct UploadEvent: Sendable {
    var identity: UploadTaskIdentity
    var result: UploadEventResult
}

/// Uploads with a background URLSession so nsurlsessiond keeps sending after
/// the app is suspended or the phone locks. URLSession.shared cannot do that,
/// and its completion handler is not allowed on a background session.
///
/// The multipart file has to stay in place until the task finishes. The system
/// may still cancel the transfer if the user force-quits the app.
final class BackgroundUploadCenter: NSObject, URLSessionDelegate, URLSessionTaskDelegate, URLSessionDataDelegate {
    static let shared = BackgroundUploadCenter()
    static let sessionIdentifier = "com.pccoding666.voicememotranscript.uploads"

    /// One lock for session creation and for the buffers. `wait` is only used
    /// while another caller is inside `URLSession` init, and that init must not
    /// call back into `activate` on the same thread.
    private let state = NSCondition()
    private var session: URLSession?
    private var isCreatingSession = false
    private var bodyBuffers: [Int: Data] = [:]
    private var eventHandler: ((UploadEvent) -> Void)?
    private var progressHandler: ((UploadTaskIdentity, Double) -> Void)?
    private var backgroundFinishHandler: (() -> Void)?
    private var pendingBackgroundFinish = false
    private var didDeliverPendingEvents = false

    func activate() {
        state.lock()
        if session != nil {
            state.unlock()
            return
        }
        if isCreatingSession {
            while session == nil {
                state.wait()
            }
            state.unlock()
            return
        }
        isCreatingSession = true
        state.unlock()

        let config = URLSessionConfiguration.background(withIdentifier: Self.sessionIdentifier)
        // User started this upload. Don't wait for Wi-Fi and power.
        // A task created while the app is already in the background is still
        // discretionary; iOS forces that, and opening the app lets it run.
        config.isDiscretionary = false
        config.sessionSendsLaunchEvents = true
        config.allowsCellularAccess = true
        config.allowsExpensiveNetworkAccess = true
        config.allowsConstrainedNetworkAccess = true
        // Idle time between bytes, not the whole transfer. A stall fails and we retry.
        config.timeoutIntervalForRequest = 120
        config.timeoutIntervalForResource = 3 * 60 * 60
        let queue = OperationQueue()
        queue.name = "voicememo.background-upload"
        queue.maxConcurrentOperationCount = 1
        let created = URLSession(configuration: config, delegate: self, delegateQueue: queue)

        state.lock()
        session = created
        isCreatingSession = false
        state.broadcast()
        state.unlock()
    }

    func setHandlers(
        onEvent: @escaping (UploadEvent) -> Void,
        onProgress: @escaping (UploadTaskIdentity, Double) -> Void
    ) {
        state.lock()
        eventHandler = onEvent
        progressHandler = onProgress
        state.unlock()
        // Events that finished before the store was listening, including a
        // relaunch, are on disk. Handle them before returning.
        for event in loadPersisted() {
            onEvent(event)
        }
    }

    /// Stores the handler from `application(_:handleEventsForBackgroundURLSession:completionHandler:)`.
    /// It has to run on the main queue after `urlSessionDidFinishEvents`, or iOS
    /// will keep relaunching the app. If the events already finished, call it now.
    func setBackgroundEventsCompletion(_ handler: @escaping () -> Void) {
        activate()
        state.lock()
        let alreadyFinished = pendingBackgroundFinish
        if alreadyFinished {
            pendingBackgroundFinish = false
        } else {
            backgroundFinishHandler = handler
        }
        state.unlock()
        if alreadyFinished {
            DispatchQueue.main.async(execute: handler)
        }
    }

    func enqueue(request: URLRequest, fromFile fileURL: URL, identity: UploadTaskIdentity) {
        activate()
        state.lock()
        let current = session
        state.unlock()
        guard let current else {
            deliver(UploadEvent(identity: identity, result: .message("无法创建上传会话。")))
            return
        }
        let task = current.uploadTask(with: request, fromFile: fileURL)
        task.taskDescription = Self.describe(identity)
        task.priority = URLSessionTask.highPriority
        task.resume()
    }

    func cancel(memoID: UUID) async {
        let tasks = await currentTasks()
        for task in tasks {
            guard let identity = Self.parse(task.taskDescription), identity.memoID == memoID else { continue }
            task.cancel()
        }
    }

    func runningIdentities() async -> [UploadTaskIdentity] {
        let tasks = await currentTasks()
        return tasks.compactMap { task in
            guard task.state == .running || task.state == .suspended else { return nil }
            return Self.parse(task.taskDescription)
        }
    }

    /// Background relaunch delivers finished tasks through the delegate, not
    /// `getAllTasks`. A normal launch with nothing queued never calls
    /// `urlSessionDidFinishEvents`, so this also times out.
    func waitUntilPendingEventsDelivered(timeout: TimeInterval) async {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            state.lock()
            let done = didDeliverPendingEvents
            state.unlock()
            if done { return }
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
    }

    static func describe(_ identity: UploadTaskIdentity) -> String {
        "\(identity.memoID.uuidString) \(identity.attempt) \(identity.token)"
    }

    static func parse(_ raw: String?) -> UploadTaskIdentity? {
        guard let raw else { return nil }
        let parts = raw.split(separator: " ")
        guard parts.count == 3,
              let memoID = UUID(uuidString: String(parts[0])),
              let attempt = Int(parts[1]),
              attempt > 0,
              !parts[2].isEmpty else {
            return nil
        }
        return UploadTaskIdentity(memoID: memoID, attempt: attempt, token: String(parts[2]))
    }

    private func currentTasks() async -> [URLSessionTask] {
        state.lock()
        let current = session
        state.unlock()
        guard let current else { return [] }
        return await withCheckedContinuation { continuation in
            current.getAllTasks { tasks in
                continuation.resume(returning: tasks)
            }
        }
    }

    /// Writes the event first. If the app is suspended or killed before the
    /// store handles it, the next launch reads it back.
    private func deliver(_ event: UploadEvent) {
        persist(event)
        state.lock()
        let handler = eventHandler
        state.unlock()
        guard let handler else { return }
        DispatchQueue.main.async {
            handler(event)
        }
    }

    func dropPersisted(token: String) {
        state.lock()
        var events = readPersistedUnlocked()
        events.removeAll { $0.token == token }
        writePersistedUnlocked(events)
        state.unlock()
    }

    private func persist(_ event: UploadEvent) {
        state.lock()
        var events = readPersistedUnlocked()
        events.removeAll { $0.token == event.identity.token }
        events.append(StoredUploadEvent(event))
        writePersistedUnlocked(events)
        state.unlock()
    }

    private func loadPersisted() -> [UploadEvent] {
        state.lock()
        let stored = readPersistedUnlocked()
        state.unlock()
        return stored.compactMap { $0.event }
    }

    private var eventLogURL: URL {
        let directory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("VoiceMemoTranscript", isDirectory: true)
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        return directory.appendingPathComponent("upload-events.json")
    }

    private func readPersistedUnlocked() -> [StoredUploadEvent] {
        guard let data = try? Data(contentsOf: eventLogURL),
              let decoded = try? JSONDecoder().decode([StoredUploadEvent].self, from: data) else {
            return []
        }
        return decoded
    }

    private func writePersistedUnlocked(_ events: [StoredUploadEvent]) {
        let url = eventLogURL
        if events.isEmpty {
            try? FileManager.default.removeItem(at: url)
            return
        }
        guard let data = try? JSONEncoder().encode(events) else { return }
        try? data.write(to: url, options: .atomic)
    }

    func urlSession(
        _ session: URLSession,
        dataTask: URLSessionDataTask,
        didReceive data: Data
    ) {
        state.lock()
        bodyBuffers[dataTask.taskIdentifier, default: Data()].append(data)
        state.unlock()
    }

    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        didSendBodyData bytesSent: Int64,
        totalBytesSent: Int64,
        totalBytesExpectedToSend: Int64
    ) {
        guard totalBytesExpectedToSend > 0, let identity = Self.parse(task.taskDescription) else { return }
        let fraction = min(1, Double(totalBytesSent) / Double(totalBytesExpectedToSend))
        state.lock()
        let handler = progressHandler
        state.unlock()
        handler?(identity, fraction)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        state.lock()
        let data = bodyBuffers.removeValue(forKey: task.taskIdentifier) ?? Data()
        state.unlock()
        guard let identity = Self.parse(task.taskDescription) else { return }
        let result: UploadEventResult
        if let error {
            let bridged = error as NSError
            if bridged.domain == NSURLErrorDomain {
                result = .transport(urlCode: bridged.code)
            } else {
                result = .message(error.localizedDescription)
            }
        } else if let http = task.response as? HTTPURLResponse {
            result = .response(status: http.statusCode, data: data)
        } else {
            result = .message("没有收到 HTTP 响应。")
        }
        deliver(UploadEvent(identity: identity, result: result))
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        state.lock()
        didDeliverPendingEvents = true
        let handler = backgroundFinishHandler
        backgroundFinishHandler = nil
        if handler == nil {
            pendingBackgroundFinish = true
        }
        state.unlock()
        if let handler {
            // Queued after each deliver()'s main.async, so the store saves the
            // memo before iOS is allowed to suspend the process.
            DispatchQueue.main.async(execute: handler)
        }
    }
}

private struct StoredUploadEvent: Codable {
    var memoID: String
    var attempt: Int
    var token: String
    var kind: String
    var status: Int?
    var body: Data?
    var urlCode: Int?
    var message: String?

    init(_ event: UploadEvent) {
        memoID = event.identity.memoID.uuidString
        attempt = event.identity.attempt
        token = event.identity.token
        switch event.result {
        case .response(let status, let data):
            kind = "response"
            self.status = status
            body = data
        case .transport(let code):
            kind = "transport"
            urlCode = code
        case .message(let text):
            kind = "message"
            message = text
        }
    }

    var event: UploadEvent? {
        guard let memoID = UUID(uuidString: memoID), attempt > 0, !token.isEmpty else { return nil }
        let identity = UploadTaskIdentity(memoID: memoID, attempt: attempt, token: token)
        switch kind {
        case "response":
            guard let status, let body else { return nil }
            return UploadEvent(identity: identity, result: .response(status: status, data: body))
        case "transport":
            guard let urlCode else { return nil }
            return UploadEvent(identity: identity, result: .transport(urlCode: urlCode))
        case "message":
            return UploadEvent(identity: identity, result: .message(message ?? "没有收到 HTTP 响应。"))
        default:
            return nil
        }
    }
}
