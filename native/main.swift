// wane — macOS 菜单栏原生组件
//
// 定位：**纯渲染层**。所有数据来自同项目的 Python 取数脚本
//       (`quota.1m.sh --json`)。
// 取数逻辑、阈值规则、降级策略仍集中在 Python 侧，
// 因此调整这些内容不需要重新编译本程序。
// 越线后发不发系统通知也由 Python 决定（lib/notify.py）。
// 这里只负责弹出通知和处理系统权限。通知失败不影响取数。
//
// 菜单栏标题使用 QuotaBarView 自绘的两行布局（标签行 + 数值行）。
//
// 配色约定：菜单栏一律系统文字色（深色菜单栏下呈白色）。
// 下拉详情的标题、主数字、次要说明和细进度轨见 MenuDetailLayout。

import Cocoa

// MARK: - 配置

/// 定位 quota.1m.sh。从可执行文件向上逐级查找，命中即停：
/// - 源码树：`<仓库>/native/Wane.app`，脚本在仓库根
/// - Release zip：解压目录里 `.app` 与 `quota.1m.sh` 同级
/// 都找不到时回退到环境变量 WANE_HOME，再不行则交给 PATH。
private func locateScriptPath() -> String {
    if let execURL = Bundle.main.executableURL {
        var directory = execURL
        // 第一次去掉可执行文件名，之后是 MacOS/、Contents/、.app/、再往上。
        // 8 级盖住「native/ + 仓库根」，并给解压目录外面多留几层。
        for _ in 0..<8 {
            directory.deleteLastPathComponent()
            let candidate = directory.appendingPathComponent("quota.1m.sh").path
            if FileManager.default.fileExists(atPath: candidate) {
                return candidate
            }
        }
    }
    if let env = ProcessInfo.processInfo.environment["WANE_HOME"] {
        let candidate = (env as NSString).appendingPathComponent("quota.1m.sh")
        if FileManager.default.fileExists(atPath: candidate) {
            return candidate
        }
    }
    return "quota.1m.sh" // 兜底：PATH 查找
}
private let scriptPath = locateScriptPath()
// App 统一 60s 调一次脚本；真正按 provider 分频在 Python 侧完成：
// 网络类（Cursor/DeepSeek/Claude/Command Code）靠 300s 缓存挡住不重复发请求，
// 本地类（ChatGPT 扫 Codex 会话文件）20s TTL 必然过期、每次重读，成本≈0。
// Antigravity 走 fetch 档：每 5 分钟跑一次官方 `agy --print /usage`。
private let refreshSeconds: TimeInterval = 60
// 登录项会挂一整天。版本检查和 60 秒的额度刷新不是一条路径。
private let releaseCheckInterval: TimeInterval = 6 * 60 * 60

// MARK: - 数据结构（对应 Python 端 build_payload）

private struct ColumnPayload: Decodable {
    let label: String
    let value: String
    // color 字段刻意不解析：菜单栏统一用系统文字色，预警色只在下拉菜单出现
}

private struct SegmentEntry: Decodable {
    let text: String
    let color: String?
    /// title / label / secondary / ok / warn / danger。优先于 color。
    let tone: String?
    /// "semibold" 时这一段用半粗，用来把标题和主数字跟说明分开。
    let emphasis: String?
    /// 百分比用等宽数字，刷新时个位不会左右跳。
    let tabular: Bool?
}

private struct TrendEntry: Decodable {
    /// 按时间升序的原始数值（百分比或余额）。
    let values: [Double]
    /// 曲线颜色：ok / warn / danger。
    let tone: String?
}

private struct MenuEntry: Decodable {
    let kind: String
    let title: String?
    let color: String?
    let mono: Bool?
    let size: Int?
    let href: String?
    /// 应用内动作名（如 configure-cursor-token）。由 buildMenu 映射到选择器，
    /// 与 href（打开链接）/ refresh（重取数据）并列，见下。
    let action: String?
    /// 动作的附加参数：DeepSeek / Claude 的 Keychain 服务名
    /// （对应 config.json 里各自的 keychainService，改配置无需重编译）
    let service: String?
    /// 「去设置…」对应的数据源 key（codex / claude / agy / cursor / deepseek / commandcode）
    let source: String?
    let refresh: Bool?
    /// tab 停靠位（pt）：title 里的 \t 会吸附到这些位置，用于菜单多列对齐。
    /// 空格补齐对 CJK 无效（苹方回退宽度 ≠ 2×等宽 ASCII），tab 是系统级对齐。
    let tabs: [Double]?
    /// 右对齐 tab 停靠位（pt）：\t 后的文字以此位置为右缘（百分比列）。
    let tabsRight: [Double]?
    /// 分段着色：一行内不同片段用不同颜色（如「Cursor Pro  91.7%」）。
    /// 存在时优先于 title/color。
    let segments: [SegmentEntry]?
    /// 整行的 tone / 层级。片段自己有 tone 时以片段为准。
    let tone: String?
    /// title / metric / note。决定缺省字号和标题是否半粗。
    let style: String?
    /// 0...100。没有这个字段时不画进度轨。
    let progress: Double?
    /// 进度轨宽度（pt）。配合 progress 使用。
    let meter: Double?
    /// 趋势行的迷你曲线数据。没有或数据不足时不画。
    let trend: TrendEntry?
}

private struct CredentialEntry: Decodable {
    let status: String
    let service: String
}

private struct Payload: Decodable {
    let stale: Bool
    let columns: [ColumnPayload]
    let menu: [MenuEntry]
    /// 这一轮已经越过阈值的项。解析失败当成没有，菜单栏照常画。
    let alerts: [QuotaAlert]
    /// 设置里的总开关。旧脚本没这个字段时按打开处理。
    let notificationsEnabled: Bool
    /// 各数据源显式凭据状态（claude / cursor / deepseek / commandcode），不依赖菜单详情开关。
    let credentials: [String: CredentialEntry]?

    private enum CodingKeys: String, CodingKey {
        case stale, columns, menu, alerts, notificationsEnabled, credentials
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        stale = try container.decode(Bool.self, forKey: .stale)
        columns = try container.decode([ColumnPayload].self, forKey: .columns)
        menu = try container.decode([MenuEntry].self, forKey: .menu)
        if let decoded = try? container.decode([QuotaAlert].self, forKey: .alerts) {
            alerts = decoded
        } else {
            alerts = []
        }
        if let enabled = try? container.decode(Bool.self, forKey: .notificationsEnabled) {
            notificationsEnabled = enabled
        } else {
            notificationsEnabled = true
        }
        credentials = try? container.decodeIfPresent([String: CredentialEntry].self, forKey: .credentials)
    }
}

