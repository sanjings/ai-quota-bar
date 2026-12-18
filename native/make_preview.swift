// 离屏渲染 README 产品预览图（docs/preview.png）。
//
// 用法：
//   swiftc -O -D PREVIEW -o /tmp/make_preview \
//     native/main.swift native/MenuDetailLayout.swift native/TrendChartLayout.swift \
//     native/QuotaBarView.swift native/UpdateCheck.swift native/SettingsConfig.swift \
//     native/SettingsFormLayout.swift native/OnboardingGuide.swift \
//     native/SettingsWindow.swift native/QuotaNotifier.swift native/make_preview.swift \
//     -framework Cocoa -framework UserNotifications \
//     && /tmp/make_preview docs/preview.png
//
// 只使用完全合成的演示数据，不运行 App、不创建状态栏项，也不读取真实额度、
// 账号、配置或钥匙串。画面由 App 现有的 Swift 视图与菜单构建逻辑离屏绘制。

import AppKit

private let leadingInset: CGFloat = 16.5
private let labelTab = 15.0
private let percentRight = 168.0
private let meterWidth = 112.0
private let scale: CGFloat = 2.0

private func hex(_ value: UInt32, alpha: CGFloat = 1) -> NSColor {
    NSColor(
        srgbRed: CGFloat((value >> 16) & 0xFF) / 255,
        green: CGFloat((value >> 8) & 0xFF) / 255,
        blue: CGFloat(value & 0xFF) / 255,
        alpha: alpha)
}

private func segment(
    _ text: String,
    tone: String? = nil,
    emphasis: String? = nil,
    tabular: Bool = false
) -> [String: Any] {
    var result: [String: Any] = ["text": text]
    if let tone { result["tone"] = tone }
    if let emphasis { result["emphasis"] = emphasis }
    if tabular { result["tabular"] = true }
    return result
}

private func separator() -> [String: Any] {
    ["kind": "sep"]
}

private func sectionTitle(_ name: String) -> [String: Any] {
    [
        "kind": "item",
        "style": "title",
        "segments": [segment(name, tone: "title", emphasis: "semibold")],
    ]
}

private func metricRow(
    _ label: String,
    _ pct: Double,
    tone: String
) -> [String: Any] {
    [
        "kind": "item",
        "style": "metric",
        "tabs": [labelTab],
        "tabsRight": [percentRight],
        "segments": [
            segment("\t\(label)", tone: "label"),
            segment(
                "\t\(String(format: "%.1f%%", pct))",
                tone: tone,
                emphasis: "semibold",
                tabular: true),
        ],
        "progress": pct,
        "meter": meterWidth,
    ]
}

private func titledMeter(_ name: String, _ pct: Double, tone: String) -> [String: Any] {
    [
        "kind": "item",
        "style": "title",
        "tabsRight": [percentRight],
        "segments": [
            segment(name, tone: "title", emphasis: "semibold"),
            segment(
                "\t\(String(format: "%.1f%%", pct))",
                tone: tone,
                emphasis: "semibold",
                tabular: true),
        ],
        "progress": pct,
        "meter": meterWidth,
    ]
}

private func note(_ text: String) -> [String: Any] {
    [
        "kind": "item",
        "title": text,
        "tone": "secondary",
        "style": "note",
        "size": 12,
        "tabs": [labelTab],
    ]
}

private func trendRow(_ conclusion: String, values: [Double], tone: String) -> [String: Any] {
    [
        "kind": "item",
        "style": "note",
        "size": 12,
        "tabs": [labelTab],
        "segments": [
            segment("\t趋势  ", tone: "secondary"),
            segment(conclusion, tone: tone, emphasis: "semibold"),
        ],
        "meter": meterWidth,
        "trend": ["values": values, "tone": tone],
    ]
}

private func deepseekRow(_ total: Double, tone: String) -> [String: Any] {
    [
        "kind": "item",
        "style": "title",
        "segments": [
            segment("DeepSeek", tone: "title", emphasis: "semibold"),
            segment("  余额", tone: "label"),
            segment(
                "  \(String(format: "¥%.2f", total))",
                tone: tone,
                emphasis: "semibold",
                tabular: true),
        ],
    ]
}

