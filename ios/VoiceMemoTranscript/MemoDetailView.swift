import SwiftUI
import UIKit

struct MemoDetailView: View {
    let memoID: UUID

    @EnvironmentObject private var store: MemoStore
    @EnvironmentObject private var settings: AppSettings
    @State private var copied = false

    private var memo: Memo? {
        store.memos.first { $0.id == memoID }
    }

    var body: some View {
        Group {
            if let memo {
                detail(memo)
            } else {
                ContentUnavailableView("这条录音已删除", systemImage: "trash")
            }
        }
        .navigationTitle(memo?.title ?? "录音")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if memo != nil {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("删除", role: .destructive) {
                        store.delete(memoID)
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func detail(_ memo: Memo) -> some View {
        List {
            if memo.status == .uploading || memo.status == .processing {
                Section {
                    HStack(spacing: 12) {
                        ProgressView()
                        Text(store.activityLine(for: memo))
                    }
                }
            }

            if let warning = memo.diarizationWarning, !warning.isEmpty {
                Section {
                    Text(warning)
                        .font(.footnote)
                        .foregroundStyle(.orange)
                }
            }

            if let error = memo.errorMessage, memo.status == .failed {
                Section("失败原因") {
                    Text(error)
                    Button("重新转写") {
                        store.transcribe(memo.id, config: settings.backend)
                    }
                }
            }

            Section("摘要") {
                if let summary = memo.summary, !summary.isEmpty {
                    MarkdownSummary(markdown: summary)
                    Button("拷贝摘要") {
                        // The stored summary is Markdown. Copy that, not the rendered text.
                        UIPasteboard.general.string = summary
                        copied = true
                    }
                } else if memo.status == .completed || memo.status == .noSpeech {
                    Text("没有生成摘要。")
                        .foregroundStyle(.secondary)
                } else {
                    Text("转写完成后，这里会显示要点和结论。")
                        .foregroundStyle(.secondary)
                }
            }

            Section("转写") {
                if memo.sentences.isEmpty {
                    if let text = memo.transcriptText, !text.isEmpty {
                        Text(text)
                            .textSelection(.enabled)
                    } else {
                        Text(transcriptPlaceholder(memo.status))
                            .foregroundStyle(.secondary)
                    }
                } else {
                    ForEach(memo.sentences) { sentence in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text(sentence.speakerLabel)
                                    .font(.caption.weight(.semibold))
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 2)
                                    .background(speakerColor(sentence.speakerID).opacity(0.15), in: Capsule())
                                Text(DisplayText.clock(milliseconds: sentence.beginMs))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Text(sentence.text)
                                .textSelection(.enabled)
                        }
                        .padding(.vertical, 2)
                    }
                }
                if memo.status == .completed, !DisplayText.transcript(for: memo).isEmpty {
                    Button("拷贝转写") {
                        UIPasteboard.general.string = DisplayText.transcript(for: memo)
                        copied = true
                    }
                }
            }

            Section {
                LabeledContent("来源", value: DisplayText.source(memo.source))
                if let duration = memo.durationSeconds {
                    LabeledContent("时长", value: DisplayText.duration(duration))
                }
                if let model = memo.asrModel {
                    LabeledContent("模型", value: model)
                }
                LabeledContent {
                    Text(DisplayText.status(memo.status))
                        .foregroundStyle(memoStatusColor(memo.status))
                } label: {
                    Text("状态")
                }
            }
        }
        .alert("已拷贝", isPresented: $copied) {
            Button("好", role: .cancel) {}
        }
    }

    private func transcriptPlaceholder(_ status: MemoStatus) -> String {
        switch status {
        case .completed:
            return "没有识别到文字。"
        case .noSpeech:
            return "没有检测到人声。"
        case .ready, .uploading, .processing, .failed:
            return "转写会按说话人分段。"
        }
    }

    private func speakerColor(_ speakerID: Int?) -> Color {
        let palette: [Color] = [.blue, .teal, .orange, .purple, .pink, .indigo]
        guard let speakerID else { return .gray }
        return palette[abs(speakerID) % palette.count]
    }
}
