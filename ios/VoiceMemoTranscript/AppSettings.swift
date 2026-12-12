import Foundation
import Combine

struct Hotword: Codable, Equatable, Hashable, Identifiable, Sendable {
    var id: UUID
    var text: String
    var weight: Int

    init(id: UUID = UUID(), text: String, weight: Int = Hotword.defaultWeight) {
        self.id = id
        self.text = text
        self.weight = weight
    }

    static let defaultWeight = 4
    static let weights = [1, 2, 3, 4, 5, 50]
    static let maxCount = 2000
    static let maxSuperCount = 50
    static let maxNonAsciiLength = 15
    static let maxAsciiSegments = 7

    static func invalidReason(for text: String) -> String? {
        if text.isEmpty {
            return "词语不能为空"
        }
        let scalars = text.unicodeScalars
        if scalars.contains(where: { $0.value < 32 || $0.value == 127 }) {
            return "词语无效"
        }
        if scalars.allSatisfy(\.isASCII) {
            let segments = text.split(whereSeparator: \.isWhitespace).count
            if segments > maxAsciiSegments {
                return "最多 7 段"
            }
            return nil
        }
        if scalars.count > maxNonAsciiLength {
            return "最多 15 个字"
        }
        return nil
    }
}

struct BackendConfig: Equatable, Sendable {
    var baseURL: String
    var sharedToken: String
    var hotwords: [Hotword] = []
}

@MainActor
final class AppSettings: ObservableObject {
    @Published var baseURL: String {
        didSet { defaults.set(baseURL, forKey: Key.baseURL) }
    }

    @Published var sharedToken: String {
        didSet { defaults.set(sharedToken, forKey: Key.token) }
    }

    @Published var hotwords: [Hotword] {
        didSet { saveHotwords() }
    }

    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        baseURL = defaults.string(forKey: Key.baseURL) ?? "http://127.0.0.1:8000"
        sharedToken = defaults.string(forKey: Key.token) ?? ""
        hotwords = Self.loadHotwords(defaults)
    }

    var backend: BackendConfig {
        BackendConfig(baseURL: baseURL, sharedToken: sharedToken, hotwords: hotwords)
    }

    @discardableResult
    func addHotword(_ raw: String) -> String? {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty {
            return nil
        }
        if let reason = Hotword.invalidReason(for: text) {
            return reason
        }
        if hotwords.contains(where: { $0.text == text }) {
            return nil
        }
        if hotwords.count >= Hotword.maxCount {
            return "最多 2000 个"
        }
        hotwords.append(Hotword(text: text))
        return nil
    }

    func removeHotwords(at offsets: IndexSet) {
        // remove(atOffsets:) is a SwiftUI helper. This file is also compiled
        // by the upload-retry test, which does not import SwiftUI.
        hotwords = hotwords.enumerated().compactMap { offset, word in
            offsets.contains(offset) ? nil : word
        }
    }

    @discardableResult
    func setHotwordWeight(id: UUID, weight: Int) -> String? {
        guard Hotword.weights.contains(weight) else { return "权重无效" }
        guard let index = hotwords.firstIndex(where: { $0.id == id }) else { return nil }
        if weight == 50 {
            let others = hotwords.filter { $0.id != id && $0.weight == 50 }.count
            if others >= Hotword.maxSuperCount {
                return "超级热词最多 50 个"
            }
        }
        hotwords[index].weight = weight
        return nil
    }

    private func saveHotwords() {
        guard let data = try? JSONEncoder().encode(hotwords) else { return }
        defaults.set(data, forKey: Key.hotwords)
    }

    private static func loadHotwords(_ defaults: UserDefaults) -> [Hotword] {
        guard let data = defaults.data(forKey: Key.hotwords),
              let decoded = try? JSONDecoder().decode([Hotword].self, from: data) else {
            return []
        }
        var seen = Set<String>()
        var superCount = 0
        var result: [Hotword] = []
        for word in decoded {
            let text = word.text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard Hotword.invalidReason(for: text) == nil, seen.insert(text).inserted else { continue }
            var weight = Hotword.weights.contains(word.weight) ? word.weight : Hotword.defaultWeight
            if weight == 50 {
                superCount += 1
                if superCount > Hotword.maxSuperCount {
                    weight = Hotword.defaultWeight
                }
            }
            if result.count >= Hotword.maxCount {
                break
            }
            result.append(Hotword(id: word.id, text: text, weight: weight))
        }
        return result
    }

    private enum Key {
        static let baseURL = "backendBaseURL"
        static let token = "appSharedToken"
        static let hotwords = "hotwords"
    }
}
