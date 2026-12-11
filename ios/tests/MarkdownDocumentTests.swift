import Foundation

private var failures = 0

private func check(_ condition: @autoclosure () -> Bool, _ message: String) {
    if !condition() {
        failures += 1
        fputs("FAIL \(message)\n", stderr)
    }
}

private func requireBlocks(_ markdown: String, _ message: String) -> [MarkdownBlock] {
    guard let blocks = MarkdownDocument.blocks(in: markdown) else {
        failures += 1
        fputs("FAIL \(message): parser returned nil\n", stderr)
        return []
    }
    return blocks
}

private func fmt(_ runs: [MarkdownRun]) -> String {
    runs.map { run in
        switch run.style {
        case .plain:
            return "{\(run.text)}"
        case .bold:
            return "[\(run.text)]"
        case .code:
            return "`\(run.text)`"
        }
    }.joined()
}

private func dump(_ blocks: [MarkdownBlock]) -> String {
    blocks.map { block in
        switch block.kind {
        case .heading(let level, let runs):
            return "h\(level) \(fmt(runs))"
        case .paragraphs(let lines):
            return "p " + lines.map(fmt).joined(separator: " / ")
        case .bullets(let items):
            return "ul " + items.map(fmt).joined(separator: " | ")
        case .numbered(let items):
            return "ol " + items.map { "\($0.number):\(fmt($0.runs))" }.joined(separator: " | ")
        case .code(let body):
            return "code \(body)"
        }
    }.joined(separator: "\n")
}

private func expect(_ markdown: String, _ description: String, _ message: String) {
    let blocks = requireBlocks(markdown, message)
    let rendered = dump(blocks)
    if rendered != description {
        failures += 1
        fputs("FAIL \(message)\n--- got ---\n\(rendered)\n--- want ---\n\(description)\n", stderr)
    }
}

@main
struct MarkdownDocumentTestMain {
    static func main() {
        run()
        if failures != 0 {
            fputs("\(failures) failed\n", stderr)
            exit(1)
        }
        fputs("ok\n", stdout)
    }
}

private func run() {
    let meetingSummary = """
**要点：**
- OPPO 新增图像生成模型（如 Image 2.1 Pro、Image 3.0、Turbo）需满足 PCC（机密计算）要求。
- PCC 与 License **紧密耦合**：当前 License 尚未最终敲定。
- QI 报价 35A3B 模型约 8 元/千次，接近快思考当前搜索调用成本（10 元/千次）。

**结论：**
当前核心卡点是 Image 2.1 Pro 等新增模型的 PCC 强制要求与 License 落地进度不匹配。
其他事项按优先级分头跟进。
"""

expect(
    meetingSummary,
    """
    p [要点：]
    ul {OPPO 新增图像生成模型（如 Image 2.1 Pro、Image 3.0、Turbo）需满足 PCC（机密计算）要求。} | {PCC 与 License }[紧密耦合]{：当前 License 尚未最终敲定。} | {QI 报价 35A3B 模型约 8 元/千次，接近快思考当前搜索调用成本（10 元/千次）。}
    p [结论：] / {当前核心卡点是 Image 2.1 Pro 等新增模型的 PCC 强制要求与 License 落地进度不匹配。} / {其他事项按优先级分头跟进。}
    """,
    "meeting summary like the detail screen"
)

let meeting = requireBlocks(meetingSummary, "meeting visible text")
let visible = dump(meeting)
check(!visible.contains("**"), "rendered meeting summary still shows **")
check(!visible.contains("- OPPO"), "bullet marker stays out of the item text")
check(visible.contains("Image 2.1 Pro"), "model names stay in the text")

expect("**要点：**", "p [要点：]", "bold label on its own line")
expect("__结论__", "p [结论]", "underscore bold")
expect("成本将**翻倍**，客户敏感", "p {成本将}[翻倍]{，客户敏感}", "bold inside a sentence")
expect("**未闭合", "p {**未闭合}", "unclosed bold stays visible")
expect("使用 `qwen-plus` 模型", "p {使用 }`qwen-plus`{ 模型}", "inline code")
expect("Image_2.1_Pro 和 file_urls", "p {Image_2.1_Pro 和 file_urls}", "single underscores are not emphasis")
expect("# 标题", "h1 {标题}", "heading")
expect("## **要点**", "h2 [要点]", "second-level heading with bold")
expect("#话题", "p {#话题}", "hash without a space is not a heading")
expect("# 标题 ##", "h1 {标题}", "closing hashes on a heading")
expect("第一行\n第二行", "p {第一行} / {第二行}", "adjacent lines stay one paragraph")
expect("第一段\n\n第二段", "p {第一段}\np {第二段}", "a blank line splits paragraphs")
expect("- 一条\n- 二条", "ul {一条} | {二条}", "dash bullets")
expect("* 星号\n+ 加号", "ul {星号} | {加号}", "star and plus bullets")
expect("-紧挨", "p {-紧挨}", "a dash without a space is not a bullet")
expect("1. 第一条\n2) 第二条", "ol 1:{第一条} | 2:{第二条}", "numbered items")
expect("2026年发布", "p {2026年发布}", "a year is not a numbered item")
expect("**要点：**\r\n- 一条\r\n", "p [要点：]\nul {一条}", "CRLF")
expect("\u{feff}# 标题", "h1 {标题}", "leading BOM")

expect(
    """
    ```markdown
    **要点：**
    - 一条
    ```
    """,
    "p [要点：]\nul {一条}",
    "outer markdown fence is the summary"
)

expect(
    """
    ```markdown
    **要点：**
    - 一条
    """,
    "p [要点：]\nul {一条}",
    "unclosed markdown fence still renders"
)

expect(
    """
    ```swift
    let x = **nope**
    ```
    """,
    "code let x = **nope**",
    "a code fence stays literal"
)

expect("普通摘要，没有标记。", "p {普通摘要，没有标记。}", "plain text is one paragraph")
expect("Save to C:\\Users\\Alice", "p {Save to C:\\Users\\Alice}", "backslashes before letters stay")
expect("\\*not bold\\*", "p {*not bold*}", "escaped asterisks stay literal")

expect(
    """
    ```
    alpha
    ```
    **Conclusion**
    ```
    beta
    ```
    """,
    "code alpha\np [Conclusion]\ncode beta",
    "separate code fences stay separate"
)

check(MarkdownDocument.blocks(in: "好\u{0000}的") == nil, "a null byte falls back instead of parsing")
check(MarkdownDocument.blocks(in: "")?.isEmpty == true, "empty text has no blocks")

    let stars = String(repeating: "*", count: 4000)
    let parsedStars = requireBlocks(stars, "long star run")
    check(parsedStars.count == 1, "a long star run is one block, not a stall")
}
