import Foundation

struct RemoteTranscript: Decodable {
    var text: String
    var sentences: [TranscriptSentence]
}

struct RemoteJob: Decodable {
    var id: String
    var status: String
    var filename: String
    var durationSeconds: Double?
    var asrModel: String?
    var diarizationWarning: String?
    var transcript: RemoteTranscript?
    var summary: String?
    var error: String?

    enum CodingKeys: String, CodingKey {
        case id
        case status
        case filename
        case transcript
        case summary
        case error
        case durationSeconds = "duration_seconds"
        case asrModel = "asr_model"
        case diarizationWarning = "diarization_warning"
    }
}

private struct APIErrorBody: Decodable {
    var message: String
}

enum TranscriptionClientError: LocalizedError {
    case invalidBaseURL
    case unreadableFile
    case server(String)
    case undecodable

    var errorDescription: String? {
        switch self {
        case .invalidBaseURL:
            return "后端地址无效。请在设置里填写 http 或 https 地址。"
        case .unreadableFile:
            return "无法读取本地录音。"
        case .server(let message):
            return message
        case .undecodable:
            return "无法解析后端响应。"
        }
    }
}

struct TranscriptionClient {
    private let session: URLSession

    init(session: URLSession = .shared) {
        self.session = session
    }

    func health(config: BackendConfig) async throws {
        let url = try endpoint("/v1/ping", config: config)
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 20
        applyToken(config, to: &request)
        let (data, response) = try await session.data(for: request)
        try validate(data: data, response: response)
    }

    func create(audioURL: URL, filename: String, config: BackendConfig) async throws -> RemoteJob {
        let url = try endpoint("/v1/transcriptions", config: config)
        let boundary = "Boundary-\(UUID().uuidString)"
        let bodyURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("voice-memo-upload-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: bodyURL) }
        try writeMultipart(
            audioURL: audioURL,
            filename: filename,
            hotwords: config.hotwords,
            boundary: boundary,
            to: bodyURL
        )
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 60 * 30
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        applyToken(config, to: &request)
        let (data, response) = try await session.upload(for: request, fromFile: bodyURL)
        try validate(data: data, response: response)
        return try decode(data)
    }

    func fetch(id: String, config: BackendConfig) async throws -> RemoteJob {
        let url = try endpoint("/v1/transcriptions/\(id)", config: config)
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 60
        applyToken(config, to: &request)
        let (data, response) = try await session.data(for: request)
        try validate(data: data, response: response)
        return try decode(data)
    }

    func wait(id: String, config: BackendConfig) async throws -> RemoteJob {
        let deadline = Date().addingTimeInterval(30 * 60)
        while true {
            try Task.checkCancellation()
            let job = try await fetch(id: id, config: config)
            if job.status == "completed" || job.status == "failed" {
                return job
            }
            if Date() >= deadline {
                throw TranscriptionClientError.server("等待转写超时。可以稍后打开这条录音重试。")
            }
            try await Task.sleep(nanoseconds: 2_000_000_000)
        }
    }

    private func endpoint(_ path: String, config: BackendConfig) throws -> URL {
        let trimmed = config.baseURL
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: trimmed + path),
              let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              url.host != nil else {
            throw TranscriptionClientError.invalidBaseURL
        }
        return url
    }

    private func applyToken(_ config: BackendConfig, to request: inout URLRequest) {
        let token = config.sharedToken.trimmingCharacters(in: .whitespacesAndNewlines)
        if !token.isEmpty {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
    }

    private func validate(data: Data, response: URLResponse) throws {
        guard let http = response as? HTTPURLResponse else {
            throw TranscriptionClientError.server("没有收到 HTTP 响应。")
        }
        guard (200 ... 299).contains(http.statusCode) else {
            if let body = try? JSONDecoder().decode(APIErrorBody.self, from: data), !body.message.isEmpty {
                throw TranscriptionClientError.server(body.message)
            }
            throw TranscriptionClientError.server("后端返回 HTTP \(http.statusCode)。")
        }
    }

    private func decode(_ data: Data) throws -> RemoteJob {
        do {
            return try JSONDecoder().decode(RemoteJob.self, from: data)
        } catch {
            throw TranscriptionClientError.undecodable
        }
    }

    /// Writes the multipart body to disk and copies the recording in 1 MB chunks.
    /// Long Voice Memos can be hundreds of megabytes; they are not held in memory twice.
    private func writeMultipart(
        audioURL: URL,
        filename: String,
        hotwords: [Hotword],
        boundary: String,
        to destination: URL
    ) throws {
        let safeName = filename
            .replacingOccurrences(of: "\"", with: "")
            .replacingOccurrences(of: "\r", with: "")
            .replacingOccurrences(of: "\n", with: "")
        guard FileManager.default.createFile(atPath: destination.path, contents: nil) else {
            throw TranscriptionClientError.unreadableFile
        }
        let output: FileHandle
        let input: FileHandle
        do {
            output = try FileHandle(forWritingTo: destination)
            input = try FileHandle(forReadingFrom: audioURL)
        } catch {
            throw TranscriptionClientError.unreadableFile
        }
        defer {
            try? output.close()
            try? input.close()
        }
        var header = Data()
        if let hotwordData = try hotwordField(hotwords) {
            header.appendUTF8("--\(boundary)\r\n")
            header.appendUTF8("Content-Disposition: form-data; name=\"hotwords\"\r\n")
            header.appendUTF8("Content-Type: application/json; charset=utf-8\r\n\r\n")
            header.append(hotwordData)
            header.appendUTF8("\r\n")
        }
        header.appendUTF8("--\(boundary)\r\n")
        header.appendUTF8("Content-Disposition: form-data; name=\"file\"; filename=\"\(safeName)\"\r\n")
        header.appendUTF8("Content-Type: application/octet-stream\r\n\r\n")
        do {
            try output.write(contentsOf: header)
            while true {
                guard let chunk = try input.read(upToCount: 1024 * 1024), !chunk.isEmpty else { break }
                try output.write(contentsOf: chunk)
            }
            var footer = Data()
            footer.appendUTF8("\r\n--\(boundary)--\r\n")
            try output.write(contentsOf: footer)
        } catch {
            throw TranscriptionClientError.unreadableFile
        }
    }

    private func hotwordField(_ hotwords: [Hotword]) throws -> Data? {
        guard !hotwords.isEmpty else { return nil }
        let payload = hotwords.map { HotwordField(text: $0.text, weight: $0.weight) }
        do {
            return try JSONEncoder().encode(payload)
        } catch {
            throw TranscriptionClientError.server("无法编码热词。")
        }
    }
}

private struct HotwordField: Encodable {
    var text: String
    var weight: Int
}

private extension Data {
    mutating func appendUTF8(_ string: String) {
        append(Data(string.utf8))
    }
}
