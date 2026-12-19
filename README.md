# Wane

![Wane 菜单栏与下拉详情预览](docs/preview.png)

上图由应用现有 Swift UI 离屏渲染，数值为合成演示数据（ChatGPT 42%、Claude 28%、Cursor 61%、DeepSeek ¥88.60），不读取真实额度或账户。

Watch your AI quotas wax and wane — right from the macOS menu bar.

在 macOS 菜单栏查看 ChatGPT、Claude、Cursor、DeepSeek、Command Code 等 AI 额度与余额。

macOS 菜单栏常驻小组件，同时显示 **ChatGPT（Codex）订阅额度**、**Claude 订阅额度**、**Antigravity 额度**、**Cursor 订阅额度双池**、**Grok Bot 独立周额度**、**DeepSeek 账户余额** 与可选的 **Command Code 额度**。Grok Bot 和 Cursor 月度双池是两笔额度，共用同一条 Cursor token。账号有这笔周额度时，菜单栏对应列的标签是 **Cursor / Grok Bot**（斜线两侧是普通空格），数值是三格已用百分比；没有时标签仍是 **Cursor**，只有两格百分比。Claude 这一列是 claude.ai 的 5 小时与周额度，已用百分比，和 ChatGPT 同一套读法。

```
ChatGPT    Claude       Cursor / Grok Bot    DeepSeek    ← 菜单栏常驻，标签+数值两行显示
4% / 4%    12% / 35%    92% / 42% / 8%       ¥2.79
```

百分比斜线两侧是发丝空格（U+200A）。没有独立 Grok Bot 周额度时，中间列的标签是 `Cursor`，百分比只有 Models 和 Others 两格。

菜单栏百分比（或余额）的含义：

| 标签 | 数字 |
|---|---|
| ChatGPT | 5 小时额度已用 / 周额度已用 |
| Claude | 5 小时额度已用 / 周额度已用。只有一格有数据时，菜单栏只显示那一格 |
| Antigravity | Gemini 5 小时 / Gemini 7 天。某一档没有时不显示那一格。Argon 和 Claude 的额度只在详情里 |
| Cursor / Grok Bot | Cursor Models / Others Models / Grok Bot。没有独立的 Grok Bot 额度时，标题退回「Cursor」，数字只有前两个 |
| DeepSeek | 账户余额（不是百分比） |
| CommandCode | 菜单栏标题为 `CommandCode`（详情和设置仍显示 `Command Code`）。默认关闭；开启后显示 5 小时额度已用 / 周额度已用（与 Claude 同格式），5 小时或周窗口无活跃窗口但接口返回有效 `used=0` 时仍保留对应格（如 `0%/28%` 或 `0%/0%`）；没有可展示窗口时显示 `--`。月度额度/余额只在详情里 |

Cursor 这一列的颜色看当前显示出来的百分比里较高的那一格；有第三格时，Grok Bot 的已用百分比也参与比较。

下拉菜单里，有计费周期数据时，Grok Bot 排在 Cursor 月度「重置倒计时」之后；周期字段缺失时，紧接在 Others Models 后面。先是一行 `Grok Bot` 和百分比（进度条跟双池用同一个开关）。接口给了重置时间时，下一行是 `重置时间  mm/dd HH:MM · 倒计时`。

账号没有这笔独立额度，或这一次没有拿到已用百分比时，这两行不出现，菜单栏标签保持「Cursor」，只显示两格百分比。菜单上写「Grok Bot」，不写协议名 Sand。下拉菜单里 ChatGPT 区块的标题是「ChatGPT」。

点击菜单栏项可展开详情：额度进度条、重置倒计时、Claude 的模型周额度（接口有才出现）、Grok Bot 的一周额度、Antigravity 各额度桶、DeepSeek 充值/赠送拆分、Command Code 的 5 小时 / 周额度与月度额度或月度余额（月度 Form A 在订阅 active 且周期结束时间为有效未来时间时显示月结时间与倒计时）。菜单底部的「用量面板」列出 ChatGPT、Claude、Cursor、DeepSeek 的官方页面。有本地历史且样本足够时，详情还会在每个有数据的计费窗口下显示与重置时间左缘对齐的结论行和迷你曲线：只显示结论，不再带「趋势」标签；预计耗尽显示「预计剩余 …」，本窗口够用显示「本窗口够用」，已用尽按百分比或余额显示「额度已用尽」或「余额已用尽」；样本不足、计费窗口已重置、余额未下降或没有估算结论时不显示这一行。数据源互相独立，只配自己要用的即可。没配 Cursor token、没配 Claude sessionKey、本机没有 Codex 会话，或本机没有已登录的官方 Antigravity 时，对应那一列会显示「不可用」或读取失败，其余照常，这不是安装失败。

---

## 从 Release 安装

仓库已由 `ai-quota-bar` 更名为 `wane`（旧链接自动跳转）。v0.3.0 及更早版本内置的「允许立即安装」下载路径写死旧仓库名而失效，请到 Release 页面手动下载新包。

### 一行安装

在终端执行：

```bash
curl -fsSL https://raw.githubusercontent.com/sanjings/wane/main/scripts/install.sh | bash
```

