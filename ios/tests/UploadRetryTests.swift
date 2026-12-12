import Foundation

private var failures = 0

private func check(_ condition: @autoclosure () -> Bool, _ message: String) {
    if !condition() {
        failures += 1
        fputs("FAIL \(message)\n", stderr)
    }
}

@main
struct UploadRetryTestMain {
    static func main() {
        run()
        if failures != 0 {
            fputs("\(failures) failed\n", stderr)
            exit(1)
        }
        fputs("ok\n", stdout)
    }
}

private func run() {
    check(UploadRetry.maxAttempts == 5, "upload tries are bounded at 5")
    check(UploadRetry.retryDelays == [2, 4, 8, 16], "backoff is 2, 4, 8, 16 seconds")
    check(URLError.networkConnectionLost.rawValue == -1005, "-1005 is networkConnectionLost")
    check(UploadRetry.retryableURLCodes.contains(-1005), "-1005 is retried")
    check(UploadRetry.isRetryable(URLError(.networkConnectionLost)), "dropped connection is retried")
    check(UploadRetry.isRetryable(URLError(.notConnectedToInternet)), "offline is retried")
    check(UploadRetry.isRetryable(URLError(.timedOut)), "timeout is retried")
    check(UploadRetry.isRetryable(URLError(.cancelled)), "a system-cancelled background transfer is retried")
    check(!UploadRetry.isRetryable(URLError(.badURL)), "a bad URL is not retried")
    check(!UploadRetry.isRetryable(URLError(.unsupportedURL)), "an unsupported URL is not retried")
    check(
        !UploadRetry.isRetryable(URLError(.secureConnectionFailed)),
        "a TLS failure is not retried"
    )

    let bridged = NSError(domain: NSURLErrorDomain, code: -1005)
    check(UploadRetry.isRetryable(bridged), "NSError -1005 is retried")
    check(
        UploadRetry.decision(failedAttempt: 1, error: URLError(.networkConnectionLost)) == .retry(after: 2),
        "first drop waits 2 seconds"
    )
    check(
        UploadRetry.decision(failedAttempt: 4, error: URLError(.networkConnectionLost)) == .retry(after: 16),
        "fourth drop waits 16 seconds"
    )
    check(
        UploadRetry.decision(failedAttempt: 5, error: URLError(.networkConnectionLost)) == .fail,
        "fifth drop is the last try"
    )

    let lost = UploadRetry.message(for: URLError(.networkConnectionLost), failedAttempts: 5)
    check(lost.contains("已自动重试 4 次"), "exhausted retries tell the user how many ran: \(lost)")
    check(lost.contains("重新转写"), "exhausted retries point at 重新转写")
    let first = UploadRetry.message(for: URLError(.networkConnectionLost), failedAttempts: 1)
    check(!first.contains("已自动重试"), "a single failure does not claim a retry happened")

    check(UploadRetry.nextAttempt(saved: 0, reset: false) == 1, "first attempt")
    check(UploadRetry.nextAttempt(saved: 4, reset: false) == 5, "fifth attempt still allowed")
    check(UploadRetry.nextAttempt(saved: 5, reset: false) == nil, "no sixth attempt")
    check(UploadRetry.nextAttempt(saved: 5, reset: true) == 1, "重新转写 starts over")

    let token = "attempt-token"
    check(
        UploadRetry.shouldAcceptUploadResult(
            activeToken: token,
            eventToken: token,
            statusIsUploading: true,
            savedAttempt: 2,
            eventAttempt: 2
        ),
        "the current attempt accepts its own result"
    )
    check(
        !UploadRetry.shouldAcceptUploadResult(
            activeToken: "newer",
            eventToken: token,
            statusIsUploading: true,
            savedAttempt: 3,
            eventAttempt: 2
        ),
        "重新转写 ignores the upload it replaced"
    )
    check(
        UploadRetry.shouldAcceptUploadResult(
            activeToken: nil,
            eventToken: token,
            statusIsUploading: true,
            savedAttempt: 2,
            eventAttempt: 2
        ),
        "relaunch accepts the attempt that was saved"
    )
    check(
        !UploadRetry.shouldAcceptUploadResult(
            activeToken: nil,
            eventToken: token,
            statusIsUploading: false,
            savedAttempt: 2,
            eventAttempt: 2
        ),
        "a finished recording does not take a late upload event"
    )
    check(
        !UploadRetry.shouldCountFailure(isApplicationActive: false, error: URLError(.networkConnectionLost)),
        "backgrounding a poll does not use up the retry budget"
    )
    check(
        UploadRetry.shouldCountFailure(isApplicationActive: true, error: URLError(.networkConnectionLost)),
        "a drop in the foreground counts"
    )
    check(
        UploadRetry.shouldCountFailure(isApplicationActive: false, error: TranscriptionClientError.server("不支持的文件类型。")),
        "a rejection still counts while the app is backgrounded"
    )

    let unsupported = httpError(status: 400, body: #"{"message":"不支持的文件类型。","code":"unsupported_media"}"#)
    check(!UploadRetry.isRetryable(unsupported), "unsupported file is not retried")
    check(UploadRetry.decision(failedAttempt: 1, error: unsupported) == .fail, "unsupported file fails immediately")
    check(
        UploadRetry.message(for: unsupported, failedAttempts: 4) == "不支持的文件类型。",
        "a rejection is shown unchanged"
    )
    check((unsupported as? LocalizedError)?.errorDescription == "不支持的文件类型。", "400 message is kept")

    let tooLong = httpError(status: 413, body: #"{"message":"音频太长。"}"#)
    check(!UploadRetry.isRetryable(tooLong), "413 with an API message is not retried")

    let storage = httpError(status: 503, body: #"{"message":"未配置对象存储。","code":"storage_not_configured"}"#)
    check(!UploadRetry.isRetryable(storage), "a JSON 503 from this API is not retried")

    let gateway = httpError(status: 502, body: "<html>bad gateway</html>")
    check(UploadRetry.isRetryable(gateway), "a gateway 502 with no API message is retried")
    check(
        UploadRetry.decision(failedAttempt: 2, error: gateway) == .retry(after: 4),
        "gateway 502 uses the same backoff"
    )

    let limited = httpError(status: 429, body: #"{"message":"稍后再试。"}"#)
    check(UploadRetry.isRetryable(limited), "429 is retried even with a message")

    let empty400 = httpError(status: 400, body: "")
    check(!UploadRetry.isRetryable(empty400), "an empty 400 is not retried forever")
    if let client = empty400 as? TranscriptionClientError, case .http(_, let message, let hasAPIMessage) = client {
        check(message == "后端返回 HTTP 400。", "empty 400 explains the status")
        check(!hasAPIMessage, "empty 400 is not an API message")
    } else {
        check(false, "empty 400 should be an HTTP client error")
    }

    check(!UploadRetry.isRetryable(TranscriptionClientError.invalidBaseURL), "a bad base URL is not retried")
    check(!UploadRetry.isRetryable(TranscriptionClientError.undecodable), "a bad JSON body is not retried")

    let created = httpBody(status: 202, json: #"{"id":"job-1","status":"queued","filename":"a.m4a"}"#)
    switch created {
    case .success(let job):
        check(job.id == "job-1", "202 decodes the job id")
        check(job.status == "queued", "202 decodes the job status")
    case .failure(let error):
        check(false, "202 should decode, got \(error)")
    }

    let directory = FileManager.default.temporaryDirectory.appendingPathComponent("upload-retry-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: directory) }
    let audio = directory.appendingPathComponent("clip.m4a")
    let payload = Data(repeating: 0x2A, count: 1_200_000)
    try? payload.write(to: audio)
    let body = directory.appendingPathComponent("body.multipart")
    let client = TranscriptionClient()
    let config = BackendConfig(baseURL: "http://127.0.0.1:8000", sharedToken: "")
    do {
        let request = try client.prepareUpload(audioURL: audio, filename: "南海渔村.m4a", config: config, bodyURL: body)
        check(request.httpMethod == "POST", "upload is a POST")
        check(request.url?.path.hasSuffix("/v1/transcriptions") ?? false, "upload posts to /v1/transcriptions")
        check(request.value(forHTTPHeaderField: "Authorization") == nil, "empty token sends no Authorization header")
        let type = request.value(forHTTPHeaderField: "Content-Type") ?? ""
        check(type.hasPrefix("multipart/form-data; boundary="), "content type is multipart")
        let boundary = type.replacingOccurrences(of: "multipart/form-data; boundary=", with: "")
        let file = try Data(contentsOf: body)
        check(file.count > payload.count, "multipart body is larger than the audio")
        check(file.range(of: Data("filename=\"南海渔村.m4a\"".utf8)) != nil, "filename is in the multipart body")
        check(file.range(of: Data("name=\"hotwords\"".utf8)) == nil, "an empty hotword list is omitted")
        check(file.range(of: payload) != nil, "audio bytes are copied through")
        check(file.prefix(2 + boundary.count) == Data("--\(boundary)".utf8), "body starts with the boundary")
        try? FileManager.default.removeItem(at: body)
        let withWords = BackendConfig(
            baseURL: "http://127.0.0.1:8000",
            sharedToken: "",
            hotwords: [Hotword(text: "祺元", weight: 5)]
        )
        _ = try client.prepareUpload(audioURL: audio, filename: "a.m4a", config: withWords, bodyURL: body)
        let worded = try Data(contentsOf: body)
        check(worded.range(of: Data("name=\"hotwords\"".utf8)) != nil, "hotwords are a multipart field")
        check(worded.range(of: Data("\"text\":\"祺元\"".utf8)) != nil, "hotword text is in the body")
        check(worded.range(of: Data("\"weight\":5".utf8)) != nil, "hotword weight is in the body")
        check(worded.range(of: payload) != nil, "audio is still copied when hotwords are sent")
        try? FileManager.default.removeItem(at: body)
        let authed = try client.prepareUpload(
            audioURL: audio,
            filename: "a.m4a",
            config: BackendConfig(baseURL: "http://127.0.0.1:8000/", sharedToken: "test-token"),
            bodyURL: body
        )
        check(
            authed.value(forHTTPHeaderField: "Authorization") == Optional("Bearer test-token"),
            "optional token is still sent when set"
        )
    } catch {
        check(false, "prepareUpload failed: \(error)")
    }

    do {
        _ = try client.prepareUpload(
            audioURL: audio,
            filename: "a.m4a",
            config: BackendConfig(baseURL: "not a url", sharedToken: ""),
            bodyURL: body
        )
        check(false, "invalid base URL should throw")
    } catch {
        check(!UploadRetry.isRetryable(error), "invalid base URL is not retried")
    }

    let identity = UploadTaskIdentity(memoID: UUID(), attempt: 2, token: "abc")
    let parsed = BackgroundUploadCenter.parse(BackgroundUploadCenter.describe(identity))
    if let parsed {
        check(parsed == identity, "task description round-trips")
    } else {
        check(false, "task description round-trips")
    }
    check(BackgroundUploadCenter.parse(nil) == nil, "missing task description is ignored")
    check(BackgroundUploadCenter.parse("not-an-id 1 token") == nil, "bad task description is ignored")
    check(
        BackgroundUploadCenter.sessionIdentifier == "com.pccoding666.voicememotranscript.uploads",
        "background session identifier stays stable across launches"
    )
}

private func httpError(status: Int, body: String) -> Error {
    switch httpBody(status: status, json: body) {
    case .success:
        return TranscriptionClientError.server("expected HTTP \(status) to fail")
    case .failure(let error):
        return error
    }
}

private func httpBody(status: Int, json: String) -> Result<RemoteJob, Error> {
    let url = URL(string: "https://example.test/v1/transcriptions")!
    let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil)!
    do {
        let job = try TranscriptionClient().interpret(data: Data(json.utf8), response: response)
        return .success(job)
    } catch {
        return .failure(error)
    }
}
