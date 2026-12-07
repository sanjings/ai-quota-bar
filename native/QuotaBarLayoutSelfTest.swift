// 不编进 App。本机：
// swiftc -parse-as-library -o /tmp/quota-bar-layout-test \
//   native/QuotaBarLayout.swift native/QuotaBarLayoutSelfTest.swift && /tmp/quota-bar-layout-test

import Foundation

private struct QuotaBarLayoutTestFailure: Error, CustomStringConvertible {
    let description: String
}

extension QuotaBarLayout {
    static func selfTest() -> Int32 {
        do {
            try runSelfTest()
            print("quota bar layout self-test ok")
            return 0
        } catch {
            fputs("\(error)\n", stderr)
            return 1
        }
    }

    private static func runSelfTest() throws {
        try expectCopy()
        try expectTypography()
        try expectPercentWidthStable()
        try expectBalanceWidthStable()
        try expectMissingCopy()
        try expectFullBar()
    }

    private static func expectCopy() throws {
        if loadingText == "额度 --" || failureText == "额度 !" || missingText == "--" || missingText == "!" {
            throw QuotaBarLayoutTestFailure(description: "空态或错误仍是单独符号")
        }
        if loadingText != "正在读取额度" || failureText != "额度读取失败" || missingText != "未取得" {
            throw QuotaBarLayoutTestFailure(description: "菜单栏空态文案不对")
        }
        for text in [loadingText, failureText, missingText] where text.count < 2 {
            throw QuotaBarLayoutTestFailure(description: "文案太短，读不出含义：\(text)")
        }
        if valueSeparator != "\u{200A}/\u{200A}" {
            throw QuotaBarLayoutTestFailure(description: "百分比分隔被改掉了")
        }
    }

    private static func expectTypography() throws {
        let tall = typography(barHeight: 33)
        let borderline = typography(barHeight: 23.5)
        let short = typography(barHeight: 22)
        let shorter = typography(barHeight: 23.49)
        if tall != borderline || short != shorter {
            throw QuotaBarLayoutTestFailure(description: "菜单栏高度分档不稳定")
        }
        if tall.labelSize < 8 || tall.labelSize >= tall.valueSize {
            throw QuotaBarLayoutTestFailure(description: "高栏标签字号不合适：\(tall.labelSize)")
        }
        if short.labelSize < 8 || short.valueSize < 10.5 || short.labelSize >= short.valueSize {
            throw QuotaBarLayoutTestFailure(description: "矮栏字号不合适")
        }
        if tall.labelSize < short.labelSize || tall.valueSize < short.valueSize {
            throw QuotaBarLayoutTestFailure(description: "高栏字号不应小于矮栏")
        }
        for item in [tall, short] {
            if item.labelWeight == "light" || item.valueWeight == "light" || item.valueWeight == "regular" {
                throw QuotaBarLayoutTestFailure(description: "字重仍然过轻：\(item)")
            }
            if item.labelWeight != "medium" || item.valueWeight != "semibold" || !item.tabularDigits {
                throw QuotaBarLayoutTestFailure(description: "字重或等宽数字不对：\(item)")
            }
            if item.columnGap != 10 || item.rowGap <= 0 || item.rowGap >= 4 {
                throw QuotaBarLayoutTestFailure(description: "行距或列距不合适：\(item)")
            }
        }
    }

    private static func expectPercentWidthStable() throws {
        let narrow = columnPlan(label: "ChatGPT", value: "4%\u{200A}/\u{200A}4%")
        let wide = columnPlan(label: "ChatGPT", value: "100%\u{200A}/\u{200A}9%")
        if narrow.widthSamples != wide.widthSamples || narrow.widthSamples != ["000%", "000%"] {
            throw QuotaBarLayoutTestFailure(description: "两位百分比的占位宽度会随位数变化：\(narrow) / \(wide)")
        }
        if narrow.shown != .segments(["4%", "4%"]) || wide.shown != .segments(["100%", "9%"]) {
            throw QuotaBarLayoutTestFailure(description: "百分比原文被改掉了")
        }
        let one = columnPlan(label: "Claude", value: "60%")
        let oneWide = columnPlan(label: "Claude", value: "100%")
        if one.widthSamples != oneWide.widthSamples || one.shown != .segments(["60%"]) {
            throw QuotaBarLayoutTestFailure(description: "单格百分比占位不稳定")
        }
        let grokNarrow = columnPlan(label: "Cursor / Grok Bot", value: "8%\u{200A}/\u{200A}8%\u{200A}/\u{200A}8%")
        let grokWide = columnPlan(label: "Cursor / Grok Bot", value: "100%\u{200A}/\u{200A}100%\u{200A}/\u{200A}100%")
        if grokNarrow.widthSamples != grokWide.widthSamples || grokNarrow.widthSamples.count != 3 {
            throw QuotaBarLayoutTestFailure(description: "三格百分比占位不稳定")
        }
        if grokNarrow.shown != .segments(["8%", "8%", "8%"]) {
            throw QuotaBarLayoutTestFailure(description: "三格百分比原文被改掉了")
        }
    }

