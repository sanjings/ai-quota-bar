// 不编进 App。本机：
// swiftc -parse-as-library -o /tmp/quota-bar-view-test \
//   native/QuotaBarView.swift native/QuotaBarViewSelfTest.swift \
//   -framework Cocoa && /tmp/quota-bar-view-test
//
// 只创建离屏 NSWindow 和合成按钮层级，不创建 NSStatusItem、不启动 App。

import AppKit

private struct QuotaBarViewTestFailure: Error, CustomStringConvertible {
    let description: String
}

private func expect(_ condition: Bool, _ message: String) throws {
    if !condition {
        throw QuotaBarViewTestFailure(description: message)
    }
}

private struct SyntheticStatusItem {
    let window: NSWindow
    let root: NSView
    let button: NSButton
    let bar: QuotaBarView
}

private let barHeight: CGFloat = 33
private let buttonHeight: CGFloat = 22

private let columns: [QuotaColumn] = [
    QuotaColumn(label: "ChatGPT", value: "42% / 18%"),
    QuotaColumn(label: "Claude", value: "28% / 46%"),
    QuotaColumn(label: "Cursor", value: "61% / 24%"),
    QuotaColumn(label: "DeepSeek", value: "¥88.60"),
    QuotaColumn(label: "Antigravity", value: "12% / 34%"),
    QuotaColumn(label: "CommandCode", value: "0% / 28%"),
]

private func makeSyntheticStatusItem(width: CGFloat) throws -> SyntheticStatusItem {
    let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: width, height: barHeight),
        styleMask: [.borderless],
        backing: .buffered,
        defer: false)
    guard let root = window.contentView else {
        throw QuotaBarViewTestFailure(description: "离屏窗口缺少 contentView")
    }
    let button = NSButton(
        frame: NSRect(x: 0, y: 0, width: width, height: buttonHeight))
    root.addSubview(button)
    let bar = QuotaBarView()
    bar.frame = button.bounds
    button.addSubview(bar)
    return SyntheticStatusItem(window: window, root: root, button: button, bar: bar)
}

/// 模拟 main.swift 的 setContent：先改内容，再更新 statusItem.length（窗口和按钮宽度），最后对齐视图。
private func setContentAndWidth(_ content: QuotaBarContent, on item: SyntheticStatusItem) {
    item.bar.content = content
    let width = item.bar.intrinsicContentSize.width
    resizeItem(to: width, item: item)
    item.bar.syncFrameToWindow()
}

private func resizeItem(to width: CGFloat, item: SyntheticStatusItem) {
    item.window.setFrame(
        NSRect(x: 0, y: 0, width: width, height: barHeight), display: false)
    item.button.frame = NSRect(x: 0, y: 0, width: width, height: buttonHeight)
}

private func hit(_ item: SyntheticStatusItem, x: CGFloat, y: CGFloat) -> NSView? {
    item.root.hitTest(NSPoint(x: x, y: y))
}

private func expectHitsWholeItem(_ item: SyntheticStatusItem) throws {
    let width = item.bar.frame.width
    try expect(width > 0, "状态栏项宽度应大于 0")
    for x in stride(from: 0.5, through: width - 0.5, by: 0.5) {
        for y in [1.0, 11.0, 21.0] as [CGFloat] {
            guard let view = hit(item, x: x, y: y) as? QuotaBarView,
                  view === item.bar else {
                let actual = hit(item, x: x, y: y).map { String(describing: $0) } ?? "nil"
                throw QuotaBarViewTestFailure(
                    description: "点击 (\(x), \(y)) 未命中菜单栏视图，实际命中 \(actual)")
            }
        }
    }
    try expect(hit(item, x: width + 2, y: 11) as? QuotaBarView == nil,
               "状态栏项右侧外部不应命中菜单栏视图")
}

private func makeMouseEvent(type: NSEvent.EventType, window: NSWindow) throws -> NSEvent {
    guard let event = NSEvent.mouseEvent(
        with: type,
        location: NSPoint(x: 10, y: 10),
        modifierFlags: [],
        timestamp: 0,
        windowNumber: window.windowNumber,
        context: nil,
        eventNumber: 0,
        clickCount: 1,
        pressure: 1) else {
        throw QuotaBarViewTestFailure(description: "无法创建合成鼠标事件")
    }
    return event
}

@main
struct QuotaBarViewSelfTestMain {
    static func main() {
        do {
            try run()
            print("quota bar view self-test ok")
        } catch {
            fputs("\(error)\n", stderr)
            exit(1)
        }
    }

    private static func run() throws {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)

        // 1. 占位文案 -> 多列：statusItem.length 变宽后，整条都能点开详情。
        let item = try makeSyntheticStatusItem(width: 50)
        item.bar.onClick = {}
        setContentAndWidth(.placeholder("额度 --"), on: item)
        let placeholderWidth = item.bar.intrinsicContentSize.width
        try expect(item.bar.frame.width == placeholderWidth,
                   "占位宽度对齐失败: \(item.bar.frame)")

