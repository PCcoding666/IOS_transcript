import Foundation

struct InboxItem: Codable, Identifiable, Equatable {
    var id: UUID
    var originalFilename: String
    var storedFilename: String
    var importedAt: Date
}

enum InboxError: LocalizedError {
    case missingContainer
    case unreadable

    var errorDescription: String? {
        switch self {
        case .missingContainer:
            return "找不到 App Group 容器。请为主 App 和分享扩展启用同一个 App Group（\(AppGroup.identifier)）并完成签名。"
        case .unreadable:
            return "无法读取分享的录音。"
        }
    }
}

/// Files dropped by the share extension for the main app to pick up.
/// Voice Memos has no public library API, so sharing writes a copy here.
enum SharedInbox {
    static func add(file url: URL, originalFilename: String) throws -> InboxItem {
        let inbox = try directory()
        let id = UUID()
        let ext = url.pathExtension.isEmpty ? "m4a" : url.pathExtension
        let storedFilename = "\(id.uuidString).\(ext)"
        let destination = inbox.appendingPathComponent(storedFilename)
        try copy(from: url, to: destination)
        let item = InboxItem(
            id: id,
            originalFilename: sanitized(originalFilename, fallbackExtension: ext),
            storedFilename: storedFilename,
            importedAt: Date()
        )
        try writeManifest(item, in: inbox, removingAudioOnFailure: destination)
        return item
    }

    static func pending() throws -> [InboxItem] {
        let inbox = try directory()
        let urls = try FileManager.default.contentsOfDirectory(at: inbox, includingPropertiesForKeys: nil)
        var items: [InboxItem] = []
        for url in urls where url.pathExtension.lowercased() == "json" {
            guard let data = try? Data(contentsOf: url),
                  let item = try? JSONCoding.decoder.decode(InboxItem.self, from: data) else {
                continue
            }
            items.append(item)
        }
        return items.sorted { $0.importedAt < $1.importedAt }
    }

    static func fileURL(for item: InboxItem) throws -> URL {
        try directory().appendingPathComponent(item.storedFilename)
    }

    static func remove(_ item: InboxItem) throws {
        let inbox = try directory()
        let audio = inbox.appendingPathComponent(item.storedFilename)
        let manifest = inbox.appendingPathComponent("\(item.id.uuidString).json")
        if FileManager.default.fileExists(atPath: audio.path) {
            try FileManager.default.removeItem(at: audio)
        }
        if FileManager.default.fileExists(atPath: manifest.path) {
            try FileManager.default.removeItem(at: manifest)
        }
    }

    private static func directory() throws -> URL {
        guard let base = AppGroup.containerURL() else {
            throw InboxError.missingContainer
        }
        let inbox = base.appendingPathComponent("Inbox", isDirectory: true)
        try FileManager.default.createDirectory(at: inbox, withIntermediateDirectories: true)
        return inbox
    }

    private static func copy(from source: URL, to destination: URL) throws {
        if FileManager.default.fileExists(atPath: destination.path) {
            try FileManager.default.removeItem(at: destination)
        }
        do {
            try FileManager.default.copyItem(at: source, to: destination)
        } catch {
            do {
                let data = try Data(contentsOf: source)
                try data.write(to: destination, options: .atomic)
            } catch {
                throw InboxError.unreadable
            }
        }
    }

    private static func writeManifest(_ item: InboxItem, in inbox: URL, removingAudioOnFailure audio: URL) throws {
        let manifest = inbox.appendingPathComponent("\(item.id.uuidString).json")
        do {
            let data = try JSONCoding.encoder.encode(item)
            try data.write(to: manifest, options: .atomic)
        } catch {
            try? FileManager.default.removeItem(at: audio)
            throw error
        }
    }

    private static func sanitized(_ name: String, fallbackExtension: String) -> String {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let base = (trimmed as NSString).lastPathComponent
        if base.isEmpty || base == "." || base == ".." {
            return "录音.\(fallbackExtension)"
        }
        if (base as NSString).pathExtension.isEmpty {
            return "\(base).\(fallbackExtension)"
        }
        return base
    }
}
