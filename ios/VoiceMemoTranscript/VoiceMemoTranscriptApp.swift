import SwiftUI
import UIKit

@main
struct VoiceMemoTranscriptApp: App {
    @UIApplicationDelegateAdaptor(UploadAppDelegate.self) private var appDelegate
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

/// Recreates the background upload session if iOS relaunches the app to
/// deliver a finished transfer. Background URLSession does not need a
/// UIBackgroundModes entry; the system wakes the app for this callback.
final class UploadAppDelegate: NSObject, UIApplicationDelegate {
    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        BackgroundUploadCenter.shared.activate()
        return true
    }

    func application(
        _ application: UIApplication,
        handleEventsForBackgroundURLSession identifier: String,
        completionHandler: @escaping () -> Void
    ) {
        guard identifier == BackgroundUploadCenter.sessionIdentifier else {
            completionHandler()
            return
        }
        BackgroundUploadCenter.shared.setBackgroundEventsCompletion(completionHandler)
    }
}
