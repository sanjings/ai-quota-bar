// 菜单「设置 Settings」打开的窗口。同时只保留一份；关掉之后再开会重新读文件。
//
// 分区、短说明和窗口高度见 SettingsFormLayout。内容放进滚动视图，
// 窗口本身不超过屏幕可见区域，底部的「应用」「保存并关闭」靠滚动到达。
// 「高级」默认折起，钥匙串服务名、缓存秒数和配置文件路径不排在首屏。

import Cocoa

final class SettingsWindowController: NSWindowController, NSWindowDelegate {
    private let configPath: String
    private let onSaved: () -> Void
    private let onCheckUpdate: (@escaping (String) -> Void) -> Void
    private let credentialStatus: (SettingsFormLayout.CredentialKind, String) -> SettingsFormLayout.CredentialStatus
    private let onConfigureCredential: (SettingsFormLayout.CredentialKind, String, @escaping (Bool) -> Void) -> Void
    private let environmentStatus: (OnboardingGuide.Source) -> SettingsFormLayout.CredentialStatus
    private let initialGuideSource: OnboardingGuide.Source?
    private let onboardingStore: OnboardingGuide.Store
    private var controls: SettingsControls?
    private var formStack: NSStackView?
    private var formScroll: NSScrollView?
    private var advancedContainer: NSStackView?
    private var advancedDisclosure: NSButton?
    private var sourceOrderList: SourceOrderListView?
    private var credentialRows: [SettingsFormLayout.CredentialKind: CredentialSettingsRow] = [:]
    private var activeDeepSeekService = SettingsFormLayout.CredentialKind.deepseek.defaultService
    private var activeClaudeService = SettingsFormLayout.CredentialKind.claude.defaultService
    private var activeCommandcodeService = SettingsFormLayout.CredentialKind.commandcode.defaultService
    private var guideInstalled = false
    private var guideCard: GuideCardView?
    private var guideContent: NSStackView?
    private var guideSession: OnboardingGuide.Session?
    private var guideNotice: String?
    private var guideConfirmed: Set<OnboardingGuide.Source> = []
    private var reopenGuideButton: NSButton?
    private var didScrollToStart = false
    private static var shared: SettingsWindowController?

    static func show(
        configPath: String,
        initialGuideSource: OnboardingGuide.Source? = nil,
        onSaved: @escaping () -> Void,
        onCheckUpdate: @escaping (@escaping (String) -> Void) -> Void,
        credentialStatus: @escaping (SettingsFormLayout.CredentialKind, String) -> SettingsFormLayout.CredentialStatus,
        onConfigureCredential: @escaping (SettingsFormLayout.CredentialKind, String, @escaping (Bool) -> Void) -> Void,
        environmentStatus: @escaping (OnboardingGuide.Source) -> SettingsFormLayout.CredentialStatus
    ) {
        if let existing = shared, existing.window?.isVisible == true {
            existing.window?.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            if let source = initialGuideSource {
                existing.presentGuide(focus: source)
            }
            return
        }
        let controller = SettingsWindowController(
            configPath: configPath,
            initialGuideSource: initialGuideSource,
            onSaved: onSaved,
            onCheckUpdate: onCheckUpdate,
            credentialStatus: credentialStatus,
            onConfigureCredential: onConfigureCredential,
            environmentStatus: environmentStatus)
        shared = controller
        controller.window?.center()
        controller.showWindow(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private init(
        configPath: String,
        initialGuideSource: OnboardingGuide.Source?,
        onSaved: @escaping () -> Void,
        onCheckUpdate: @escaping (@escaping (String) -> Void) -> Void,
        credentialStatus: @escaping (SettingsFormLayout.CredentialKind, String) -> SettingsFormLayout.CredentialStatus,
        onConfigureCredential: @escaping (SettingsFormLayout.CredentialKind, String, @escaping (Bool) -> Void) -> Void,
        environmentStatus: @escaping (OnboardingGuide.Source) -> SettingsFormLayout.CredentialStatus,
        onboardingStore: OnboardingGuide.Store = OnboardingGuide.Store()
    ) {
        self.configPath = configPath
        self.initialGuideSource = initialGuideSource
        self.onSaved = onSaved
        self.onCheckUpdate = onCheckUpdate
        self.credentialStatus = credentialStatus
        self.onConfigureCredential = onConfigureCredential
        self.environmentStatus = environmentStatus
        self.onboardingStore = onboardingStore
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: SettingsFormLayout.windowWidth, height: 560),
            styleMask: [.titled, .closable, .miniaturizable],
            backing: .buffered,
            defer: false)
        window.title = "设置"
        window.hidesOnDeactivate = false
        window.isReleasedWhenClosed = false
        super.init(window: window)
        window.delegate = self
        install()
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }

    override func showWindow(_ sender: Any?) {
        super.showWindow(sender)
        if !didScrollToStart {
            didScrollToStart = true
            scrollToStart()
        }
    }

    func windowWillClose(_ notification: Notification) {
        DispatchQueue.main.async { [weak self] in
            guard let self, Self.shared === self else { return }
            Self.shared = nil
        }
    }

