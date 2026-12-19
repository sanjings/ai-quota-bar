// 下拉详情的层级和进度轨。不依赖 AppKit，方便单独自测。
//
// 菜单栏那一列仍用系统文字色。这里只服务点开后的详情：
//   标题（数据源名字）半粗、最醒目的中性色
//   主数字（已用百分比或余额）半粗，并按正常 / 预警 / 危险上色
//   次要说明（重置时间、月结时间、计费周期、赠金拆分）小一号、更淡，但不要发灰
//
// 进度不再排成整行方块字符。有百分比时，在数字右缘外侧画一条细轨。
// 关掉「显示进度条」或格数为 0 时不画轨；文字列的 tab 仍由 report.py 保留。
// 可点行（刷新、配置、充值）永远不画轨，点击留给系统菜单项。
//
// percentRight 必须和 report.py 的 PERCENT_RIGHT 相同。
// 菜单行自己会带 tabsRight；percentRight 只在缺省时使用。

import Foundation

struct MenuRGB: Equatable {
    var red: Double
    var green: Double
    var blue: Double
}

enum MenuDetailLayout {
    static let percentRight: Double = 168
    static let meterGap: Double = 12
    static let defaultMeterPoints: Double = 112
    static let barHeight: Double = 6
    static let trendTextGap: Double = 8

    static func meterOrigin(percentRight: Double?) -> Double {
        (percentRight ?? self.percentRight) + meterGap
    }

    /// 趋势行文字（含前导 tab）在曲线左缘前保留一段空隙，避免与曲线重叠。
    static func trendTextLimit(percentRight: Double?) -> Double {
        max(0, meterOrigin(percentRight: percentRight) - trendTextGap)
    }

    /// 0...100 收成 0...1。非数字当成空轨。
    static func fraction(_ percent: Double) -> Double {
        if percent.isNaN || percent.isInfinite { return 0 }
        return min(1, max(0, percent / 100))
    }

    /// 有进度、宽度为正、并且这一行不能点时，才画轨。
    static func showsMeter(progress: Double?, meter: Double?, actionable: Bool) -> Bool {
        if actionable { return false }
        guard let meter, meter > 0 else { return false }
        guard let progress, progress.isFinite else { return false }
        return true
    }

    /// 填充宽度。不到一条的用量仍留出一个圆头，避免 1% 看不见；0% 只留空轨。
    static func fillWidth(meterWidth: Double, fraction: Double, thickness: Double? = nil) -> Double {
        if meterWidth <= 0 || fraction <= 0 { return 0 }
        let clamped = min(1, max(0, fraction))
        let bar = thickness ?? barHeight
        return min(meterWidth, max(bar, meterWidth * clamped))
    }

    static func textColor(tone: String, dark: Bool) -> MenuRGB? {
        switch tone {
        case "title":
            return dark ? rgb(0xF5, 0xF5, 0xF7) : rgb(0x1C, 0x1C, 0x1E)
        case "label":
            return dark ? rgb(0xEB, 0xEB, 0xF0) : rgb(0x3A, 0x3A, 0x3C)
        case "secondary":
            return dark ? rgb(0xB4, 0xB4, 0xB8) : rgb(0x63, 0x63, 0x66)
        case "ok":
            return dark ? rgb(0x7E, 0xB6, 0xE8) : rgb(0x2F, 0x6F, 0xAD)
        case "warn":
            return dark ? rgb(0xE6, 0xA2, 0x3C) : rgb(0xB8, 0x4E, 0x00)
        case "danger":
            return dark ? rgb(0xFF, 0x8A, 0x80) : rgb(0xC4, 0x1A, 0x16)
        default:
            return nil
        }
    }

    static func trackColor(dark: Bool) -> MenuRGB {
        dark ? rgb(0x5C, 0x5C, 0x60) : rgb(0xD8, 0xD8, 0xDE)
    }

    static func meterFill(tone: String, dark: Bool) -> MenuRGB {
        textColor(tone: tone, dark: dark) ?? textColor(tone: "ok", dark: dark)!
    }

    private static func rgb(_ red: Int, _ green: Int, _ blue: Int) -> MenuRGB {
        MenuRGB(
            red: Double(red) / 255,
            green: Double(green) / 255,
            blue: Double(blue) / 255)
    }
}
