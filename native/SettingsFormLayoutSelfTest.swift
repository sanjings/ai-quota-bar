// 不编进 App。本机：
// swiftc -parse-as-library -o /tmp/settings-form-layout-test \
//   native/SettingsFormLayout.swift native/SettingsFormLayoutSelfTest.swift \
//   && /tmp/settings-form-layout-test

import Foundation

private struct SettingsFormLayoutTestFailure: Error, CustomStringConvertible {
    let description: String
}

extension SettingsFormLayout {
    static func selfTest() -> Int32 {
        do {
            try runSelfTest()
            print("settings form layout self-test ok")
            return 0
        } catch {
            fputs("\(error)\n", stderr)
            return 1
        }
    }

    private static func runSelfTest() throws {
        try expectSections()
        try expectCopy()
        try expectCloseBehavior()
        try expectHeightFitsLaptop()
    }

    private static func expectSections() throws {
        if sections.dropLast().contains(where: { $0.advanced }) || sections.last?.advanced != true {
            throw SettingsFormLayoutTestFailure(description: "「高级」应是最后一区，并且默认不排在常用项前面")
        }
        let primary = sections.filter { !$0.advanced }
        let advanced = sections.filter(\.advanced)
        if advanced.count != 1 || advanced[0].title != "高级" {
            throw SettingsFormLayoutTestFailure(description: "应只有一个「高级」区")
        }
        if primary.map(\.title) != ["数据源", "凭据与充值", "通知", "阈值", "更新", "显示"] {
            throw SettingsFormLayoutTestFailure(description: "常用分区顺序不对：\(primary.map(\.title))")
        }
        if !advancedStartsCollapsed {
            throw SettingsFormLayoutTestFailure(description: "高级区应默认折起，钥匙串和路径不出现在首屏")
        }

        let primaryRows = primary.flatMap(\.rows)
        let advancedRows = advanced.flatMap(\.rows)
        let described = sections.flatMap(\.rows).map { String(describing: $0) }
        if Set(described).count != described.count {
            throw SettingsFormLayoutTestFailure(description: "同一行出现了两次")
        }

        if primaryRows.compactMap(sourceID) != defaultSourceOrder {
            throw SettingsFormLayoutTestFailure(description: "数据源开关应在首屏，默认顺序为 ChatGPT、Claude、Antigravity、Cursor、DeepSeek、Command Code")
        }
        if normalizeSourceOrder(nil) != defaultSourceOrder {
            throw SettingsFormLayoutTestFailure(description: "没有保存顺序时应使用默认顺序")
        }
        if normalizeSourceOrder(["deepseek", "deepseek", "nope", "codex"]).map(\.rawValue)
            != ["deepseek", "codex", "claude", "agy", "cursor", "commandcode"] {
            throw SettingsFormLayoutTestFailure(description: "顺序规范化应去重、丢掉未知项并补全")
        }
        if usagePanelOrder(normalizeSourceOrder(["cursor", "agy", "codex"])).map(\.rawValue)
            != ["cursor", "codex", "claude", "deepseek", "commandcode"] {
            throw SettingsFormLayoutTestFailure(description: "用量面板顺序不应包含 Antigravity")
        }
        for source in SourceID.allCases where advancedRows.contains(.source(source)) {
            throw SettingsFormLayoutTestFailure(description: "\(source.title) 不应放进高级")
        }
        for row in [Row.notifications, .autoUpdate, .showBars, .warn, .danger, .lowBalance, .checkUpdate]
            where !primaryRows.contains(row) || advancedRows.contains(row) {
            throw SettingsFormLayoutTestFailure(description: "常用开关或阈值不在首屏：\(row)")
        }
        for row in [Row.deepseekService, .claudeService, .commandcodeService, .cacheFetch, .cacheLocal, .configPath]
            where primaryRows.contains(row) || !advancedRows.contains(row) {
            throw SettingsFormLayoutTestFailure(description: "钥匙串、缓存或配置路径不应出现在首屏：\(row)")
        }
        if advancedRows.first != .advancedHint || advancedRows.last != .configPath {
            throw SettingsFormLayoutTestFailure(description: "高级区应以短说明开头，配置路径放在最后")
        }
        if notificationSection?.rows.contains(.notificationHelp) != true
            || updateSection?.rows.contains(.updateHelp) != true {
            throw SettingsFormLayoutTestFailure(description: "通知和更新的短说明应跟在对应开关后面")
        }
        guard let credSection = sections.first(where: { $0.title == "凭据与充值" }) else {
            throw SettingsFormLayoutTestFailure(description: "缺少「凭据与充值」分区")
        }
        if credSection.advanced
            || credSection.rows != [.credential(.claude), .credential(.cursor), .credential(.deepseek),
                                    .credential(.commandcode), .commandcodeHelp, .credentialHelp] {
            throw SettingsFormLayoutTestFailure(description: "「凭据与充值」行顺序或位置不对：\(credSection)")
        }
        if CredentialKind.claude.defaultService != "claude-session-key"
            || CredentialKind.cursor.defaultService != "cursor-access-token"
            || CredentialKind.deepseek.defaultService != "deepseek-api-key"
            || CredentialKind.commandcode.defaultService != "commandcode-api-key" {
            throw SettingsFormLayoutTestFailure(description: "凭据默认钥匙串服务名不对")
        }
        if CredentialStatus(wireValue: "configured") != .configured
            || CredentialStatus(wireValue: "missing") != .missing
            || CredentialStatus(wireValue: "invalid") != .invalid
            || CredentialStatus(wireValue: "other") != nil {
            throw SettingsFormLayoutTestFailure(description: "凭据状态 wireValue 解析不对")
        }
        if CredentialStatus.configured.badgeText != "已配置"
            || CredentialStatus.missing.badgeText != "未配置"
            || CredentialStatus.invalid.badgeText != "已失效" {
            throw SettingsFormLayoutTestFailure(description: "凭据状态胶囊文案不对")
        }
        if credentialButtonTitle(for: .claude, status: .missing) != "配置密钥…"
            || credentialButtonTitle(for: .claude, status: .configured) != "更换密钥…"
            || credentialButtonTitle(for: .claude, status: .invalid) != "更换密钥…"
            || credentialButtonTitle(for: .cursor, status: .missing) != "配置 Token…"
            || credentialButtonTitle(for: .cursor, status: .configured) != "更换 Token…"
            || credentialButtonTitle(for: .deepseek, status: .missing) != "配置密钥…"
            || credentialButtonTitle(for: .deepseek, status: .configured) != "更换密钥…"
            || credentialButtonTitle(for: .commandcode, status: .missing) != "配置密钥…"
            || credentialButtonTitle(for: .commandcode, status: .configured) != "更换密钥…"
            || credentialButtonTitle(for: .commandcode, status: .invalid) != "更换密钥…" {
            throw SettingsFormLayoutTestFailure(description: "凭据按钮文案不对")
        }
        if fieldLabel(for: .deepseekService) != "DeepSeek 钥匙串服务名"
            || fieldLabel(for: .claudeService) != "Claude 钥匙串服务名"
            || fieldLabel(for: .commandcodeService) != "Command Code 钥匙串服务名"
            || fieldLabel(for: .cacheFetch) != "网络缓存（秒）"
            || fieldLabel(for: .cacheLocal) != "本地缓存（秒）"
            || fieldLabel(for: .configPath) != "配置文件" {
            throw SettingsFormLayoutTestFailure(description: "高级区字段名称不对")
        }
    }