    private func install() {
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 8
        stack.edgeInsets = NSEdgeInsets(top: 16, left: 20, bottom: 16, right: 20)

        do {
            let root = try ConfigStore.load(from: configPath)
            let form = ConfigStore.Form.read(from: root)
            activeDeepSeekService = form.keychainService
            activeClaudeService = form.claudeKeychainService
            activeCommandcodeService = form.commandcodeKeychainService
            let controls = SettingsControls(
                form: form,
                target: self,
                applyAction: #selector(applyClicked),
                saveCloseAction: #selector(saveCloseClicked),
                checkAction: #selector(checkClicked))
            self.controls = controls
            installGuide(into: stack)
            for section in SettingsFormLayout.sections where !section.advanced {
                if section.title == "数据源" {
                    let list = SourceOrderListView()
                    for source in form.sourceOrder {
                        list.addSourceRow(sourceRow(
                            source,
                            menu: controls.menuButton(source),
                            detail: controls.detailButton(source)))
                    }
                    sourceOrderList = list
                    addSection(stack, title: section.title, rows: [list])
                } else {
                    addSection(stack, title: section.title, rows: section.rows.map {
                        view(for: $0, controls: controls, configPath: configPath)
                    })
                }
            }
            if let advanced = SettingsFormLayout.sections.first(where: \.advanced) {
                addAdvanced(stack, section: advanced, controls: controls)
            }
            let note = wrappingLabel(SettingsFormLayout.saveHelp, size: 12, color: .secondaryLabelColor)
            stack.addArrangedSubview(note)
            let bottom = NSStackView(views: [controls.applyButton, controls.saveCloseButton, controls.status])
            bottom.orientation = .horizontal
            bottom.alignment = .centerY
            bottom.spacing = 12
            stack.addArrangedSubview(bottom)
        } catch {
            stack.addArrangedSubview(wrappingLabel(error.localizedDescription, size: 13, color: .labelColor))
            stack.addArrangedSubview(wrappingLabel(
                "没有改动文件。修好 config.json 后关掉窗口再打开。",
                size: 12,
                color: .secondaryLabelColor))
        }

        mount(stack)
    }

    @objc private func applyClicked() {
        finish(after: .apply)
    }

    @objc private func saveCloseClicked() {
        finish(after: .saveAndClose)
    }

    /// 「应用」停在窗口里。「保存并关闭」只在写入成功后关闭。
    /// 若网络缓存低于下限被钳制，关闭前弹窗说明，避免静默生效。
    private func finish(after action: SettingsFormLayout.SaveAction) {
        let outcome = writeConfig()
        guard SettingsFormLayout.shouldCloseWindow(after: action, succeeded: outcome.succeeded) else {
            return
        }
        if outcome.fetchClamped, let window {
            let alert = NSAlert()
            alert.messageText = "已按最低值保存"
            alert.informativeText = "「\(SettingsFormLayout.fieldLabel(for: .cacheFetch))」不能低于 \(ConfigStore.minimumCacheFetchSeconds) 秒，已调整为 \(ConfigStore.minimumCacheFetchSeconds) 秒并保存。"
            alert.addButton(withTitle: "好")
            alert.beginSheetModal(for: window) { [weak self] _ in
                self?.window?.close()
            }
            return
        }
        window?.close()
    }

    /// 校验通过才写入。失败时弹窗说明原因，调用方不要关窗口。
    private func writeConfig() -> (succeeded: Bool, fetchClamped: Bool) {
        guard let controls else { return (false, false) }
        let service = controls.service.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        let claudeService = controls.claudeService.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        let commandcodeService = controls.commandcodeService.stringValue
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !service.isEmpty, !claudeService.isEmpty, !commandcodeService.isEmpty else {
            showAlert("钥匙串服务名不能为空。")
            return (false, false)
        }
        guard
            let low = requireNumber(controls.lowBalance, name: SettingsFormLayout.fieldLabel(for: .lowBalance)),
            let width = requireNumber(controls.barWidth, name: SettingsFormLayout.fieldLabel(for: .barWidth)),
            let warn = requireNumber(controls.warn, name: SettingsFormLayout.fieldLabel(for: .warn)),
            let danger = requireNumber(controls.danger, name: SettingsFormLayout.fieldLabel(for: .danger)),
            let fetch = requireNumber(controls.cacheFetch, name: SettingsFormLayout.fieldLabel(for: .cacheFetch)),
            let local = requireNumber(controls.cacheLocal, name: SettingsFormLayout.fieldLabel(for: .cacheLocal))
        else { return (false, false) }

        let (clampedFetch, fetchClamped) = ConfigStore.clampCacheFetch(fetch)
        let form = ConfigStore.Form(
            cursorMenu: controls.cursorMenu.state == .on,
            cursorDetail: controls.cursorDetail.state == .on,
            codexMenu: controls.codexMenu.state == .on,
            codexDetail: controls.codexDetail.state == .on,
            deepseekMenu: controls.deepseekMenu.state == .on,
            deepseekDetail: controls.deepseekDetail.state == .on,
            claudeMenu: controls.claudeMenu.state == .on,
            claudeDetail: controls.claudeDetail.state == .on,
            agyMenu: controls.agyMenu.state == .on,
            agyDetail: controls.agyDetail.state == .on,
            commandcodeMenu: controls.commandcodeMenu.state == .on,
            commandcodeDetail: controls.commandcodeDetail.state == .on,
            keychainService: service,
            claudeKeychainService: claudeService,
            commandcodeKeychainService: commandcodeService,
            lowBalanceThreshold: low,
            showBars: controls.showBars.state == .on,
            barWidth: width,
            cacheFetch: clampedFetch,
            cacheLocal: local,
            warn: warn,
            danger: danger,
            autoUpdate: controls.autoUpdate.state == .on,
            notificationsEnabled: controls.notifications.state == .on,
            sourceOrder: sourceOrderList?.currentOrder ?? SettingsFormLayout.defaultSourceOrder)
        do {
            let root = try ConfigStore.load(from: configPath)
            form.write(into: root)
            try ConfigStore.save(root, to: configPath)
        } catch {
            showAlert(error.localizedDescription)
            return (false, false)
        }
        if fetchClamped {
            controls.cacheFetch.stringValue = ConfigStore.formatNumber(clampedFetch)
            controls.status.stringValue = "已保存（网络缓存已钳制为 \(ConfigStore.minimumCacheFetchSeconds) 秒）"
        } else {
            controls.status.stringValue = "已保存，下一轮刷新生效。"
        }
        activeDeepSeekService = service
        activeClaudeService = claudeService
        activeCommandcodeService = commandcodeService
        credentialRows[.deepseek]?.update(status: credentialStatus(.deepseek, activeDeepSeekService))
        credentialRows[.claude]?.update(status: credentialStatus(.claude, activeClaudeService))
        credentialRows[.commandcode]?.update(
            status: credentialStatus(.commandcode, activeCommandcodeService))
        onSaved()
        return (true, fetchClamped)
    }

    @objc private func checkClicked() {
        controls?.updateStatus.stringValue = "正在检查…"
        onCheckUpdate { [weak self] message in
            self?.controls?.updateStatus.stringValue = message
        }
    }

    @objc private func toggleAdvanced(_ sender: NSButton) {
        guard let disclosure = advancedDisclosure else { return }
        if sender !== disclosure {
            disclosure.state = disclosure.state == .on ? .off : .on
        }
        advancedContainer?.isHidden = disclosure.state != .on
        resizeDocument()
    }

    private func requireNumber(_ field: NSTextField, name: String) -> NSNumber? {
        if let number = ConfigStore.parseNumber(field.stringValue) {
            return number
        }
        showAlert("「\(name)」需要填写数字。")
        return nil
    }

    private func showAlert(_ message: String) {
        guard let window else { return }
        let alert = NSAlert()
        alert.messageText = "无法保存"
        alert.informativeText = message
        alert.addButton(withTitle: "好")
        alert.beginSheetModal(for: window)
    }

    // MARK: - 配置引导

    private func guideStatus(for source: OnboardingGuide.Source) -> SettingsFormLayout.CredentialStatus {
        if guideConfirmed.contains(source) { return .configured }
        if let kind = source.credentialKind {
            return credentialStatus(kind, activeService(for: kind))
        }
        return environmentStatus(source)
    }

    private func allSourcesUnconfigured() -> Bool {
        !OnboardingGuide.Source.allCases.contains { guideStatus(for: $0) == .configured }
    }

    private func installGuide(into stack: NSStackView) {
        let card = GuideCardView()
        card.orientation = .vertical
        card.alignment = .leading
        card.spacing = 6
        card.edgeInsets = NSEdgeInsets(top: 12, left: 14, bottom: 12, right: 14)
        card.wantsLayer = true
        card.identifier = NSUserInterfaceItemIdentifier("onboarding.card")
        card.isHidden = true
        card.widthAnchor.constraint(equalToConstant: 400).isActive = true

        let content = NSStackView()
        content.orientation = .vertical
        content.alignment = .leading
        content.spacing = 6
        content.widthAnchor.constraint(equalToConstant: 372).isActive = true
        card.addArrangedSubview(content)
        guideCard = card
        guideContent = content

        let reopen = NSButton(
            title: "重新打开配置引导",
            target: self,
            action: #selector(reopenGuideClicked))
        reopen.bezelStyle = .rounded
        reopen.controlSize = .small
        reopen.font = .systemFont(ofSize: 12)
        reopen.identifier = NSUserInterfaceItemIdentifier("onboarding.reopen")
        reopen.isHidden = true
        reopenGuideButton = reopen

        stack.addArrangedSubview(card)
        stack.addArrangedSubview(reopen)
        stack.setCustomSpacing(8, after: card)
        stack.setCustomSpacing(14, after: reopen)
        guideInstalled = true

        let autoShow = onboardingStore.shouldAutoShow(allSourcesUnconfigured: allSourcesUnconfigured())
        if let focus = initialGuideSource {
            beginGuide(session: onboardingStore.manualSession(focus: focus))
        } else if autoShow {
            beginGuide(session: onboardingStore.resumeSession())
        } else {
            reopen.isHidden = false
        }
    }

    private func presentGuide(focus: OnboardingGuide.Source?) {
        guard guideInstalled else { return }
        beginGuide(session: onboardingStore.manualSession(focus: focus))
        scrollToStart()
    }

    @objc private func reopenGuideClicked() {
        beginGuide(session: onboardingStore.manualSession())
        scrollToStart()
    }

    private func beginGuide(session: OnboardingGuide.Session) {
        guideSession = session
        guideNotice = nil
        guard !session.isComplete else {
            onboardingStore.save(session)
            finishGuide()
            return
        }
        guideCard?.isHidden = false
        reopenGuideButton?.isHidden = true
        renderGuide()
        resizeDocument()
    }

    private func finishGuide() {
        guideSession = nil
        guideNotice = nil
        guideCard?.isHidden = true
        reopenGuideButton?.isHidden = false
        if let content = guideContent {
            for view in content.arrangedSubviews {
                content.removeArrangedSubview(view)
                view.removeFromSuperview()
            }
        }
        resizeDocument()
    }

    private func renderGuide() {
        guard let content = guideContent,
              let session = guideSession,
              let source = session.current
        else { return }
        for view in content.arrangedSubviews {
            content.removeArrangedSubview(view)
            view.removeFromSuperview()
        }

        let header = NSStackView()
        header.orientation = .horizontal
        header.alignment = .centerY
        header.spacing = 10
        let heading = NSTextField(labelWithString: "配置引导")
        heading.font = .boldSystemFont(ofSize: 13)
        let progress = NSTextField(labelWithString: "\(session.position) / \(session.sources.count)")
        progress.font = .systemFont(ofSize: 12)
        progress.textColor = .secondaryLabelColor
        progress.identifier = NSUserInterfaceItemIdentifier("onboarding.progress")
        header.addArrangedSubview(heading)
        header.addArrangedSubview(progress)
        content.addArrangedSubview(header)
        content.setCustomSpacing(4, after: header)

        let title = NSTextField(labelWithString: source.title)
        title.font = .boldSystemFont(ofSize: 13)
        title.identifier = NSUserInterfaceItemIdentifier("onboarding.source")
        content.addArrangedSubview(title)

        addGuideParagraph("为什么需要", source.why, to: content)
        addGuideParagraph("怎么获得", source.how, to: content)
        addGuideParagraph("填入后立即验证", source.verify, to: content)

        let status = guideStatus(for: source)
        let statusLabel = NSTextField(labelWithString: "当前状态：\(status.badgeText)")
        statusLabel.font = .systemFont(ofSize: 12)
        statusLabel.textColor = .secondaryLabelColor
        statusLabel.identifier = NSUserInterfaceItemIdentifier("onboarding.status")
        content.addArrangedSubview(statusLabel)
        if let guideNotice {
            let notice = guideWrappingLabel(guideNotice)
            notice.textColor = .systemRed
            notice.identifier = NSUserInterfaceItemIdentifier("onboarding.notice")
            content.addArrangedSubview(notice)
        }

        let buttons = NSStackView()
        buttons.orientation = .horizontal
        buttons.alignment = .centerY
        buttons.spacing = 8
        let primaryTitle: String
        if source.credentialKind != nil {
            primaryTitle = status == .missing ? "配置并立即验证" : "更换并立即验证"
        } else {
            primaryTitle = "立即验证"
        }
        let primary = NSButton(title: primaryTitle, target: self, action: #selector(guidePrimaryClicked))
        primary.bezelStyle = .rounded
        primary.identifier = NSUserInterfaceItemIdentifier("onboarding.primary")
        let skip = NSButton(title: "跳过此步", target: self, action: #selector(guideSkipClicked))
        skip.bezelStyle = .rounded
        skip.identifier = NSUserInterfaceItemIdentifier("onboarding.skip")
        buttons.addArrangedSubview(primary)
        buttons.addArrangedSubview(skip)
        content.addArrangedSubview(buttons)
    }

    private func addGuideParagraph(_ heading: String, _ text: String, to stack: NSStackView) {
        let label = NSTextField(labelWithString: heading)
        label.font = .systemFont(ofSize: 11, weight: .semibold)
        label.textColor = .secondaryLabelColor
        stack.addArrangedSubview(label)
        stack.setCustomSpacing(2, after: label)
        let body = guideWrappingLabel(text)
        stack.addArrangedSubview(body)
    }

    private func guideWrappingLabel(_ text: String) -> NSTextField {
        let label = NSTextField(wrappingLabelWithString: text)
        label.font = .systemFont(ofSize: 12)
        label.preferredMaxLayoutWidth = 368
        return label
    }

    @objc private func guideSkipClicked() {
        guard var session = guideSession else { return }
        _ = session.skipCurrent()
        onboardingStore.save(session)
        guard !session.isComplete else {
            finishGuide()
            return
        }
        guideSession = session
        guideNotice = nil
        renderGuide()
        resizeDocument()
    }

    @objc private func guidePrimaryClicked() {
        guard let session = guideSession, let source = session.current else { return }
        if let kind = source.credentialKind {
            let service = activeService(for: kind)
            guideNotice = nil
            onConfigureCredential(kind, service) { [weak self] succeeded in
                guard let self, self.guideSession?.current == source else { return }
                if succeeded {
                    self.guideConfirmed.insert(source)
                    self.credentialRows[kind]?.update(status: .configured)
                    if kind == .commandcode {
                        self.controls?.detailButton(.commandcode).state = .on
                    }
                    self.advanceGuide(after: source)
                } else {
                    self.guideNotice = "未通过校验，未写入；可重试或跳过此步。"
                    self.renderGuide()
                    self.resizeDocument()
                }
            }
            return
        }
        let status = environmentStatus(source)
        if status == .configured {
            advanceGuide(after: source)
        } else {
            guideNotice = source == .codex
                ? "还没找到本地会话目录：请先安装并登录 Codex CLI，完成一次对话后再验证，或跳过此步。"
                : "还没找到 agy 命令：请先安装并登录官方 Antigravity CLI，再验证，或跳过此步。"
            renderGuide()
            resizeDocument()
        }
    }

    private func advanceGuide(after source: OnboardingGuide.Source) {
        guard var session = guideSession, session.current == source else { return }
        _ = session.completeCurrent()
        onboardingStore.save(session)
        guard !session.isComplete else {
            finishGuide()
            return
        }
        guideSession = session
        guideNotice = nil
        renderGuide()
        resizeDocument()
    }

    private func addSection(_ stack: NSStackView, title: String, rows: [NSView]) {
        let header = NSTextField(labelWithString: title)
        header.font = .boldSystemFont(ofSize: 13)
        stack.addArrangedSubview(header)
        stack.setCustomSpacing(4, after: header)
        for (index, row) in rows.enumerated() {
            stack.addArrangedSubview(row)
            if index == rows.count - 1 {
                stack.setCustomSpacing(14, after: row)
            }
        }
    }

    private func addAdvanced(_ stack: NSStackView, section: SettingsFormLayout.Section, controls: SettingsControls) {
        let disclosure = NSButton()
        disclosure.setButtonType(.onOff)
        disclosure.bezelStyle = .disclosure
        disclosure.title = ""
        disclosure.setAccessibilityLabel(section.title)
        disclosure.state = SettingsFormLayout.advancedStartsCollapsed ? .off : .on
        disclosure.target = self
        disclosure.action = #selector(toggleAdvanced(_:))

        let title = NSButton()
        title.title = section.title
        title.setButtonType(.momentaryChange)
        title.isBordered = false
        title.font = .boldSystemFont(ofSize: 13)
        title.target = self
        title.action = #selector(toggleAdvanced(_:))

        let header = NSStackView(views: [disclosure, title])
        header.orientation = .horizontal
        header.alignment = .centerY
        header.spacing = 4
        stack.addArrangedSubview(header)
        stack.setCustomSpacing(4, after: header)

        let box = NSStackView()
        box.orientation = .vertical
        box.alignment = .leading
        box.spacing = 8
        box.edgeInsets = NSEdgeInsets(top: 2, left: 18, bottom: 4, right: 0)
        for row in section.rows {
            box.addArrangedSubview(view(for: row, controls: controls, configPath: configPath))
        }
        box.isHidden = SettingsFormLayout.advancedStartsCollapsed
        stack.addArrangedSubview(box)
        stack.setCustomSpacing(14, after: box)
        advancedDisclosure = disclosure
        advancedContainer = box
    }

    private func view(
        for row: SettingsFormLayout.Row,
        controls: SettingsControls,
        configPath: String
    ) -> NSView {
        switch row {
        case .source(let source):
            return sourceRow(source, menu: controls.menuButton(source), detail: controls.detailButton(source))
        case .credential(let kind):
            let service = activeService(for: kind)
            let row = CredentialSettingsRow(
                kind: kind,
                status: credentialStatus(kind, service),
                onConfigure: { [weak self] in
                    guard let self else { return }
                    let currentService = self.activeService(for: kind)
                    self.onConfigureCredential(kind, currentService) { [weak self] succeeded in
                        guard succeeded else { return }
                        self?.credentialRows[kind]?.update(status: .configured)
                        if kind == .commandcode {
                            self?.controls?.detailButton(.commandcode).state = .on
                        }
                    }
                },
                onTopUp: kind == .deepseek ? {
                    if let url = URL(string: "https://platform.deepseek.com/top_up") {
                        NSWorkspace.shared.open(url)
                    }
                } : nil)
            credentialRows[kind] = row
            return row
        case .commandcodeHelp:
            return wrappingLabel(SettingsFormLayout.commandcodeHelp, size: 12, color: .secondaryLabelColor)
        case .credentialHelp:
            return wrappingLabel(SettingsFormLayout.credentialHelp, size: 12, color: .secondaryLabelColor)
        case .notifications:
            return controls.notifications
        case .notificationHelp:
            return wrappingLabel(SettingsFormLayout.notificationHelp, size: 12, color: .secondaryLabelColor)
        case .warn:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.warn)
        case .danger:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.danger)
        case .lowBalance:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.lowBalance)
        case .showBars:
            return controls.showBars
        case .barWidth:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.barWidth)
        case .autoUpdate:
            return controls.autoUpdate
        case .updateHelp:
            return wrappingLabel(SettingsFormLayout.updateHelp, size: 12, color: .secondaryLabelColor)
        case .checkUpdate:
            return controls.checkButton
        case .updateStatus:
            return controls.updateStatus
        case .advancedHint:
            return wrappingLabel(SettingsFormLayout.advancedHint, size: 12, color: .secondaryLabelColor)
        case .deepseekService:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.service)
        case .claudeService:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.claudeService)
        case .commandcodeService:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.commandcodeService)
        case .cacheFetch:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.cacheFetch)
        case .cacheLocal:
            return labeledRow(SettingsFormLayout.fieldLabel(for: row), controls.cacheLocal)
        case .configPath:
            return pathRow(SettingsFormLayout.fieldLabel(for: row), configPath)
        }
    }

    /// 返回当前已生效（已落盘 config）的钥匙串服务名，不读取「高级」里尚未保存的草稿输入。
    private func activeService(for kind: SettingsFormLayout.CredentialKind) -> String {
        switch kind {
        case .claude:
            return activeClaudeService
        case .cursor:
            return SettingsFormLayout.CredentialKind.cursor.defaultService
        case .deepseek:
            return activeDeepSeekService
        case .commandcode:
            return activeCommandcodeService
        }
    }

    /// 窗口先放到可见区域的上限里排一次版，再按内容收缩。文档更高时在窗口里滚动。
    private func mount(_ stack: NSStackView) {
        let width = CGFloat(SettingsFormLayout.windowWidth)
        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.setContentHuggingPriority(.required, for: .vertical)
        stack.setContentCompressionResistancePriority(.required, for: .vertical)

        let document = FlippedDocumentView(frame: NSRect(x: 0, y: 0, width: width, height: 10))
        document.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: document.topAnchor),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            stack.widthAnchor.constraint(equalToConstant: width),
        ])

        let scroll = NSScrollView()
        scroll.translatesAutoresizingMaskIntoConstraints = false
        scroll.hasVerticalScroller = true
        scroll.hasHorizontalScroller = false
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.drawsBackground = true
        scroll.borderType = .noBorder
        scroll.backgroundColor = .windowBackgroundColor

        let clip = FlippedClipView()
        clip.drawsBackground = false
        scroll.contentView = clip
        scroll.documentView = document
        document.autoresizingMask = []

        let content = NSView()
        content.addSubview(scroll)
        window?.contentView = content
        NSLayoutConstraint.activate([
            scroll.topAnchor.constraint(equalTo: content.topAnchor),
            scroll.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: content.bottomAnchor),
        ])

        let visible = NSScreen.main?.visibleFrame.height ?? CGFloat(SettingsFormLayout.referenceVisibleHeight())
        let cap = CGFloat(SettingsFormLayout.maxContentHeight(visibleHeight: Double(visible)))
        window?.setContentSize(NSSize(width: width, height: max(cap, CGFloat(SettingsFormLayout.minimumContentHeight))))
        formStack = stack
        formScroll = scroll
        content.layoutSubtreeIfNeeded()
        resizeDocument()

        let height = CGFloat(SettingsFormLayout.contentHeight(
            fitting: Double(document.frame.height),
            visibleHeight: Double(visible)))
        window?.setContentSize(NSSize(width: width, height: height))
        content.layoutSubtreeIfNeeded()
        resizeDocument()
        scrollToStart(scroll)
    }

    private func resizeDocument() {
        guard let stack = formStack, let document = formScroll?.documentView else { return }
        let width = CGFloat(SettingsFormLayout.windowWidth)
        stack.layoutSubtreeIfNeeded()
        let fitted = max(stack.fittingSize.height, CGFloat(SettingsFormLayout.minimumContentHeight))
        document.setFrameSize(NSSize(width: width, height: fitted))
        document.autoresizingMask = []
        if let scroll = formScroll {
            scroll.reflectScrolledClipView(scroll.contentView)
        }
    }

    private func scrollToStart() {
        guard let scroll = formScroll else { return }
        scrollToStart(scroll)
    }

    private func scrollToStart(_ scroll: NSScrollView) {
        let clip = scroll.contentView
        clip.scroll(to: .zero)
        scroll.reflectScrolledClipView(clip)
    }
}

