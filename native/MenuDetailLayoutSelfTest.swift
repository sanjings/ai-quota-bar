// 不编进 App。本机：
// swiftc -parse-as-library -o /tmp/menu-detail-layout-test \
//   native/MenuDetailLayout.swift native/MenuDetailLayoutSelfTest.swift \
//   && /tmp/menu-detail-layout-test

import Foundation

private struct MenuDetailLayoutTestFailure: Error, CustomStringConvertible {
    let description: String
}

private func luminance(_ color: MenuRGB) -> Double {
    func channel(_ value: Double) -> Double {
        if value <= 0.04045 { return value / 12.92 }
        return pow((value + 0.055) / 1.055, 2.4)
    }
    return 0.2126 * channel(color.red) + 0.7152 * channel(color.green) + 0.0722 * channel(color.blue)
}

private func contrast(_ color: MenuRGB, _ background: MenuRGB) -> Double {
    let left = luminance(color)
    let right = luminance(background)
    let lighter = max(left, right)
    let darker = min(left, right)
    return (lighter + 0.05) / (darker + 0.05)
}

private func expect(_ condition: Bool, _ message: String) throws {
    if !condition {
        throw MenuDetailLayoutTestFailure(description: message)
    }
}

private func requireTone(_ tone: String, dark: Bool) throws -> MenuRGB {
    guard let color = MenuDetailLayout.textColor(tone: tone, dark: dark) else {
        throw MenuDetailLayoutTestFailure(description: "缺少 \(tone) \(dark ? "深色" : "亮色")")
    }
    return color
}

private func expectHierarchy(dark: Bool) throws {
    let title = try requireTone("title", dark: dark)
    let label = try requireTone("label", dark: dark)
    let secondary = try requireTone("secondary", dark: dark)
    let titleL = luminance(title)
    let labelL = luminance(label)
    let secondaryL = luminance(secondary)
    if dark {
        try expect(titleL > labelL && labelL > secondaryL, "深色标题、名称、说明的明暗顺序反了")
    } else {
        try expect(titleL < labelL && labelL < secondaryL, "亮色标题、名称、说明的明暗顺序反了")
    }
}

private func expectReadable(_ tone: String, dark: Bool, background: MenuRGB) throws {
    let color = try requireTone(tone, dark: dark)
    let ratio = contrast(color, background)
    try expect(ratio >= 4.5, "\(tone) \(dark ? "深色" : "亮色") 对比不够：\(ratio)")
}

private func expectStatesDistinct(dark: Bool) throws {
    let ok = try requireTone("ok", dark: dark)
    let warn = try requireTone("warn", dark: dark)
    let danger = try requireTone("danger", dark: dark)
    try expect(ok != warn && warn != danger && ok != danger, "正常、预警、危险撞色了")
    if dark {
        try expect(warn.green > warn.blue + 0.25, "深色预警应是琥珀，而不是红")
        try expect(danger.red > 0.9 && danger.green > 0.4 && danger.blue > 0.4,
                   "深色危险应是柔和的红，而不是纯红")
        try expect(abs(danger.green - danger.blue) < 0.15, "深色危险的色相偏了")
    } else {
        try expect(warn.red > warn.green && warn.green > warn.blue && warn.blue < 0.05,
                   "亮色预警应是琥珀")
        try expect(danger.red > 0.6 && danger.red < 0.9 && danger.green < 0.2 && danger.blue < 0.2,
                   "亮色危险应是沉一点的红，而不是 #FF1111")
        try expect(ok.blue > ok.red && ok.blue > ok.green, "亮色正常态应是克制的蓝")
    }
    let laser = MenuRGB(red: 1, green: 17.0 / 255, blue: 17.0 / 255)
    try expect(danger != laser && warn != laser, "预警或危险仍是刺眼的纯红")
}

@main
struct MenuDetailLayoutSelfTestMain {
    static func main() {
        do {
            try run()
            print("menu detail layout self-test ok")
        } catch {
            fputs("\(error)\n", stderr)
            exit(1)
        }
    }

