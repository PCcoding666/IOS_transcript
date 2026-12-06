import UIKit

final class ShareViewController: UIViewController {
    private let titleLabel = UILabel()
    private let statusLabel = UILabel()
    private let doneButton = UIButton(type: .system)
    private var importedCount = 0

    private static let typeIdentifiers = [
        "com.apple.m4a-audio",
        "public.mpeg-4-audio",
        "public.mp3",
        "com.apple.coreaudio-format",
        "public.aiff-audio",
        "com.microsoft.waveform-audio",
        "public.audio",
    ]

    override func viewDidLoad() {
        super.viewDidLoad()
        configureLayout()
        importAttachments()
    }

    private func configureLayout() {
        view.backgroundColor = .systemBackground
        titleLabel.text = "语音转写"
        titleLabel.font = .preferredFont(forTextStyle: .title2)
        titleLabel.textAlignment = .center
        statusLabel.text = "正在保存录音…"
        statusLabel.font = .preferredFont(forTextStyle: .body)
        statusLabel.textColor = .secondaryLabel
        statusLabel.numberOfLines = 0
        statusLabel.textAlignment = .center
        doneButton.setTitle("完成", for: .normal)
        doneButton.titleLabel?.font = .preferredFont(forTextStyle: .headline)
        doneButton.addTarget(self, action: #selector(finish), for: .touchUpInside)
        doneButton.isEnabled = false

        let stack = UIStackView(arrangedSubviews: [titleLabel, statusLabel, doneButton])
        stack.axis = .vertical
        stack.alignment = .fill
        stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor),
            stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
        ])
        preferredContentSize = CGSize(width: 0, height: 220)
    }

    private func importAttachments() {
        let items = extensionContext?.inputItems as? [NSExtensionItem] ?? []
        let providers = items.flatMap { $0.attachments ?? [] }
        let matched = providers.compactMap { provider -> (NSItemProvider, String)? in
            guard let type = Self.typeIdentifiers.first(where: { provider.hasItemConformingToTypeIdentifier($0) }) else {
                return nil
            }
            return (provider, type)
        }
        guard !matched.isEmpty else {
            show(message: "没有找到音频。请从语音备忘录的分享菜单选择本 App。", success: false)
            return
        }

        let group = DispatchGroup()
        let lock = NSLock()
        var saved = 0
        var failure: String?

        for (provider, type) in matched.prefix(10) {
            group.enter()
            provider.loadFileRepresentation(forTypeIdentifier: type) { url, error in
                defer { group.leave() }
                guard let url else {
                    lock.lock()
                    failure = failure ?? error?.localizedDescription ?? "无法读取分享内容。"
                    lock.unlock()
                    return
                }
                let filename = Self.filename(provider: provider, url: url)
                do {
                    _ = try SharedInbox.add(file: url, originalFilename: filename)
                    lock.lock()
                    saved += 1
                    lock.unlock()
                } catch {
                    lock.lock()
                    failure = error.localizedDescription
                    lock.unlock()
                }
            }
        }

        group.notify(queue: .main) { [weak self] in
            guard let self else { return }
            self.importedCount = saved
            if saved > 0 {
                let noun = saved == 1 ? "一条录音" : "\(saved) 条录音"
                self.show(message: "已保存\(noun)。打开「语音转写」后会自动开始转写。", success: true)
            } else {
                self.show(message: failure ?? "没有保存任何录音。", success: false)
            }
        }
    }

    private func show(message: String, success: Bool) {
        statusLabel.text = message
        statusLabel.textColor = success ? .label : .systemRed
        doneButton.isEnabled = true
    }

    @objc private func finish() {
        if importedCount > 0 {
            extensionContext?.completeRequest(returningItems: nil)
            return
        }
        let message = statusLabel.text ?? "没有保存录音。"
        let error = NSError(
            domain: "VoiceMemoTranscript",
            code: 1,
            userInfo: [NSLocalizedDescriptionKey: message]
        )
        extensionContext?.cancelRequest(withError: error)
    }

    private static func filename(provider: NSItemProvider, url: URL) -> String {
        let suggested = provider.suggestedName ?? url.lastPathComponent
        if (suggested as NSString).pathExtension.isEmpty, !url.pathExtension.isEmpty {
            return "\(suggested).\(url.pathExtension)"
        }
        return suggested
    }
}