/// 引导卡片的底色和描边，随浅色/深色外观刷新。
private final class GuideCardView: NSStackView {
    override var wantsUpdateLayer: Bool { true }

    override func updateLayer() {
        layer?.cornerRadius = 8
        layer?.borderWidth = 1
        layer?.borderColor = NSColor.separatorColor.cgColor
        layer?.backgroundColor = NSColor.controlAccentColor.withAlphaComponent(0.07).cgColor
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsDisplay = true
    }
}

private final class FlippedClipView: NSClipView {
    override var isFlipped: Bool { true }
}

private final class FlippedDocumentView: NSView {
    override var isFlipped: Bool { true }
}

private final class SettingsControls {
    let cursorMenu: NSButton
    let cursorDetail: NSButton
    let codexMenu: NSButton
    let codexDetail: NSButton
    let deepseekMenu: NSButton
    let deepseekDetail: NSButton
    let claudeMenu: NSButton
    let claudeDetail: NSButton
    let agyMenu: NSButton
    let agyDetail: NSButton
    let commandcodeMenu: NSButton
    let commandcodeDetail: NSButton
    let service: NSTextField
    let claudeService: NSTextField
    let commandcodeService: NSTextField
    let lowBalance: NSTextField
    let showBars: NSButton
    let barWidth: NSTextField
    let warn: NSTextField
    let danger: NSTextField
    let cacheFetch: NSTextField
    let cacheLocal: NSTextField
    let autoUpdate: NSButton
    let notifications: NSButton
    let checkButton: NSButton
    let updateStatus: NSTextField
    let applyButton: NSButton
    let saveCloseButton: NSButton
    let status: NSTextField