    private static func expectBalanceWidthStable() throws {
        let small = columnPlan(label: "DeepSeek", value: "¥2.79")
        let larger = columnPlan(label: "DeepSeek", value: "¥20.79")
        if small.widthSamples != larger.widthSamples || small.widthSamples != ["¥0000.79"] {
            throw QuotaBarLayoutTestFailure(description: "余额占位会随整数位数变化：\(small) / \(larger)")
        }
        if small.shown != .segments(["¥2.79"]) || larger.shown != .segments(["¥20.79"]) {
            throw QuotaBarLayoutTestFailure(description: "余额原文被改掉了")
        }
        let big = columnPlan(label: "DeepSeek", value: "¥12345.79")
        if big.shown != .segments(["¥12345.79"]) || big.widthSamples != ["¥00000.79"] {
            throw QuotaBarLayoutTestFailure(description: "更长的余额不应被截断：\(big)")
        }
        if skeleton(big.widthSamples[0]) != skeleton("¥12345.79") {
            throw QuotaBarLayoutTestFailure(description: "余额占位的位数和原文不一致")
        }
        let dollars = columnPlan(label: "DeepSeek", value: "$8.50")
        let dollarsWide = columnPlan(label: "DeepSeek", value: "$108.50")
        if dollars.widthSamples != dollarsWide.widthSamples || dollars.shown != .segments(["$8.50"]) {
            throw QuotaBarLayoutTestFailure(description: "美元余额占位不稳定")
        }
    }

    private static func expectMissingCopy() throws {
        let chatgpt = columnPlan(label: "ChatGPT", value: "--")
        let loaded = columnPlan(label: "ChatGPT", value: "4%\u{200A}/\u{200A}12%")
        if chatgpt.shown != .message("未取得") || chatgpt.widthSamples != loaded.widthSamples {
            throw QuotaBarLayoutTestFailure(description: "ChatGPT 缺数时文案或预留宽度不对：\(chatgpt)")
        }
        let cursor = columnPlan(label: "Cursor", value: "--")
        if cursor.shown != .message(missingText) || cursor.widthSamples != ["000%", "000%"] {
            throw QuotaBarLayoutTestFailure(description: "Cursor 缺数占位不对")
        }
        let grok = columnPlan(label: "Cursor / Grok Bot", value: "--")
        let grokLoaded = columnPlan(label: "Cursor / Grok Bot", value: "1%\u{200A}/\u{200A}2%\u{200A}/\u{200A}3%")
        if grok.shown != .message(missingText) || grok.widthSamples != grokLoaded.widthSamples {
            throw QuotaBarLayoutTestFailure(description: "Grok Bot 列缺数时没有按三格预留")
        }
        let deepseek = columnPlan(label: "DeepSeek", value: "--")
        let balance = columnPlan(label: "DeepSeek", value: "¥2.79")
        if deepseek.shown != .message(missingText) {
            throw QuotaBarLayoutTestFailure(description: "DeepSeek 缺数文案不对")
        }
        if skeleton(deepseek.widthSamples[0]) != skeleton(balance.widthSamples[0]) {
            throw QuotaBarLayoutTestFailure(description: "DeepSeek 缺数预留和余额位数不一致")
        }
        let phrase = columnPlan(label: "Claude", value: "不可用")
        if phrase.shown != .message("不可用") {
            throw QuotaBarLayoutTestFailure(description: "已经是一句说明时不应再改写")
        }
    }

    private static func expectFullBar() throws {
        let columns: [(String, String)] = [
            ("ChatGPT", "4%\u{200A}/\u{200A}4%"),
            ("Claude", "12%\u{200A}/\u{200A}35%"),
            ("Cursor / Grok Bot", "92%\u{200A}/\u{200A}42%\u{200A}/\u{200A}8%"),
            ("DeepSeek", "¥2.79"),
            ("Antigravity", "3%\u{200A}/\u{200A}70%"),
        ]
        let refreshed: [(String, String)] = [
            ("ChatGPT", "100%\u{200A}/\u{200A}100%"),
            ("Claude", "8%\u{200A}/\u{200A}100%"),
            ("Cursor / Grok Bot", "100%\u{200A}/\u{200A}7%\u{200A}/\u{200A}100%"),
            ("DeepSeek", "¥18.79"),
            ("Antigravity", "100%\u{200A}/\u{200A}9%"),
        ]
        if columns.count != refreshed.count {
            throw QuotaBarLayoutTestFailure(description: "对照列数量不一致")
        }
        for (before, after) in zip(columns, refreshed) {
            if before.0 != after.0 {
                throw QuotaBarLayoutTestFailure(description: "列标签被换掉了")
            }
            let left = columnPlan(label: before.0, value: before.1)
            let right = columnPlan(label: after.0, value: after.1)
            if left.widthSamples != right.widthSamples {
                throw QuotaBarLayoutTestFailure(description: "\(before.0) 刷新后占位宽度变了")
            }
            if case .segments(let texts) = left.shown {
                if texts.joined(separator: valueSeparator) != before.1 {
                    throw QuotaBarLayoutTestFailure(description: "\(before.0) 显示值不再是原数：\(texts)")
                }
            } else {
                throw QuotaBarLayoutTestFailure(description: "\(before.0) 有数字时不应变成整句提示")
            }
        }
    }

    private static func skeleton(_ text: String) -> String {
        String(text.map { $0.isNumber ? "0" : $0 })
    }
}

@main
struct QuotaBarLayoutSelfTestMain {
    static func main() {
        exit(QuotaBarLayout.selfTest())
    }
}