/// 完全合成的演示 payload。数值只用于展示，不来自任何真实账户。
private func syntheticPayload() -> [String: Any] {
    let thinSpace = "\u{200A}"
    let columns: [[String: Any]] = [
        ["label": "ChatGPT", "value": "42%\(thinSpace)/\(thinSpace)18%", "color": "#3B82F6"],
        ["label": "Claude", "value": "28%\(thinSpace)/\(thinSpace)46%", "color": "#3B82F6"],
        ["label": "Cursor / Grok Bot", "value": "61%\(thinSpace)/\(thinSpace)24%\(thinSpace)/\(thinSpace)12%", "color": "#F59E0B"],
        ["label": "DeepSeek", "value": "¥88.60", "color": "#3B82F6"],
    ]

    var menu: [[String: Any]] = []
    menu.append(sectionTitle("ChatGPT"))
    menu.append(metricRow("5小时额度", 42.0, tone: "ok"))
    menu.append(note("\t重置时间  09/18 14:00 · 4 小时 19 分钟"))
    menu.append(trendRow(
        "预计剩余 2 小时 30 分钟",
        values: [26, 28, 30, 31, 33, 35, 38, 42],
        tone: "ok"))
    menu.append(metricRow("周额度", 18.0, tone: "ok"))

    menu.append(separator())
    menu.append(sectionTitle("Claude"))
    menu.append(metricRow("5小时额度", 28.0, tone: "ok"))
    menu.append(note("\t重置时间  09/18 13:00 · 3 小时 19 分钟"))
    menu.append(metricRow("周额度", 46.0, tone: "ok"))
    menu.append(note("\t重置时间  09/21 08:00 · 2 天 22 小时"))

    menu.append(separator())
    menu.append(titledMeter("Cursor Pro", 61.0, tone: "warn"))
    menu.append(trendRow(
        "预计剩余 6 天 4 小时",
        values: [38, 42, 45, 49, 52, 55, 58, 61],
        tone: "warn"))
    menu.append(metricRow("Cursor Models", 61.0, tone: "warn"))
    menu.append(metricRow("Others Models", 24.0, tone: "ok"))
    menu.append(metricRow("Grok Bot", 12.0, tone: "ok"))
    menu.append(note("\t重置倒计时  12 天 6 小时 12 分钟"))

    menu.append(separator())
    menu.append(deepseekRow(88.60, tone: "ok"))
    menu.append(note("\t赠金余额 ¥12.50 · 充值余额 ¥76.10"))
    menu.append(trendRow(
        "预计剩余 18 天 4 小时",
        values: [96.0, 94.5, 93.0, 91.5, 90.5, 89.5, 88.6],
        tone: "ok"))

    menu.append(separator())
    menu.append([
        "kind": "item",
        "refresh": true,
        "segments": [
            segment("上次更新 09:41:00", tone: "secondary"),
            segment(" · 手动刷新"),
        ],
    ])

    return [
        "stale": false,
        "columns": columns,
        "menu": menu,
        "alerts": [Any](),
        "notificationsEnabled": true,
    ]
}

private func makeBitmap(width: Int, height: Int) -> (NSBitmapImageRep, NSGraphicsContext) {
    let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: width,
        pixelsHigh: height,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0)!
    rep.size = NSSize(width: CGFloat(width) / scale, height: CGFloat(height) / scale)
    let context = NSGraphicsContext(bitmapImageRep: rep)!
    context.imageInterpolation = .high
    context.shouldAntialias = true
    return (rep, context)
}

/// 把实际 Swift 视图画进 2x 位图。调用方负责当前 graphics context。
private func renderView(_ view: NSView, dark: NSAppearance) -> NSImage? {
    let size = view.bounds.size
    guard size.width > 0, size.height > 0 else { return nil }
    let pixelWidth = Int(ceil(size.width * scale))
    let pixelHeight = Int(ceil(size.height * scale))
    let (rep, context) = makeBitmap(width: pixelWidth, height: pixelHeight)
    rep.size = size

    NSGraphicsContext.saveGraphicsState()
    let viewContext = NSGraphicsContext(cgContext: context.cgContext, flipped: view.isFlipped)
    if view.isFlipped {
        context.cgContext.translateBy(x: 0, y: size.height)
        context.cgContext.scaleBy(x: 1, y: -1)
    }
    NSGraphicsContext.current = viewContext
    dark.performAsCurrentDrawingAppearance {
        view.appearance = dark
        view.draw(view.bounds)
    }
    NSGraphicsContext.restoreGraphicsState()

    let image = NSImage(size: size)
    image.addRepresentation(rep)
    return image
}

private func drawAttributedTitle(
    _ attributed: NSAttributedString,
    x: CGFloat,
    rowY: CGFloat,
    rowHeight: CGFloat
) {
    let size = attributed.size()
    attributed.draw(at: NSPoint(
        x: x,
        y: rowY + (rowHeight - size.height) / 2))
}

