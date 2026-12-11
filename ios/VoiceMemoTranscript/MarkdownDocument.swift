import Foundation

/// Markdown subset used by voice-memo summaries.
///
/// Headings, paragraphs, bullet lists, numbered lists, bold, and inline code
/// become blocks. The stored string is not rewritten. `blocks(in:)` returns nil
/// when the text should be shown unchanged.
enum MarkdownDocument {
    static func blocks(in markdown: String) -> [MarkdownBlock]? {
        if markdown.contains("\u{0000}") {
            return nil
        }
        do {
            return try parse(markdown)
        } catch {
            return nil
        }
    }

    private static func parse(_ markdown: String) throws -> [MarkdownBlock] {
        let source = unwrapOuterFence(normalize(markdown))
        let rawLines = source.components(separatedBy: "\n")
        var blocks: [MarkdownBlock] = []
        var nextID = 0
        var paragraph: [[MarkdownRun]] = []
        var bullets: [[MarkdownRun]] = []
        var numbers: [MarkdownNumberedItem] = []

        func makeID() -> Int {
            defer { nextID += 1 }
            return nextID
        }

        func flushParagraph() {
            guard !paragraph.isEmpty else { return }
            blocks.append(MarkdownBlock(id: makeID(), kind: .paragraphs(paragraph)))
            paragraph = []
        }

        func flushBullets() {
            guard !bullets.isEmpty else { return }
            blocks.append(MarkdownBlock(id: makeID(), kind: .bullets(bullets)))
            bullets = []
        }

        func flushNumbers() {
            guard !numbers.isEmpty else { return }
            blocks.append(MarkdownBlock(id: makeID(), kind: .numbered(numbers)))
            numbers = []
        }

        func flushAll() {
            flushParagraph()
            flushBullets()
            flushNumbers()
        }

        var index = 0
        while index < rawLines.count {
            let start = index
            let line = rawLines[index]
            if line.trimmingCharacters(in: .whitespaces).isEmpty {
                flushAll()
                index += 1
            } else if fenceInfo(line) != nil, let end = nextClosingFence(rawLines, after: index) {
                flushAll()
                let body = rawLines[(index + 1)..<end].joined(separator: "\n")
                blocks.append(MarkdownBlock(id: makeID(), kind: .code(body)))
                index = end + 1
            } else if let info = fenceInfo(line), isMarkdownFence(info), nextClosingFence(rawLines, after: index) == nil {
                // An unclosed ```markdown fence would otherwise hide the summary. Skip the marker.
                index += 1
            } else if let heading = matchHeading(line) {
                flushAll()
                blocks.append(MarkdownBlock(id: makeID(), kind: .heading(level: heading.level, runs: inline(heading.text))))
                index += 1
            } else if let item = matchBullet(line) {
                flushParagraph()
                flushNumbers()
                bullets.append(inline(item))
                index += 1
            } else if let item = matchNumbered(line) {
                flushParagraph()
                flushBullets()
                numbers.append(MarkdownNumberedItem(number: item.number, runs: inline(item.text)))
                index += 1
            } else {
                flushBullets()
                flushNumbers()
                paragraph.append(inline(line))
                index += 1
            }
            if index <= start {
                throw MarkdownParseError.stalled
            }
        }
        flushAll()
        return blocks
    }

    private static func normalize(_ markdown: String) -> String {
        var text = markdown.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
        if text.hasPrefix("\u{feff}") {
            text.removeFirst()
        }
        return text
    }