// MARK: - 颜色工具

private func parseHex(_ hex: String?) -> NSColor? {
    guard let hex, hex.hasPrefix("#"), hex.count == 7 else { return nil }
    var value: UInt64 = 0
    guard Scanner(string: String(hex.dropFirst())).scanHexInt64(&value) else { return nil }
    return NSColor(
        srgbRed: CGFloat((value >> 16) & 0xFF) / 255.0,
        green: CGFloat((value >> 8) & 0xFF) / 255.0,
        blue: CGFloat(value & 0xFF) / 255.0,
        alpha: 1.0)
}

private var isDarkAppearance: Bool {
    NSApp.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
}

/// 旧数据里的十六进制色。详情现在走 tone，这里只留给还带 color 的行。
private func adapt(_ color: NSColor) -> NSColor {
    guard isDarkAppearance else { return color }
    return color.blended(withFraction: 0.32, of: .white) ?? color
}

private func menuNSColor(_ rgb: MenuRGB) -> NSColor {
    NSColor(srgbRed: CGFloat(rgb.red), green: CGFloat(rgb.green), blue: CGFloat(rgb.blue), alpha: 1)
}

private func menuColor(tone: String?, hex: String?) -> NSColor? {
    if let tone, let rgb = MenuDetailLayout.textColor(tone: tone, dark: isDarkAppearance) {
        return menuNSColor(rgb)
    }
    if let parsed = parseHex(hex) {
        return adapt(parsed)
    }
    return nil
}

private func menuFont(entry: MenuEntry, segment: SegmentEntry?) -> NSFont {
    let fallback = entry.style == "note" ? 12 : 13
    let points = CGFloat(entry.size ?? fallback)
    let semibold: Bool
    if let emphasis = segment?.emphasis {
        semibold = emphasis == "semibold"
    } else {
        semibold = segment == nil && entry.style == "title"
    }
    let weight: NSFont.Weight = semibold ? .semibold : .regular
    if entry.mono == true {
        return .monospacedSystemFont(ofSize: points, weight: weight)
    }
    if segment?.tabular == true {
        return .monospacedDigitSystemFont(ofSize: points, weight: weight)
    }
    return .systemFont(ofSize: points, weight: weight)
}

private func meterTone(of entry: MenuEntry) -> String {
    if let segments = entry.segments {
        for segment in segments.reversed() {
            if let tone = segment.tone, MenuDetailLayout.textColor(tone: tone, dark: false) != nil,
               tone == "ok" || tone == "warn" || tone == "danger" {
                return tone
            }
        }
    }
    if let tone = entry.tone, tone == "ok" || tone == "warn" || tone == "danger" {
        return tone
    }
    return "ok"
}

// MARK: - 菜单信息行自绘视图

/// 信息行的文字起点要和系统菜单项对齐。像素实测：标准项文字原点比
/// 自绘视图原点靠左 3.5pt，20 - 3.5 = 16.5。tab 停靠位按这个原点调校。
private enum MenuRowMetrics {
    static let leadingInset: CGFloat = 16.5
    /// 额度行名称的 tab，与 report.py 的 LABEL_TAB 相同。
    /// 进度轨右缘留白要和「5小时额度」这一列的左缘相同，不是数据源标题。
    static let rowIndent: CGFloat = 15
    static let trailingInset: CGFloat = leadingInset + rowIndent
    static let verticalPadding: CGFloat = 6

    static func frame(for content: NSAttributedString, minimumTextWidth: CGFloat) -> NSRect {
        let size = content.size()
        return NSRect(
            x: 0,
            y: 0,
            width: max(ceil(size.width), minimumTextWidth) + leadingInset + trailingInset,
            height: ceil(size.height) + verticalPadding)
    }

    static func draw(_ content: NSAttributedString, in bounds: NSRect) {
        let size = content.size()
        content.draw(at: NSPoint(x: leadingInset, y: (bounds.height - size.height) / 2))
    }
}

/// 信息行不能点。自绘之后仍要把点击交回菜单，否则菜单不会像普通项那样收起。
private class MenuInfoRowView: NSView {
    override var isFlipped: Bool { true }

    override func mouseUp(with event: NSEvent) {
        enclosingMenuItem?.menu?.cancelTracking()
    }
}

/// 禁用菜单项会把 attributedTitle 的显式色往白里掺。不能点击的信息行
/// 改用本视图自绘，标题和次要说明才不会发灰。行高只跟文字走，不跟进度轨走。
private final class MenuRowView: MenuInfoRowView {
    private let content: NSAttributedString

    init(content: NSAttributedString, minimumTextWidth: CGFloat = 0) {
        self.content = content
        super.init(frame: .zero)
        frame = MenuRowMetrics.frame(for: content, minimumTextWidth: minimumTextWidth)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        MenuRowMetrics.draw(content, in: bounds)
    }
}

/// 细进度轨。高度与 MenuRowView 相同，关掉进度条时换回 MenuRowView，行高不变。
/// 只用于不能点的用量行。刷新、配置、充值仍是系统菜单项。
private final class MenuMeterRowView: MenuInfoRowView {
    private let content: NSAttributedString
    private let fraction: CGFloat
    private let meterWidth: CGFloat
    private let meterOrigin: CGFloat
    private let fill: NSColor
    private let track: NSColor

    init(content: NSAttributedString, fraction: Double, meterWidth: CGFloat,
         meterOrigin: CGFloat, fill: NSColor, track: NSColor) {
        self.content = content
        self.fraction = CGFloat(fraction)
        self.meterWidth = meterWidth
        self.meterOrigin = meterOrigin
        self.fill = fill
        self.track = track
        super.init(frame: .zero)
        frame = MenuRowMetrics.frame(
            for: content,
            minimumTextWidth: meterOrigin + meterWidth)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        MenuRowMetrics.draw(content, in: bounds)
        let barHeight = CGFloat(MenuDetailLayout.barHeight)
        let trackRect = NSRect(
            x: MenuRowMetrics.leadingInset + meterOrigin,
            y: (bounds.height - barHeight) / 2,
            width: meterWidth,
            height: barHeight)
        track.setFill()
        NSBezierPath(roundedRect: trackRect, xRadius: barHeight / 2, yRadius: barHeight / 2).fill()
        let fillWidth = CGFloat(MenuDetailLayout.fillWidth(
            meterWidth: Double(meterWidth),
            fraction: Double(fraction)))
        if fillWidth > 0 {
            fill.setFill()
            let fillRect = NSRect(x: trackRect.minX, y: trackRect.minY,
                                  width: min(meterWidth, fillWidth), height: barHeight)
            NSBezierPath(roundedRect: fillRect, xRadius: barHeight / 2, yRadius: barHeight / 2).fill()
        }
    }
}