private func drawSystemRow(
    title: String,
    symbol: String,
    panelX: CGFloat,
    rowY: CGFloat,
    rowHeight: CGFloat,
    tint: NSColor
) {
    let symbolConfig = NSImage.SymbolConfiguration(pointSize: 13, weight: .medium)
        .applying(NSImage.SymbolConfiguration(paletteColors: [tint]))
    if let icon = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?
        .withSymbolConfiguration(symbolConfig) {
        let iconSize = icon.size
        icon.draw(
            in: NSRect(
                x: panelX + 12,
                y: rowY + (rowHeight - iconSize.height) / 2,
                width: iconSize.width,
                height: iconSize.height),
            from: .zero,
            operation: .sourceOver,
            fraction: 1,
            respectFlipped: false,
            hints: [.interpolation: NSImageInterpolation.high.rawValue])
    }
    let paragraph = NSMutableParagraphStyle()
    paragraph.alignment = .left
    let attrs: [NSAttributedString.Key: Any] = [
        .font: NSFont.systemFont(ofSize: 13, weight: .regular),
        .foregroundColor: tint,
        .paragraphStyle: paragraph,
    ]
    let text = NSAttributedString(string: title, attributes: attrs)
    let size = text.size()
    text.draw(at: NSPoint(
        x: panelX + 33,
        y: rowY + (rowHeight - size.height) / 2))
}

enum PreviewMain {
    static func run() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        guard let dark = NSAppearance(named: .darkAqua) else {
            fatalError("无法创建深色外观")
        }
        app.appearance = dark

        let payload = syntheticPayload()
        let jsonData = try! JSONSerialization.data(withJSONObject: payload, options: [])
        let json = String(data: jsonData, encoding: .utf8)!
        let target = QuotaBarApp()
        guard let menu = QuotaBarApp.previewMenu(payloadJSON: json, target: target) else {
            fatalError("合成 payload 无法构建菜单")
        }

        let barView = QuotaBarView()
        let columns: [QuotaColumn] = [
            QuotaColumn(label: "ChatGPT", value: "42%\u{200A}/\u{200A}18%"),
            QuotaColumn(label: "Claude", value: "28%\u{200A}/\u{200A}46%"),
            QuotaColumn(label: "Cursor / Grok Bot", value: "61%\u{200A}/\u{200A}24%\u{200A}/\u{200A}12%"),
            QuotaColumn(label: "DeepSeek", value: "¥88.60"),
        ]
        barView.content = .columns(columns)
        let barHeight: CGFloat = 33
        barView.frame = NSRect(x: 0, y: 0, width: 600, height: barHeight)
        let barWidth = ceil(barView.intrinsicContentSize.width)
        barView.frame = NSRect(x: 0, y: 0, width: barWidth, height: barHeight)
        guard let barImage = renderView(barView, dark: dark) else {
            fatalError("菜单栏视图渲染失败")
        }

        enum Row {
            case separator
            case menuView(NSView)
            case menuTitle(NSAttributedString)
            case system(title: String, symbol: String)
        }

        struct RowInfo {
            let row: Row
            let width: CGFloat
            let height: CGFloat
        }

        let menuBarRowHeight: CGFloat = 22
        var rows: [RowInfo] = []
        for item in menu.items {
            if item.isSeparatorItem {
                rows.append(RowInfo(row: .separator, width: 0, height: 10))
            } else if let view = item.view {
                rows.append(RowInfo(
                    row: .menuView(view),
                    width: ceil(view.frame.width),
                    height: ceil(view.frame.height)))
            } else {
                let mutable = NSMutableAttributedString(
                    attributedString: item.attributedTitle ?? NSAttributedString())
                let fallback = NSColor(white: 0.96, alpha: 1)
                mutable.enumerateAttribute(
                    .foregroundColor,
                    in: NSRange(location: 0, length: mutable.length)
                ) { value, range, _ in
                    if value == nil {
                        mutable.addAttribute(.foregroundColor, value: fallback, range: range)
                    }
                }
                rows.append(RowInfo(row: .menuTitle(mutable), width: 0, height: 22))
            }
        }
        rows.append(RowInfo(row: .separator, width: 0, height: 10))
        rows.append(RowInfo(row: .system(title: "用量面板", symbol: "chart.bar"), width: 0, height: menuBarRowHeight))
        rows.append(RowInfo(row: .system(title: "设置 Settings", symbol: "gearshape"), width: 0, height: menuBarRowHeight))