    private static func expectCopy() throws {
        let expectedNotification = "达到预警、危险，或余额低于阈值时各提醒一次。同一重置周期不重复。关掉后不再发送。"
        let expectedCredential = "密钥仅写入本机钥匙串，不保存在配置文件中；更换后会立即校验并刷新，无需点击「应用」。"
        let expectedCommandcode = "API Key 获取路径：commandcode.ai → Studio → API Keys。只存本机钥匙串，不读取命令行登录文件。"
        let expectedUpdate = "默认只在菜单提示，点一下打开 Release 页面。勾选并保存后，确认过才会安装，配置和缓存会保留。"
        let expectedSave = "「应用」写入后不关窗口，下一轮刷新生效。「保存并关闭」成功后才关闭。直接关掉不会保存。"
        let expectedAdvanced = "服务名要和钥匙串条目一致。网络缓存最低 60 秒，一般不用改。"
        if notificationHelp != expectedNotification || credentialHelp != expectedCredential
            || commandcodeHelp != expectedCommandcode
            || updateHelp != expectedUpdate || saveHelp != expectedSave || advancedHint != expectedAdvanced {
            throw SettingsFormLayoutTestFailure(description: "说明文案应是短句")
        }
        for text in [notificationHelp, credentialHelp, commandcodeHelp, updateHelp, saveHelp, advancedHint] {
            if text.contains("/") || text.contains("~") || text.count > 80 {
                throw SettingsFormLayoutTestFailure(description: "说明里不该出现完整路径，也应保持短句：\(text)")
            }
        }
        if !saveHelp.contains(applyTitle) || !saveHelp.contains(saveAndCloseTitle) {
            throw SettingsFormLayoutTestFailure(description: "保存说明应同时提到「应用」和「保存并关闭」")
        }
        if applyTitle != "应用" || saveAndCloseTitle != "保存并关闭" {
            throw SettingsFormLayoutTestFailure(description: "按钮标题应保持「应用」和「保存并关闭」")
        }
    }

