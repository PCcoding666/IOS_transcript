import SwiftUI

@main
struct VoiceMemoTranscriptApp: App {
    @StateObject private var store = MemoStore()
    @StateObject private var settings = AppSettings()

    var body: some Scene {
        WindowGroup {
            LibraryView()
                .environmentObject(store)
                .environmentObject(settings)
        }
    }
}