脚本会查询[最新正式 Release](https://github.com/sanjings/wane/releases/latest)（不含预发布和草稿），下载 `Wane-<版本>-macos.zip` 与同名 `.sha256`，校验通过后解压到 `~/Applications/Wane/`，去掉隔离属性并打开 `Wane.app`。重复安装或升级会替换 `~/Applications/Wane/` 里的程序文件，但保留同目录的 `config.json` 与 `cache/`。校验不匹配、下载失败或 zip 结构异常时会给出错误提示并以非 0 退出，不改动现有安装。

可以用参数或环境变量指定安装目录和版本，或使用本地 zip 离线安装：

| 参数 | 环境变量 | 说明 |
|---|---|---|
| `--install-dir DIR` | `WANE_INSTALL_DIR` | 安装目录，默认 `~/Applications/Wane` |
| `--version VERSION` | `WANE_VERSION` | 指定正式版本，如 `0.4.1` 或 `v0.4.1`；默认最新正式 Release |
| `--zip FILE` | `WANE_ZIP` | 使用本地 zip 替代在线下载，默认找同名 `.sha256` |
| `--sha256 FILE` | `WANE_SHA256` | 指定本地校验文件，配合 `--zip` 使用 |
| `--no-open` | `WANE_NO_OPEN=1` | 安装后不自动打开 `Wane.app` |

通过管道执行时参数用 `bash -s --` 传入；已经克隆仓库也可以直接运行 `bash scripts/install.sh`。例如：

```bash
curl -fsSL https://raw.githubusercontent.com/sanjings/wane/main/scripts/install.sh | bash -s -- --install-dir "$HOME/Applications/Wane"
curl -fsSL https://raw.githubusercontent.com/sanjings/wane/main/scripts/install.sh | bash -s -- --zip ./Wane-0.4.1-macos.zip
```

### 手动安装（备选）

可下载的预编译包见 [最新 Release](https://github.com/sanjings/wane/releases/latest)。`v0.2.1` 是第一个带设置面板、完整自动更新、额度通知和 Claude 的预编译包。[v0.1.0](https://github.com/sanjings/wane/releases/tag/v0.1.0) 只有源码包，[v0.2.0-rc.1](https://github.com/sanjings/wane/releases/tag/v0.2.0-rc.1) 是预发布，都不是当前下载入口。正式版 `v0.2.0` 已经发布。

zip 里是 ad-hoc 签名的 `Wane.app`，以及同层的 `quota.1m.sh`、`lib/report.py`、`lib/notify.py`、`lib/release_check.py`、`config.json`，还有 `INSTALL.txt`。菜单栏程序负责显示和系统通知，取数仍由这些脚本完成。`lib/notify.py` 决定这一轮要不要发额度预警。`lib/release_check.py` 用来询问有没有新版本；设置里打开「允许立即安装」后，也用它下载并校验安装包。按下面的顺序安装即可；zip 里的 `INSTALL.txt` 是同一套说明的短版。

1. **下载 zip**。在上面的 Release 页面下载 `Wane-<版本>-macos.zip`。同页的 `.sha256` 是 `shasum -a 256` 的结果，用来核对文件，可以不做。
2. **解压，整份目录留在一起**。解压后得到一个文件夹，例如 `Wane-0.4.1-macos/`。这个文件夹可以整体放到任意位置，包括「应用程序」下面的子文件夹。**不要只把 `Wane.app` 拖进「应用程序」**。`.app` 必须和同层的 `quota.1m.sh`、`lib/report.py`、`lib/notify.py`、`lib/release_check.py`、`config.json` 留在同一目录；只拷走 `.app` 时，菜单没有数据。删掉 `lib/notify.py` 时额度仍在，只是不再发越线通知。删掉 `lib/release_check.py` 时额度仍在，只是不再提示新版本。
3. **先看 `INSTALL.txt`**。解压目录里的这份短说明覆盖同一套打开方式：Gatekeeper、配置文件、开机自启加哪一份。
4. **去掉隔离属性**。这个包是 `codesign --sign -` 的 ad-hoc 签名，没有 Apple Developer ID，也没有公证。从浏览器下载后 Gatekeeper 会拦截，常见提示是「无法验证开发者」或「已损坏」。在解压目录打开「终端」，执行：

   ```bash
   xattr -dr com.apple.quarantine .
   ```

5. **打开 `.app`**。再双击 `Wane.app`。系统设置 → 隐私与安全性里的「仍要打开」，以及右键 → 打开，有时也能过；仍提示已损坏时，回到第 4 步。
6. **开机自启（可选）**。把**这个解压目录里的** `Wane.app` 加进登录项，不要加另一份拷贝。macOS 13 及以后：系统设置 → 通用 → 登录项（较新版本里叫「登录项与扩展」）。macOS 12：系统偏好设置 → 用户与群组 → 登录项。

配置改同目录的 `config.json`，改完无需重启，下一轮刷新生效。缓存写在同目录的 `cache/`，第一次取数后出现。Cursor / DeepSeek / Claude / Command Code 的凭证写在本机钥匙串，步骤与源码安装相同，见下文「配置」。没配 Cursor token、没配 Claude sessionKey，或本机没有 Codex 会话时，对应那一列会显示「不可用」或读取失败，其余照常，这不是安装失败。Command Code 默认关闭，配置 API Key 并验证通过后详情自动显示，菜单栏仍保持默认关闭。

要求：macOS 12 或更新，以及本机有 `/usr/bin/python3`（安装 Xcode 命令行工具后就有）。`release.yml` 在 `macos-latest` 上打出来的是 **arm64** 可执行文件。Intel Mac 跑不了这个包，请按下面的「快速开始」在本机编译。

启动之后，菜单栏程序会在后台询问 GitHub 有没有比当前构建更新的正式 Release（预发布和草稿不算）。启动时问一次，之后每 6 小时再问一次。有的话，下拉菜单顶部多一行「发现新版本 … · 打开 Release」，点一下用浏览器打开该 Release 页面。这是默认行为：不下载，也不替换正在运行的 `.app`。离线、被限流或返回异常时不显示这一行，额度刷新照常进行。

设置里勾选「允许立即安装新版本」并保存后，这一行改为「发现新版本 … · 立即更新」。点下去会下载该 Release 的 zip，用同页的 `.sha256` 校验。校验通过后还要再确认一次，才会退出、替换**这一份解压目录**里的程序文件并重新打开。`config.json` 和 `cache/` 会保留。网络失败、校验和不匹配或解压失败时会提示原因，不会覆盖现有安装，额度刷新也不停。源码目录里的 `.app`（和 `quota.1m.sh` 不在同一层）不会自动替换。

不想用自动安装时，仍可以自己下载 zip，先退出旧进程，再打开新目录里的 `.app`：

```bash
pkill -f "Wane.app/Contents/MacOS/wane"
```

## 快速开始

从源码编译时，下面的命令都在仓库根目录执行。[v0.1.0](https://github.com/sanjings/wane/releases/tag/v0.1.0) 的 Release 说明是摘要，没有包含生成 `AppIcon.icns`。按本文件的步骤安装。

`native/AppIcon.icns` 在 `.gitignore` 里，克隆下来没有这个文件。`native/build.sh` 只把它拷进 `.app`，文件不存在时会停在「图标」那一步（`cp: native/AppIcon.icns: No such file or directory`）。第一次构建先生成图标；`native/AppIcon.icns` 已经在时，可以跳过 `swiftc` 和 `iconutil` 两行。

```bash
git clone https://github.com/sanjings/wane.git
cd wane
swiftc native/make_icon.swift -o /tmp/make_icon && /tmp/make_icon
iconutil -c icns native/AppIcon.iconset -o native/AppIcon.icns
bash native/build.sh
open native/"Wane.app"
```

`/tmp/make_icon` 按源文件位置把 `AppIcon.iconset` 写到 `native/`。跑完应能看到 `native/AppIcon.iconset`；没有的话，确认当前目录是仓库根。`iconutil` 再打成 `native/AppIcon.icns`。`bash native/build.sh` 用脚本自身所在目录编译，产物是 `native/Wane.app`（ad-hoc 签名）。

程序从可执行文件向上逐级查找 `quota.1m.sh`。源码树里 `.app` 在 `native/`，脚本在仓库根；Release zip 里脚本与 `.app` 同级。两条都能找到。把 `.app` 单独放到一个没有 `quota.1m.sh` 的目录（例如只把 `.app` 拷进「应用程序」，而不是整份解压目录）时，菜单没有数据。从 Release 安装时，整份目录的放法见上文第 2 步。

然后在菜单栏点开这一项配置。菜单里的入口会先向对应接口校验，通过才写入 Keychain；Command Code 在设置 →「凭据与充值」或配置引导里配置 API Key，同样先校验、通过才写入 Keychain。命令行里 Cursor 同样先校验；下面这三条 DeepSeek、Claude 和 Command Code 的 `security` 命令不校验，粘错了要等下一轮刷新才看得到失败。服务名、校验规则和两种入口的差别见下文「配置」。

```bash
bash scripts/cursor-token.sh                                         # Cursor，可选
security add-generic-password -U -s deepseek-api-key -a "$USER" -w   # DeepSeek，可选
security add-generic-password -U -s claude-session-key -a "$USER" -w # Claude，可选
security add-generic-password -U -s commandcode-api-key -a "$USER" -w # Command Code，可选
```

> 要求：macOS 12+（`native/Info.plist` 的 `LSMinimumSystemVersion`）。Xcode 命令行工具提供 `swiftc`、`iconutil` 和 `/usr/bin/python3`。取数脚本 `quota.1m.sh` 按这个顺序找解释器：`/usr/bin/python3`、`/opt/homebrew/bin/python3`、`/usr/local/bin/python3`。`scripts/cursor-token.sh` 固定使用 `/usr/bin/python3`。
> 可执行文件是 `Wane.app/Contents/MacOS/wane`。它向上查找 `quota.1m.sh`，源码构建时该文件在仓库根，所以开发副本放在 `native/`。
> 若 `.app` 必须放在找不到脚本的位置：先退出已在运行的实例，再让新进程带上仓库根目录。已经在跑的实例不会改环境。登录项由系统拉起，读不到这个变量；开机自启请用解压目录或 `native/` 里、旁边能找到 `quota.1m.sh` 的那一份。在仓库根目录执行（`$(pwd)` 就是仓库根，目录里要有 `quota.1m.sh`）：
>
> ```bash
> pkill -f "Wane.app/Contents/MacOS/wane" || true
> open --env "WANE_HOME=$(pwd)" -n "/你放置的路径/Wane.app"
> ```
>
> 只有向上找 `quota.1m.sh` 失败时才会读 `WANE_HOME`。
> ChatGPT 额度不用配凭证，读的是本机 Codex CLI 会话；Cursor / DeepSeek / Claude / Command Code 的凭证说明见下文。Grok Bot 不另配凭证，和 Cursor 共用 `cursor-access-token`。Claude 用的是 claude.ai 的 `sessionKey`，不是 Claude Code 的 OAuth，也不是 API Key。Command Code 只读 Keychain 中配置的 API Key，不读取命令行登录文件（如 `~/.commandcode/auth.json`）。
> 凭证只进本机 Keychain，边界见 [SECURITY.md](SECURITY.md)。

**开机自启**：把 `native/Wane.app` 这个路径加进登录项。从 Release 安装的，改为解压目录里的那一份（见上文第 6 步），不要加另一份拷贝。macOS 13 及以后：系统设置 → 通用 → 登录项（较新版本里叫「登录项与扩展」）。macOS 12：系统偏好设置 → 用户与群组 → 登录项。

**退出**：菜单栏点开 → 按 Esc 收起菜单，或

```bash
pkill -f "Wane.app/Contents/MacOS/wane"
```

---

## 数据来源

| 项目 | 获取方式 | 凭证 | 说明 |
|---|---|---|---|
| ChatGPT 额度 | **本地解析** `~/.codex/sessions` 会话记录 | 无需（订阅登录态由 Codex CLI 维护） | 无网络请求；数据随 Codex 任务结束更新 |
| Cursor 双池额度 | `api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage` | macOS Keychain，service = `cursor-access-token`（**需手动配置一次**） | 月度 Models / Others。未公开接口，已做容错 |
| Grok Bot 一周额度 | `api2.cursor.sh/aiserver.v1.DashboardService/GetSandUsageStatus` | 与 Cursor 同一条 Keychain token，不另配 | 旧套餐上的独立一周额度。有已用百分比时，菜单栏在 Models / Others 后再加一格。下拉里放在「重置倒计时」之后，自带「重置时间 · 倒计时」。没有额度或请求失败时省略，不影响 Cursor 双池 |
| DeepSeek 余额 | `api.deepseek.com/user/balance`（官方公开接口） | macOS Keychain 中的 API Key | |
| Claude 订阅用量 | `claude.ai/api/organizations`，再 `claude.ai/api/organizations/{uuid}/usage` | macOS Keychain 中的 `sessionKey`（默认 service `claude-session-key`） | 用量页用的未公开接口。已用百分比，不是 API 余额。见下文「配置 Claude 密钥」 |
| Antigravity 额度 | 本机官方 `agy --print /usage --output-format json` | 无需另配。登录态留在官方 Antigravity | 每 5 分钟一次。不读 OAuth，不自己请求 Google。见下文「Antigravity 额度」 |
| Command Code 额度 | `https://api.commandcode.ai` 的 `GET /v1/billing/credits` 与 `GET /v1/billing/subscriptions`（`Authorization: Bearer <key>`，固定 `User-Agent: Wane/0.4.1`） | macOS Keychain 中的 API Key（默认 service `commandcode-api-key`），需在设置或引导里配置一次；不读取 CLI 登录文件 | 5 小时 / 周滚动窗口 + 月度额度或余额；月度 Form A 在订阅 active 且 `currentPeriodEnd` 为有效未来时间时显示月结时间与倒计时，Form B 只显示一行余额且不显示日期；只读这两个 GET，不调用 `/v1/usage/summary`，无需 `orgId`/`whoami`。核心路径、字段、认证头与错误体已用授权 Key 只读核对通过，需自定义 User-Agent（urllib 默认 UA 会被 Cloudflare 403）；取消状态不影响月结时间显示。套餐月度上限表来自官方 CLI v1.96.2，需随官方套餐调整维护（见下文「Command Code 额度与配置」） |

**关于 Cursor 凭证的边界（重要）**：额度用的 token **不从 Cursor 内部存储读取，也不解密**。
你自己从客户端取出，存进自己的 Keychain 条目，程序只读这一条。
Keychain 里的 `Cursor Safe Storage` 不碰。

菜单标题上的套餐名是唯一例外：只读 `state.vscdb` 里的 `stripeMembershipType`
（`pro`、`ultra` 这种代码，不是 token）。读不到具体套餐时，下拉里的套餐名显示「Cursor」。
菜单栏那一列的标签不看套餐代码：有独立 Grok Bot 周额度时是「Cursor / Grok Bot」，否则是「Cursor」。

这样做的取舍很明确：**放弃"零配置自动读取"，换取代码里没有任何绕过第三方应用
凭据保护的部分**——可审计、可长期维护，也不会因为 Cursor 改加密方案就整体失效。
代价是 token 约 2 个月到期，需要重新配置一次（见下节）。

**Cursor 请求不会触发 token 刷新**：程序只用不换，避免 refresh token 轮转把
Cursor 登录态踢掉。若在 Cursor 里退出登录/重新登录，旧 token 会失效，需重新配置。

**ChatGPT 数据的边界**：额度数据（`rate_limits`）只在 Codex 任务结束时写入本地
会话文件，不是实时接口——不用 Codex 时数据停留在最后一次任务；窗口重置时刻
过后由本地推断归零显示。需 ChatGPT 订阅登录 + 官方直连（经代理/路由时该字段为空）。

**Command Code 数据的边界**：只用授权 API Key 以只读 GET 访问 `api.commandcode.ai`，
不读取命令行 CLI 登录文件或缓存，不调用未批准的 `/v1/usage/summary`。
Key 只写入本机 Keychain，不落库、不写日志、不进缓存/仓库/预览图/截图，界面也不回显。
真实接口已由项目方用 owner 授权的 Key 完成只读核对：`/v1` 可用（`/alpha` 也返回 200，实现继续用 `/v1`），
`credits` 与 `subscriptions` 两个 GET 均返回 200；无需 `orgId`，因此未调用 `whoami`。
菜单栏列标题使用 `CommandCode`，详情与设置仍使用 `Command Code`，详情窗口标签为「5小时额度」「周额度」；
5 小时或周窗口无活跃计时（接口返回有效 `used=0` 且 `resetAt=0`/缺失）时仍显示 `0.0%`，但不显示重置时间，过期且 `used>0` 仍隐藏旧值；
月度 Form A 的订阅周期结束时间仅在 active 且为有效未来时间时展示为月结时间（取 `subscriptions.currentPeriodEnd`，表示当前订阅周期/月结结束时刻，不声称下一次一定重置）；
真实响应包含 `cancelAtPeriodEnd`/`cancelAt`/`canceledAt`，取消状态不影响月结时间显示，仍按 active + 有效未来 `currentPeriodEnd` 门控；
真实 Keychain、真机 UI 与系统通知流程仍待真机验证。

各数据源**互相独立**：Command Code 也独立取数、缓存与失败降级，其中一个失效时，其余照常显示，失效的那项会给出文字提示而非中断整个组件。
Grok Bot 算在 Cursor 这一次取数里：周额度请求失败，或账号没有这笔额度时，只是不显示 Grok Bot，Cursor 双池仍用这次结果。

### 本地用量趋势

每次成功取数（不是缓存命中或降级缓存）后，按当前开启的数据源分别把已用百分比或余额追加到 `cache/history/<数据源>.json`。每个计费窗口单独一条系列，重置时间变化时旧窗口的点会被丢弃。每个系列最多保留最近 240 点，每个数据源最多 32 个系列，超过 7 天的点会清理；写入和读取时都会执行这套清理。历史只依赖本机已经取到的数据，不新增任何网络请求，也不改变 401/403 熔断、429 退避和 60 秒抓取缓存下限。关闭或隐藏的数据源不记录；历史文件读写失败不影响取数、菜单和通知。

详情里的预计耗尽按最近 1 小时的样本速度计算（近 1 小时不够时退回本窗口样本），至少需要 2 个样本且跨度达到 5 分钟；刚好在重置时刻达到 100% 也算「本窗口够用」。余额则按余额下降速度估算。趋势行只显示结论，用单个前导 tab 与重置时间左缘对齐，结论按阈值等级的主色加粗，右侧迷你曲线与进度轨同起点、同宽度；长结论在曲线左缘前留出空隙并截断，关闭进度条或调整进度条宽度时也不撑宽菜单，新增趋势行和「去设置…」等设置入口不会撑宽菜单。样本不足、计费窗口已重置、余额未下降，以及没有重置时间的零增长不显示趋势行；百分比耗尽只显示「预计剩余 …」或「本窗口够用」，达到 100% 显示「额度已用尽」，余额为 0 显示「余额已用尽」。Command Code 窗口带 `exceeded=true` 且百分比未到 100% 时跳过该窗口的趋势预测（不显示「预计剩余 …」或「本窗口够用」），达到 100% 仍显示「额度已用尽」；颜色与通知不变。

---

## 配置

从菜单栏下拉打开「设置 Settings」，或直接编辑同目录的 `config.json`（改完无需重启，下一次刷新自动生效）。这个文件只在本机，不进仓库；仓库里的 `config.example.json` 是同一份默认值，打安装包时会放成 `config.json`。

首次打开设置，或所有数据源都未配置时，设置窗顶部会显示分步配置引导：逐个数据源说明「为什么需要」「怎么获得」「填入后立即验证」，每一步都可以跳过。全部跳过或完成配置后引导不再自动出现，之后可用窗口顶部的「重新打开配置引导」再看。引导状态只记在本机偏好设置里，不写入 `config.json`，也不改变钥匙串读写与取数逻辑。下拉详情里未配置或配置无效的数据源会多一行「去设置…」，点开即进入设置里的配置引导。

| 键 | 默认 | 说明 |
|---|---|---|
| `cursor.menu` / `cursor.detail` | `true` | 菜单栏、详情是否显示 Cursor（含同一条 token 上的 Grok Bot）。`codex`、`deepseek`、`claude` 同样有这两项，默认都开 |
| `cursor.enabled` | `true` | 旧配置。没有 `menu` 和 `detail` 时，两处都跟着它。两处都关时写成 false，并且不再取数、不再为这个源发通知 |
| `codex.enabled` | `true` | 同上，管 ChatGPT |
| `deepseek.enabled` | `true` | 同上，管 DeepSeek 余额 |
| `deepseek.keychainService` | `deepseek-api-key` | Keychain 条目的服务名 |
| `deepseek.lowBalanceThreshold` | `20.0` | 余额低于此值时预警（标红并给出充值链接） |
| `claude.enabled` | `true` | 同上，管 Claude |
| `claude.keychainService` | `claude-session-key` | Keychain 条目的服务名 |
| `agy.menu` / `agy.detail` | `false` | 菜单栏只显示 Gemini 5 小时和 Gemini 7 天。详情列出全部额度桶。默认都关 |
| `agy.enabled` | `false` | 同上。没有 `menu` 和 `detail` 时两处都跟着它 |
| `commandcode.menu` / `commandcode.detail` | `false` | 菜单栏、详情是否显示 Command Code。默认都关；首次配置验证通过后详情自动打开，菜单栏保持默认关闭，可在设置里手动改回 |
| `commandcode.enabled` | `false` | 同上。没有 `menu` 和 `detail` 时两处都跟着它；关闭或没有 Key 时不发任何网络请求 |
| `commandcode.keychainService` | `commandcode-api-key` | Keychain 条目的服务名 |
| `display.cacheSeconds.fetch` | `300` | 网络类数据源的缓存秒数（最低 60 秒，低于 60 秒会被自动钳制） |
| `display.cacheSeconds.local` | `20` | 本地类数据源（ChatGPT）的缓存秒数 |
| `display.showBars` | `true` | 下拉菜单中是否显示进度条 |
| `display.barWidth` | `8` | 进度条格数 |
| `display.sourceOrder` | `["codex", "claude", "agy", "cursor", "deepseek", "commandcode"]` | 数据源顺序：ChatGPT、Claude、Antigravity、Cursor、DeepSeek、Command Code。设置里拖动手柄调整，点「应用」或「保存并关闭」后写入。菜单栏多列、下拉详情和「用量面板」子菜单都按这个顺序；用量面板没有 Antigravity。Grok Bot 仍在 Cursor 块内。缺省或非法项按这个默认顺序补全；旧配置没有 `commandcode` 时自动补在末尾 |
| `thresholds.warn` | `50.0` | 用量达到该百分比转为琥珀色，并作为额度通知的预警线 |
| `thresholds.danger` | `80.0` | 用量达到该百分比转为红色，并作为额度通知的危险线 |
| `notifications.enabled` | `true` | 为 true 时，ChatGPT 与 Claude 的 5 小时和周额度、Claude 下拉里的模型周额度和额外用量、Cursor 的合计、两个模型池和 Grok Bot、Antigravity 各额度桶的已用百分比、DeepSeek 余额、Command Code 的 5 小时和周额度达到上面的阈值（或 Command Code 官方标记为超限）时，各发一条本机系统通知。Command Code 月度额度/余额不发通知，也不做趋势预测；月度 Form A 的月结时间仅作展示。同一阈值在同一重置周期只发一次；掉下去又在 30 分钟内回来不重复发。把阈值调低后，下一轮刷新按新阈值再判断。`false` 则不发。通知失败不影响菜单栏取数。Claude 不另设开关或阈值 |
| `update.auto` | `false` | 为 true 时，菜单里的新版本可以下载、校验，确认后替换当前 Release 目录。默认关闭，只打开 Release 页面 |

**刷新节奏**：App 每 60 秒调用一次取数脚本；网络类（Cursor 双池与 Grok Bot、DeepSeek、Claude、Antigravity、Command Code）由 300 秒
缓存挡住不重复发请求。Command Code 关闭或没有 Key 时零网络请求。Grok Bot 跟 Cursor 双池放在同一次结果里，共用这一档缓存。Antigravity 到点才运行一次官方 `agy --print /usage`，超时 30 秒。本地类（ChatGPT）每次重读（成本≈0）。新增数据源只需在
`lib/report.py` 中决定归 fetch 还是 local 档。

**手动刷新**：点「手动刷新」时无视普通缓存 TTL，立即重取已启用的数据源（本地 ChatGPT 每次重扫，网络类也真正请求，不再返回旧缓存）。为避免误触引发风控，网络类数据源有 10 秒防连点：10 秒内再次手动刷新只显示已有结果、不重复发请求。

**防风控机制**：为避免在凭据失效、风控拦截或限流期间高频重打未公开接口，程序内置四项保护：

- **401 / 403 同凭据熔断**：Claude、Cursor、DeepSeek、Command Code 返回 HTTP 401 或 403（含 Cloudflare / 风控 403）时，会在 `cache/state.json` 记录熔断状态与当前凭据的 SHA-256 指纹（不保存凭据原文）。熔断期间后台定时刷新会跳过该数据源的远程请求并维持原有错误提示；更换凭据，或点击「手动刷新」/ 通过配置弹窗重新验证后解除并重新请求。
- **429 指数退避**：网络数据源返回 HTTP 429 时进入冷却期，按 15 分钟 → 30 分钟 → 60 分钟（封顶）指数退避；若响应带有合法 `Retry-After`（秒数或 HTTP 日期），取较大值并同样以 60 分钟封顶。冷却期内跳过远程请求并继续用缓存降级展示，成功取数后重置退避计数；「手动刷新」可绕过退避尝试一次。
- **手动刷新 10 秒防连点**：网络类数据源在 10 秒内连续手动刷新时只返回已有结果，不重复发请求；本地 ChatGPT 不受此限，每次手动刷新都重新扫描本地会话文件。
- **抓取缓存最低 60 秒**：`display.cacheSeconds.fetch` 默认 300 秒，无论在 `config.json` 还是设置面板中都强制不低于 60 秒，设置面板低于 60 秒时会显式提示并钳制为 60 秒。

### Command Code 额度与配置

Command Code 默认关闭，用来查看 **5 小时 / 周滚动额度** 以及 **月度额度或月度余额**。
菜单栏标题显示 `CommandCode`（去掉中间空格，仅菜单栏列标题如此；详情面板和设置窗仍显示 `Command Code`）。
菜单栏开启后只显示 5 小时与周的已用百分比（与 Claude 同格式），不显示月度；
详情按 `Command Code`、`5小时额度`、`周额度`、`月度额度` / `月度余额` 的顺序排列。
首次配置验证通过后详情自动显示，菜单栏仍保持默认关闭；可在「设置 Settings」→「数据源」 | 「凭据与充值」里单独调整。

**API Key 获取路径**：登录 `commandcode.ai` → `Studio` → `API Keys` 创建 API Key。
设置窗口的 Command Code 凭据项和首次配置引导都提供这条路径提示。把 Key 粘贴进弹窗后会**立即校验**，
只有校验通过才写入本机 Keychain（默认 service `commandcode-api-key`）；
校验失败或接口返回 401/403 时给出明确提示，**不会覆盖原有可用 Key**。
Key 只用于请求时的 `Authorization: Bearer <key>`，不会显示、打印、写日志、进缓存、进仓库、进预览图或截图，
也不会自动读取命令行 CLI 的登录文件（如 `~/.commandcode/auth.json`）。

**只读边界与接口状态**：只允许两个只读 GET：

- `GET https://api.commandcode.ai/v1/billing/credits`
- `GET https://api.commandcode.ai/v1/billing/subscriptions`

仅在启用且配置了 Key 时调用；关闭或没有 Key 时零网络请求。
`/v1/usage/summary` 未获批准，不调用；`/v1/whoami` 当前未调用，真实接口核对确认无需 `orgId`。
请求头固定带 `Authorization: Bearer <key>`、`Accept: application/json` 和 `User-Agent: Wane/0.4.1`：
urllib 默认 `Python-urllib/...` User-Agent 会被 Cloudflare 返回 HTTP 403，固定自定义 User-Agent 后同一 Key、同一 URL 返回 200。
真实接口核对结果（owner 授权 Key、只读执行，无真实 Key/账号 ID/隐私字段写入仓库）：

- `/v1` 可用，`/alpha` 也返回 200，实现继续使用 `/v1`；无需 `orgId`，没有调用 `whoami`。
- `credits` 顶层结构为 `credits{monthlyCredits, purchasedCredits, freeCredits, ...}` 与
  `windowLimits{fiveHour{used, cap, exceeded, resetAt(ms)}, weekly{...}}`；
  解析兼容这种真实结构以及旧 fixture 的扁平字段和 `{"data": ...}` 包装。
- `subscriptions` 为 `{"success": true, "data": {...}}`；`data` 含 `status`、`planId`、
  `currentPeriodStart`/`currentPeriodEnd`（ISO-8601 字符串，如 `YYYY-MM-DDTHH:MM:SS.000Z`，保留毫秒时间戳兼容）
  以及 `cancelAtPeriodEnd`/`cancelAt`/`canceledAt`。
- 真实套餐 `individual-go-v1` 在套餐表内（月度上限 10 credits）；`monthlyCredits≈8.3308` 时 Form A 约为 `16.7%`。
- 接口字段、认证头和错误体已核对通过；取消状态不影响月结时间显示，真实 Keychain / 真机 UI / 通知仍待真机验证。

**窗口与月度规则**：

- `windowLimits.fiveHour` / `weekly` 读取 `{used, cap, exceeded, resetAt}`，`resetAt` 为毫秒时间戳。
  `cap <= 0`、缺失或无效视为不可展示；百分比保留 1 位小数并封顶 `100.0%`，
  超过 100% 或 `used >= cap` 或 `exceeded=true` 用危险色；通知沿用现有预警 / 危险阈值，同一重置周期不重复。
  `exceeded=true` 且百分比未到 100% 时跳过该窗口的趋势预测（不显示「预计剩余 …」/「本窗口够用」），达到 100% 仍按既有规则显示「额度已用尽」。
  5 小时或周窗口无活跃窗口时（如 `resetAt=0`/缺失且有效的 `used=0, cap>0`）仍显示对应窗口的 0.0% 和 0% 进度条，
  只是不显示「重置时间」行；菜单栏随之保留对应格，例如仅 5 小时空闲为 `0%/28%`，两格都空闲为 `0%/0%`。
  `resetAt` 已过期且 `used>0` 仍按过期旧值隐藏，不展示旧消耗（5 小时与周相同）。
  有有效未来 `resetAt` 的 5 小时 / 周额度有进度条、重置时间与倒计时；本地历史样本足够时显示趋势结论，重置时隐藏。
- 月度：只有当 `subscriptions` 为 `active` 订阅（大小写不敏感）且 `planId` 在套餐表内，且 `monthlyCredits` / `purchasedCredits` / `freeCredits` 齐全时，
  才按 Form A 计算百分比：
  `totalRemaining = max(monthly,0) + max(purchased,0) + max(free,0)`，
  `totalPool = max(planMonthly, monthly) + max(0,purchased) + max(0,free)`，
  `pct = min((totalPool - totalRemaining) / totalPool * 100, 100)`。
  Form A 显示百分比、进度条与阈值着色，不显示趋势、预计耗尽或通知；
  当订阅为 active 且 `currentPeriodEnd` 是有效的未来时间（`> now`）时，在月度额度行下显示与 5 小时 / 周同格式的
  `月结时间 MM/dd HH:MM · 倒计时`。月度日期取 `subscriptions.currentPeriodEnd`，表示当前订阅周期/月结结束时刻，
  不称为「重置时间」，因为真实响应无法可靠区分续期还是取消/到期，因此也不声称下一次一定重置；
  5 小时 / 周仍使用「重置时间」。
  `currentPeriodEnd` 缺失、无法解析、已过期或等于当前时间、订阅非 active 或订阅缺失时不显示月结时间，也不编造。
  真实响应包含 `cancelAtPeriodEnd`、`cancelAt`、`canceledAt`（核对时观察到 `cancelAtPeriodEnd=false` 但 `cancelAt`/`canceledAt` 有值）；
  取消状态不影响月结时间显示，仍按「active + 有效未来 `currentPeriodEnd`」门控。
- 不满足 Form A（未知 `planId`、订阅缺失或非 active、任一字段缺失）时退回 Form B：
  只显示一行中性的「月度余额」数值（`monthlyCredits`），不显示进度条、百分比、日期、预测、阈值着色、趋势或通知；
  `monthlyCredits` 也缺失时不显示该行。
- 5 小时 / 周都没有可展示窗口时只展示月度；全部缺失或解析失败时显示现有 `Command Code 不可用` 失败空态，不编造 `0%`
  （只有接口明确返回有效 `used=0` 且 `cap>0` 的空闲窗口才展示 `0.0%`）。
  未配置时显示中性未配置空态和「去设置…」，与 DeepSeek / Claude / Cursor 的入口一致。

**套餐月度上限表**（credits，来自官方 CLI v1.96.2，不是接口下发字段；官方调整套餐时需要同步维护）：

| planId | 月度上限 |
|---|---|
| `individual-go` | 10 |
| `individual-go-v1` | 10 |
| `individual-goat` | 70 |
| `individual-pro` | 30 |
| `individual-pro-v1` | 80 |
| `individual-provider` | 15 |
| `individual-max` | 150 |
| `individual-ultra` | 300 |
| `teams-pro` | 40 |

维护风险：套餐表、接口路径、字段、认证头与错误体已用授权 Key 只读核对通过，但仍可能随上游实现变化；
取消状态不影响月结时间显示，真实 Keychain / 真机 UI / 通知待真机验证；
上游改套餐或改接口时需要同步更新本表与解析逻辑。

### Antigravity 额度

本机需要已登录的官方 Antigravity CLI（命令名是 `agy`）。官方安装包放在 `~/.local/bin`，Homebrew 放在 `/opt/homebrew/bin` 或 `/usr/local/bin`。菜单栏作为登录项启动时，PATH 里没有这些目录，程序会按这个顺序自己找。菜单栏每 5 分钟执行一次 `agy --print /usage --output-format json`。登录和向 Google 的请求都发生在这个官方命令里，本程序不读 OAuth，也不自己发请求。`/usage` 不返回套餐名。

菜单栏是 Gemini 5 小时和 Gemini 7 天的已用百分比，颜色看这两格里较高的一格。详情里再列出 Argon 每周额度，以及 Claude 和 GPT 共用的 5 小时、7 天。不认识的额度桶不显示。没登录时这个命令会打出登录链接并干等，程序看到后马上结束它，链接不留下，这一列显示未登录。没装官方命令，或 30 秒内没有返回时，这一列显示不可用，其余照常。没装时下一分钟再查；其余失败等 5 分钟再试，所以登录后最多 5 分钟才会出数。默认两处都关，在设置里分开勾选「菜单栏」和「详情」。

### 配置 DeepSeek 密钥

密钥存入 macOS Keychain，不落明文文件。菜单和命令行写的是同一条 Keychain 记录；菜单会先校验，命令行不会。

**① 在菜单栏里配置（推荐）** —— 下拉菜单点「配置 DeepSeek 密钥」，粘贴后保存。
弹窗里有「从剪贴板填入」。保存前会先调 `https://api.deepseek.com/user/balance` 验证，**通过才写入**；
失败只提示原因，不会覆盖原有可用密钥。Key 须以 `sk-` 开头，否则提示「格式不对：DeepSeek 的 Key 以 sk- 开头」；
接口拒绝时提示「密钥无效（HTTP 401）」。配置成功后保留「更换密钥」入口。
写入的 Keychain 服务名来自 `config.json` 的 `deepseek.keychainService`（默认 `deepseek-api-key`）。

**② 命令行**：

```bash
security add-generic-password -U -s deepseek-api-key -a "$USER" -w
```

`-s` 必须和 `deepseek.keychainService` 一致，改过配置就要换成同一个名字。`-a` 用当前用户名，与程序写入时一致。
`-w` 放在最后且不跟密码，是为了不把密钥留在进程参数里。`security` 会问两次（输入、再输入一次），
**两次都不回显**。`-U` 表示已存在时覆盖。
这条路**不做校验**，也不检查 `sk-` 前缀——粘错了要等下一轮刷新才会报「密钥已失效」。

未配置时，下拉菜单会显示「DeepSeek 不可用 · 未配置密钥」并给出可点击的配置入口，**不影响其余部分正常使用**。
DeepSeek 的 Key **不会过期**，配置一次长期有效。

> 提示：DeepSeek 的余额是**账户级**的，同一账号下任意一个 API Key 查到的余额都相同；
> 建议新建一个专用 Key（如命名 `menubar-quota`），便于将来单独撤销而不影响其他服务。

### 配置 Claude 密钥

这一列是 **claude.ai 订阅用量**：5 小时窗口和周额度的**已用百分比**。不是 Console 里的 API 预付费余额。Anthropic 没有公开的剩余余额接口；Admin API 的用量和费用报表只给历史消耗，而且个人账号不能用。程序不调用那些接口，也不发会扣费的 Messages 请求。

凭证是浏览器里的 `sessionKey`（以 `sk-ant-sid` 开头），写入 macOS Keychain。它等同 claude.ai 的登录态，不是 `sk-ant-api`，也不是 `sk-ant-admin`。菜单会先向用量接口校验，通过才写入。下面的 `security` 命令不校验。

**① 在菜单栏里配置（推荐）** —— 下拉菜单点「配置 Claude 密钥」，粘贴后保存。

1. 浏览器打开 https://claude.ai/settings/usage 并登录
2. 开发者工具 → Application → Cookies → `https://claude.ai`
3. 复制 `sessionKey` 的值。粘贴 `sessionKey=sk-ant-sid...` 整段也可以

保存前会请求 `https://claude.ai/api/organizations`，选用 `capabilities` 含 `chat` 的组织（有订阅标记时优先那个），再请求 `https://claude.ai/api/organizations/{uuid}/usage`。失败只提示原因，不覆盖原来还能用的密钥。Keychain 服务名来自 `claude.keychainService`（默认 `claude-session-key`）。

**② 命令行**（不校验。粘贴 sessionKey 本身，不要带 `sessionKey=` 前缀）：

```bash
security add-generic-password -U -s claude-session-key -a "$USER" -w
```

`-s` 必须和 `claude.keychainService` 一致。`-a` 用当前用户名。`-w` 放在最后且不跟密码。粘错了要等下一轮刷新才会看到失败。

未配置时，下拉菜单显示「Claude 不可用 · 未配置密钥」，其余数据源照常。退出 claude.ai 或登录过期（接口 401/403）时，显示「密钥已失效」。组织拒绝查询时显示「没有订阅用量权限」。免费账号常常没有用量数字，会显示「当前账号没有订阅额度数据」，不会显示成 0%。

下拉里有进度条和重置时间。接口若另外给出模型周额度，或已经开启的额外用量百分比，会多出对应的一行。菜单栏优先放 5 小时和周额度（缺一格就只显示有的那格）；两格都没有时，改显示模型周额度或额外用量，最多两格。颜色看菜单栏上这两格里较高的一格，沿用设置里的预警 / 危险阈值。模型周额度和额外用量在下拉里按同一套阈值着色，通知也覆盖它们。不为 Claude 单做开关。直达页面：https://claude.ai/settings/usage

接口未公开。稳定使用的字段是 `five_hour` / `seven_day` 的 `utilization`（0–100，表示已用）和 `resets_at`。这两格缺失时，改读 `limits` 里 `kind` 为 `session` / `weekly_all` 的 `percent`。模型周额度优先用 `limits` 里 `weekly_scoped`（`scope.model.display_name`），否则用旧字段 `seven_day_opus` / `seven_day_sonnet`。实验代号不展示。没有剩余条数，也没有美元余额。程序不读 Claude Code 的凭据文件或钥匙串，也不刷新它的登录态。有多个带 `chat` 的组织时，用第一个 `billing_type` 含 `subscription` 的。成功结果与其它网络源一样缓存 300 秒；这一列失败不会清掉其它列。

### 配置 Cursor token

Cursor 的额度查询需要你的**订阅登录态**（Bearer token）。它只有 Cursor 客户端知道，
程序不会去解 Cursor 的密文，所以需要你取一次并交给自己机器的 Keychain 保管。

**先把 token 取出来（两种入口通用）**：

1. 在 Cursor 里按 `⌘⇧P` 打开命令面板，输入 `Toggle Developer Tools` 回车
   （不依赖菜单栏名字——Cursor 各版本菜单结构不同，命令面板是稳定的）
2. 切到 **Network** 面板，过滤框输入 `cursor.sh`
3. 触发一次请求：点右上角齿轮打开 Cursor Settings，或点左下角账户头像，
   直到列表里出现 `api2.cursor.sh`
4. 点开它 → Headers → Request Headers → 复制 `authorization: Bearer eyJ...` 整行
   （只复制 `eyJ...` 部分、或带 `Bearer ` 前缀都可以，程序会自动识别）
5. 列表里一直没有请求 → 命令面板执行 `Reload Window` 后再试

**然后再选一种方式配置，效果相同：**

**① 在菜单栏里配置（推荐）** —— 下拉菜单点「配置 Cursor token」，弹窗里粘贴后保存。
弹窗内还有「从剪贴板填入」，可以先复制再点它。保存前会**先验证**：
通过才写入 Keychain（服务名 `cursor-access-token`，账户名是当前用户），失败只提示原因、不覆盖原有可用 token。
配置成功后，有效期和更换合成一行，整行可点：「Token 有效至 … · 更换 token」。换账号时不必去终端删条目。

**② 命令行配置**：

```bash
bash scripts/cursor-token.sh
```

脚本会再印一遍上面的取 token 步骤，然后让你粘贴（**不回显**）。顺序是先请求接口验证，**通过才写入** Keychain：

- 通过 → 打印两个模型池的百分比和到期日，再写入
- 失败 → 不写入、也不覆盖原来还能用的条目

之后随时可以检查现状：

```bash
bash scripts/cursor-token.sh --check
```

**何时需要重新配置**：

| 情况 | 表现 |
|---|---|
| 还没到期，剩余不足 7 天，接口仍返回额度 | 同一行：琥珀色「Token N 天后过期 … · 更换 token」 |
| 接口仍返回额度，但 token 里的 `exp` 已过 | 同一行：红色「Token 已过期 … · 更换 token」 |
| 接口返回 401（到期被拒，或在 Cursor 里退出 / 重新登录） | 「Cursor 不可用 · token 已失效」，入口是「配置 Cursor token」 |
| Keychain 里没有 `cursor-access-token` | 「Cursor 不可用 · 未配置 token」，入口同样是「配置 Cursor token」 |

---

## 常见问题

**菜单栏里看不到这个组件**

按顺序排查：

```bash
PROJ="$(pwd)"   # 项目根目录

# 1. 程序是否在运行
pgrep -lf "Wane.app/Contents/MacOS/wane"

# 2. 是否在正常取数（时间应为 2 分钟内）
stat -f "%Sm %N" -t "%H:%M:%S" "$PROJ/cache/state.json"

# 3. 若前两项都正常但依然看不见 → 重启一次通常即可恢复
pkill -f "Wane.app/Contents/MacOS/wane"
open "$PROJ/native/Wane.app"
```

第 3 步能恢复的原因：菜单栏项的位置由系统分配，偶发会分配到屏幕外；
重启会重新申请位置。

**`build.sh` 停在「图标」，找不到 `AppIcon.icns`**

按上文「快速开始」先跑 `swiftc` / `make_icon` 和 `iconutil`。`build.sh` 不生成图标。

**菜单栏是 `Cursor`，没有 `Grok Bot`**

账号没有独立的 Grok Bot 周额度时就是这样：下拉里不出现 Grok Bot 行，标签保持「Cursor」，Cursor Models / Others Models 照常。这一次请求没有返回已用百分比时同样隐藏，下一轮刷新再判断。

**显示 `Cursor 不可用 · 未配置 token`**

还没配置。点下一行的「配置 Cursor token」在弹窗里粘贴；或用命令行
`bash scripts/cursor-token.sh`。

**显示 `Cursor 不可用 · token 已失效`**

接口返回了 401：token 到期（约 2 个月）或在 Cursor 里重新登录过。点「配置 Cursor token」更新。
保存前会先验证，通过后用 `security add-generic-password -U` 覆盖原来那条（服务名 `cursor-access-token`）。
额度数字还在时，点「Token 有效至 … · 更换 token」这一整行。接口已经 401 时，点「配置 Cursor token」。

**显示 `ChatGPT 不可用 · …`**

原因接在标题后面。常见原因：未安装 Codex CLI / 本机会话中无额度数据。需在 Codex CLI 用
ChatGPT 订阅账号登录并直连官方（走本地代理/路由时额度字段不下发），
跑一次任务后即可显示。这一项没有单独的配置入口。

**显示 `DeepSeek 不可用 · 未配置密钥`**

按上文「配置 DeepSeek 密钥」写入即可。

**显示 `Claude 不可用 · 未配置密钥`**

按上文「配置 Claude 密钥」写入 `sessionKey`。`sk-ant-api` 和 `sk-ant-admin` 不能用在这一列。

**显示 `Claude 不可用 · 密钥已失效`**

登录已过期，或已经退出 claude.ai。重新从 Cookie 里复制 `sessionKey`。保存前会先验证，通过后覆盖原来那条。

**显示 `Command Code · 未配置密钥` 或 `Command Code 不可用`**

未配置时是中性空态，点「去设置…」进入设置配置引导或「凭据与充值」；API Key 获取路径是 `commandcode.ai` → `Studio` → `API Keys`。
接口失败或全部额度缺失时显示 `Command Code 不可用` 和具体原因；401/403 表示 Key 无效或已失效，重新配置即可，失败不会覆盖原有 Key（请求已固定带 `User-Agent: Wane/0.4.1`，避免 urllib 默认 UA 被 Cloudflare 误判 403）。
Command Code 默认关闭；配置验证通过后详情自动显示，若想显示在菜单栏，需要到设置 →「数据源」勾选 Command Code 的「菜单栏」并保存。

**显示 `Claude 不可用 · 当前账号没有订阅额度数据`**

请求成功了，但 5 小时、周额度和模型周额度都是空的。免费账号常见。这不是 0%。

**显示 `DeepSeek 不可用 · 密钥已失效`**

说明接口返回了 401：key 被删除/重建，或账号状态异常。重新执行配置命令即可。
注意这类错误**不会**降级显示上次的余额——余额数字看起来还正常、实际上 key 已失效，
是最容易误判的情形，所以宁可报警也不留旧值。

**DeepSeek 显示「余额不足，已无法发起请求」**

接口的 `is_available` 为 `false`，即余额已不足以发起任何请求。此时仍显示真实余额
（通常是 `¥0.00`），但会用红色标注。与「低于阈值」不同：后者只是建议充值，
仍可正常调用。

**菜单里出现「发现新版本 … · 打开 Release」**

点这一行会用浏览器打开对应的 GitHub Release，不会自动下载或安装。安装仍按上面的「从 Release 安装」重新解压一份。这一行不出现，表示已经是最新的正式版，或这次没有问到 GitHub。问不到时额度显示不受影响。

若设置里已打开「允许立即安装新版本」，这一行会写成「立即更新」。校验失败时会说明原因，当前目录保持原样。

**菜单里出现「发现新版本 … · 立即更新」**

设置里的开关是开的，并且这个正式版带有 macOS zip。点下去会先下载并校验，通过后询问是否退出并安装。取消则不替换文件。

**数据看起来是旧的**

上游接口请求失败时，程序会降级显示上一次成功的数据（缓存），并在下拉菜单顶部提示
「数据为缓存值（刷新失败）」。检查网络或对应服务的可用性。
ChatGPT 部分停在旧值属正常（见上文「ChatGPT 数据的边界」）。

**没有弹出额度通知**

先看设置里「超过阈值时发出系统通知」是否开着，以及用量是否到了预警、危险或低余额。第一次会先说明用途，再出现系统的通知权限对话框；若当时选了不允许，到「系统设置 → 通知 → Wane」打开。同一阈值在同一次重置周期里只发一次。把阈值调低并保存后，下一轮刷新会再发。通知发不出去时，菜单栏数字仍会更新。

---

## 目录结构

```
  wane/
  ├── quota.1m.sh              # 取数入口：定位 python3 并调用 report.py；版本参数转给 release_check.py；通知计划转给 notify.py
  ├── lib/report.py            # 取数 + 输出（数据层的全部逻辑，含阈值判定）
  ├── lib/notify.py            # 额度预警：哪些该提醒、同一周期是否已经发过
  ├── lib/release_check.py     # 对比当前版本与 GitHub 最新正式 Release；可下载校验并替换 Release 目录
  ├── config.example.json      # 配置模板（进仓库）。安装包里会放成 config.json
  ├── config.json              # 本机配置（git 忽略，设置面板写这里）
  ├── scripts/
  │   ├── cursor-token.sh      # 交互式配置 Cursor token 到 Keychain（含验证）
  │   └── install.sh           # 一行安装脚本：从 Release 下载、校验并安装到 ~/Applications/Wane/
  ├── cache/state.json         # 运行时缓存（失败时降级显示用，git 忽略）
  ├── cache/notify-ledger.json # 已发过的额度通知（git 忽略，不含凭证）
  ├── cache/history/           # 按数据源分开的本地用量历史（git 忽略）
  │   └── <数据源>.json         #   每源独立；容量上限与 7 天过期清理
  ├── native/                  # 原生 App
  │   ├── main.swift           #   程序主体（脚本定位、定时刷新、菜单构建）
  │   ├── QuotaNotifier.swift  #   系统通知和权限引导
  │   ├── UpdateCheck.swift    #   后台询问最新正式 Release；「立即更新」时下载并校验
  │   ├── QuotaBarView.swift   #   菜单栏自绘视图（外观参数在此）
  │   ├── TrendChartLayout.swift # 详情趋势行的迷你曲线几何（可单独自测）
  │   ├── make_icon.swift      #   App 图标生成器（代码绘制，可复现）
  │   ├── make_preview.swift   #   README 预览图离屏渲染器（合成数据，仅 -D PREVIEW 编译）
  │   ├── AppIcon.iconset/     #   图标中间产物（git 忽略，make_icon 生成）
  │   ├── AppIcon.icns         #   构建用图标（iconutil 生成，git 忽略）
  │   ├── Info.plist           #   LSUIElement=1（无 Dock 图标）；最低系统 12.0
  │   ├── build.sh             #   编译 + 打包（拷贝已有的 AppIcon.icns，不负责生成）
  │   ├── package.sh           #   生成 Release zip（图标 + build.sh + 同层脚本）
  │   └── Wane.app           #   应用本体（构建产物，git 忽略）
  ├── docs/
  │   └── preview.png          #   README 2x 产品预览（离屏渲染，合成演示数据）
  ├── SECURITY.md              # 凭证处理与数据流向声明
  └── README.md                # 本文件
  ```

**取数与显示是分离的**：`lib/report.py` 负责取数和阈值判定，`lib/notify.py` 负责这一轮要不要提醒，原生 App 负责画菜单和弹出系统通知。
因此调整阈值、去重或通知文案只改 Python 即可（改完下一次刷新生效，无需重新编译）；
改外观或通知权限引导才需要重新编译 Swift。

---

## 改动与卸载

**修改外观**（字体、间距、配色）→ 改 `native/QuotaBarView.swift`，然后：

```bash
bash native/build.sh
```

**修改取数逻辑 / 阈值行为** → 改 `lib/report.py` 或 `config.json`，无需编译。

**修改通知去重或文案** → 改 `lib/notify.py`，无需编译。

**修改通知权限引导** → 改 `native/QuotaNotifier.swift`，然后 `bash native/build.sh`。

**重新生成 README 预览图** → 改 `native/make_preview.swift`（只用完全合成的演示数据），在仓库根目录按该文件头的 `swiftc -O -D PREVIEW` 命令编译后运行，输出到 `docs/preview.png`。加 `--commandcode-shots <目录>` 可额外输出 Command Code 的设置、引导、详情和菜单栏亮/暗截图。离屏渲染，不启动 App，也不创建真实菜单栏项。

**重新生成图标** → 改 `native/make_icon.swift`（深色 squircle、白色月牙与光晕参数在文件里），然后在仓库根目录执行与「快速开始」相同的三步。`build.sh` 不会调用 `iconutil`，只拷贝已经生成的 `native/AppIcon.icns`：

```bash
swiftc native/make_icon.swift -o /tmp/make_icon && /tmp/make_icon
iconutil -c icns native/AppIcon.iconset -o native/AppIcon.icns
bash native/build.sh
```

**卸载**：

```bash
pkill -f "Wane.app/Contents/MacOS/wane"
rm -rf <项目目录>
security delete-generic-password -s cursor-access-token   # 若配置过 Cursor token
security delete-generic-password -s deepseek-api-key      # 若配置过 DeepSeek 密钥；改过 keychainService 时换成那个名字
security delete-generic-password -s claude-session-key    # 若配置过 Claude sessionKey；改过 keychainService 时换成那个名字
security delete-generic-password -s commandcode-api-key   # 若配置过 Command Code API Key；改过 keychainService 时换成那个名字
# 并从登录项中移除 Wane（路径见上文「开机自启」）
```

---

## 持续集成

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) 在 `ubuntu-latest` 和 `macos-latest` 两个 runner 上跑。`push` 到任意分支，以及目标为 `main` 的 `pull_request`，都会触发这两个任务。

- `ubuntu-latest`：Python 编译检查（`py_compile`）、shell 语法检查（`bash -n`），以及 macOS 应用源文件和 `Info.plist` 的结构检查。
- `macos-latest`：在干净检出上按「快速开始」先生成 `native/AppIcon.icns`，再执行 `bash native/build.sh` 真实编译并校验 `Wane.app`；随后运行全部 Swift 自测（`MenuDetailLayout`、`SettingsConfig`、`SettingsFormLayout`、`OnboardingGuide`、`TrendChartLayout`、`QuotaBarView`）和 `lib/release_check.py`、`lib/report.py`、`lib/notify.py` 的 Python 自测。

打版本 tag 时另有一条流水线：[`.github/workflows/release.yml`](.github/workflows/release.yml) 在 `macos-latest` 上执行 `bash native/package.sh`，把 zip 挂到同名 Release。它不替代上面的 CI 检查。

---

## 发布

维护者在合并后的 `main` 上推送版本 tag 后，`release.yml` 会构建 zip。tag 形如 `v0.4.1`。带连字符的 tag（如 `v0.2.0-rc.1`）会标成预发布。Release 已经存在（含草稿）时，工作流只上传产物。

本地打出同一个 zip：

```bash
APP_VERSION=0.4.1 bash native/package.sh
# 产物：dist/Wane-0.4.1-macos.zip 与同名的 .sha256
```

`package.sh` 把 `.app` 写到临时目录，不覆盖 `native/Wane.app`。日常改完 Swift 仍用 `bash native/build.sh`。

打新的正式版时，在合并后的 `main` 上打 tag。例如 `v0.4.1`：

```bash
git checkout main
git pull origin main
git tag v0.4.1
git push origin v0.4.1
```

`release.yml` 由这次 tag 推送启动。

已有同名 Release 时，也可以在本地打包后补传：

```bash
gh release upload v0.4.1 dist/Wane-0.4.1-macos.zip dist/Wane-0.4.1-macos.zip.sha256 --clobber
```

这条流水线只上传 zip。应用默认只打开 Release 页面；「允许立即安装」打开并且你确认之后，才会替换当前解压目录。

---

## 说明

Cursor 的额度接口（月度双池，以及 Grok Bot 周额度 `GetSandUsageStatus`）为**未公开的逆向接口**，可能随上游版本变更而失效；
ChatGPT 的额度数据依赖 Codex CLI 的本地会话记录格式，同样可能随版本变更；
Claude 的订阅用量来自 claude.ai 用量页的未公开接口（`/api/organizations/{uuid}/usage`），同样可能变更。它不是 Admin API，也不是预付费余额；
DeepSeek 余额接口为官方公开接口。Antigravity 额度来自本机官方 `agy --print /usage`，每 5 分钟一次。Command Code 接口路径、字段、认证头与错误体已用授权 Key 只读核对通过（需固定自定义 User-Agent 避免 urllib 默认 UA 被 Cloudflare 403，无需 `orgId`/`whoami`），取消状态不影响月结时间显示，真实 Keychain / 真机 UI / 通知待真机验证；套餐月度上限表来自官方 CLI v1.96.2，需随官方调整维护。程序已对字段做容错处理，取不到时降级显示而非崩溃。

---

## 免责声明

本项目为非官方的开源工具，与 **OpenAI**、**Anthropic**、**Cursor**、**DeepSeek**、**Google**、**Command Code** 均无任何隶属、合作、赞助或背书关系。文中及应用界面提及的所有产品名称、服务名称与商标均归各自权利人所有，仅用于标识对应的数据来源。
