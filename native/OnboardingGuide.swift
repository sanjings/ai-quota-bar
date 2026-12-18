// 首次配置引导的数据与状态。不依赖 AppKit，方便单独自测。
//
// 触发：首次打开设置，或所有数据源都未配置时，在设置窗顶部显示分步引导。
// 每一步可跳过；全部跳过或完成配置后引导不再自动出现，可在设置里手动再次打开。
// 引导状态只写本机 UserDefaults，不改 config.json，也不读写任何凭据内容。

import Foundation

enum OnboardingGuide {
    enum Source: String, CaseIterable {
        case codex
        case claude
        case agy
        case cursor
        case deepseek
        case commandcode

        var title: String {
            switch self {
            case .codex: return "ChatGPT（Codex）"
            case .claude: return "Claude"
            case .agy: return "Antigravity"
            case .cursor: return "Cursor / Grok Bot"
            case .deepseek: return "DeepSeek"
            case .commandcode: return "Command Code"
            }
        }

        /// 为什么需要这个数据源。
        var why: String {
            switch self {
            case .codex:
                return "在菜单栏显示 ChatGPT（Codex）的 5 小时额度与周额度。"
            case .claude:
                return "在菜单栏显示 Claude 订阅的 5 小时额度与周额度，详情里还有模型周额度。"
            case .agy:
                return "在菜单栏显示 Antigravity 的 Gemini 5 小时与 7 天额度。"
            case .cursor:
                return "在菜单栏显示 Cursor Models / Others 双池额度；同一 token 还用于 Grok Bot 的独立周额度。"
            case .deepseek:
                return "在菜单栏显示 DeepSeek 账户余额与充值 / 赠金拆分。"
            case .commandcode:
                return "查看 Command Code 的 5 小时与每周额度，详情里还有月度额度或余额；菜单栏默认不显示。"
            }
        }

        /// 凭据或本机环境怎么获得。
        var how: String {
            switch self {
            case .codex:
                return "不需要密钥。本机安装并登录 Codex CLI（ChatGPT 订阅账号），完成一次对话后额度会写入本地会话记录。"
            case .claude:
                return "登录 claude.ai 后，从浏览器 Cookie 复制 sessionKey；它是 claude.ai 的会话 Cookie，不是 Claude Code 的 OAuth，也不是 API Key。"
            case .agy:
                return "本机安装并登录官方 Antigravity CLI（命令名 agy）。不需要另配密钥，登录态留在官方工具里。"
            case .cursor:
                return "在 Cursor 按 ⌘⇧P 打开命令面板，运行 Toggle Developer Tools；在 Network 里找一次请求的 Authorization: Bearer token（约 2 个月过期）。"
            case .deepseek:
                return "在 platform.deepseek.com 创建一个 API Key（以 sk- 开头）。"
            case .commandcode:
                return "登录 commandcode.ai，进入 Studio → API Keys 创建 API Key。在配置弹窗里粘贴；程序不会读取命令行登录文件。"
            }
        }

        /// 填入后怎么立即验证。
        var verify: String {
            switch self {
            case .codex:
                return "点「立即验证」检查本地会话目录是否存在；新额度要等下一次 Codex 任务结束才会更新。"
            case .claude:
                return "填入后点「配置并立即验证」：先向 claude.ai 校验，通过才写入本机钥匙串并刷新；失败不会覆盖已有密钥。"
            case .agy:
                return "点「立即验证」检查本机能否找到 agy；未登录时对应列保持不可用，其余数据源照常。"
            case .cursor:
                return "填入后点「配置并立即验证」：先向 Cursor 校验，通过才写入本机钥匙串并刷新；失败不会覆盖已有 token。"
            case .deepseek:
                return "填入后点「配置并立即验证」：确认 Key 有效后写入本机钥匙串并刷新；失败不会覆盖已有密钥。"
            case .commandcode:
                return "填入后点「配置并立即验证」：先向 Command Code 校验，通过才写入本机钥匙串并刷新；失败不会覆盖已有密钥。验证成功后详情自动显示，菜单栏保持默认关闭。"
            }
        }

        /// 需要钥匙串凭据的数据源；其余两个靠本机环境。
        var credentialKind: SettingsFormLayout.CredentialKind? {
            switch self {
            case .claude: return .claude
            case .cursor: return .cursor
            case .deepseek: return .deepseek
            case .commandcode: return .commandcode
            case .codex, .agy: return nil
            }
        }
    }

    /// 尚未全部跳过/完成过，且（首次打开设置 或 所有数据源都未配置）才自动显示。
    static func shouldAutoShow(
        finishedBefore: Bool,
        firstOpen: Bool,
        allSourcesUnconfigured: Bool
    ) -> Bool {
        if finishedBefore { return false }
        return firstOpen || allSourcesUnconfigured
    }