// MARK: - 应用主体

/// 趋势行：左侧说明文字，右侧画一条细小的消耗曲线。
private final class MenuTrendRowView: MenuInfoRowView {
    private let content: NSAttributedString
    private let points: [TrendChartPoint]
    private let chartOrigin: CGFloat
    private let chartWidth: CGFloat
    private let chartHeight: CGFloat
    private let stroke: NSColor

    /// 长结论按可用宽度截断并加省略号，避免压到右侧曲线，也不撑宽菜单行。
    private static func fittedContent(
        _ content: NSAttributedString,
        maxWidth: CGFloat
    ) -> NSAttributedString {
        guard maxWidth > 0 else { return NSAttributedString() }
        guard content.size().width > maxWidth else { return content }
        let attributes: [NSAttributedString.Key: Any]
        if content.length > 0 {
            attributes = content.attributes(at: content.length - 1, effectiveRange: nil)
        } else {
            attributes = [:]
        }
        let ellipsis = NSAttributedString(string: "…", attributes: attributes)
        var low = 0
        var high = content.length
        while low < high {
            let mid = (low + high + 1) / 2
            let candidate = NSMutableAttributedString(
                attributedString: content.attributedSubstring(
                    from: NSRange(location: 0, length: mid)))
            candidate.append(ellipsis)
            if candidate.size().width <= maxWidth {
                low = mid
            } else {
                high = mid - 1
            }
        }
        let fitted = NSMutableAttributedString(
            attributedString: content.attributedSubstring(
                from: NSRange(location: 0, length: low)))
        fitted.append(ellipsis)
        return fitted
    }

    init(content: NSAttributedString,
         values: [Double],
         chartOrigin: CGFloat,
         chartWidth: CGFloat,
         chartHeight: CGFloat,
         textLimit: CGFloat,
         stroke: NSColor) {
        let fitted = Self.fittedContent(content, maxWidth: textLimit)
        self.content = fitted
        self.points = TrendChartLayout.points(
            values: values,
            width: Double(chartWidth),
            height: Double(chartHeight),
            inset: 1)
        self.chartOrigin = chartOrigin
        self.chartWidth = chartWidth
        self.chartHeight = chartHeight
        self.stroke = stroke
        super.init(frame: .zero)
        frame = MenuRowMetrics.frame(
            for: fitted,
            minimumTextWidth: chartOrigin + chartWidth)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        MenuRowMetrics.draw(content, in: bounds)
        guard points.count >= 2 else { return }
        let originX = MenuRowMetrics.leadingInset + chartOrigin
        let originY = (bounds.height - chartHeight) / 2
        let path = NSBezierPath()
        for (index, point) in points.enumerated() {
            let location = NSPoint(
                x: originX + CGFloat(point.x),
                y: originY + CGFloat(point.y))
            if index == 0 {
                path.move(to: location)
            } else {
                path.line(to: location)
            }
        }
        path.lineWidth = 2.0
        path.lineJoinStyle = .round
        path.lineCapStyle = .round
        stroke.setStroke()
        path.stroke()
        if let last = points.last {
            let dot = NSRect(
                x: originX + CGFloat(last.x) - 1.75,
                y: originY + CGFloat(last.y) - 1.75,
                width: 3.5,
                height: 3.5)
            stroke.setFill()
            NSBezierPath(ovalIn: dot).fill()
        }
    }
}

final class QuotaBarApp: NSObject, NSApplicationDelegate {

    private var statusItem: NSStatusItem!
    private let barView = QuotaBarView()
    private var timer: Timer?
    private var payload: Payload?
    private var isFetching = false
    /// 比当前构建新的正式 Release。没有，或这次没问成，就是 nil。
    private var updateNotice: ReleaseNotice?
    private var isCheckingRelease = false
    private var isInstallingUpdate = false
    private var releaseCompletions: [(ReleaseCheckOutcome) -> Void] = []
    private var releaseTimer: Timer?
    /// 配置弹窗里的输入框（「从剪贴板填入」按钮需要引用它）
    private weak var tokenField: NSSecureTextField?

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = statusItem.button {
            // 初始铺满按钮；入窗后 QuotaBarView.syncFrameToWindow 会把视图
            // 扩到整个状态栏项窗口（窗口是新菜单栏高度，按钮仅 22pt）。
            // 点击由视图转发（视图盖住按钮后按钮收不到点击）
            barView.frame = button.bounds
            button.addSubview(barView)
            barView.onClick = { [weak self] in self?.handleClick() }
        }

        setContent(.placeholder("额度 --"))
        QuotaNotifier.install()
        refresh()

        let timer = Timer(timeInterval: refreshSeconds, repeats: true) { [weak self] _ in
            self?.refresh()
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer

        // 额度刷新已经在上面启动。版本检查失败只是菜单里不出现那一行。
        checkForRelease()
        let releaseTimer = Timer(timeInterval: releaseCheckInterval, repeats: true) { [weak self] _ in
            self?.checkForRelease()
        }
        RunLoop.main.add(releaseTimer, forMode: .common)
        self.releaseTimer = releaseTimer

        // 系统外观切换时重绘（否则深色模式下颜色不会跟着变）
        DistributedNotificationCenter.default().addObserver(
            self,
            selector: #selector(appearanceChanged),
            name: NSNotification.Name("AppleInterfaceThemeChangedNotification"),
            object: nil)
    }

    @objc private func appearanceChanged() {
        if let payload { apply(payload) }
    }

    // MARK: 数据刷新

    @objc func refresh() {
        refresh(manual: false)
    }

    @objc private func manualRefresh() {
        refresh(manual: true)
    }