    init(form: ConfigStore.Form, target: AnyObject, applyAction: Selector, saveCloseAction: Selector, checkAction: Selector) {
        cursorMenu = checkbox("菜单栏", on: form.cursorMenu)
        cursorDetail = checkbox("详情", on: form.cursorDetail)
        codexMenu = checkbox("菜单栏", on: form.codexMenu)
        codexDetail = checkbox("详情", on: form.codexDetail)
        deepseekMenu = checkbox("菜单栏", on: form.deepseekMenu)
        deepseekDetail = checkbox("详情", on: form.deepseekDetail)
        claudeMenu = checkbox("菜单栏", on: form.claudeMenu)
        claudeDetail = checkbox("详情", on: form.claudeDetail)
        agyMenu = checkbox("菜单栏", on: form.agyMenu)
        agyDetail = checkbox("详情", on: form.agyDetail)
        commandcodeMenu = checkbox("菜单栏", on: form.commandcodeMenu)
        commandcodeDetail = checkbox("详情", on: form.commandcodeDetail)
        service = editor(form.keychainService)
        claudeService = editor(form.claudeKeychainService)
        commandcodeService = editor(form.commandcodeKeychainService)
        lowBalance = editor(ConfigStore.formatNumber(form.lowBalanceThreshold))
        showBars = checkbox("显示进度条", on: form.showBars)
        barWidth = editor(ConfigStore.formatNumber(form.barWidth))
        warn = editor(ConfigStore.formatNumber(form.warn))
        danger = editor(ConfigStore.formatNumber(form.danger))
        cacheFetch = editor(ConfigStore.formatNumber(form.cacheFetch))
        cacheFetch.placeholderString = "最低 \(ConfigStore.minimumCacheFetchSeconds) 秒"
        cacheFetch.toolTip = "最低 \(ConfigStore.minimumCacheFetchSeconds) 秒，默认 \(ConfigStore.defaultCacheFetchSeconds) 秒"
        cacheLocal = editor(ConfigStore.formatNumber(form.cacheLocal))
        autoUpdate = checkbox("允许立即安装新版本", on: form.autoUpdate)
        notifications = checkbox("超过阈值时发出系统通知", on: form.notificationsEnabled)
        checkButton = NSButton(title: "检查更新", target: target, action: checkAction)
        checkButton.bezelStyle = .rounded
        updateStatus = wrappingLabel("检查更新后会显示结果。", size: 12, color: .secondaryLabelColor)
        applyButton = NSButton(title: SettingsFormLayout.applyTitle, target: target, action: applyAction)
        applyButton.bezelStyle = .rounded
        saveCloseButton = NSButton(title: SettingsFormLayout.saveAndCloseTitle, target: target, action: saveCloseAction)
        saveCloseButton.bezelStyle = .rounded
        saveCloseButton.keyEquivalent = "\r"
        status = NSTextField(labelWithString: form.cacheFetchClamped
            ? "网络缓存已按最低 \(ConfigStore.minimumCacheFetchSeconds) 秒读取"
            : "")
        status.font = .systemFont(ofSize: 12)
        status.textColor = .secondaryLabelColor
    }

