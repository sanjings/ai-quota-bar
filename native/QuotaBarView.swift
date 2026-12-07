// QuotaBarView — 菜单栏自绘视图
//
// 为什么不用 NSStatusItem.button.attributedTitle：
//   1. 垂直居中：attributedTitle 贴菜单栏上沿，只能用 baselineOffset 猜；
//      自绘可以按字体度量把两行放在栏高正中。
//   2. 列内对齐：标签和数值各自在列宽里居中，列距固定。
//   3. 无行高裁切风险（attributedTitle 的 maximumLineHeight 小于字体
//      行高时会裁掉字形）。
//
// 字号和占位规则在 QuotaBarLayout。数值用等宽数字，并按 100% / 四位整数
// 余额预留宽度，刷新时列宽不跟着位数变。
//
// 配色约定：菜单栏一律系统文字色（深色菜单栏下呈白色，自动适配），
// 预警配色只出现在下拉菜单里（见 main.swift 的 buildMenu）。
// 某一列没有数字时写「未取得」，仍是系统文字色，不另上预警色。

import Cocoa

struct QuotaColumn {
    let label: String
    let value: String
}

enum QuotaBarContent {
    case placeholder(String)
    case error(String)
    case columns([QuotaColumn])
}

final class QuotaBarView: NSView {

    var content: QuotaBarContent = .placeholder(QuotaBarLayout.loadingText) {
        didSet {
            needsDisplay = true
            invalidateIntrinsicContentSize()
        }
    }

    /// 点击（左/右键）回调，由 main.swift 接去弹菜单
    var onClick: (() -> Void)?

    // MARK: - 布局参数

    /// 布局参考高度：状态栏项窗口的真实高度（Tahoe 刘海屏为 33pt）。
    /// 系统给按钮的高度仍是老公约 22pt（即便窗口 33pt），按 bounds
    /// 布局会永远拿不到大字号分支，垂直中心也会偏低。
    private var layoutHeight: CGFloat { window?.frame.height ?? bounds.height }

    private var typography: QuotaBarLayout.Typography {
        QuotaBarLayout.typography(barHeight: Double(layoutHeight))
    }

    private var valueFont: NSFont {
        font(size: typography.valueSize, weight: typography.valueWeight, tabular: typography.tabularDigits)
    }

    private var labelFont: NSFont {
        font(size: typography.labelSize, weight: typography.labelWeight, tabular: false)
    }

    private var columnGap: CGFloat { CGFloat(typography.columnGap) }

    // 注意：不要使用 isFlipped = true。
    // 实测 NSString.draw(at:) 在翻转上下文里绘制点会变成"文本顶部"，
    // 在普通（y 向上）上下文里才是 baseline 起点。本视图保持非翻转，
    // 所有 y 坐标从视图底边向上计算。

    // MARK: - 尺寸

    override var intrinsicContentSize: NSSize {
        let width: CGFloat
        switch content {
        case .placeholder(let text), .error(let text):
            width = textWidth(text, font: valueFont)
        case .columns(let cols):
            width = cols.map(columnWidth).reduce(0, +)
                + columnGap * CGFloat(max(cols.count - 1, 0))
        }
        return NSSize(width: ceil(width), height: NSView.noIntrinsicMetric)
    }

    private func font(size: Double, weight: String, tabular: Bool) -> NSFont {
        let nsWeight: NSFont.Weight = weight == "semibold" ? .semibold : .medium
        let points = CGFloat(size)
        if tabular {
            return .monospacedDigitSystemFont(ofSize: points, weight: nsWeight)
        }
        return .systemFont(ofSize: points, weight: nsWeight)
    }

    private func textWidth(_ text: String, font: NSFont) -> CGFloat {
        (text as NSString).size(withAttributes: [.font: font]).width
    }

    private func textAttrs(_ font: NSFont) -> [NSAttributedString.Key: Any] {
        [.font: font, .foregroundColor: NSColor.labelColor]
    }

    private func plan(for column: QuotaColumn) -> QuotaBarLayout.ColumnPlan {
        QuotaBarLayout.columnPlan(label: column.label, value: column.value)
    }

    /// 样本宽度和实际字符串宽度取较大者。等宽数字下，100% 与 000% 同宽，
    /// 4% 更窄，所以列宽停在样本上，不随当前位数变。
    private func valueBlockWidth(_ plan: QuotaBarLayout.ColumnPlan) -> CGFloat {
        switch plan.shown {
        case .message(let text):
            return max(samplesWidth(plan.widthSamples), textWidth(text, font: valueFont))
        case .segments(let segments):
            return segmentBlockWidth(segments, samples: plan.widthSamples)
        }
    }

    private func samplesWidth(_ samples: [String]) -> CGFloat {
        var width: CGFloat = 0
        let gap = textWidth(QuotaBarLayout.valueSeparator, font: valueFont)
        for (index, sample) in samples.enumerated() {
            if index > 0 { width += gap }
            width += textWidth(sample, font: valueFont)
        }
        return width
    }

