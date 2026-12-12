import Foundation

/// Decides whether a failed upload or status poll should run again.
///
/// URLError.networkConnectionLost (-1005) is the on-screen 「网络连接已中断。」.
/// That drop is retried. A JSON error from this API (unsupported file, audio
/// too long, and so on) is shown immediately and is not retried.
enum UploadRetry {
    static let maxAttempts = 5
    /// Delays after failed attempts 1, 2, 3, and 4. Attempt 5 is the last try.
    static let retryDelays: [TimeInterval] = [2, 4, 8, 16]

    /// Connection drops and other losses of the socket, including a background
    /// transfer the system cancelled. Not certificate errors or a bad URL.
    static let retryableURLCodes: Set<Int> = [
        URLError.backgroundSessionInUseByAnotherProcess.rawValue, // -996
        URLError.backgroundSessionWasDisconnected.rawValue, // -997
        URLError.cancelled.rawValue, // -999
        URLError.timedOut.rawValue, // -1001
        URLError.cannotFindHost.rawValue, // -1003
        URLError.cannotConnectToHost.rawValue, // -1004
        URLError.networkConnectionLost.rawValue, // -1005
        URLError.dnsLookupFailed.rawValue, // -1006
        URLError.notConnectedToInternet.rawValue, // -1009
        URLError.internationalRoamingOff.rawValue, // -1018
        URLError.callIsActive.rawValue, // -1019
        URLError.dataNotAllowed.rawValue, // -1020
        URLError.cannotLoadFromNetwork.rawValue, // -2000
    ]

    enum Decision: Equatable {
        case retry(after: TimeInterval)
        case fail
    }

    static func decision(failedAttempt: Int, error: Error) -> Decision {
        guard failedAttempt < maxAttempts, isRetryable(error) else { return .fail }
        return .retry(after: delay(afterFailedAttempt: failedAttempt))
    }

    static func delay(afterFailedAttempt attempt: Int) -> TimeInterval {
        let index = min(max(attempt, 1), retryDelays.count) - 1
        return retryDelays[index]
    }

    /// `nil` when the saved count has already used every attempt.
    /// A manual retry passes `reset: true` and starts again at 1.
    static func nextAttempt(saved: Int, reset: Bool) -> Int? {
        let base = reset ? 0 : max(saved, 0)
        let next = base + 1
        guard next <= maxAttempts else { return nil }
        return next
    }

    /// A relaunch has no in-memory token. Accept the system event when it
    /// belongs to the attempt we persisted. A newer attempt rejects the old one.
    static func shouldAcceptUploadResult(
        activeToken: String?,
        eventToken: String,
        statusIsUploading: Bool,
        savedAttempt: Int?,
        eventAttempt: Int
    ) -> Bool {
        if let activeToken {
            return activeToken == eventToken
        }
        return statusIsUploading && savedAttempt == eventAttempt
    }

    /// Suspending the app fails an in-process poll with -1005. That does not
    /// use up the foreground retry budget. A real rejection still counts.
    static func shouldCountFailure(isApplicationActive: Bool, error: Error) -> Bool {
        if !isApplicationActive && isRetryable(error) {
            return false
        }
        return true
    }

    static func isRetryable(_ error: Error) -> Bool {
        if let client = error as? TranscriptionClientError {
            guard case .http(let status, _, let hasAPIMessage) = client else { return false }
            return isRetryableHTTP(status, hasAPIMessage: hasAPIMessage)
        }
        if let urlError = error as? URLError {
            return retryableURLCodes.contains(urlError.code.rawValue)
        }
        let bridged = error as NSError
        if bridged.domain == NSURLErrorDomain {
            return retryableURLCodes.contains(bridged.code)
        }
        return false
    }

    /// 408 and 429 are retried even when the body is JSON. Other statuses are
    /// retried only when nobody sent an API `message` (a gateway timeout, not
    /// this server refusing the file).
    static func isRetryableHTTP(_ status: Int, hasAPIMessage: Bool) -> Bool {
        if status == 408 || status == 429 {
            return true
        }
        if hasAPIMessage {
            return false
        }
        return status == 500 || status == 502 || status == 503 || status == 504
    }

    static func message(for error: Error, failedAttempts: Int) -> String {
        let base = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
        guard isRetryable(error), failedAttempts > 1 else { return base }
        let retries = failedAttempts - 1
        let trimmed = base.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.hasSuffix("。") {
            return "\(trimmed)已自动重试 \(retries) 次，仍未完成。可以点「重新转写」。"
        }
        if trimmed.hasSuffix(".") {
            return "\(trimmed) 已自动重试 \(retries) 次，仍未完成。可以点「重新转写」。"
        }
        return "\(trimmed)。已自动重试 \(retries) 次，仍未完成。可以点「重新转写」。"
    }
}
