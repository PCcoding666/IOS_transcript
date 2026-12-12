from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_detail_renders_markdown_and_copies_the_stored_summary():
    detail = (ROOT / "ios/VoiceMemoTranscript/MemoDetailView.swift").read_text(encoding="utf-8")
    assert "MarkdownSummary(markdown: summary)" in detail
    assert "UIPasteboard.general.string = summary" in detail
    assert "Text(summary)" not in detail

    parser = (ROOT / "ios/VoiceMemoTranscript/MarkdownDocument.swift").read_text(encoding="utf-8")
    view = (ROOT / "ios/VoiceMemoTranscript/MarkdownSummary.swift").read_text(encoding="utf-8")
    assert "func blocks(in markdown: String) -> [MarkdownBlock]?" in parser
    assert "Text(verbatim: markdown)" in view

    project = (ROOT / "ios/gen_xcodeproj.py").read_text(encoding="utf-8")
    assert '"MarkdownDocument.swift"' in project
    assert '"MarkdownSummary.swift"' in project
    pbx = (ROOT / "ios/VoiceMemoTranscript.xcodeproj/project.pbxproj").read_text(encoding="utf-8")
    assert "MarkdownDocument.swift" in pbx
    assert "MarkdownSummary.swift" in pbx
