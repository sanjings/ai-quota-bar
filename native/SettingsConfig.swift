// 读写与 quota.1m.sh 同目录的 config.json。
//
// Python 每次启动都 load_config()：这里只负责把文件写回去，
// 下一轮刷新自然读到新值。面板没展示的键原样保留。

import Foundation

enum ConfigStoreError: LocalizedError {
    case notObject
    case unreadable(String)

    var errorDescription: String? {
        switch self {
        case .notObject:
            return "config.json 的顶层不是对象。"
        case .unreadable(let detail):
            return detail
        }
    }
}

enum ConfigStore {
    static let defaultCacheFetchSeconds = 300
    static let minimumCacheFetchSeconds = 60

    /// 与 quota.1m.sh 里 `cd -P` 之后的目录一致，软链也落到同一份 config.json。
    static func configPath(besideScript scriptPath: String) -> String? {
        guard scriptPath.contains("/") else { return nil }
        let resolved = (scriptPath as NSString).resolvingSymlinksInPath
        let directory = (resolved as NSString).deletingLastPathComponent
        guard !directory.isEmpty else { return nil }
        return (directory as NSString).appendingPathComponent("config.json")
    }

    /// 文件不存在时返回空对象（与 Python 读失败后走默认配置一样）。
    /// 解析失败则抛出，调用方不得覆盖原文件。
    static func load(from path: String) throws -> NSMutableDictionary {
        guard FileManager.default.fileExists(atPath: path) else {
            return NSMutableDictionary()
        }
        let data: Data
        do {
            data = try Data(contentsOf: URL(fileURLWithPath: path))
        } catch {
            throw ConfigStoreError.unreadable(error.localizedDescription)
        }
        if data.isEmpty {
            return NSMutableDictionary()
        }
        let object: Any
        do {
            object = try JSONSerialization.jsonObject(with: data, options: [.mutableContainers])
        } catch {
            throw ConfigStoreError.unreadable("config.json 无法解析：\(error.localizedDescription)")
        }
        guard let root = object as? NSMutableDictionary else {
            throw ConfigStoreError.notObject
        }
        return root
    }

    static func save(_ root: NSMutableDictionary, to path: String) throws {
        let data = try JSONSerialization.data(
            withJSONObject: root,
            options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
        var text = String(data: data, encoding: .utf8) ?? ""
        if !text.hasSuffix("\n") {
            text += "\n"
        }
        try Data(text.utf8).write(to: URL(fileURLWithPath: path), options: .atomic)
    }

    /// 复用已有子字典，这样保存不会丢掉面板没编辑的键。
    static func child(_ key: String, in parent: NSMutableDictionary) -> NSMutableDictionary {
        if let existing = parent[key] as? NSMutableDictionary {
            return existing
        }
        if let existing = parent[key] as? NSDictionary {
            let copy = NSMutableDictionary(dictionary: existing)
            parent[key] = copy
            return copy
        }
        let created = NSMutableDictionary()
        parent[key] = created
        return created
    }

    static func parseNumber(_ text: String) -> NSNumber? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        if let integer = Int(trimmed) {
            return NSNumber(value: integer)
        }
        guard let value = Double(trimmed), value.isFinite else { return nil }
        return NSNumber(value: value)
    }

    static func formatNumber(_ number: NSNumber) -> String {
        if isBool(number) { return "" }
        let value = number.doubleValue
        guard value.isFinite else { return "" }
        if value.rounded() == value, abs(value) <= Double(Int.max) {
            return String(Int(value))
        }
        return String(value)
    }

    static func clampCacheFetch(_ number: NSNumber) -> (value: NSNumber, clamped: Bool) {
        if isBool(number) {
            return (NSNumber(value: defaultCacheFetchSeconds), false)
        }
        let value = number.doubleValue
        guard value.isFinite else {
            return (NSNumber(value: defaultCacheFetchSeconds), false)
        }
        if value < Double(minimumCacheFetchSeconds) {
            return (NSNumber(value: minimumCacheFetchSeconds), true)
        }
        return (number, false)
    }

    private static func isBool(_ number: NSNumber) -> Bool {
        CFGetTypeID(number) == CFBooleanGetTypeID()
    }

    struct Form {
        var cursorMenu: Bool
        var cursorDetail: Bool
        var codexMenu: Bool
        var codexDetail: Bool
        var deepseekMenu: Bool
        var deepseekDetail: Bool
        var claudeMenu: Bool
        var claudeDetail: Bool
        var agyMenu: Bool
        var agyDetail: Bool
        var commandcodeMenu: Bool
        var commandcodeDetail: Bool
        var keychainService: String
        var claudeKeychainService: String
        var commandcodeKeychainService: String
        var lowBalanceThreshold: NSNumber
        var showBars: Bool
        var barWidth: NSNumber
        var cacheFetch: NSNumber
        /// 读取 config.json 时原值小于下限并被钳制。打开设置窗据此提示，不静默。
        var cacheFetchClamped: Bool = false
        var cacheLocal: NSNumber
        var warn: NSNumber
        var danger: NSNumber
        /// 关闭时只提示并打开 Release 页。打开后菜单可以下载并安装。
        var autoUpdate: Bool
        /// 关掉后不发系统通知。阈值仍用 thresholds 和 lowBalanceThreshold。
        var notificationsEnabled: Bool
        /// 设置「数据源」列表的顺序。拖动只改窗口里的草稿，保存时才写入。
        var sourceOrder: [SettingsFormLayout.SourceID]

