// 菜单栏两行摘要的排版规则。不依赖 AppKit，方便单独自测。
//
// 各列的标签和数值仍来自取数结果。这里只决定：
//   - 字号和字重（矮菜单栏、高菜单栏各一套）
//   - 百分比、余额按固定位数占位，避免 4% 变成 100% 时列宽左右跳
//   - 没有数字时显示完整短句，而不是「--」或「!」
//
// 占位样本（如 000%）只用来量宽度，不会画到菜单栏上。
// 真正画出来的仍是原来的数字。颜色由 QuotaBarView 统一用系统文字色。

import Foundation

enum QuotaBarLayout {
    static let loadingText = "正在读取额度"
    static let failureText = "额度读取失败"
    static let missingText = "未取得"
    /// 与取数结果里的发丝空格一致，斜线两侧不改成别的间距。
    static let valueSeparator = "\u{200A}/\u{200A}"

    struct Typography: Equatable {
        var labelSize: Double
        var valueSize: Double
        var labelWeight: String
        var valueWeight: String
        /// 数值用等宽数字，同一位数的 1 和 8 不会挤动后面的列。
        var tabularDigits: Bool
        var columnGap: Double
        var rowGap: Double
    }

    struct ColumnPlan: Equatable {
        enum Shown: Equatable {
            /// 整格一句可读文案，例如「未取得」。
            case message(String)
            /// 与取数结果对应的各格原文，如「4%」「¥2.79」。
            case segments([String])
        }

        var shown: Shown
        /// 与 shown 的各格对齐；message 时是这一列预留的宽度样本。
        var widthSamples: [String]
    }

    /// 33pt 左右的高菜单栏用大一号；22pt 老菜单栏收一档，避免两行被裁切。
    static func typography(barHeight: Double) -> Typography {
        if barHeight >= 23.5 {
            return Typography(
                labelSize: 9,
                valueSize: 12,
                labelWeight: "medium",
                valueWeight: "semibold",
                tabularDigits: true,
                columnGap: 10,
                rowGap: 2.5)
        }
        return Typography(
            labelSize: 8,
            valueSize: 10.5,
            labelWeight: "medium",
            valueWeight: "semibold",
            tabularDigits: true,
            columnGap: 10,
            rowGap: 1.5)
    }

    static func columnPlan(label: String, value: String) -> ColumnPlan {
        let trimmed = value.trimmingCharacters(in: trimSet)
        if isMissing(trimmed) {
            return ColumnPlan(shown: .message(missingText), widthSamples: reservedSamples(for: label))
        }
        let parts = slots(in: trimmed)
        if parts.count == 1, parseNumber(parts[0]) == nil {
            return ColumnPlan(shown: .message(parts[0]), widthSamples: [parts[0]])
        }
        var segments: [String] = []
        var samples: [String] = []
        for part in parts where !part.isEmpty {
            segments.append(part)
            samples.append(widthSample(for: part))
        }
        return ColumnPlan(shown: .segments(segments), widthSamples: samples)
    }

    // MARK: - 解析

    private static let trimSet = CharacterSet.whitespacesAndNewlines.union(
        CharacterSet(charactersIn: "\u{200A}\u{2009}\u{2007}\u{2008}\u{00A0}\u{202F}"))

    private struct ParsedNumber {
        var prefix: String
        var intDigits: String
        var fraction: String
        var suffix: String
    }

    private static func slots(in value: String) -> [String] {
        value.split(separator: "/", omittingEmptySubsequences: false).map {
            $0.trimmingCharacters(in: trimSet)
        }
    }

    /// 整格没有字母也没有数字，就是占位符号（「--」「!」这类）。
    private static func isMissing(_ value: String) -> Bool {
        let parts = slots(in: value)
        if parts.isEmpty { return true }
        return parts.allSatisfy { part in
            !part.contains(where: { $0.isLetter || $0.isNumber })
        }
    }

    private static func parseNumber(_ slot: String) -> ParsedNumber? {
        let chars = Array(slot)
        guard let start = chars.firstIndex(where: { $0.isNumber }) else { return nil }
        let prefix = String(chars[..<start])
        var index = start
        var intDigits = ""
        while index < chars.count, chars[index].isNumber {
            intDigits.append(chars[index])
            index += 1
        }
        var fraction = ""
        if index < chars.count, chars[index] == "." {
            var cursor = index + 1
            var digits = ""
            while cursor < chars.count, chars[cursor].isNumber {
                digits.append(chars[cursor])
                cursor += 1
            }
            if !digits.isEmpty {
                fraction = "." + digits
                index = cursor
            }
        }
        let suffix = String(chars[index...])
        if intDigits.isEmpty { return nil }
        return ParsedNumber(prefix: prefix, intDigits: intDigits, fraction: fraction, suffix: suffix)
    }

    private static func widthSample(for slot: String) -> String {
        guard let parsed = parseNumber(slot) else { return slot }
        if parsed.suffix == "%" || parsed.suffix == "％" {
            let zeros = String(repeating: "0", count: max(3, parsed.intDigits.count))
            return parsed.prefix + zeros + parsed.suffix
        }
        // 余额：整数至少留 4 位，小数保持原样。多出来的位数照实加宽，不截断。
        if parsed.suffix.isEmpty && (!parsed.prefix.isEmpty || !parsed.fraction.isEmpty) {
            let zeros = String(repeating: "0", count: max(4, parsed.intDigits.count))
            return parsed.prefix + zeros + parsed.fraction
        }
        return slot
    }

    /// 还没有数字时，按这一列平时的形状留宽：
    /// 百分比两格；带 Grok Bot 的三格；DeepSeek 按常见的两位小数余额。
    private static func reservedSamples(for label: String) -> [String] {
        if label == "DeepSeek" {
            return ["¥0000.00"]
        }
        let groups = label.contains("Grok") ? 3 : 2
        return Array(repeating: "000%", count: groups)
    }
}
