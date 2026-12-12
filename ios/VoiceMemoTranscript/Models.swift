import Foundation

enum MemoSource: String, Codable {
    case share
    case files
}

enum MemoStatus: String, Codable {
    case ready
    case uploading
    case processing
    case completed
    case failed
    case noSpeech
}

struct TranscriptSentence: Codable, Hashable, Identifiable {
    var index: Int
    var speakerID: Int?
    var beginMs: Int
    var endMs: Int
    var text: String

    var id: String { "\(index)-\(beginMs)-\(endMs)" }

    enum CodingKeys: String, CodingKey {
        case index
        case speakerID = "speaker_id"
        case beginMs = "begin_ms"
        case endMs = "end_ms"
        case text
    }

    var speakerLabel: String {
        guard let speakerID else { return "说话人" }
        return "说话人 \(speakerID + 1)"
    }
}

struct Memo: Identifiable, Codable, Hashable {
    var id: UUID
    var title: String
    var createdAt: Date
    var source: MemoSource
    var audioFilename: String
    var durationSeconds: Double?
    var status: MemoStatus
    var remoteJobID: String?
    var asrModel: String?
    var summary: String?
    var sentences: [TranscriptSentence]
    var transcriptText: String?
    var errorMessage: String?
    var diarizationWarning: String?
}

enum DisplayText {
    static func duration(_ seconds: Double) -> String {
        let total = max(0, Int(seconds.rounded()))
        let hours = total / 3600
        let minutes = (total % 3600) / 60
        let secs = total % 60
        if hours > 0 {
            return String(format: "%d:%02d:%02d", hours, minutes, secs)
        }
        return String(format: "%d:%02d", minutes, secs)
    }

    static func clock(milliseconds: Int) -> String {
        duration(Double(max(milliseconds, 0)) / 1000)
    }

    static func status(_ status: MemoStatus) -> String {
        switch status {
        case .ready: return "待转写"
        case .uploading: return "上传中"
        case .processing: return "转写中"
        case .completed: return "完成"
        case .failed: return "失败"
        case .noSpeech: return "没有检测到人声"
        }
    }

    /// No-speech is an empty recognition result. Real request and backend failures stay `.failed`.
    static func isNoSpeech(jobStatus: String, errorCode: String?, message: String?) -> Bool {
        if jobStatus == "no_speech" || errorCode == "no_speech" {
            return true
        }
        guard jobStatus == "failed", let message else { return false }
        if message.contains("ASR_RESPONSE_HAVE_NO_WORDS") {
            return true
        }
        return message == "没有检测到人声" || message == "没有检测到人声。"
    }

    static func source(_ source: MemoSource) -> String {
        switch source {
        case .share: return "分享"
        case .files: return "文件"
        }
    }

    static func title(from filename: String) -> String {
        let base = (filename as NSString).deletingPathExtension
        let trimmed = base.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? "语音备忘录" : trimmed
    }

    static func transcript(for memo: Memo) -> String {
        if memo.sentences.isEmpty {
            return memo.transcriptText ?? ""
        }
        return memo.sentences.map { sentence in
            "\(sentence.speakerLabel) \(clock(milliseconds: sentence.beginMs))\n\(sentence.text)"
        }.joined(separator: "\n\n")
    }
}