    func menuButton(_ source: SettingsFormLayout.SourceID) -> NSButton {
        switch source {
        case .cursor: return cursorMenu
        case .codex: return codexMenu
        case .deepseek: return deepseekMenu
        case .claude: return claudeMenu
        case .agy: return agyMenu
        case .commandcode: return commandcodeMenu
        }
    }

    func detailButton(_ source: SettingsFormLayout.SourceID) -> NSButton {
        switch source {
        case .cursor: return cursorDetail
        case .codex: return codexDetail
        case .deepseek: return deepseekDetail
        case .claude: return claudeDetail
        case .agy: return agyDetail
        case .commandcode: return commandcodeDetail
        }
    }
}

private func checkbox(_ title: String, on: Bool) -> NSButton {
    let button = NSButton(checkboxWithTitle: title, target: nil, action: nil)
    button.state = on ? .on : .off
    button.font = .systemFont(ofSize: 13)
    return button
}

private func editor(_ value: String) -> NSTextField {
    let field = NSTextField(string: value)
    field.font = .systemFont(ofSize: 13)
    field.translatesAutoresizingMaskIntoConstraints = false
    field.widthAnchor.constraint(equalToConstant: 180).isActive = true
    return field
}

private func sourceRow(
    _ source: SettingsFormLayout.SourceID,
    menu: NSButton,
    detail: NSButton
) -> SourceSettingsRow {
    let handle = SourceDragHandleView(source: source)
    let label = NSTextField(labelWithString: source.title)
    label.font = .systemFont(ofSize: 13)
    label.translatesAutoresizingMaskIntoConstraints = false
    label.widthAnchor.constraint(equalToConstant: 110).isActive = true
    let row = SourceSettingsRow(source: source, views: [handle, label, menu, detail])
    row.orientation = .horizontal
    row.alignment = .centerY
    row.spacing = 8
    handle.row = row
    return row
}

