// 设置窗口的分区、文案和高度。不依赖 AppKit，方便单独自测。
//
// 常用开关在前面。钥匙串服务名、缓存秒数和配置文件路径收在「高级」里，
// 默认折起来。窗口高度不超过屏幕可见区域，多出来的内容在窗口里滚动。

import Foundation

enum SettingsFormLayout {
    static let windowWidth: Double = 440

    /// 标题栏大约高度，用来从可见区域里留出窗口框。
    static let titleBarHeight: Double = 28
    /// 可见区域边缘留出的空隙，避免窗口贴住菜单栏或 Dock。
    static let visibleFrameMargin: Double = 16
    /// 内容少于此高度时仍给窗口一个能放下按钮的尺寸。
    static let minimumContentHeight: Double = 80

    /// 验收用的常见笔记本屏幕高度（点）。
    static let referenceScreenHeight: Double = 900
    /// 估算可见区域时扣掉的菜单栏和 Dock。运行时用 NSScreen.visibleFrame，已经不含这两块。
    static let referenceMenuBarHeight: Double = 37
    static let referenceDockHeight: Double = 64

    static let advancedStartsCollapsed = true

    static let applyTitle = "应用"
    static let saveAndCloseTitle = "保存并关闭"

    static let notificationHelp = "达到预警、危险，或余额低于阈值时各提醒一次。同一重置周期不重复。关掉后不再发送。"
    static let credentialHelp = "密钥仅写入本机钥匙串，不保存在配置文件中；更换后会立即校验并刷新，无需点击「应用」。"
    static let commandcodeHelp = "API Key 获取路径：commandcode.ai → Studio → API Keys。只存本机钥匙串，不读取命令行登录文件。"
    static let updateHelp = "默认只在菜单提示，点一下打开 Release 页面。勾选并保存后，确认过才会安装，配置和缓存会保留。"
    static let saveHelp = "「应用」写入后不关窗口，下一轮刷新生效。「保存并关闭」成功后才关闭。直接关掉不会保存。"
    static let advancedHint = "服务名要和钥匙串条目一致。网络缓存最低 60 秒，一般不用改。"

    enum SourceID: String, Equatable, CaseIterable {
        case cursor
        case codex
        case deepseek
        case claude
        case agy
        case commandcode

        var title: String {
            switch self {
            case .cursor: return "Cursor"
            case .codex: return "ChatGPT"
            case .deepseek: return "DeepSeek"
            case .claude: return "Claude"
            case .agy: return "Antigravity"
            case .commandcode: return "Command Code"
            }
        }
    }

    /// 从未调整过顺序时，设置列表、菜单栏、下拉详情都用这个顺序。
    /// Grok Bot 在 Cursor 块里，不单独出现。
    static let defaultSourceOrder: [SourceID] = [.codex, .claude, .agy, .cursor, .deepseek, .commandcode]

    /// 丢掉未知和重复的 id，缺的按默认顺序补在后面。
    static func normalizeSourceOrder(_ raw: [String]?) -> [SourceID] {
        var ordered: [SourceID] = []
        var seen = Set<String>()
        for item in raw ?? [] {
            guard let id = SourceID(rawValue: item), !seen.contains(item) else { continue }
            seen.insert(item)
            ordered.append(id)
        }
        for id in defaultSourceOrder where !seen.contains(id.rawValue) {
            ordered.append(id)
            seen.insert(id.rawValue)
        }
        return ordered
    }

    /// 用量面板子菜单没有 Antigravity，其余跟同一顺序。
    static func usagePanelOrder(_ order: [SourceID]) -> [SourceID] {
        order.filter { $0 != .agy }
    }

    enum CredentialKind: String, Equatable, CaseIterable {
        case claude
        case cursor
        case deepseek
        case commandcode

        var title: String {
            switch self {
            case .claude: return "Claude"
            case .cursor: return "Cursor"
            case .deepseek: return "DeepSeek"
            case .commandcode: return "Command Code"
            }
        }

        var defaultService: String {
            switch self {
            case .claude: return "claude-session-key"
            case .cursor: return "cursor-access-token"
            case .deepseek: return "deepseek-api-key"
            case .commandcode: return "commandcode-api-key"
            }
        }
    }

    enum CredentialStatus: Equatable {
        case configured
        case missing
        case invalid