        setContentAndWidth(.columns(columns), on: item)
        let columnsWidth = item.bar.intrinsicContentSize.width
        try expect(columnsWidth > placeholderWidth,
                   "合成 fixture 应比占位更宽: \(columnsWidth) <= \(placeholderWidth)")
        try expect(item.bar.frame.width == columnsWidth,
                   "多列宽度未铺满: frame=\(item.bar.frame) intrinsic=\(columnsWidth)")
        try expect(item.bar.frame.height == barHeight,
                   "视图应覆盖状态栏项窗口高度: \(item.bar.frame)")
        try expectHitsWholeItem(item)

        // 菜单栏列标题 CommandCode 应按字体实测宽度完整分配，不截断。
        let labelOnly = QuotaBarView()
        labelOnly.content = .columns([QuotaColumn(label: "CommandCode", value: "0%")])
        let labelFont = NSFont.systemFont(ofSize: 7, weight: .light)
        let labelWidth = ceil(("CommandCode" as NSString)
            .size(withAttributes: [.font: labelFont]).width)
        try expect(labelOnly.intrinsicContentSize.width >= labelWidth,
                   "CommandCode 列宽小于标签宽度: \(labelOnly.intrinsicContentSize.width) < \(labelWidth)")

        // 2. 左侧第一列、原占位宽度之后的列、列间空白和右端都命中同一个视图。
        for x in [0.5, placeholderWidth + 2, columnsWidth / 2, columnsWidth - 0.5] as [CGFloat] {
            guard let view = hit(item, x: x, y: 11) as? QuotaBarView,
                  view === item.bar else {
                throw QuotaBarViewTestFailure(description: "关键位置 x=\(x) 未命中菜单栏视图")
            }
        }

        // 3. 左右键回调都能从最右侧列触发。
        var clicks = 0
        item.bar.onClick = { clicks += 1 }
        let left = try makeMouseEvent(type: .leftMouseDown, window: item.window)
        let right = try makeMouseEvent(type: .rightMouseDown, window: item.window)
        guard let rightColumnHit = hit(item, x: columnsWidth - 4, y: 11) else {
            throw QuotaBarViewTestFailure(description: "最右列未命中任何视图")
        }
        rightColumnHit.mouseDown(with: left)
        try expect(clicks == 1, "左侧点击未回调: \(clicks)")
        rightColumnHit.rightMouseDown(with: right)
        try expect(clicks == 2, "右侧点击未回调: \(clicks)")

        // 4. 只发生按钮变宽、没有额外调用 syncFrameToWindow 时，autoresizing 也要跟随。
        let autoItem = try makeSyntheticStatusItem(width: 50)
        setContentAndWidth(.placeholder("额度 --"), on: autoItem)
        autoItem.bar.content = .columns(columns)
        let autoWidth = autoItem.bar.intrinsicContentSize.width
        resizeItem(to: autoWidth, item: autoItem)
        try expect(autoItem.bar.frame.width == autoWidth,
                   "宽度未通过 autoresizing 跟随: \(autoItem.bar.frame) expected \(autoWidth)")
        guard let autoLastHit = hit(autoItem, x: autoWidth - 4, y: 11) as? QuotaBarView,
              autoLastHit === autoItem.bar else {
            throw QuotaBarViewTestFailure(description: "autoresizing 后最右列未命中菜单栏视图")
        }

        // 5. 窗口先变宽、按钮后变宽时，不能把视图宽度重复叠加放大。
        let transitionItem = try makeSyntheticStatusItem(width: 50)
        transitionItem.bar.content = .columns(columns)
        let transitionWidth = transitionItem.bar.intrinsicContentSize.width
        transitionItem.window.setFrame(
            NSRect(x: 0, y: 0, width: transitionWidth, height: barHeight), display: false)
        transitionItem.bar.syncFrameToWindow()
        try expect(transitionItem.bar.frame.width == 50,
                   "按钮尚未变宽时视图不应提前超宽: \(transitionItem.bar.frame)")
        transitionItem.button.frame = NSRect(x: 0, y: 0, width: transitionWidth, height: buttonHeight)
        transitionItem.bar.syncFrameToWindow()
        try expect(transitionItem.bar.frame.width == transitionWidth,
                   "过渡后视图宽度错误: \(transitionItem.bar.frame) expected \(transitionWidth)")
        guard let transitionLastHit =
            hit(transitionItem, x: transitionWidth - 4, y: 11) as? QuotaBarView,
              transitionLastHit === transitionItem.bar else {
            throw QuotaBarViewTestFailure(description: "过渡后最右列未命中菜单栏视图")
        }

        // 6. 缩回短文案后，点击区域同步缩小，不残留旧宽度。
        setContentAndWidth(.error("额度 !"), on: item)
        let errorWidth = item.bar.intrinsicContentSize.width
        try expect(item.bar.frame.width == errorWidth,
                   "缩窄后视图宽度残留: \(item.bar.frame) expected \(errorWidth)")
        try expect(hit(item, x: errorWidth - 0.5, y: 11) as? QuotaBarView === item.bar,
                   "缩窄后项内未命中菜单栏视图")
        try expect(hit(item, x: errorWidth + 4, y: 11) as? QuotaBarView == nil,
                   "缩窄后项外不应继续命中菜单栏视图")
    }
}
