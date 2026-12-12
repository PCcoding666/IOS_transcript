import Foundation
import Combine

struct BackendConfig: Equatable, Sendable {
    var baseURL: String
    var sharedToken: String
}

@MainActor
final class AppSettings: ObservableObject {
    @Published var baseURL: String {
        didSet { defaults.set(baseURL, forKey: Key.baseURL) }
    }

    @Published var sharedToken: String {
        didSet { defaults.set(sharedToken, forKey: Key.token) }
    }

    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        baseURL = defaults.string(forKey: Key.baseURL) ?? "http://127.0.0.1:8000"
        sharedToken = defaults.string(forKey: Key.token) ?? ""
    }

    var backend: BackendConfig {
        BackendConfig(baseURL: baseURL, sharedToken: sharedToken)
    }

    private enum Key {
        static let baseURL = "backendBaseURL"
        static let token = "appSharedToken"
    }
}