    private func segmentBlockWidth(_ segments: [String], samples: [String]) -> CGFloat {
        var width: CGFloat = 0
        let gap = textWidth(QuotaBarLayout.valueSeparator, font: valueFont)
        for (index, pair) in zip(segments, samples).enumerated() {
            if index > 0 { width += gap }
            width += max(textWidth(pair.0, font: valueFont), textWidth(pair.1, font: valueFont))
        }
        return width
    }

    private func columnWidth(_ column: QuotaColumn) -> CGFloat {
        let planned = plan(for: column)
        return max(textWidth(column.label, font: labelFont), valueBlockWidth(planned))
    }

    // MARK: - 绘制

    override func draw(_ dirtyRect: NSRect) {
        switch content {
        case .placeholder(let text), .error(let text):
            drawSingleLine(text)
        case .columns(let cols):
            drawColumns(cols)
        }
    }

    private func drawSingleLine(_ text: String) {
        let x = (bounds.width - textWidth(text, font: valueFont)) / 2
        draw(text, at: NSPoint(x: x, y: centeredBaseline(for: valueFont)), font: valueFont)
    }

    private func drawColumns(_ cols: [QuotaColumn]) {
        let lines = baselines()
        var x: CGFloat = 0
        for column in cols {
            let planned = plan(for: column)
            let width = columnWidth(column)
            let labelWidth = textWidth(column.label, font: labelFont)
            let blockWidth = valueBlockWidth(planned)
            draw(column.label,
                 at: NSPoint(x: x + (width - labelWidth) / 2, y: lines.label),
                 font: labelFont)
            drawValue(planned,
                      left: x + (width - blockWidth) / 2,
                      baseline: lines.value)
            x += width + columnGap
        }
    }

    private func drawValue(_ plan: QuotaBarLayout.ColumnPlan, left: CGFloat, baseline: CGFloat) {
        switch plan.shown {
        case .message(let text):
            let block = valueBlockWidth(plan)
            let width = textWidth(text, font: valueFont)
            draw(text, at: NSPoint(x: left + (block - width) / 2, y: baseline), font: valueFont)
        case .segments(let segments):
            var x = left
            let separator = QuotaBarLayout.valueSeparator
            let gap = textWidth(separator, font: valueFont)
            for (index, pair) in zip(segments, plan.widthSamples).enumerated() {
                if index > 0 {
                    draw(separator, at: NSPoint(x: x, y: baseline), font: valueFont)
                    x += gap
                }
                let box = max(textWidth(pair.0, font: valueFont), textWidth(pair.1, font: valueFont))
                let textW = textWidth(pair.0, font: valueFont)
                draw(pair.0, at: NSPoint(x: x + box - textW, y: baseline), font: valueFont)
                x += box
            }
        }
    }

    /// 两行作为一个整体在菜单栏高度里居中。行距留在标签下降部（p、g、y）
    /// 和数字大写字顶之间，避免叠在一起。
    private func baselines() -> (label: CGFloat, value: CGFloat) {
        let gap = CGFloat(typography.rowGap)
        let labelAscent = labelFont.ascender
        let labelDescent = -labelFont.descender
        let valueCap = valueFont.capHeight
        let valueDescent = -valueFont.descender
        let ink = labelAscent + labelDescent + gap + valueCap + valueDescent
        let topPad = max(1, (layoutHeight - ink) / 2)
        let labelBaseline = layoutHeight - topPad - labelAscent
        var valueBaseline = labelBaseline - labelDescent - gap - valueCap
        let lowest = -valueFont.descender
        if valueBaseline < lowest {
            valueBaseline = lowest
        }
        return (labelBaseline, valueBaseline)
    }

    private func centeredBaseline(for font: NSFont) -> CGFloat {
        (layoutHeight - (font.ascender - font.descender)) / 2 - font.descender
    }

    private func draw(_ text: String, at point: NSPoint, font: NSFont) {
        (text as NSString).draw(at: point, withAttributes: textAttrs(font))
    }

    // MARK: - 视图尺寸跟随窗口

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        syncFrameToWindow()
    }

    override func layout() {
        super.layout()
        syncFrameToWindow()
    }

    /// 视图扩到整个状态栏项窗口：系统给的按钮只有 22pt 老公约高度且
    /// 贴在窗口底边，而窗口本身是新菜单栏高度（33pt）。AppKit 默认
    /// 不裁剪子视图，绘制与点击可以延伸到按钮之外的窗口区域。
    private func syncFrameToWindow() {
        guard let window, let button = superview, window.frame.height > 0 else { return }
        let target = NSRect(x: -button.frame.origin.x, y: -button.frame.origin.y,
                            width: window.frame.width, height: window.frame.height)
        if frame != target { frame = target }
    }

    // MARK: - 事件与外观

    override func mouseDown(with event: NSEvent) { onClick?() }
    override func rightMouseDown(with event: NSEvent) { onClick?() }

    override func viewDidChangeEffectiveAppearance() {
        needsDisplay = true
    }
}