    /// A whole-document ``` / ```markdown fence is the summary itself, not a code sample.
    private static func unwrapOuterFence(_ markdown: String) -> String {
        var current = markdown
        for _ in 0..<2 {
            let parts = current.components(separatedBy: "\n")
            guard let first = parts.firstIndex(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty }),
                  let last = parts.lastIndex(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty }),
                  first < last,
                  let language = fenceInfo(parts[first]),
                  isMarkdownFence(language),
                  let close = nextClosingFence(parts, after: first),
                  close == last else {
                break
            }
            current = parts[(first + 1)..<close].joined(separator: "\n")
        }
        return current
    }

    private static func isMarkdownFence(_ language: String) -> Bool {
        ["", "md", "markdown", "text"].contains(language.lowercased())
    }

    /// Opening fence info string, when the line is only ``` plus an optional single token.
    private static func fenceInfo(_ line: String) -> String? {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        guard trimmed.hasPrefix("```") else { return nil }
        let rest = trimmed.dropFirst(3)
        guard !rest.contains("`") else { return nil }
        let info = rest.trimmingCharacters(in: .whitespaces)
        guard !info.contains(where: { $0.isWhitespace }) else { return nil }
        return String(info)
    }

    private static func isClosingFence(_ line: String) -> Bool {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        return trimmed.count >= 3 && trimmed.allSatisfy { $0 == "`" }
    }

    private static func nextClosingFence(_ lines: [String], after index: Int) -> Int? {
        var cursor = index + 1
        while cursor < lines.count {
            if isClosingFence(lines[cursor]) {
                return cursor
            }
            cursor += 1
        }
        return nil
    }

    private static func stripIndent(_ line: String, max: Int) -> String {
        var count = 0
        var rest = Substring(line)
        while count < max, let first = rest.first, first == " " {
            rest = rest.dropFirst()
            count += 1
        }
        return String(rest)
    }

    private static func matchHeading(_ line: String) -> (level: Int, text: String)? {
        let trimmed = stripIndent(line, max: 3)
        var level = 0
        var rest = Substring(trimmed)
        while let first = rest.first, first == "#", level < 6 {
            level += 1
            rest = rest.dropFirst()
        }
        guard level > 0, let space = rest.first, space == " " || space == "\t" else { return nil }
        rest = rest.drop(while: { $0 == " " || $0 == "\t" })
        var text = String(rest)
        while let range = text.range(of: #"\s+#+\s*$"#, options: .regularExpression) {
            text.removeSubrange(range)
        }
        text = text.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty else { return nil }
        return (level, text)
    }

    private static func matchBullet(_ line: String) -> String? {
        let trimmed = stripIndent(line, max: 3)
        guard let marker = trimmed.first, marker == "-" || marker == "*" || marker == "+" else { return nil }
        let rest = trimmed.dropFirst()
        guard let space = rest.first, space == " " || space == "\t" else { return nil }
        let content = rest.drop(while: { $0 == " " || $0 == "\t" })
        guard !content.isEmpty else { return nil }
        return String(content)
    }

    private static func matchNumbered(_ line: String) -> (number: Int, text: String)? {
        let trimmed = stripIndent(line, max: 3)
        var digits = ""
        var rest = Substring(trimmed)
        while let character = rest.first, character >= "0" && character <= "9", digits.count < 9 {
            digits.append(character)
            rest = rest.dropFirst()
        }
        guard let number = Int(digits) else { return nil }
        guard let punct = rest.first, punct == "." || punct == ")" else { return nil }
        rest = rest.dropFirst()
        guard let space = rest.first, space == " " || space == "\t" else { return nil }
        let content = rest.drop(while: { $0 == " " || $0 == "\t" })
        guard !content.isEmpty else { return nil }
        return (number, String(content))
    }

    /// Bold (`**` or `__`) and inline code. Unclosed markers stay in the text.
    private static func inline(_ source: String, depth: Int = 0) -> [MarkdownRun] {
        if depth > 8 {
            return [MarkdownRun(text: source, style: .plain)]
        }
        var runs: [MarkdownRun] = []
        var plain = ""
        var index = source.startIndex

        func flush() {
            guard !plain.isEmpty else { return }
            runs.append(MarkdownRun(text: plain, style: .plain))
            plain.removeAll(keepingCapacity: true)
        }

        while index < source.endIndex {
            if source[index] == "\\" {
                let next = source.index(after: index)
                if next < source.endIndex, escapablePunctuation.contains(source[next]) {
                    plain.append(source[next])
                    index = source.index(after: next)
                    continue
                }
            }
            if source[index] == "`" {
                let contentStart = source.index(after: index)
                if let end = source[contentStart...].firstIndex(of: "`") {
                    let content = String(source[contentStart..<end])
                    if !content.isEmpty {
                        flush()
                        runs.append(MarkdownRun(text: content, style: .code))
                        index = source.index(after: end)
                        continue
                    }
                }
            }
            if source[index...].hasPrefix("**") || source[index...].hasPrefix("__") {
                let marker = source[index...].hasPrefix("**") ? "**" : "__"
                let contentStart = source.index(index, offsetBy: marker.count)
                if let end = markerIndex(marker, in: source, from: contentStart) {
                    let content = String(source[contentStart..<end])
                    if !content.isEmpty {
                        flush()
                        for run in inline(content, depth: depth + 1) {
                            if run.style == .plain {
                                runs.append(MarkdownRun(text: run.text, style: .bold))
                            } else {
                                runs.append(run)
                            }
                        }
                        index = source.index(end, offsetBy: marker.count)
                        continue
                    }
                }
            }
            plain.append(source[index])
            index = source.index(after: index)
        }
        flush()
        if runs.isEmpty {
            return [MarkdownRun(text: source, style: .plain)]
        }
        return runs
    }

    private static func markerIndex(_ marker: String, in source: String, from start: String.Index) -> String.Index? {
        var index = start
        while index < source.endIndex {
            if source[index...].hasPrefix(marker) {
                return index
            }
            index = source.index(after: index)
        }
        return nil
    }
}

enum MarkdownParseError: Error {
    case stalled
}

/// CommonMark ASCII punctuation. A backslash only escapes one of these.
private let escapablePunctuation: Set<Character> = [
    "!", "\"", "#", "$", "%", "&", "'", "(", ")", "*", "+", ",", "-", ".", "/",
    ":", ";", "<", "=", ">", "?", "@", "[", "\\", "]", "^", "_", "`", "{", "|", "}", "~",
]

struct MarkdownRun: Equatable {
    enum Style: Equatable {
        case plain
        case bold
        case code
    }

    var text: String
    var style: Style
}

struct MarkdownNumberedItem: Equatable {
    var number: Int
    var runs: [MarkdownRun]
}

struct MarkdownBlock: Equatable, Identifiable {
    enum Kind: Equatable {
        case heading(level: Int, runs: [MarkdownRun])
        case paragraphs([[MarkdownRun]])
        case bullets([[MarkdownRun]])
        case numbered([MarkdownNumberedItem])
        case code(String)
    }

    var id: Int
    var kind: Kind
}