private func labeledRow(_ title: String, _ field: NSTextField) -> NSStackView {
    let label = NSTextField(labelWithString: title)
    label.font = .systemFont(ofSize: 13)
    label.alignment = .right
    label.translatesAutoresizingMaskIntoConstraints = false
    label.widthAnchor.constraint(equalToConstant: 176).isActive = true
    let row = NSStackView(views: [label, field])
    row.orientation = .horizontal
    row.alignment = .centerY
    row.spacing = 8
    return row
}

private func pathRow(_ title: String, _ path: String) -> NSStackView {
    let label = NSTextField(labelWithString: title)
    label.font = .systemFont(ofSize: 13)
    label.alignment = .right
    label.translatesAutoresizingMaskIntoConstraints = false
    label.widthAnchor.constraint(equalToConstant: 176).isActive = true
    let value = NSTextField(labelWithString: path)
    value.font = .systemFont(ofSize: 11)
    value.textColor = .secondaryLabelColor
    value.lineBreakMode = .byTruncatingMiddle
    value.maximumNumberOfLines = 1
    value.translatesAutoresizingMaskIntoConstraints = false
    value.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    value.widthAnchor.constraint(equalToConstant: 180).isActive = true
    let row = NSStackView(views: [label, value])
    row.orientation = .horizontal
    row.alignment = .centerY
    row.spacing = 8
    return row
}