        static func read(from root: NSDictionary) -> Form {
            let cursor = root["cursor"] as? NSDictionary
            let codex = root["codex"] as? NSDictionary
            let deepseek = root["deepseek"] as? NSDictionary
            let claude = root["claude"] as? NSDictionary
            let agy = root["agy"] as? NSDictionary
            let commandcode = root["commandcode"] as? NSDictionary
            let display = root["display"] as? NSDictionary
            let cache = display?["cacheSeconds"] as? NSDictionary
            let thresholds = root["thresholds"] as? NSDictionary
            let update = root["update"] as? NSDictionary
            let notifications = root["notifications"] as? NSDictionary
            let cursorPlaces = readPlaces(cursor, defaultOn: true)
            let codexPlaces = readPlaces(codex, defaultOn: true)
            let deepseekPlaces = readPlaces(deepseek, defaultOn: true)
            let claudePlaces = readPlaces(claude, defaultOn: true)
            let agyPlaces = readPlaces(agy, defaultOn: false)
            let commandcodePlaces = readPlaces(commandcode, defaultOn: false)
            let rawFetch = readNumber(cache?["fetch"], default: ConfigStore.defaultCacheFetchSeconds)
            let clampedFetch = ConfigStore.clampCacheFetch(rawFetch)
            return Form(
                cursorMenu: cursorPlaces.0,
                cursorDetail: cursorPlaces.1,
                codexMenu: codexPlaces.0,
                codexDetail: codexPlaces.1,
                deepseekMenu: deepseekPlaces.0,
                deepseekDetail: deepseekPlaces.1,
                claudeMenu: claudePlaces.0,
                claudeDetail: claudePlaces.1,
                agyMenu: agyPlaces.0,
                agyDetail: agyPlaces.1,
                commandcodeMenu: commandcodePlaces.0,
                commandcodeDetail: commandcodePlaces.1,
                keychainService: (deepseek?["keychainService"] as? String) ?? "deepseek-api-key",
                claudeKeychainService: (claude?["keychainService"] as? String) ?? "claude-session-key",
                commandcodeKeychainService: (commandcode?["keychainService"] as? String) ?? "commandcode-api-key",
                lowBalanceThreshold: readNumber(deepseek?["lowBalanceThreshold"], default: 20),
                showBars: readBool(display?["showBars"], default: true),
                barWidth: readNumber(display?["barWidth"], default: 8),
                cacheFetch: clampedFetch.value,
                cacheFetchClamped: clampedFetch.clamped,
                cacheLocal: readNumber(cache?["local"], default: 20),
                warn: readNumber(thresholds?["warn"], default: 50),
                danger: readNumber(thresholds?["danger"], default: 80),
                autoUpdate: readBool(update?["auto"], default: false),
                notificationsEnabled: readBool(notifications?["enabled"], default: true),
                sourceOrder: SettingsFormLayout.normalizeSourceOrder(
                    (display?["sourceOrder"] as? [Any])?.compactMap { $0 as? String }))
        }

        func write(into root: NSMutableDictionary) {
            let cursor = ConfigStore.child("cursor", in: root)
            writePlaces(cursorMenu, cursorDetail, into: cursor)
            let codex = ConfigStore.child("codex", in: root)
            writePlaces(codexMenu, codexDetail, into: codex)
            let deepseek = ConfigStore.child("deepseek", in: root)
            writePlaces(deepseekMenu, deepseekDetail, into: deepseek)
            deepseek["keychainService"] = keychainService
            deepseek["lowBalanceThreshold"] = lowBalanceThreshold
            let claude = ConfigStore.child("claude", in: root)
            writePlaces(claudeMenu, claudeDetail, into: claude)
            claude["keychainService"] = claudeKeychainService
            let agy = ConfigStore.child("agy", in: root)
            writePlaces(agyMenu, agyDetail, into: agy)
            let commandcode = ConfigStore.child("commandcode", in: root)
            writePlaces(commandcodeMenu, commandcodeDetail, into: commandcode)
            commandcode["keychainService"] = commandcodeKeychainService
            let display = ConfigStore.child("display", in: root)
            display["showBars"] = showBars
            display["barWidth"] = barWidth
            let cache = ConfigStore.child("cacheSeconds", in: display)
            cache["fetch"] = ConfigStore.clampCacheFetch(cacheFetch).value
            cache["local"] = cacheLocal
            let thresholds = ConfigStore.child("thresholds", in: root)
            thresholds["warn"] = warn
            thresholds["danger"] = danger
            let update = ConfigStore.child("update", in: root)
            update["auto"] = autoUpdate
            let notifications = ConfigStore.child("notifications", in: root)
            notifications["enabled"] = notificationsEnabled
            display["sourceOrder"] = SettingsFormLayout.normalizeSourceOrder(
                sourceOrder.map(\.rawValue)).map(\.rawValue)
        }
    }

    /// 没有 menu、detail 时两处都跟着 enabled。enabled 也没有就用 defaultOn。
    private static func readPlaces(_ section: NSDictionary?, defaultOn: Bool) -> (Bool, Bool) {
        let fallback = readBool(section?["enabled"], default: defaultOn)
        let menu = section?["menu"] == nil ? fallback : readBool(section?["menu"], default: fallback)
        let detail = section?["detail"] == nil ? fallback : readBool(section?["detail"], default: fallback)
        return (menu, detail)
    }

    private static func writePlaces(_ menu: Bool, _ detail: Bool, into section: NSMutableDictionary) {
        section["menu"] = menu
        section["detail"] = detail
        section["enabled"] = menu || detail
    }

    private static func readBool(_ value: Any?, default defaultValue: Bool) -> Bool {
        guard let number = value as? NSNumber else { return defaultValue }
        return number.boolValue
    }

    private static func readNumber(_ value: Any?, default defaultValue: Int) -> NSNumber {
        guard let number = value as? NSNumber, !isBool(number) else {
            return NSNumber(value: defaultValue)
        }
        return number
    }
}
