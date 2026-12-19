// 不编进 App。本机：
// swiftc -parse-as-library -o /tmp/onboarding-guide-test \
//   native/SettingsFormLayout.swift native/OnboardingGuide.swift \
//   native/OnboardingGuideSelfTest.swift && /tmp/onboarding-guide-test

import Foundation

private struct OnboardingGuideTestFailure: Error, CustomStringConvertible {
    let description: String
}

extension OnboardingGuide {
    static func selfTest() -> Int32 {
        do {
            try runSelfTest()
            print("onboarding guide self-test ok")
            return 0
        } catch {
            fputs("\(error)\n", stderr)
            return 1
        }
    }

    private static func expect(_ condition: Bool, _ message: String) throws {
        if !condition {
            throw OnboardingGuideTestFailure(description: message)
        }
    }

    private static func runSelfTest() throws {
        try expectCopyAndOrder()
        try expectAutoShowConditions()
        try expectSkipAllFinishes()
        try expectCompleteConfigFinishes()
        try expectResumePartialProgress()
        try expectManualReopen()
        try expectEnvironmentChecks()
    }

    private static func expectCopyAndOrder() throws {
        try expect(Source.allCases == [.codex, .claude, .agy, .cursor, .deepseek, .commandcode],
                   "引导步骤顺序应与默认数据源顺序一致")
        for source in Source.allCases {
            try expect(!source.title.isEmpty, "\(source) 缺少标题")
            try expect(!source.why.isEmpty && !source.how.isEmpty && !source.verify.isEmpty,
                       "\(source) 的为什么/怎么获得/立即验证说明不能为空")
        }
        try expect(Source.codex.credentialKind == nil && Source.agy.credentialKind == nil,
                   "ChatGPT 与 Antigravity 靠本机环境")
        try expect(Source.claude.credentialKind == .claude
                       && Source.cursor.credentialKind == .cursor
                       && Source.deepseek.credentialKind == .deepseek
                       && Source.commandcode.credentialKind == .commandcode,
                   "Claude / Cursor / DeepSeek / Command Code 靠钥匙串凭据")
        try expect(Source.claude.how.contains("sessionKey") && Source.cursor.how.contains("Bearer")
                       && Source.deepseek.how.contains("sk-") && Source.codex.how.contains("Codex CLI")
                       && Source.agy.how.contains("agy")
                       && Source.commandcode.how.contains("commandcode.ai")
                       && Source.commandcode.how.contains("Studio")
                       && Source.commandcode.how.contains("API Keys"),
                   "每一步都应说明凭据或环境怎么获得")
        try expect(!Source.claude.verify.isEmpty && Source.claude.verify.contains("立即验证")
                       && Source.commandcode.verify.contains("立即验证")
                       && Source.commandcode.why.contains("5 小时")
                       && Source.commandcode.why.contains("周额度")
                       && !Source.commandcode.why.contains("每周")
                       && Source.commandcode.why.contains("月度"),
                   "凭据步骤应说明填入后立即验证，Command Code 应说明三类额度")
    }

    private static func expectAutoShowConditions() throws {
        try expect(shouldAutoShow(finishedBefore: false, firstOpen: true, allSourcesUnconfigured: false),
                   "首次打开设置时应自动显示引导")
        try expect(shouldAutoShow(finishedBefore: false, firstOpen: false, allSourcesUnconfigured: true),
                   "所有数据源都未配置时应自动显示引导")
        try expect(!shouldAutoShow(finishedBefore: false, firstOpen: false, allSourcesUnconfigured: false),
                   "非首次且已有已配置数据源时不应自动显示")
        try expect(!shouldAutoShow(finishedBefore: true, firstOpen: true, allSourcesUnconfigured: true),
                   "全部跳过或完成后不应再自动显示")

        let (defaults, name) = makeDefaults()
        defer { clear(defaults, name) }
        let store = Store(defaults: defaults)
        try expect(!store.hasOpenedSettings, "新机器还没打开过设置")
        try expect(store.shouldAutoShow(allSourcesUnconfigured: false),
                   "第一次打开设置应自动显示引导")
        try expect(store.hasOpenedSettings, "打开过设置后应记录")
        try expect(!store.shouldAutoShow(allSourcesUnconfigured: false),
                   "第二次打开设置且并非全未配置时不应自动显示")
        let store2 = Store(defaults: defaults)
        store2.isFinished = true
        try expect(!store2.shouldAutoShow(allSourcesUnconfigured: true),
                   "完成过引导后即使全未配置也不自动显示")
    }

    private static func expectSkipAllFinishes() throws {
        let (defaults, name) = makeDefaults()
        defer { clear(defaults, name) }
        let store = Store(defaults: defaults)
        var session = store.resumeSession()
        try expect(session.current == .codex && session.position == 1,
                   "引导应从第一个数据源开始")
        try expect(session.skipCurrent() == .codex, "跳过应返回当前数据源")
        try expect(session.current == .claude && session.position == 2,
                   "跳过后应进入下一步")
        store.save(session)
        try expect(!store.isFinished, "只跳过一步时引导还未结束")

        while let skipped = session.skipCurrent() {
            _ = skipped
            store.save(session)
        }
        try expect(session.isComplete, "全部跳过后引导应结束")
        try expect(store.isFinished, "全部跳过后应记录完成，不再自动出现")
        try expect(store.doneSources == Set(Source.allCases), "全部跳过应记录每一步")
        try expect(!store.shouldAutoShow(allSourcesUnconfigured: true),
                   "全部跳过之后不应自动出现")
    }