private func wrappingLabel(_ text: String, size: CGFloat, color: NSColor) -> NSTextField {
    let label = NSTextField(wrappingLabelWithString: text)
    label.font = .systemFont(ofSize: size)
    label.textColor = color
    label.preferredMaxLayoutWidth = 400
    return label
}


private let sourceOrderPasteboardType = NSPasteboard.PasteboardType("com.sanjings.wane.source-order-row")

/// 设置「数据源」的一行。只有左侧手柄能开始拖动。
private final class SourceSettingsRow: NSStackView {
    let source: SettingsFormLayout.SourceID

    init(source: SettingsFormLayout.SourceID, views: [NSView]) {
        self.source = source
        super.init(frame: .zero)
        for view in views {
            addArrangedSubview(view)
        }
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }
}

/// 行左侧的拖动手柄。整行和右侧勾选都不是拖动源。
private final class SourceDragHandleView: NSImageView, NSDraggingSource {
    let source: SettingsFormLayout.SourceID
    weak var row: SourceSettingsRow?

    init(source: SettingsFormLayout.SourceID) {
        self.source = source
        super.init(frame: .zero)
        image = NSImage(systemSymbolName: "line.3.horizontal", accessibilityDescription: "拖动以调整顺序")
        contentTintColor = .tertiaryLabelColor
        imageScaling = .scaleProportionallyDown
        translatesAutoresizingMaskIntoConstraints = false
        widthAnchor.constraint(equalToConstant: 16).isActive = true
        heightAnchor.constraint(equalToConstant: 16).isActive = true
        setAccessibilityLabel("拖动以调整顺序")
        toolTip = "拖动以调整顺序"
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .openHand)
    }

    override func mouseDown(with event: NSEvent) {
        guard let row else { return }
        let item = NSPasteboardItem()
        item.setString(source.rawValue, forType: sourceOrderPasteboardType)
        let draggingItem = NSDraggingItem(pasteboardWriter: item)
        let frame = convert(row.bounds, from: row)
        draggingItem.setDraggingFrame(frame, contents: snapshot(of: row))
        beginDraggingSession(with: [draggingItem], event: event, source: self)
    }

    func draggingSession(
        _ session: NSDraggingSession,
        sourceOperationMaskFor context: NSDraggingContext
    ) -> NSDragOperation {
        context == .withinApplication ? .move : []
    }

    private func snapshot(of view: NSView) -> NSImage? {
        guard let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: rep)
        let image = NSImage(size: view.bounds.size)
        image.addRepresentation(rep)
        return image
    }
}

/// 数据源列表。拖动过程只改这里的行顺序，不写 config.json。
private final class SourceOrderListView: NSStackView {
    private var rows: [SourceSettingsRow] = []
    private let insertionLine = NSView()
    private var insertionIndex: Int?

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        orientation = .vertical
        alignment = .leading
        spacing = 8
        registerForDraggedTypes([sourceOrderPasteboardType])
        insertionLine.wantsLayer = true
        insertionLine.layer?.backgroundColor = NSColor.controlAccentColor.cgColor
        insertionLine.isHidden = true
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }

    override var isFlipped: Bool { true }

    var currentOrder: [SettingsFormLayout.SourceID] {
        rows.map(\.source)
    }

    func addSourceRow(_ row: SourceSettingsRow) {
        rows.append(row)
        addArrangedSubview(row)
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        updateInsertion(sender)
        return canAccept(sender) ? .move : []
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        updateInsertion(sender)
        return canAccept(sender) ? .move : []
    }

    override func draggingExited(_ sender: NSDraggingInfo?) {
        hideInsertion()
    }

    override func prepareForDragOperation(_ sender: NSDraggingInfo) -> Bool {
        canAccept(sender)
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        defer { hideInsertion() }
        guard canAccept(sender),
              let id = sender.draggingPasteboard.string(forType: sourceOrderPasteboardType)
        else { return false }
        let insertion = insertionIndex ?? insertionIndex(for: sender)
        move(id: id, to: insertion)
        return true
    }

    private func canAccept(_ sender: NSDraggingInfo) -> Bool {
        sender.draggingPasteboard.availableType(from: [sourceOrderPasteboardType]) != nil
    }

    private func updateInsertion(_ sender: NSDraggingInfo) {
        guard canAccept(sender) else {
            hideInsertion()
            return
        }
        let index = insertionIndex(for: sender)
        insertionIndex = index
        showInsertion(at: index)
    }

    private func insertionIndex(for sender: NSDraggingInfo) -> Int {
        let point = convert(sender.draggingLocation, from: nil)
        for (index, row) in rows.enumerated() {
            if point.y < row.frame.midY {
                return index
            }
        }
        return rows.count
    }

    private func showInsertion(at index: Int) {
        if insertionLine.superview !== self {
            addSubview(insertionLine)
        }
        let y: CGFloat
        if rows.isEmpty {
            y = 0
        } else if index <= 0 {
            y = rows[0].frame.minY
        } else if index >= rows.count {
            y = rows[rows.count - 1].frame.maxY
        } else {
            y = (rows[index - 1].frame.maxY + rows[index].frame.minY) / 2
        }
        insertionLine.frame = NSRect(x: 0, y: y - 1, width: bounds.width, height: 2)
        insertionLine.isHidden = false
    }

    private func hideInsertion() {
        insertionIndex = nil
        insertionLine.isHidden = true
    }

    private func move(id: String, to insertion: Int) {
        guard let from = rows.firstIndex(where: { $0.source.rawValue == id }) else { return }
        let row = rows.remove(at: from)
        var dest = insertion
        if from < dest {
            dest -= 1
        }
        dest = min(max(dest, 0), rows.count)
        rows.insert(row, at: dest)
        for view in arrangedSubviews {
            removeArrangedSubview(view)
        }
        for item in rows {
            addArrangedSubview(item)
        }
    }
}

