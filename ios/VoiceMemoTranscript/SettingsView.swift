import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var settings: AppSettings
    @EnvironmentObject private var store: MemoStore
    @Environment(\.dismiss) private var dismiss

    @State private var healthMessage: String?

    var body: some View {
        Form {
            Section {
                TextField("http://127.0.0.1:8000", text: $settings.baseURL)
                    .textInputAutocapitalization(.never)
                    .keyboardType(.URL)
                    .autocorrectionDisabled()
                Button("检查连接") {
                    Task { await checkHealth() }
                }
                if let healthMessage {
                    Text(healthMessage)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            } header: {
                Text("后端地址")
            } footer: {
                Text("模拟器可以用 127.0.0.1。真机请填电脑的局域网地址，手机和电脑在同一网络，后端需监听 0.0.0.0。")
            }

            Section {
                SecureField("可选", text: $settings.sharedToken)
            } header: {
                Text("App 口令")
            } footer: {
                Text("这是后端的 APP_SHARED_TOKEN，用来限制谁可以调用你的服务器。它不是百炼 API Key。DASHSCOPE_API_KEY 只放在后端环境变量里，不会编译进 App 或分享扩展。")
            }

            Section {
                LabeledContent("App Group", value: AppGroup.identifier)
                    .font(.footnote)
                if let warning = store.appGroupWarning {
                    Text(warning)
                        .font(.footnote)
                        .foregroundStyle(.orange)
                } else {
                    Text("分享扩展把录音写入这个容器，主 App 打开后读取。文件导入不依赖 App Group。")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            } header: {
                Text("分享导入")
            }

            Section("关于") {
                LabeledContent("版本", value: appVersion)
                Text("录音只上传到你配置的后端。后端转写一次，再用转写文本生成摘要，不会把音频再送给摘要模型。")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .navigationTitle("设置")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button("完成") { dismiss() }
            }
        }
        .onAppear { store.refreshAppGroupStatus() }
    }

    private var appVersion: String {
        let short = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "1.0"
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "1"
        return "\(short) (\(build))"
    }

    private func checkHealth() async {
        do {
            try await TranscriptionClient().health(config: settings.backend)
            healthMessage = "后端可访问。"
        } catch {
            healthMessage = error.localizedDescription
        }
    }
}