    private static func expectCompleteConfigFinishes() throws {
        let (defaults, name) = makeDefaults()
        defer { clear(defaults, name) }
        let store = Store(defaults: defaults)
        var session = store.resumeSession()
        try expect(session.completeCurrent() == .codex, "完成配置应消耗当前步骤")
        store.save(session)
        try expect(session.current == .claude, "完成配置后进入下一步")
        try expect(!store.isFinished, "尚未走完时不应标记完成")

        _ = session.skipCurrent()
        while session.current != nil {
            _ = session.completeCurrent()
        }
        store.save(session)
        try expect(session.isComplete && store.isFinished,
                   "全部完成配置或跳过后应标记完成")
        try expect(store.doneSources == Set(Source.allCases), "完成配置的步骤也应记录")
        try expect(!store.shouldAutoShow(allSourcesUnconfigured: true),
                   "完成后不应自动出现")
    }

    private static func expectResumePartialProgress() throws {
        let (defaults, name) = makeDefaults()
        defer { clear(defaults, name) }
        let store = Store(defaults: defaults)
        let _ = store.shouldAutoShow(allSourcesUnconfigured: true)
        var session = store.resumeSession()
        _ = session.skipCurrent()
        _ = session.completeCurrent()
        store.save(session)
        try expect(store.doneSources == [.codex, .claude], "已处理的步骤应落盘")

        let resumed = Store(defaults: defaults).resumeSession()
        try expect(resumed.current == .agy && resumed.position == 3,
                   "再次打开设置应从未处理的步骤继续")
        try expect(store.shouldAutoShow(allSourcesUnconfigured: true),
                   "尚未走完且全未配置时仍应自动显示")
    }

    private static func expectManualReopen() throws {
        let (defaults, name) = makeDefaults()
        defer { clear(defaults, name) }
        let store = Store(defaults: defaults)
        var session = store.resumeSession()
        while session.current != nil {
            _ = session.skipCurrent()
        }
        store.save(session)
        try expect(store.isFinished, "走完后应标记完成")

        let manual = store.manualSession()
        try expect(manual.current == .codex && manual.done.isEmpty,
                   "手动再次打开应从头展示每一步")
        try expect(store.isFinished, "手动再次打开不改变已完成的自动显示策略")

        let focused = store.manualSession(focus: .deepseek)
        try expect(focused.current == .deepseek && focused.sources.count == Source.allCases.count,
                   "从菜单「去设置…」进入时应先展示对应数据源，并保留其余步骤")
        try expect(Set(focused.sources) == Set(Source.allCases), "聚焦不应丢步骤")

        var rerun = manual
        while rerun.current != nil {
            _ = rerun.completeCurrent()
        }
        store.save(rerun)
        try expect(store.isFinished && store.doneSources == Set(Source.allCases),
                   "手动完成后仍保持完成状态")
    }

    private static func expectEnvironmentChecks() throws {
        let root = URL(fileURLWithPath: NSTemporaryDirectory(), isDirectory: true)
            .appendingPathComponent("wane-onboarding-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }

        try expect(!Environment.codexConfigured(home: root.path),
                   "没有 ~/.codex/sessions 时应视为未配置")
        let sessions = root.appendingPathComponent(".codex/sessions", isDirectory: true)
        try FileManager.default.createDirectory(at: sessions, withIntermediateDirectories: true)
        try expect(Environment.codexConfigured(home: root.path),
                   "存在 ~/.codex/sessions 目录时应视为已配置")

        let bin = root.appendingPathComponent("bin", isDirectory: true)
        try FileManager.default.createDirectory(at: bin, withIntermediateDirectories: true)
        try expect(Environment.agyExecutable(searchPaths: [bin.path]) == nil,
                   "没有 agy 时不应找到")
        let agy = bin.appendingPathComponent("agy")
        try Data("#!/bin/sh\n".utf8).write(to: agy)
        try expect(Environment.agyExecutable(searchPaths: [bin.path]) == nil,
                   "没有执行权限的 agy 不应算可用")
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: agy.path)
        try expect(Environment.agyExecutable(searchPaths: [bin.path]) == agy.path,
                   "可执行的 agy 应被找到")
        try expect(Environment.configured(.agy, home: root.path, agyPaths: [bin.path]),
                   "环境检查应覆盖 Antigravity")
        try expect(Environment.configured(.codex, home: root.path),
                   "环境检查应覆盖 ChatGPT")
        try expect(!Environment.configured(.cursor, home: root.path)
                       && !Environment.configured(.deepseek, home: root.path)
                       && !Environment.configured(.claude, home: root.path)
                       && !Environment.configured(.commandcode, home: root.path),
                   "凭据类数据源不按本机环境判断，也不读取命令行登录文件")
    }

    private static func makeDefaults() -> (UserDefaults, String) {
        let name = "wane.onboarding.selftest.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return (defaults, name)
    }

    private static func clear(_ defaults: UserDefaults, _ name: String) {
        defaults.removePersistentDomain(forName: name)
    }
}

@main
struct OnboardingGuideSelfTestMain {
    static func main() {
        exit(OnboardingGuide.selfTest())
    }
}
