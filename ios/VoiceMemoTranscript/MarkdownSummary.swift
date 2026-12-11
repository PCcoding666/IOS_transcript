import SwiftUI

/// Renders a stored summary. Plain text is the fallback when Markdown parsing fails.
struct MarkdownSummary: View {
    let markdown: String

    var body: some View {
        if let blocks = MarkdownDocument.blocks(in: markdown), !blocks.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(blocks) { block in
                    row(block)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
            .multilineTextAlignment(.leading)
            .textSelection(.enabled)
        } else {
            Text(verbatim: markdown)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        }
    }

    @ViewBuilder
    private func row(_ block: MarkdownBlock) -> some View {
        switch block.kind {
        case .heading(let level, let runs):
            runsText([runs])
                .font(level == 1 ? .headline : .body)
                .fontWeight(.semibold)
        case .paragraphs(let lines):
            runsText(lines)
        case .bullets(let items):
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(items.enumerated()), id: \.offset) { _, runs in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(verbatim: "•")
                            .foregroundStyle(.secondary)
                        runsText([runs])
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        case .numbered(let items):
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(verbatim: "\(item.number).")
                            .foregroundStyle(.secondary)
                            .monospacedDigit()
                            .fixedSize()
                        runsText([item.runs])
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        case .code(let body):
            if !body.isEmpty {
                Text(verbatim: body)
                    .font(.body.monospaced())
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func runsText(_ lines: [[MarkdownRun]]) -> Text {
        var text = Text(verbatim: "")
        for (lineIndex, line) in lines.enumerated() {
            if lineIndex > 0 {
                text = text + Text(verbatim: "\n")
            }
            for run in line where !run.text.isEmpty {
                text = text + styled(run)
            }
        }
        return text
    }

    private func styled(_ run: MarkdownRun) -> Text {
        let text = Text(verbatim: run.text)
        switch run.style {
        case .plain:
            return text
        case .bold:
            return text.bold()
        case .code:
            return text.font(.body.monospaced())
        }
    }
}