        init?(wireValue: String) {
            switch wireValue {
            case "configured": self = .configured
            case "missing": self = .missing
            case "invalid": self = .invalid
            default: return nil
            }
        }

        var badgeText: String {
            switch self {
            case .configured: return "已配置"
            case .missing: return "未配置"
            case .invalid: return "已失效"
            }
        }
    }

    static func credentialButtonTitle(for kind: CredentialKind, status: CredentialStatus) -> String {
        switch (kind, status) {
        case (.cursor, .missing): return "配置 Token…"
        case (.cursor, .configured), (.cursor, .invalid): return "更换 Token…"
        case (.claude, .missing), (.deepseek, .missing), (.commandcode, .missing):
            return "配置密钥…"
        case (.claude, .configured), (.claude, .invalid),
             (.deepseek, .configured), (.deepseek, .invalid),
             (.commandcode, .configured), (.commandcode, .invalid):
            return "更换密钥…"
        }
    }

    enum Row: Equatable {
        case source(SourceID)
        case credential(CredentialKind)
        case commandcodeHelp
        case credentialHelp
        case notifications
        case notificationHelp
        case warn
        case danger
        case lowBalance
        case showBars
        case barWidth
        case autoUpdate
        case updateHelp
        case checkUpdate
        case updateStatus
        case advancedHint
        case deepseekService
        case claudeService
        case commandcodeService
        case cacheFetch
        case cacheLocal
        case configPath
    }

    struct Section: Equatable {
        var title: String
        var advanced: Bool
        var rows: [Row]
    }

    static let sections: [Section] = [
        Section(title: "数据源", advanced: false, rows: defaultSourceOrder.map { .source($0) }),
        Section(
            title: "凭据与充值",
            advanced: false,
            rows: [.credential(.claude), .credential(.cursor), .credential(.deepseek),
                   .credential(.commandcode), .commandcodeHelp, .credentialHelp]),
        Section(title: "通知", advanced: false, rows: [.notifications, .notificationHelp]),
        Section(title: "阈值", advanced: false, rows: [.warn, .danger, .lowBalance]),
        Section(title: "更新", advanced: false, rows: [.autoUpdate, .updateHelp, .checkUpdate, .updateStatus]),
        Section(title: "显示", advanced: false, rows: [.showBars, .barWidth]),
        Section(
            title: "高级",
            advanced: true,
            rows: [.advancedHint, .deepseekService, .claudeService, .commandcodeService,
                   .cacheFetch, .cacheLocal, .configPath]),
    ]

    enum SaveAction: Equatable {
        case apply
        case saveAndClose
    }

    /// 只有「保存并关闭」并且写入成功时才关窗口。校验失败或「应用」都不关。
    static func shouldCloseWindow(after action: SaveAction, succeeded: Bool) -> Bool {
        action == .saveAndClose && succeeded
    }

    /// 900 点屏幕扣掉菜单栏和 Dock 之后的可见高度。运行时优先用真实的 visibleFrame。
    static func referenceVisibleHeight(screenHeight: Double = referenceScreenHeight) -> Double {
        screenHeight - referenceMenuBarHeight - referenceDockHeight
    }

    /// visibleHeight 是屏幕可见高度（已不含菜单栏和 Dock）。返回值是内容区上限，不含标题栏。
    static func maxContentHeight(visibleHeight: Double) -> Double {
        max(0, visibleHeight - titleBarHeight - visibleFrameMargin)
    }

    static func contentHeight(fitting: Double, visibleHeight: Double) -> Double {
        let natural = max(fitting, minimumContentHeight)
        return min(natural, maxContentHeight(visibleHeight: visibleHeight))
    }

    static func fieldLabel(for row: Row) -> String {
        switch row {
        case .warn: return "预警"
        case .danger: return "危险"
        case .lowBalance: return "低余额阈值"
        case .barWidth: return "进度条格数"
        case .deepseekService: return "DeepSeek 钥匙串服务名"
        case .claudeService: return "Claude 钥匙串服务名"
        case .commandcodeService: return "Command Code 钥匙串服务名"
        case .cacheFetch: return "网络缓存（秒）"
        case .cacheLocal: return "本地缓存（秒）"
        case .configPath: return "配置文件"
        case .source, .credential, .commandcodeHelp, .credentialHelp, .notifications, .notificationHelp, .showBars,
             .autoUpdate, .updateHelp, .checkUpdate, .updateStatus, .advancedHint:
            return ""
        }
    }
}