    private static func expectCloseBehavior() throws {
        if shouldCloseWindow(after: .apply, succeeded: true)
            || shouldCloseWindow(after: .apply, succeeded: false)
            || shouldCloseWindow(after: .saveAndClose, succeeded: false) {
            throw SettingsFormLayoutTestFailure(description: "「应用」不应关窗口；校验失败时「保存并关闭」也不应关")
        }
        if !shouldCloseWindow(after: .saveAndClose, succeeded: true) {
            throw SettingsFormLayoutTestFailure(description: "「保存并关闭」只在写入成功后关闭")
        }
    }

    private static func expectHeightFitsLaptop() throws {
        let screen = 900.0
        let visible = referenceVisibleHeight(screenHeight: screen)
        if visible + referenceMenuBarHeight + referenceDockHeight != screen {
            throw SettingsFormLayoutTestFailure(description: "900 点屏幕的可见高度估算不一致")
        }
        if referenceVisibleHeight() != visible {
            throw SettingsFormLayoutTestFailure(description: "缺省应按 900 点屏幕估算可见高度")
        }
        let cap = maxContentHeight(visibleHeight: visible)
        if contentHeight(fitting: 2000, visibleHeight: visible) != cap {
            throw SettingsFormLayoutTestFailure(description: "超出屏幕的内容区应被限制在可见高度内")
        }
        if contentHeight(fitting: 400, visibleHeight: visible) != 400 {
            throw SettingsFormLayoutTestFailure(description: "内容不满一屏时应按内容收缩窗口")
        }
        if contentHeight(fitting: 10, visibleHeight: visible) != minimumContentHeight {
            throw SettingsFormLayoutTestFailure(description: "过短的内容仍应留下最小高度")
        }
        let frame = cap + titleBarHeight
        if frame > visible || frame + referenceMenuBarHeight + referenceDockHeight > screen {
            throw SettingsFormLayoutTestFailure(description: "约 900 点高的屏幕上，窗口框会超出屏幕：内容区 \(cap)")
        }
        if windowWidth != 440 {
            throw SettingsFormLayoutTestFailure(description: "设置窗口宽度应保持 440")
        }
    }

    private static var notificationSection: Section? {
        sections.first { $0.title == "通知" }
    }

    private static var updateSection: Section? {
        sections.first { $0.title == "更新" }
    }

    private static func sourceID(_ row: Row) -> SourceID? {
        if case .source(let source) = row { return source }
        return nil
    }
}

@main
struct SettingsFormLayoutSelfTestMain {
    static func main() {
        exit(SettingsFormLayout.selfTest())
    }
}