        let maxRowWidth = rows.map(\.width).max() ?? 320
        let panelInset: CGFloat = 4
        let panelWidth = maxRowWidth + panelInset * 2
        let panelTopPadding: CGFloat = 6
        let panelBottomPadding: CGFloat = 7
        let rowsHeight = rows.reduce(CGFloat(0)) { $0 + $1.height }
        let panelHeight = rowsHeight + panelTopPadding + panelBottomPadding

        let logicalWidth = max(600, max(panelWidth, barWidth) + 80)
        let menuBarHeight: CGFloat = 34
        let panelGap: CGFloat = 6
        let logicalHeight = menuBarHeight + panelGap + panelHeight + 44

        let pixelWidth = Int(round(logicalWidth * scale))
        let pixelHeight = Int(round(logicalHeight * scale))
        let (rep, context) = makeBitmap(width: pixelWidth, height: pixelHeight)
        rep.size = NSSize(width: logicalWidth, height: logicalHeight)

        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        dark.performAsCurrentDrawingAppearance {
            // 桌面背景
            let gradient = NSGradient(colors: [hex(0x24364F), hex(0x101621)])!
            gradient.draw(
                in: NSRect(x: 0, y: 0, width: logicalWidth, height: logicalHeight),
                angle: -62)
            let glow = NSGradient(
                starting: hex(0x5C8AC4, alpha: 0.32),
                ending: hex(0x5C8AC4, alpha: 0))!
            glow.draw(
                fromCenter: NSPoint(x: logicalWidth * 0.24, y: logicalHeight * 0.82),
                radius: 0,
                toCenter: NSPoint(x: logicalWidth * 0.24, y: logicalHeight * 0.82),
                radius: logicalHeight * 0.62,
                options: [])
            let secondGlow = NSGradient(
                starting: hex(0x8C6EB8, alpha: 0.18),
                ending: hex(0x8C6EB8, alpha: 0))!
            secondGlow.draw(
                fromCenter: NSPoint(x: logicalWidth * 0.86, y: logicalHeight * 0.18),
                radius: 0,
                toCenter: NSPoint(x: logicalWidth * 0.86, y: logicalHeight * 0.18),
                radius: logicalHeight * 0.55,
                options: [])

            // 菜单栏
            let barRect = NSRect(x: 0, y: logicalHeight - menuBarHeight, width: logicalWidth, height: menuBarHeight)
            hex(0x0A0D14, alpha: 0.42).setFill()
            barRect.fill()
            let barHighlight = NSGradient(
                starting: NSColor.white.withAlphaComponent(0.10),
                ending: NSColor.white.withAlphaComponent(0.02))!
            barHighlight.draw(in: barRect, angle: -90)
            NSColor.white.withAlphaComponent(0.14).setFill()
            NSRect(x: 0, y: logicalHeight - menuBarHeight, width: logicalWidth, height: 1).fill()

            let clockText = NSAttributedString(
                string: "09:41",
                attributes: [
                    .font: NSFont.systemFont(ofSize: 13, weight: .medium),
                    .foregroundColor: NSColor.white.withAlphaComponent(0.92),
                ])
            let clockSize = clockText.size()
            let clockX = logicalWidth - 16 - clockSize.width
            let wifiTint = NSColor.white.withAlphaComponent(0.88)
            let wifiConfig = NSImage.SymbolConfiguration(pointSize: 14, weight: .medium)
                .applying(NSImage.SymbolConfiguration(paletteColors: [wifiTint]))
            let wifiImage = NSImage(systemSymbolName: "wifi", accessibilityDescription: nil)?
                .withSymbolConfiguration(wifiConfig)
            let wifiSize = wifiImage?.size ?? .zero
            let wifiX = clockX - 24 - wifiSize.width
            let barViewX = wifiX - 16 - barWidth
            let barViewY = logicalHeight - menuBarHeight + 0.5

            let highlightRect = NSRect(
                x: barViewX - 8,
                y: logicalHeight - menuBarHeight + 3,
                width: barWidth + 16,
                height: menuBarHeight - 6)
            let highlightPath = NSBezierPath(
                roundedRect: highlightRect,
                xRadius: 7,
                yRadius: 7)
            NSColor.white.withAlphaComponent(0.15).setFill()
            highlightPath.fill()

            barImage.draw(
                in: NSRect(x: barViewX, y: barViewY, width: barWidth, height: barHeight),
                from: .zero,
                operation: .sourceOver,
                fraction: 1,
                respectFlipped: false,
                hints: [.interpolation: NSImageInterpolation.high.rawValue])

            clockText.draw(at: NSPoint(
                x: clockX,
                y: logicalHeight - menuBarHeight + (menuBarHeight - clockSize.height) / 2))

            if let wifi = wifiImage {
                wifi.draw(in: NSRect(
                    x: wifiX,
                    y: logicalHeight - menuBarHeight + (menuBarHeight - wifiSize.height) / 2,
                    width: wifiSize.width,
                    height: wifiSize.height))
            }

            // 下拉面板
            let panelY = logicalHeight - menuBarHeight - panelGap - panelHeight
            let panelX = min(
                max(20, barViewX + (barWidth - panelWidth) / 2),
                logicalWidth - panelWidth - 20)
            let panelPath = NSBezierPath(
                roundedRect: NSRect(x: panelX, y: panelY, width: panelWidth, height: panelHeight),
                xRadius: 12,
                yRadius: 12)

            let shadow = NSShadow()
            shadow.shadowOffset = NSSize(width: 0, height: -14)
            shadow.shadowBlurRadius = 28
            shadow.shadowColor = NSColor.black.withAlphaComponent(0.48)
            NSGraphicsContext.saveGraphicsState()
            shadow.set()
            NSColor.black.withAlphaComponent(0.55).setFill()
            panelPath.fill()
            NSGraphicsContext.restoreGraphicsState()

            let panelFill = NSGradient(
                starting: hex(0x2B2E36, alpha: 0.96),
                ending: hex(0x1B1D23, alpha: 0.97))!
            panelFill.draw(in: panelPath, angle: -90)
            NSColor.white.withAlphaComponent(0.16).setStroke()
            panelPath.lineWidth = 1
            panelPath.stroke()

            NSGraphicsContext.saveGraphicsState()
            panelPath.addClip()

            var cursorY = panelY + panelHeight - panelTopPadding
            for info in rows {
                let rowY = cursorY - info.height
                switch info.row {
                case .separator:
                    let lineY = rowY + info.height / 2
                    let line = NSBezierPath()
                    line.move(to: NSPoint(x: panelX + 12, y: lineY))
                    line.line(to: NSPoint(x: panelX + panelWidth - 12, y: lineY))
                    line.lineWidth = 1
                    NSColor.white.withAlphaComponent(0.12).setStroke()
                    line.stroke()
                case .menuView(let view):
                    if let image = renderView(view, dark: dark) {
                        let destination = NSRect(
                            x: panelX + panelInset,
                            y: rowY,
                            width: ceil(view.frame.width),
                            height: ceil(view.frame.height))
                        image.draw(
                            in: destination,
                            from: .zero,
                            operation: .sourceOver,
                            fraction: 1,
                            respectFlipped: false,
                            hints: [.interpolation: NSImageInterpolation.high.rawValue])
                    }
                case .menuTitle(let attrs):
                    drawAttributedTitle(
                        attrs,
                        x: panelX + panelInset + leadingInset,
                        rowY: rowY,
                        rowHeight: info.height)
                case .system(let title, let symbol):
                    drawSystemRow(
                        title: title,
                        symbol: symbol,
                        panelX: panelX,
                        rowY: rowY,
                        rowHeight: info.height,
                        tint: NSColor(white: 0.96, alpha: 1))
                }
                cursorY = rowY
            }

            NSGraphicsContext.restoreGraphicsState()
        }
        NSGraphicsContext.restoreGraphicsState()

        let png = rep.representation(using: .png, properties: [:])!
        let outputPath: URL
        if CommandLine.arguments.count > 1 {
            outputPath = URL(fileURLWithPath: CommandLine.arguments[1])
        } else {
            let source = URL(fileURLWithPath: #filePath)
            let root = source.deletingLastPathComponent().deletingLastPathComponent()
            outputPath = root.appendingPathComponent("docs/preview.png")
        }
        try! FileManager.default.createDirectory(
            at: outputPath.deletingLastPathComponent(),
            withIntermediateDirectories: true)
        try! png.write(to: outputPath)

        print("preview written: \(outputPath.path)")
        print("pixels: \(rep.pixelsWide)x\(rep.pixelsHigh) (logical \(Int(logicalWidth))x\(Int(logicalHeight)) @2x)")
        print("panel: \(Int(panelWidth))x\(Int(panelHeight)) pt; rows: \(rows.count)")
    }
}