/// 凭据状态胶囊（「已配置」「未配置」「已失效」），随浅色/深色外观自适应。
private final class StatusPillView: NSView {
    var status: SettingsFormLayout.CredentialStatus {
        didSet {
            label.stringValue = status.badgeText
            needsDisplay = true
        }
    }

    private let label: NSTextField

    init(status: SettingsFormLayout.CredentialStatus) {
        self.status = status
        self.label = NSTextField(labelWithString: status.badgeText)
        super.init(frame: .zero)
        wantsLayer = true
        label.font = .systemFont(ofSize: 11, weight: .medium)
        label.translatesAutoresizingMaskIntoConstraints = false
        label.setContentHuggingPriority(.required, for: .horizontal)
        label.setContentCompressionResistancePriority(.required, for: .horizontal)
        addSubview(label)
        NSLayoutConstraint.activate([
            label.topAnchor.constraint(equalTo: topAnchor, constant: 2),
            label.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -2),
            label.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            label.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
        ])
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }

    override var wantsUpdateLayer: Bool { true }

    override func updateLayer() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        let bg: NSColor
        let fg: NSColor
        switch status {
        case .configured:
            bg = NSColor.systemGreen.withAlphaComponent(dark ? 0.18 : 0.12)
            fg = dark
                ? NSColor(srgbRed: 0.188, green: 0.820, blue: 0.345, alpha: 1)
                : NSColor(srgbRed: 0.106, green: 0.498, blue: 0.216, alpha: 1)
        case .missing:
            bg = NSColor.secondaryLabelColor.withAlphaComponent(0.12)
            fg = .secondaryLabelColor
        case .invalid:
            bg = NSColor.systemRed.withAlphaComponent(dark ? 0.18 : 0.12)
            fg = dark
                ? NSColor(srgbRed: 1.0, green: 0.541, blue: 0.502, alpha: 1)
                : NSColor(srgbRed: 0.769, green: 0.102, blue: 0.086, alpha: 1)
        }
        layer?.backgroundColor = bg.cgColor
        layer?.cornerRadius = bounds.height / 2
        label.textColor = fg
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsDisplay = true
    }
}

/// 设置「凭据与充值」的一行：左侧名称 + 状态胶囊，右侧操作按钮。
private final class CredentialSettingsRow: NSStackView {
    private let kind: SettingsFormLayout.CredentialKind
    private let pill: StatusPillView
    private let configureButton: NSButton
    private let onConfigure: () -> Void
    private let onTopUp: (() -> Void)?

    init(
        kind: SettingsFormLayout.CredentialKind,
        status: SettingsFormLayout.CredentialStatus,
        onConfigure: @escaping () -> Void,
        onTopUp: (() -> Void)?
    ) {
        self.kind = kind
        self.pill = StatusPillView(status: status)
        self.onConfigure = onConfigure
        self.onTopUp = onTopUp
        self.configureButton = NSButton(
            title: SettingsFormLayout.credentialButtonTitle(for: kind, status: status),
            target: nil,
            action: nil)
        super.init(frame: .zero)

        orientation = .horizontal
        alignment = .centerY
        spacing = 8
        translatesAutoresizingMaskIntoConstraints = false
        widthAnchor.constraint(equalToConstant: 400).isActive = true

        let nameLabel = NSTextField(labelWithString: kind.title)
        nameLabel.font = .systemFont(ofSize: 13, weight: .medium)
        nameLabel.translatesAutoresizingMaskIntoConstraints = false
        nameLabel.widthAnchor.constraint(equalToConstant: 96).isActive = true
        addArrangedSubview(nameLabel)

        pill.setContentHuggingPriority(.required, for: .horizontal)
        addArrangedSubview(pill)

        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        spacer.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        addArrangedSubview(spacer)

        if onTopUp != nil {
            let topUpButton = NSButton(title: "去充值 ↗", target: self, action: #selector(topUpClicked))
            topUpButton.bezelStyle = .rounded
            addArrangedSubview(topUpButton)
        }

        configureButton.bezelStyle = .rounded
        configureButton.target = self
        configureButton.action = #selector(configureClicked)
        addArrangedSubview(configureButton)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError() }

    func update(status: SettingsFormLayout.CredentialStatus) {
        pill.status = status
        configureButton.title = SettingsFormLayout.credentialButtonTitle(for: kind, status: status)
    }

    @objc private func configureClicked() {
        onConfigure()
    }

    @objc private func topUpClicked() {
        onTopUp?()
    }
}

#if PREVIEW
extension SettingsWindowController {
    /// 离屏预览用：使用临时配置和一次性 UserDefaults，不看真实配置/钥匙串。
    static func preview(
        configPath: String,
        guideFocus: OnboardingGuide.Source? = nil,
        credentialStatuses: [SettingsFormLayout.CredentialKind: SettingsFormLayout.CredentialStatus] = [:]
    ) -> SettingsWindowController {
        let suite = "wane.preview.onboarding.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        let store = OnboardingGuide.Store(defaults: defaults)
        store.isFinished = true
        let controller = SettingsWindowController(
            configPath: configPath,
            initialGuideSource: guideFocus,
            onSaved: {},
            onCheckUpdate: { done in done("") },
            credentialStatus: { kind, _ in credentialStatuses[kind] ?? .missing },
            onConfigureCredential: { _, _, done in done(false) },
            environmentStatus: { _ in .missing },
            onboardingStore: store)
        defaults.removePersistentDomain(forName: suite)
        return controller
    }
}
#endif