    /// 一次引导过程：按顺序走数据源，已跳过或已配置的不再重复。
    struct Session: Equatable {
        let sources: [Source]
        private(set) var done: Set<Source>

        init(sources: [Source] = Source.allCases, done: Set<Source> = []) {
            self.sources = sources
            self.done = done
        }

        var pending: [Source] { sources.filter { !done.contains($0) } }
        var current: Source? { pending.first }
        var isComplete: Bool { current == nil }
        /// 当前步骤位置（从 1 开始）；已完成时为步骤总数。
        var position: Int {
            min(sources.count - pending.count + 1, sources.count)
        }

        @discardableResult
        mutating func skipCurrent() -> Source? {
            guard let source = current else { return nil }
            done.insert(source)
            return source
        }

        @discardableResult
        mutating func completeCurrent() -> Source? {
            guard let source = current else { return nil }
            done.insert(source)
            return source
        }
    }

    /// UserDefaults 持久化。键名固定；不读写 config.json 或 Keychain。
    final class Store {
        static let finishedKey = "wane.onboarding.finished"
        static let openedKey = "wane.onboarding.opened"
        static let doneKey = "wane.onboarding.doneSources"

        private let defaults: UserDefaults

        init(defaults: UserDefaults = .standard) {
            self.defaults = defaults
        }

        var isFinished: Bool {
            get { defaults.bool(forKey: Self.finishedKey) }
            set { defaults.set(newValue, forKey: Self.finishedKey) }
        }

        var hasOpenedSettings: Bool {
            get { defaults.bool(forKey: Self.openedKey) }
            set { defaults.set(newValue, forKey: Self.openedKey) }
        }

        var doneSources: Set<Source> {
            get {
                let raw = defaults.stringArray(forKey: Self.doneKey) ?? []
                return Set(raw.compactMap(Source.init(rawValue:)))
            }
            set {
                defaults.set(newValue.map(\.rawValue).sorted(), forKey: Self.doneKey)
            }
        }

        /// 每次打开设置调用一次。第一次调用会把「打开过设置」落盘。
        func shouldAutoShow(allSourcesUnconfigured: Bool) -> Bool {
            let firstOpen = !hasOpenedSettings
            hasOpenedSettings = true
            return OnboardingGuide.shouldAutoShow(
                finishedBefore: isFinished,
                firstOpen: firstOpen,
                allSourcesUnconfigured: allSourcesUnconfigured)
        }

        /// 自动引导从上次停下的步骤继续；手动再次打开则从头走一遍。
        func resumeSession() -> Session {
            Session(done: doneSources)
        }

        /// 手动再次打开。focus 不为空时把对应数据源排在最前。
        func manualSession(focus: Source? = nil) -> Session {
            guard let focus else { return Session() }
            let ordered = [focus] + Source.allCases.filter { $0 != focus }
            return Session(sources: ordered)
        }

        /// 保存已处理的步骤；全部处理完后写入完成标记，之后不再自动出现。
        func save(_ session: Session) {
            doneSources = doneSources.union(session.done)
            if session.isComplete {
                isFinished = true
            }
        }
    }

    /// 本机环境检查。只查本地文件/可执行文件，不发网络请求。
    enum Environment {
        static func codexSessionsPath(home: String = NSHomeDirectory()) -> String {
            (home as NSString).appendingPathComponent(".codex/sessions")
        }

        static func codexConfigured(home: String = NSHomeDirectory()) -> Bool {
            var isDirectory: ObjCBool = false
            let path = codexSessionsPath(home: home)
            return FileManager.default.fileExists(atPath: path, isDirectory: &isDirectory)
                && isDirectory.boolValue
        }

        static func agySearchPaths(home: String = NSHomeDirectory()) -> [String] {
            [
                (home as NSString).appendingPathComponent(".local/bin"),
                "/opt/homebrew/bin",
                "/usr/local/bin",
            ]
        }

        static func agyExecutable(searchPaths: [String]) -> String? {
            for directory in searchPaths {
                let candidate = (directory as NSString).appendingPathComponent("agy")
                if FileManager.default.isExecutableFile(atPath: candidate) {
                    return candidate
                }
            }
            return nil
        }

        static func configured(
            _ source: Source,
            home: String = NSHomeDirectory(),
            agyPaths: [String]? = nil
        ) -> Bool {
            switch source {
            case .codex:
                return codexConfigured(home: home)
            case .agy:
                return agyExecutable(searchPaths: agyPaths ?? agySearchPaths(home: home)) != nil
            case .claude, .cursor, .deepseek, .commandcode:
                return false
            }
        }
    }
}