    private static func run() throws {
        try expect(MenuDetailLayout.textColor(tone: "nope", dark: false) == nil, "未知 tone 不应有颜色")
        try expect(MenuDetailLayout.percentRight == 168, "百分比右缘被改了")
        try expect(MenuDetailLayout.meterGap == 12, "进度轨间距被改了")
        try expect(MenuDetailLayout.meterOrigin(percentRight: nil) == 180, "缺省进度起点不对")
        try expect(MenuDetailLayout.meterOrigin(percentRight: 168) == 180, "进度应紧挨百分比右缘")
        try expect(MenuDetailLayout.meterOrigin(percentRight: nil) > MenuDetailLayout.percentRight + 8,
                   "进度轨和数字贴得太近")
        try expect(MenuDetailLayout.trendTextLimit(percentRight: nil) == 172,
                   "趋势文字应在曲线左缘前留出空隙")
        try expect(MenuDetailLayout.trendTextLimit(percentRight: 168) == 172,
                   "趋势文字右缘应和进度列保持同一基线")
        try expect(MenuDetailLayout.trendTextLimit(percentRight: -20) == 0,
                   "没有可用宽度时不应返回负数")

        try expect(MenuDetailLayout.fraction(-5) == 0, "负数进度应是空轨")
        try expect(MenuDetailLayout.fraction(0) == 0, "0% 填充应为 0")
        try expect(MenuDetailLayout.fraction(50) == 0.5, "50% 应对半")
        try expect(MenuDetailLayout.fraction(100) == 1, "100% 应画满")
        try expect(MenuDetailLayout.fraction(140) == 1, "超过 100 应夹住")
        try expect(MenuDetailLayout.fraction(.nan) == 0, "非数字进度应是空轨")

        try expect(MenuDetailLayout.fillWidth(meterWidth: 56, fraction: 0) == 0, "0% 不该有填充")
        let sliver = MenuDetailLayout.fillWidth(meterWidth: 56, fraction: 0.01)
        try expect(sliver >= MenuDetailLayout.barHeight && sliver < 56, "很小的用量应能看见一个圆头")
        try expect(MenuDetailLayout.fillWidth(meterWidth: 56, fraction: 1) == 56, "满格应铺满轨宽")
        try expect(MenuDetailLayout.fillWidth(meterWidth: 0, fraction: 1) == 0, "没有宽度就不填充")

        try expect(MenuDetailLayout.showsMeter(progress: 0, meter: 56, actionable: false),
                   "0% 也要留出进度轨")
        try expect(!MenuDetailLayout.showsMeter(progress: 40, meter: 56, actionable: true),
                   "可点行不能画进度轨")
        try expect(!MenuDetailLayout.showsMeter(progress: nil, meter: 56, actionable: false),
                   "没有进度时不画")
        try expect(!MenuDetailLayout.showsMeter(progress: 40, meter: 0, actionable: false),
                   "宽度为 0 时不画")
        try expect(!MenuDetailLayout.showsMeter(progress: .nan, meter: 56, actionable: false),
                   "非数字进度不画")

        let white = MenuRGB(red: 1, green: 1, blue: 1)
        let darkBackground = MenuRGB(red: 44.0 / 255, green: 44.0 / 255, blue: 46.0 / 255)
        let washed = MenuRGB(red: 136.0 / 255, green: 135.0 / 255, blue: 128.0 / 255)
        for tone in ["title", "label", "secondary", "ok", "warn", "danger"] {
            try expectReadable(tone, dark: false, background: white)
            try expectReadable(tone, dark: true, background: darkBackground)
        }
        let secondary = try requireTone("secondary", dark: false)
        try expect(contrast(secondary, white) > contrast(washed, white),
                   "次要说明仍比原来的灰更发灰")
        try expectHierarchy(dark: false)
        try expectHierarchy(dark: true)
        try expectStatesDistinct(dark: false)
        try expectStatesDistinct(dark: true)

        for dark in [false, true] {
            let track = MenuDetailLayout.trackColor(dark: dark)
            let background = dark ? darkBackground : white
            let ratio = contrast(track, background)
            try expect(ratio >= 1.2 && ratio <= 3, "进度轨底色应看得见，但不要抢数字：\(ratio)")
            let warn = try requireTone("warn", dark: dark)
            let danger = try requireTone("danger", dark: dark)
            try expect(track != warn && track != danger, "进度轨底色不应等于预警或危险")
            try expect(MenuDetailLayout.meterFill(tone: "warn", dark: dark) == warn, "预警填充应跟数字同色")
            try expect(MenuDetailLayout.meterFill(tone: "danger", dark: dark) == danger, "危险填充应跟数字同色")
            try expect(MenuDetailLayout.meterFill(tone: "warn", dark: dark)
                       != MenuDetailLayout.meterFill(tone: "danger", dark: dark),
                       "预警和危险的进度填充撞了")
        }
    }
}
