import SwiftUI
import UniformTypeIdentifiers

struct LibraryView: View {
    @EnvironmentObject private var store: MemoStore
    @EnvironmentObject private var settings: AppSettings
    @Environment(\.scenePhase) private var scenePhase

    @State private var showImporter = false
    @State private var showSettings = false

    var body: some View {
        NavigationStack {
            Group {
                if store.memos.isEmpty {
                    emptyState
                } else {
                    memoList
                }
            }
            .navigationTitle("语音转写")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        showSettings = true
                    } label: {
                        Image(systemName: "gearshape")
                    }
                    .accessibilityLabel("设置")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showImporter = true
                    } label: {
                        Image(systemName: "folder.badge.plus")
                    }
                    .accessibilityLabel("从文件导入")
                }
            }
            .navigationDestination(for: UUID.self) { id in
                MemoDetailView(memoID: id)
            }
            .fileImporter(
                isPresented: $showImporter,
                allowedContentTypes: [.audio, .mpeg4Audio, .mp3, .wav, .aiff],
                allowsMultipleSelection: false
            ) { result in
                handleImport(result)
            }
            .sheet(isPresented: $showSettings) {
                NavigationStack {
                    SettingsView()
                }
            }
            .alert(
                "无法导入",
                isPresented: Binding(
                    get: { store.lastError != nil },
                    set: { if !$0 { store.lastError = nil } }
                )
            ) {
                Button("好", role: .cancel) { store.lastError = nil }
            } message: {
                Text(store.lastError ?? "")
            }
            .task {
                store.resumeInFlight(config: settings.backend)
                await store.drainInbox(config: settings.backend)
            }
            .onChange(of: scenePhase) { _, phase in
                guard phase == .active else { return }
                store.applicationBecameActive(config: settings.backend)
                Task { await store.drainInbox(config: settings.backend) }
            }
        }
    }

    private var emptyState: some View {
        ContentUnavailableView {
            Label("还没有录音", systemImage: "waveform")
        } description: {
            Text("可以从语音备忘录分享到本 App，或先导出到「文件」再导入。本 App 不会自动读取语音备忘录资料库。开始前请在设置里填写你自己的后端地址。百炼 API Key 不放在 App 里。")
        } actions: {
            VStack(spacing: 12) {
                Button("从文件导入") { showImporter = true }
                    .buttonStyle(.borderedProminent)
                Text("分享：打开「语音备忘录」里的一条录音，点分享，选择「语音转写」。")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                Link(
                    "Apple：如何分享录音",
                    destination: URL(string: "https://support.apple.com/guide/iphone/share-a-recording-iph3d6dc359/ios")!
                )
                Link(
                    "Apple：如何导出到文件",
                    destination: URL(string: "https://support.apple.com/guide/iphone/export-a-recording-to-files-iph831c37815/ios")!
                )
            }
            .padding(.horizontal)
        }
    }

    private var memoList: some View {
        List {
            Section {
                ForEach(store.memos) { memo in
                    NavigationLink(value: memo.id) {
                        MemoRow(memo: memo)
                    }
                    .swipeActions(edge: .trailing) {
                        Button("删除", role: .destructive) {
                            store.delete(memo.id)
                        }
                    }
                }
            } footer: {
                Text("不会自动同步语音备忘录。新的分享会在回到本 App 时出现在这里。")
            }
        }
        .refreshable {
            await store.drainInbox(config: settings.backend)
        }
    }

    private func handleImport(_ result: Result<[URL], Error>) {
        switch result {
        case .failure(let error):
            store.lastError = error.localizedDescription
        case .success(let urls):
            guard let url = urls.first else { return }
            let access = url.startAccessingSecurityScopedResource()
            Task {
                defer {
                    if access {
                        url.stopAccessingSecurityScopedResource()
                    }
                }
                await store.importFile(from: url, config: settings.backend)
            }
        }
    }
}

private struct MemoRow: View {
    let memo: Memo

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(memo.title)
                .font(.body)
                .lineLimit(1)
            HStack(spacing: 8) {
                Text(memo.createdAt, format: .dateTime.month().day().hour().minute())
                Text(DisplayText.source(memo.source))
                if let duration = memo.durationSeconds {
                    Text(DisplayText.duration(duration))
                }
                Text(DisplayText.status(memo.status))
                    .foregroundStyle(memoStatusColor(memo.status))
                    .layoutPriority(1)
            }
            .font(.caption)
            .foregroundStyle(.secondary)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }
}

func memoStatusColor(_ status: MemoStatus) -> Color {
    switch status {
    case .completed: return .green
    case .failed: return .red
    case .uploading, .processing: return .blue
    case .noSpeech, .ready: return .secondary
    }
}