    private func refresh(manual: Bool) {
        guard !isFetching else { return }
        isFetching = true

        DispatchQueue.global(qos: .utility).async { [weak self] in
            let result = Self.runScript(manual: manual)
            DispatchQueue.main.async {
                guard let self else { return }
                self.isFetching = false
                if let result {
                    self.payload = result
                    self.apply(result)
                } else {
                    self.setError()
                }
            }
        }
    }

    private static func runScript(manual: Bool = false) -> Payload? {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: scriptPath)
        process.arguments = manual ? ["--json", "--manual"] : ["--json"]
        process.standardInput = FileHandle.nullDevice

        let out = Pipe()
        process.standardOutput = out
        process.standardError = Pipe()

        do {
            try process.run()
        } catch {
            return nil
        }

        // 先读满再等待退出，避免大输出把管道缓冲写满造成死锁
        let data = out.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()

        guard process.terminationStatus == 0 else { return nil }
        return try? JSONDecoder().decode(Payload.self, from: data)
    }

    // MARK: 版本提示（与额度刷新无关）

    /// 问 GitHub 有没有更新的正式 Release。不碰 isFetching / payload。
    private func checkForRelease(completion: ((ReleaseCheckOutcome) -> Void)? = nil) {
        if let completion {
            releaseCompletions.append(completion)
        }
        guard !isCheckingRelease else { return }
        guard let current = ReleaseCheck.currentMarketingVersion() else {
            finishReleaseCheck(.failed)
            return
        }
        isCheckingRelease = true
        let script = scriptPath
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let outcome = ReleaseCheck.run(scriptPath: script, current: current)
            DispatchQueue.main.async {
                self?.finishReleaseCheck(outcome)
            }
        }
    }

    private func finishReleaseCheck(_ outcome: ReleaseCheckOutcome) {
        isCheckingRelease = false
        switch outcome {
        case .update(let notice):
            updateNotice = notice
        case .upToDate:
            updateNotice = nil
        case .failed:
            break
        }
        let waiting = releaseCompletions
        releaseCompletions = []
        for completion in waiting {
            completion(outcome)
        }
    }

    private func autoUpdateEnabled() -> Bool {
        guard let path = ConfigStore.configPath(besideScript: scriptPath),
              let root = try? ConfigStore.load(from: path)
        else { return false }
        return ConfigStore.Form.read(from: root).autoUpdate
    }

    /// 插在下拉菜单顶部。关闭自动安装时只打开 Release 页。
    private func addReleaseNotice(to menu: NSMenu) {
        guard let notice = updateNotice else { return }
        let item: NSMenuItem
        if isInstallingUpdate {
            item = NSMenuItem(title: "正在准备更新…", action: nil, keyEquivalent: "")
            item.isEnabled = false
        } else if autoUpdateEnabled(), notice.zip != nil, notice.sha256 != nil {
            item = NSMenuItem(
                title: "发现新版本 \(notice.tag) · 立即更新",
                action: #selector(installUpdate),
                keyEquivalent: "")
            item.target = self
            item.isEnabled = true
        } else {
            item = NSMenuItem(
                title: "发现新版本 \(notice.tag) · 打开 Release",
                action: #selector(openLink(_:)),
                keyEquivalent: "")
            item.target = self
            item.representedObject = notice.url
            item.isEnabled = true
        }
        menu.insertItem(item, at: 0)
        // 额度菜单各段前面已经有分隔线，这里不再叠一条。
        if menu.items.count > 1 && !menu.items[1].isSeparatorItem {
            menu.insertItem(.separator(), at: 1)
        }
    }

    /// 下载并校验。确认之后才退出并替换。不碰 isFetching / payload。
    @objc private func installUpdate() {
        guard !isInstallingUpdate else { return }
        guard let notice = updateNotice, let zip = notice.zip, let sha = notice.sha256 else { return }
        guard let install = packagedInstallDirectory() else {
            offerReleasePage(
                "无法自动安装",
                "这一份不是 Release 解压目录（Wane.app 与 quota.1m.sh 不在同一层）。没有替换任何文件。",
                url: notice.url)
            return
        }
        isInstallingUpdate = true
        let script = scriptPath
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let staged = ReleaseCheck.stage(scriptPath: script, zip: zip, sha: sha)
            DispatchQueue.main.async {
                guard let self else { return }
                switch staged {
                case .failed(let message):
                    self.isInstallingUpdate = false
                    self.showMessage("更新失败", message + "\n额度显示不受影响。", style: .warning)
                case .ready(let root):
                    self.confirmInstall(notice, staged: root, install: install)
                }
            }
        }
    }

    private func confirmInstall(_ notice: ReleaseNotice, staged: URL, install: URL) {
        let alert = NSAlert()
        alert.messageText = "安装 \(notice.tag)？"
        alert.informativeText = "校验已通过。继续会退出当前程序，替换这一份安装目录里的程序文件，然后打开新版本。config.json 和 cache 会保留。"
        alert.addButton(withTitle: "立即安装")
        alert.addButton(withTitle: "取消")
        NSApp.activate(ignoringOtherApps: true)
        let response = alert.runModal()
        guard response == .alertFirstButtonReturn else {
            isInstallingUpdate = false
            discardStage(staged)
            return
        }
        guard beginSwap(install: install, staged: staged) else {
            isInstallingUpdate = false
            discardStage(staged)
            showMessage("无法开始安装", "没有退出，也没有改动当前安装。\n额度显示不受影响。", style: .warning)
            return
        }
        NSApp.terminate(nil)
    }

    /// 等当前进程退出后再替换，避免换到一半。失败时返回 false，调用方不退出。
    private func beginSwap(install: URL, staged: URL) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: scriptPath)
        process.arguments = [
            "--apply-update",
            install.path,
            staged.path,
            "--wait-pid",
            String(ProcessInfo.processInfo.processIdentifier),
            "--relaunch",
        ]
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            return false
        }
        process.waitUntilExit()
        return process.terminationStatus == 0
    }

    private func packagedInstallDirectory() -> URL? {
        let install = Bundle.main.bundleURL.deletingLastPathComponent()
        let script = install.appendingPathComponent("quota.1m.sh").path
        guard FileManager.default.fileExists(atPath: script) else { return nil }
        return install
    }

    private func discardStage(_ root: URL) {
        let parent = root.deletingLastPathComponent()
        guard parent.lastPathComponent.hasPrefix("quota-staged-") else { return }
        try? FileManager.default.removeItem(at: parent)
    }

    private func offerReleasePage(_ title: String, _ body: String, url: URL) {
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = title
        alert.informativeText = body
        alert.addButton(withTitle: "打开 Release")
        alert.addButton(withTitle: "取消")
        NSApp.activate(ignoringOtherApps: true)
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        NSWorkspace.shared.open(url)
    }

    /// 用量面板跟随设置里保存的数据源顺序。该子菜单没有 Antigravity。
    private func usagePanelOrder() -> [SettingsFormLayout.SourceID] {
        guard let path = ConfigStore.configPath(besideScript: scriptPath),
              let root = try? ConfigStore.load(from: path)
        else {
            return SettingsFormLayout.usagePanelOrder(SettingsFormLayout.defaultSourceOrder)
        }
        return SettingsFormLayout.usagePanelOrder(ConfigStore.Form.read(from: root).sourceOrder)
    }

    /// 页脚不进 Python 菜单。用量页是固定链接；设置打开的是本 App 的窗口。
    private func addSettingsItem(to menu: NSMenu) {
        if menu.items.isEmpty || !menu.items[menu.items.count - 1].isSeparatorItem {
            menu.addItem(.separator())
        }
        let usage = NSMenuItem(title: "用量面板", action: nil, keyEquivalent: "")
        let pages = NSMenu()
        pages.autoenablesItems = false
        let usagePages: [SettingsFormLayout.SourceID: (String, String)] = [
            .codex: ("ChatGPT", "https://chatgpt.com/settings/usage"),
            .claude: ("Claude", "https://claude.ai/settings/usage"),
            .cursor: ("Cursor", "https://cursor.com/dashboard?tab=spending"),
            .deepseek: ("DeepSeek", "https://platform.deepseek.com/usage"),
        ]
        for source in usagePanelOrder() {
            guard let (title, href) = usagePages[source] else { continue }
            let page = NSMenuItem(title: title, action: #selector(openLink(_:)), keyEquivalent: "")
            page.target = self
            page.representedObject = URL(string: href)
            page.isEnabled = true
            pages.addItem(page)
        }
        pages.addItem(.separator())
        let topUp = NSMenuItem(title: "DeepSeek 充值 ↗", action: #selector(openLink(_:)), keyEquivalent: "")
        topUp.target = self
        topUp.representedObject = URL(string: "https://platform.deepseek.com/top_up")
        topUp.isEnabled = true
        pages.addItem(topUp)
        usage.submenu = pages
        usage.isEnabled = true
        // 两行都自带图标，左边才对齐。系统齿轮只认标题恰好是「设置…」。
        usage.image = NSImage(systemSymbolName: "chart.bar", accessibilityDescription: "用量面板")
        menu.addItem(usage)
        let item = NSMenuItem(title: "设置 Settings", action: #selector(openSettings), keyEquivalent: "")
        item.image = NSImage(systemSymbolName: "gearshape", accessibilityDescription: "设置")
        item.target = self
        item.isEnabled = true
        menu.addItem(item)
    }

    @objc private func openSettings() {
        showSettings(focus: nil)
    }

    @objc private func openSettingsFromMenu(_ sender: NSMenuItem) {
        let source = (sender.representedObject as? String)
            .flatMap(OnboardingGuide.Source.init(rawValue:))
        showSettings(focus: source)
    }

    private func showSettings(focus: OnboardingGuide.Source?) {
        guard let path = ConfigStore.configPath(besideScript: scriptPath) else {
            showMessage(
                "找不到配置",
                "没有定位到取数脚本所在目录，无法读写 config.json。",
                style: .warning)
            return
        }
        // 菜单收起会让这个无 Dock 的 App 失活，同步开窗口会被一起藏起来。
        DispatchQueue.main.async { [weak self] in
            SettingsWindowController.show(
                configPath: path,
                initialGuideSource: focus,
                onSaved: { [weak self] in
                    QuotaNotifier.allowPromptAgain()
                    self?.refresh()
                },
                onCheckUpdate: { [weak self] done in
                    self?.checkForRelease { outcome in
                        done(Self.releaseStatus(outcome))
                    }
                },
                credentialStatus: { [weak self] kind, service in
                    self?.credentialStatus(for: kind, service: service) ?? .missing
                },
                onConfigureCredential: { [weak self] kind, service, done in
                    guard let self else {
                        done(false)
                        return
                    }
                    let spec: CredentialSpec
                    switch kind {
                    case .claude: spec = Self.claudeSpec
                    case .cursor: spec = Self.cursorSpec
                    case .deepseek: spec = Self.deepseekSpec
                    case .commandcode: spec = Self.commandcodeSpec
                    }
                    done(self.configureCredential(spec, service: service))
                },
                environmentStatus: { source in
                    Self.environmentStatus(for: source)
                })
        }
    }

    /// 引导用的本机环境检查，只查本地文件/可执行文件，不发网络请求。
    private static func environmentStatus(
        for source: OnboardingGuide.Source
    ) -> SettingsFormLayout.CredentialStatus {
        switch source {
        case .codex, .agy:
            return OnboardingGuide.Environment.configured(source) ? .configured : .missing
        case .claude, .cursor, .deepseek, .commandcode:
            return .missing
        }
    }

    // MARK: 菜单栏两行标题（自绘）

    private func apply(_ payload: Payload) {
        setContent(.columns(payload.columns.map { QuotaColumn(label: $0.label, value: $0.value) }))
        // 菜单栏已经画完。后面的通知失败停在 QuotaNotifier 里。
        QuotaNotifier.deliver(
            alerts: payload.alerts,
            enabled: payload.notificationsEnabled,
            scriptPath: scriptPath)
    }

    /// 更新视图内容并同步状态项宽度（自绘视图需要显式给定长度）
    private func setContent(_ content: QuotaBarContent) {
        barView.content = content
        statusItem.length = barView.intrinsicContentSize.width
        // 宽度变化后立即对齐；不能只依赖后续 layout 回调（不一定再触发）。
        barView.syncFrameToWindow()
    }

    private func setError() {
        setContent(.error("额度 !"))
    }

    // MARK: 下拉菜单

    @objc private func handleClick() {
        guard let payload else {
            refresh()
            return
        }
        let menu = Self.buildMenu(payload, target: self)
        addReleaseNotice(to: menu)
        addSettingsItem(to: menu)
        statusItem.menu = menu
        statusItem.button?.performClick(nil)
        statusItem.menu = nil
    }

    private static func buildMenu(_ payload: Payload, target: QuotaBarApp) -> NSMenu {
        let menu = NSMenu()
        menu.autoenablesItems = false

        // 默认文字色：禁用项会把"接近 labelColor 的值"替换成 disabled 灰
        // （实测动态 labelColor、其烘焙形态、纯白均被替换，渲染亮度仅 ~80；
        // 而显式非默认色全部忠实渲染）。96%/4% 灰白视觉等同黑/白，
        // 但不等于 labelColor 的值，可逃过替换
        let defaultColor = NSColor(white: isDarkAppearance ? 0.96 : 0.04, alpha: 1)

        for entry in payload.menu {
            if entry.kind == "sep" {
                menu.addItem(.separator())
                continue
            }

            let item = NSMenuItem()
            let isActionable = entry.href != nil || entry.refresh == true || entry.action != nil

            var paragraphStyle: NSMutableParagraphStyle?
            if entry.tabs != nil || entry.tabsRight != nil {
                let style = NSMutableParagraphStyle()
                // 左对齐列（名称）+ 右对齐列（百分比）。进度轨不占 tab，
                // 关掉之后百分比仍停在同一条右缘上。
                style.tabStops = (entry.tabs ?? []).map {
                    NSTextTab(textAlignment: .left, location: CGFloat($0))
                } + (entry.tabsRight ?? []).map {
                    NSTextTab(textAlignment: .right, location: CGFloat($0))
                }
                paragraphStyle = style
            }

            let text = NSMutableAttributedString()
            if let segments = entry.segments {
                for segment in segments {
                    var attributes: [NSAttributedString.Key: Any] = [
                        .font: menuFont(entry: entry, segment: segment),
                    ]
                    if let paragraphStyle { attributes[.paragraphStyle] = paragraphStyle }
                    if let painted = menuColor(tone: segment.tone, hex: segment.color) {
                        attributes[.foregroundColor] = painted
                    } else if isActionable {
                        // 可点项的无色段不设颜色：系统默认色，悬停时反白。
                    } else {
                        attributes[.foregroundColor] = defaultColor
                    }
                    text.append(NSAttributedString(string: segment.text, attributes: attributes))
                }
            } else if let title = entry.title {
                var attributes: [NSAttributedString.Key: Any] = [
                    .font: menuFont(entry: entry, segment: nil),
                ]
                if let paragraphStyle { attributes[.paragraphStyle] = paragraphStyle }
                if entry.tone == nil && entry.color == nil && isActionable {
                    // 配置、充值这类整行可点的项把颜色交给系统。
                } else if let painted = menuColor(tone: entry.tone, hex: entry.color) {
                    attributes[.foregroundColor] = painted
                } else if !isActionable {
                    attributes[.foregroundColor] = defaultColor
                }
                text.append(NSAttributedString(string: title, attributes: attributes))
            }

            let percentEdge = entry.tabsRight?.max()
            let meterOrigin = MenuDetailLayout.meterOrigin(percentRight: percentEdge)
            let meterWidth = entry.meter ?? MenuDetailLayout.defaultMeterPoints
            let trendTextLimit = CGFloat(MenuDetailLayout.trendTextLimit(percentRight: percentEdge))
            let minimumTextWidth = CGFloat(entry.tabsRight?.max() ?? 0)
            // 不能点的信息行自绘，避免禁用态把标题和说明洗灰。
            // sub 仍走系统项：MenuRowView 不认 indentationLevel。
            // 可点行永远不用自绘视图，刷新和配置才能点。
            if isActionable || entry.kind == "sub" {
                item.attributedTitle = text
            } else if let trend = entry.trend, trend.values.count >= 2 {
                let tone = trend.tone ?? "ok"
                let rgb = MenuDetailLayout.textColor(tone: tone, dark: isDarkAppearance)
                    ?? MenuDetailLayout.textColor(tone: "ok", dark: isDarkAppearance)!
                item.attributedTitle = text
                item.view = MenuTrendRowView(
                    content: text,
                    values: trend.values,
                    chartOrigin: CGFloat(meterOrigin),
                    chartWidth: CGFloat(meterWidth),
                    chartHeight: CGFloat(TrendChartLayout.defaultHeight),
                    textLimit: trendTextLimit,
                    stroke: menuNSColor(rgb))
            } else if MenuDetailLayout.showsMeter(
                progress: entry.progress, meter: meterWidth, actionable: isActionable) {
                item.attributedTitle = text
                item.view = MenuMeterRowView(
                    content: text,
                    fraction: MenuDetailLayout.fraction(entry.progress ?? 0),
                    meterWidth: CGFloat(meterWidth),
                    meterOrigin: CGFloat(meterOrigin),
                    fill: menuNSColor(MenuDetailLayout.meterFill(
                        tone: meterTone(of: entry), dark: isDarkAppearance)),
                    track: menuNSColor(MenuDetailLayout.trackColor(dark: isDarkAppearance)))
            } else {
                item.attributedTitle = text
                item.view = MenuRowView(content: text, minimumTextWidth: minimumTextWidth)
            }

            if let href = entry.href, let url = URL(string: href) {
                item.target = target
                item.action = #selector(openLink(_:))
                item.representedObject = url
            } else if entry.refresh == true {
                item.target = target
                item.action = #selector(manualRefresh)
            } else if let action = entry.action {
                item.target = target
                switch action {
                case "configure-cursor-token":
                    item.action = #selector(configureCursorToken)
                case "configure-deepseek-key":
                    item.action = #selector(configureDeepSeekKey(_:))
                    if let service = entry.service {
                        item.representedObject = service
                    }
                case "configure-claude-key":
                    item.action = #selector(configureClaudeKey(_:))
                    if let service = entry.service {
                        item.representedObject = service
                    }
                case "open-settings":
                    item.action = #selector(openSettingsFromMenu(_:))
                    if let source = entry.source {
                        item.representedObject = source
                    }
                default:
                    break
                }
            }

            // 只有带动作的项才可点击：无动作的信息行禁用后不参与 hover 高亮。
            item.isEnabled = item.action != nil

            if entry.kind == "sub" {
                item.indentationLevel = 1
            }
            menu.addItem(item)
        }

        return menu
    }

    private static func releaseStatus(_ outcome: ReleaseCheckOutcome) -> String {
        switch outcome {
        case .update(let notice):
            return "发现新版本 \(notice.tag)。"
        case .upToDate:
            return "已是最新的正式版。"
        case .failed:
            return "这次没有检查到。额度显示不受影响。"
        }
    }

    @objc private func openLink(_ sender: NSMenuItem) {
        if let url = sender.representedObject as? URL {
            NSWorkspace.shared.open(url)
        }
    }

    // MARK: - 菜单内配置凭证（Cursor token / DeepSeek 密钥共用）

    private struct VerifyResult: Decodable {
        let ok: Bool
        let error: String?
        /// 成功摘要由 Python 侧拼好：各数据源的字段不同（百分比 vs 余额），
        /// 格式化集中在一处，Swift 只负责显示
        let summary: String?
    }

    /// 校验结果：成功带数据，失败带可直接展示的中文原因
    private enum VerifyOutcome {
        case ok(VerifyResult)
        case failed(String)
    }

    /// 一种可配置凭证的静态描述：各数据源只差文案、Keychain 服务名与校验参数
    private struct CredentialSpec {
        let kind: SettingsFormLayout.CredentialKind
        let title: String
        let hint: String
        let placeholder: String
        let service: String
        let verifyFlag: String
        /// 出现在提示语里的名词（"token" / "密钥"）
        let noun: String
    }

    private static let cursorSpec = CredentialSpec(
        kind: .cursor,
        title: "配置 Cursor token",
        hint: """
        ① 在 Cursor 里按 ⌘⇧P 打开命令面板，输入 Toggle Developer Tools，回车
        ② 切到 Network 面板，过滤框输入 cursor.sh
        ③ 触发一次请求：点右上角齿轮打开 Cursor Settings（或点左下角账户头像），
           直到列表里出现 api2.cursor.sh
        ④ 点开它 → Headers → Request Headers → 复制
           authorization: Bearer eyJ... 整行，粘贴到下面

        看不到请求时：命令面板执行 Reload Window 后重试。

        token 等同登录凭证，只保存在本机 Keychain，约 2 个月后需更新。
        """,
        placeholder: "eyJ...（纯 token 或整行 authorization 都可以）",
        service: SettingsFormLayout.CredentialKind.cursor.defaultService,
        verifyFlag: "--verify-cursor-token",
        noun: "token")

    private static let deepseekSpec = CredentialSpec(
        kind: .deepseek,
        title: "配置 DeepSeek 密钥",
        hint: """
        在 https://platform.deepseek.com/api_keys 创建一个 API Key
        （以 sk- 开头），粘贴到下面。

        余额是账户级的，同一账号下任意一个 Key 查询结果都相同；
        建议用专用 Key，便于将来单独撤销。密钥不会过期。
        """,
        placeholder: "sk-...",
        service: SettingsFormLayout.CredentialKind.deepseek.defaultService,
        verifyFlag: "--verify-deepseek-key",
        noun: "密钥")

    private static let claudeSpec = CredentialSpec(
        kind: .claude,
        title: "配置 Claude 密钥",
        hint: """
        这是 claude.ai 的 sessionKey，不是 API Key，也不是 sk-ant-admin。

        ① 浏览器打开 https://claude.ai/settings/usage 并登录
        ② 开发者工具 → Application → Cookies → https://claude.ai
        ③ 复制 sessionKey 的值（以 sk-ant-sid 开头）。粘贴 sessionKey=... 整段也可以

        它等同网页登录态，只写本机 Keychain。退出 claude.ai 或过期后需重新配置。
        这里显示的是订阅已用百分比，不是 Console 里的预付费余额。
        """,
        placeholder: "sk-ant-sid...",
        service: SettingsFormLayout.CredentialKind.claude.defaultService,
        verifyFlag: "--verify-claude-key",
        noun: "密钥")

    private static let commandcodeSpec = CredentialSpec(
        kind: .commandcode,
        title: "配置 Command Code 密钥",
        hint: """
        ① 浏览器打开 https://commandcode.ai 并登录
        ② 进入 Studio → API Keys 创建 API Key
        ③ 复制 API Key，粘贴到下面

        只用于读取 Command Code 的 5 小时 / 每周额度与月度额度或余额。
        密钥只写入本机 Keychain，不保存明文，也不读取命令行登录文件。
        """,
        placeholder: "API Key",
        service: SettingsFormLayout.CredentialKind.commandcode.defaultService,
        verifyFlag: "--verify-commandcode-key",
        noun: "密钥")

    @objc private func configureCursorToken() {
        _ = configureCredential(Self.cursorSpec, service: Self.cursorSpec.service)
    }

    /// DeepSeek 的服务名以菜单项带来的为准（对应 config.json 的
    /// deepseek.keychainService），这样改配置不需要重编译
    @objc private func configureDeepSeekKey(_ sender: NSMenuItem) {
        let service = (sender.representedObject as? String) ?? Self.deepseekSpec.service
        _ = configureCredential(Self.deepseekSpec, service: service)
    }

    /// Claude 的服务名以菜单项带来的为准（对应 config.json 的 claude.keychainService）
    @objc private func configureClaudeKey(_ sender: NSMenuItem) {
        let service = (sender.representedObject as? String) ?? Self.claudeSpec.service
        _ = configureCredential(Self.claudeSpec, service: service)
    }

    private func credentialStatus(
        for kind: SettingsFormLayout.CredentialKind,
        service: String
    ) -> SettingsFormLayout.CredentialStatus {
        if let entry = payload?.credentials?[kind.rawValue],
           entry.service == service,
           let parsed = SettingsFormLayout.CredentialStatus(wireValue: entry.status) {
            return parsed
        }
        return hasKeychainItem(service: service) ? .configured : .missing
    }

    private func hasKeychainItem(service: String) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/security")
        process.arguments = ["find-generic-password", "-s", service]
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            return false
        }
        process.waitUntilExit()
        return process.terminationStatus == 0
    }

    /// 弹窗粘贴 → 校验 → 写 Keychain → 刷新菜单。
    /// 校验放在写入之前，失败不会覆盖掉当前仍可用的凭证。
    @discardableResult
    private func configureCredential(_ spec: CredentialSpec, service: String) -> Bool {
        let alert = NSAlert()
        alert.messageText = spec.title
        alert.informativeText = spec.hint
        alert.addButton(withTitle: "保存")
        alert.addButton(withTitle: "取消")

        let container = NSView(frame: NSRect(x: 0, y: 0, width: 420, height: 56))
        let field = NSSecureTextField(frame: NSRect(x: 0, y: 28, width: 420, height: 24))
        field.placeholderString = spec.placeholder
        container.addSubview(field)
        tokenField = field

        let pasteButton = NSButton(title: "从剪贴板填入",
                                   target: self,
                                   action: #selector(fillTokenFromClipboard))
        pasteButton.bezelStyle = .rounded
        pasteButton.frame = NSRect(x: 0, y: 0, width: 130, height: 24)
        container.addSubview(pasteButton)

        alert.accessoryView = container
        NSApp.activate(ignoringOtherApps: true)
        guard alert.runModal() == .alertFirstButtonReturn else { return false }

        let secret = Self.normalizeToken(field.stringValue)
        guard !secret.isEmpty else {
            showMessage("没有输入内容", "请粘贴\(spec.noun)后重试。", style: .warning)
            return false
        }

        // 1) 先校验：不写入、不改缓存
        switch verify(secret, flag: spec.verifyFlag) {
        case .failed(let message):
            showMessage("\(spec.noun)校验失败", message, style: .warning)
            return false
        case .ok(let result):
            // 2) 校验通过才落库
            if let writeError = writeToKeychain(secret, service: service) {
                showMessage("写入 Keychain 失败", writeError, style: .critical)
                return false
            }
            if spec.kind == .commandcode {
                enableCommandCodeDetail()
            }
            showMessage("配置成功", result.summary ?? "已保存。")
            refresh(manual: true)
            return true
        }
    }

    /// 首次配置 Command Code 验证成功后自动打开详情，菜单栏仍保持默认关闭。
    /// 只改 commandcode 段，保留其他字段与已有菜单开关。
    private func enableCommandCodeDetail() {
        guard let path = ConfigStore.configPath(besideScript: scriptPath) else { return }
        do {
            let root = try ConfigStore.load(from: path)
            let section = ConfigStore.child("commandcode", in: root)
            let menuOn = (section["menu"] as? NSNumber)?.boolValue ?? false
            section["menu"] = NSNumber(value: menuOn)
            section["detail"] = NSNumber(value: true)
            section["enabled"] = NSNumber(value: true)
            try ConfigStore.save(root, to: path)
        } catch {
            // 密钥已写入且校验通过；详情开关写入失败时保留原配置，下轮刷新照常。
        }
    }

    @objc private func fillTokenFromClipboard() {
        guard let text = NSPasteboard.general.string(forType: .string) else { return }
        tokenField?.stringValue = text
    }

    private func verify(_ secret: String, flag: String) -> VerifyOutcome {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: scriptPath)
        process.arguments = [flag]
        let input = Pipe()
        let out = Pipe()
        process.standardInput = input
        process.standardOutput = out
        process.standardError = Pipe()
        do {
            try process.run()
        } catch {
            return .failed("无法执行取数脚本：\(error.localizedDescription)")
        }
        // 先写满 stdin 再关，避免对方阻塞在读 stdin 上
        input.fileHandleForWriting.write(Data(secret.utf8))
        try? input.fileHandleForWriting.close()
        let data = out.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard let result = try? JSONDecoder().decode(VerifyResult.self, from: data) else {
            return .failed("脚本返回了无法解析的结果")
        }
        return result.ok ? .ok(result) : .failed(result.error ?? "未知错误")
    }

    private static func normalizeToken(_ raw: String) -> String {
        var text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        // Claude 的 Cookie 头里有空格。先抽出 sessionKey，避免只剩单词 Cookie。
        if let range = text.range(of: "sessionkey=", options: [.caseInsensitive]) {
            text = String(text[range.upperBound...])
            if let semi = text.firstIndex(of: ";") {
                text = String(text[..<semi])
            }
            text = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if text.count >= 2, let first = text.first, first == text.last,
               first == "\"" || first == "'" {
                text = String(text.dropFirst().dropLast())
            }
            return text.trimmingCharacters(in: .whitespacesAndNewlines)
                .components(separatedBy: .whitespacesAndNewlines).first ?? ""
        }
        if let range = text.range(of: "bearer ", options: [.caseInsensitive, .backwards]) {
            text = String(text[range.upperBound...])
        }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
            .components(separatedBy: .whitespacesAndNewlines).first ?? ""
    }

    /// 写 Keychain。密码从 stdin 交给脚本，由脚本用 security 的交互提示写入，
    /// 不把明文放进 argv（ps 看不到）。条目仍由 security 创建，之后 Python
    /// 再用 security 读取时不会弹出授权框。
    private func writeToKeychain(_ secret: String, service: String) -> String? {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: scriptPath)
        process.arguments = ["--store-keychain", service]
        let input = Pipe()
        let err = Pipe()
        process.standardInput = input
        // 丢掉 stdout。挂上管道却不读，输出一多会把子进程堵死。
        process.standardOutput = FileHandle.nullDevice
        process.standardError = err
        do {
            try process.run()
        } catch {
            return "无法执行取数脚本：\(error.localizedDescription)"
        }
        input.fileHandleForWriting.write(Data(secret.utf8))
        try? input.fileHandleForWriting.close()
        let data = err.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus != 0 else { return nil }
        let text = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return text.isEmpty ? "写入 Keychain 失败（退出码 \(process.terminationStatus)）" : text
    }

    private func showMessage(_ title: String, _ body: String,
                             style: NSAlert.Style = .informational) {
        let alert = NSAlert()
        alert.alertStyle = style
        alert.messageText = title
        alert.informativeText = body
        alert.addButton(withTitle: "好")
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
    }
}

#if PREVIEW
extension QuotaBarApp {
    static func previewMenu(payloadJSON: String, target: QuotaBarApp) -> NSMenu? {
        guard let data = payloadJSON.data(using: .utf8),
              let payload = try? JSONDecoder().decode(Payload.self, from: data)
        else { return nil }
        return buildMenu(payload, target: target)
    }
}
#endif

// MARK: - 入口

#if PREVIEW
PreviewMain.run()
#else
let application = NSApplication.shared
let appDelegate = QuotaBarApp()
application.delegate = appDelegate
application.setActivationPolicy(.accessory)
application.run()
#endif
