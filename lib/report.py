#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cursor / DeepSeek / Claude / Command Code 额度采集与输出。

由 quota.1m.sh 调用，向 stdout 输出结构化 JSON（供原生菜单栏 App 消费）。

设计要点
--------
1. 取数（fetch_*）与输出（build_payload）分离，阈值与容错规则集中在取数侧。
2. Cursor 令牌只读用户自己写入的 Keychain 条目（cursor-access-token），
   不读取、不解密 Cursor 的内部存储，也不主动刷新 token。
3. 接口字段做容错，取不到时降级显示而不是崩溃。
4. 全部使用标准库，不依赖任何第三方包。
5. Claude 只读用户自己粘贴进 Keychain 的 claude.ai sessionKey。
   不读 Claude Code 的凭据文件或钥匙串，也不刷新登录态。
"""

import base64
import email.utils
import hashlib
import json
import math
import os
import select
import signal
import subprocess
import sys
import time
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

HOME = os.path.expanduser("~")
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(BASE_DIR, "cache")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
STATE_PATH = os.path.join(CACHE_DIR, "state.json")
HISTORY_DIR = os.path.join(CACHE_DIR, "history")

CURSOR_USAGE_URL = (
    "https://api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage"
)
# Grok Bot 在协议里叫 Sand，和 Cursor 月度双池不是同一个额度。
CURSOR_GROK_URL = (
    "https://api2.cursor.sh/aiserver.v1.DashboardService/GetSandUsageStatus"
)

# Cursor 额度的凭证：由用户自己提供，存在 macOS Keychain 的这条条目里
# （service = cursor-access-token，account = $USER）。
#
# 本程序不解密 Cursor 的 token，额度凭证只读用户自己的 Keychain 条目。
# 菜单上的套餐名例外：只读 state.vscdb 里的 stripeMembershipType（如 pro），
# 不读 accessToken。读不到具体套餐时显示「Cursor」。
CURSOR_TOKEN_SERVICE = "cursor-access-token"
CURSOR_DB = os.path.join(
    HOME, "Library", "Application Support", "Cursor", "User",
    "globalStorage", "state.vscdb",
)
PLAN_NAMES = {
    "free": "Cursor Free",
    "pro": "Cursor Pro",
    "pro_plus": "Cursor Pro+",
    "ultra": "Cursor Ultra",
    "team": "Cursor Team",
}
DEEPSEEK_BALANCE_URL = "https://api.deepseek.com/user/balance"

# Claude 订阅用量：claude.ai 用量页背后的接口，不是已公开的 Admin API。
# Admin 的 usage/cost 只给历史消耗，且没有剩余余额；这里要的是 5 小时 / 周已用百分比。
# 凭证是用户从浏览器复制的 sessionKey，不是 sk-ant-api / sk-ant-admin。
CLAUDE_ORGS_URL = "https://claude.ai/api/organizations"
CLAUDE_USAGE_URL = "https://claude.ai/api/organizations/%s/usage"
CLAUDE_KEYCHAIN_SERVICE = "claude-session-key"
CLAUDE_SESSION_PREFIX = "sk-ant-sid"

# Command Code 只读用量接口。已用 owner 授权 Key 只读核对：
# /v1/billing/credits 与 /v1/billing/subscriptions 可用，无需 orgId/whoami。
# urllib 默认 User-Agent 会被 Cloudflare 返回 403，必须带固定自定义 UA。
# 仅调用这两个 GET；whoami 未接入，usage summary 未获批准。
COMMANDCODE_BASE_URL = "https://api.commandcode.ai"
COMMANDCODE_CREDITS_URL = COMMANDCODE_BASE_URL + "/v1/billing/credits"
COMMANDCODE_SUBSCRIPTIONS_URL = COMMANDCODE_BASE_URL + "/v1/billing/subscriptions"
COMMANDCODE_USER_AGENT = "Wane/0.4.1"
COMMANDCODE_KEYCHAIN_SERVICE = "commandcode-api-key"
# 官方 CLI v1.96.2 的 projectUsageView 内置套餐月度上限（credits）。
# 这是官方 CLI 的硬编码表，不是接口下发字段；官方调整套餐时需要同步维护。
COMMANDCODE_PLAN_MONTHLY_CREDITS = {
    "individual-go": 10.0,
    "individual-go-v1": 10.0,
    "individual-goat": 70.0,
    "individual-pro": 30.0,
    "individual-pro-v1": 80.0,
    "individual-provider": 15.0,
    "individual-max": 150.0,
    "individual-ultra": 300.0,
    "teams-pro": 40.0,
}
COMMANDCODE_WINDOWS = (
    ("fiveHour", "5小时额度"),
    ("weekly", "周额度"),
)

# 菜单栏、下拉详情、用量面板共用的数据源顺序。
# 从未保存过顺序时，就是现在菜单栏的顺序。Grok Bot 在 Cursor 块里，不单独排。
SOURCE_ORDER_DEFAULT = ("codex", "claude", "agy", "cursor", "deepseek", "commandcode")

# Codex CLI 会话记录目录：订阅额度数据（rate_limits）写在 rollout jsonl 里，
# 每个 turn 结束刷新一次。纯本地文件解析，无网络请求。
CODEX_SESSIONS_DIR = os.path.join(HOME, ".codex", "sessions")
# 只跑未改过的官方 agy。登录和请求都留在 agy 里，这里不读 OAuth。
AGY_TIMEOUT = 30
AGY_LABELS = (
    ("gemini-5h", "Gemini 5h"),
    ("gemini-weekly", "Gemini 7d"),
    ("gemini-argon-wtu-weekly", "Argon 7d"),
    ("3p-5h", "Claude 5h"),
    ("3p-weekly", "Claude 7d"),
)
AGY_SETUP_HINT = "需要本机已安装并登录的官方 Antigravity"

FETCH_CACHE_DEFAULT_SECONDS = 300
FETCH_CACHE_MIN_SECONDS = 60
BACKOFF_BASE_SECONDS = 15 * 60
BACKOFF_MAX_SECONDS = 60 * 60
# 手动刷新防连点：网络类数据源在该秒数内不重复发请求（本地 ChatGPT 不受限）。
MANUAL_THROTTLE_SECONDS = 10

DEFAULT_CONFIG = {
    "cursor": {"enabled": True},
    "deepseek": {
        "enabled": True,
        "keychainService": "deepseek-api-key",
        "lowBalanceThreshold": 20.0,
    },
    "codex": {"enabled": True},
    "claude": {
        "enabled": True,
        "keychainService": CLAUDE_KEYCHAIN_SERVICE,
    },
    "agy": {"enabled": False},
    "commandcode": {
        "enabled": False,
        "menu": False,
        "detail": False,
        "keychainService": COMMANDCODE_KEYCHAIN_SERVICE,
    },
    "display": {
        # 缓存 TTL 按获取方式分两档：fetch=走网络的 provider（Cursor/DeepSeek/Claude/Command Code），
        # local=纯本地读取的 provider（ChatGPT 扫 Codex 会话文件，成本≈0）。
        # App 每 60s 调用一次：local 档必然过期 → 重读；fetch 档命中 → 不发请求。
        # 新增 provider 只需决定归哪档，App 侧无需感知。
        "cacheSeconds": {"fetch": FETCH_CACHE_DEFAULT_SECONDS, "local": 20},
        "showBars": True,
        "barWidth": 8,
        "sourceOrder": list(SOURCE_ORDER_DEFAULT),
    },
    "thresholds": {"warn": 50.0, "danger": 80.0},
    # 缺省打开。设置面板可以关掉。判断仍用上面的 thresholds 和低余额阈值。
    "notifications": {"enabled": True},
}

# 菜单栏列上的色值。下拉详情不再使用这些十六进制色：
# 标题、数字和说明走 tone，由 Swift 按亮色/深色各取一套，
# 避免再把纯红、正橙掺白后变得刺眼或发灰。
COLOR = {
    "ok": "#0969DA",
    "warn": "#FFA500",
    "danger": "#FF1111",
    "muted": "#888780",
    "title": "#444441",
}

# 详情里名称列、百分比右缘。进度轨画在右缘右侧，不占文字列。
# 与 native/MenuDetailLayout.swift 的 percentRight、meterGap 保持一致。
LABEL_TAB = 15
PERCENT_RIGHT = 168
METER_CELL_PT = 14

# --------------------------------------------------------------------------
# 配置与缓存
# --------------------------------------------------------------------------

def deep_merge(base, override):
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def clamp_fetch_cache_seconds(value):
    """网络抓取缓存间隔下限 60 秒；非数字或非有限值回退默认 300 秒。"""
    if isinstance(value, bool):
        return FETCH_CACHE_DEFAULT_SECONDS
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return FETCH_CACHE_DEFAULT_SECONDS
    if not math.isfinite(seconds):
        return FETCH_CACHE_DEFAULT_SECONDS
    if seconds < FETCH_CACHE_MIN_SECONDS:
        return FETCH_CACHE_MIN_SECONDS
    return int(seconds) if seconds.is_integer() else seconds


def normalize_config(user_cfg):
    cfg = deep_merge(DEFAULT_CONFIG, user_cfg if isinstance(user_cfg, dict) else {})
    display = cfg.get("display")
    if not isinstance(display, dict):
        display = dict(DEFAULT_CONFIG["display"])
        cfg["display"] = display
    cache = display.get("cacheSeconds")
    if not isinstance(cache, dict):
        cache = dict(DEFAULT_CONFIG["display"]["cacheSeconds"])
        display["cacheSeconds"] = cache
    cache["fetch"] = clamp_fetch_cache_seconds(cache.get("fetch"))
    raw_order = display.get("sourceOrder")
    display["sourceOrder"] = (
        normalize_source_order(raw_order)
        if raw_order is not None else list(SOURCE_ORDER_DEFAULT)
    )
    return cfg


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            user_cfg = json.load(handle)
    except Exception:
        user_cfg = {}
    return normalize_config(user_cfg)


def load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(state):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except Exception:
        pass


# --------------------------------------------------------------------------
# 网络
# --------------------------------------------------------------------------

class HttpStatusError(RuntimeError):
    """带 HTTP 状态码与 Retry-After 头的请求错误，供熔断与 429 退避判定。"""

    def __init__(self, status, message=None, retry_after=None):
        super().__init__(message or ("HTTP %s" % status))
        self.status = status
        self.retry_after = retry_after


def http_json(url, method="GET", headers=None, payload=None, timeout=12):
    data = None
    hdrs = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        raise HttpStatusError(exc.code, retry_after=retry_after)
    except urllib.error.URLError as exc:
        raise RuntimeError("网络不可达（%s）" % exc.reason)
    return json.loads(raw)


# --------------------------------------------------------------------------
# Cursor
# --------------------------------------------------------------------------

class CredentialError(RuntimeError):
    """凭证缺失或失效：不降级显示旧值，必须让用户看到可执行的提示。"""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status

def read_cursor_plan_label():
    """套餐显示名。只读 membership 代码，不读 token。读不到就返回 Cursor。"""
    if not os.path.exists(CURSOR_DB):
        return "Cursor"
    uri = "file:" + urllib.parse.quote(CURSOR_DB) + "?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=5)
    except sqlite3.Error:
        return "Cursor"
    try:
        row = connection.execute(
            "SELECT value FROM ItemTable WHERE key = ?",
            ("cursorAuth/stripeMembershipType",),
        ).fetchone()
    except sqlite3.Error:
        return "Cursor"
    finally:
        connection.close()
    membership = ((row[0] if row else "") or "").strip().lower()
    return PLAN_NAMES.get(membership, "Cursor")


def read_cursor_token():
    """读取用户自己配置在 Keychain 里的 Cursor token。

    只读这一条 Keychain 条目，不碰 Cursor 的任何内部存储。
    未配置时给出可执行的提示，而不是静默回退到旧值。
    """
    try:
        result = subprocess.run(
            ["security", "find-generic-password",
             "-s", CURSOR_TOKEN_SERVICE, "-w"],
            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("读取 Keychain 失败（%s）" % exc)
    token = (result.stdout or "").strip()
    if result.returncode != 0 or not token:
        raise CredentialError("未配置 Cursor token")
    token = normalize_token(token)
    if token.count(".") != 2:
        raise CredentialError("Cursor token 格式不对（应为三段式 JWT）")
    return token


def normalize_token(raw):
    """规范化用户粘贴的内容，兼容三种常见形态：

    - 纯 token：`eyJhbGci...`
    - 带前缀：`Bearer eyJhbGci...`
    - 整行复制：`authorization: Bearer eyJhbGci...`

    这样用户直接从 DevTools 的 Request Headers 复制整行也能用。
    """
    text = (raw or "").strip().strip('"').strip("'").strip()
    marker = text.lower().rfind("bearer ")
    if marker >= 0:
        text = text[marker + len("bearer "):]
    parts = text.split()
    return parts[0] if parts else ""


def store_keychain(service, secret, account=None):
    """把凭证写入 Keychain。密码走 security 的交互提示，不放进 argv。

    `security -w` 带上具体密码时，ps 能看到明文。省略密码并作为最后一项时，
    security 会在终端里询问（并要求再输一次）。这里用 pty 应答，调用方的
    命令行里只有 service 名。
    """
    import pty
    import select

    account = account or os.environ.get("USER") or ""
    secret = (secret or "").strip("\r\n")
    if not account:
        raise RuntimeError("无法确定当前用户")
    if not secret:
        raise RuntimeError("没有内容")

    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["/usr/bin/security", "add-generic-password", "-U",
         "-s", service, "-a", account, "-w"],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True,
    )
    os.close(slave)
    # 一次是密码，一次是 retype。多写无害：进程退出后多余输入被丢弃。
    blob = (secret + "\n").encode("utf-8")
    try:
        os.write(master, blob)
        os.write(master, blob)
        deadline = time.time() + 8
        while time.time() < deadline and proc.poll() is None:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    os.read(master, 4096)  # 丢掉回显，绝不向外打印
                except OSError:
                    break
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
            raise RuntimeError("写入 Keychain 超时")
    finally:
        os.close(master)
    if proc.returncode != 0:
        raise RuntimeError("写入 Keychain 失败（security 退出码 %s）" % proc.returncode)


def token_expiry(token):
    """从 JWT 载荷读 exp（只解码，不验签，也不需要任何密钥）。"""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload).decode("utf-8"))
        expiry = data.get("exp")
        return int(expiry) if expiry else None
    except Exception:
        return None


def fetch_cursor():
    token = read_cursor_token()
    try:
        data = http_json(
            CURSOR_USAGE_URL,
            method="POST",
            headers={
                "Authorization": "Bearer " + token,
                "Connect-Protocol-Version": "1",
            },
            payload={},
        )
    except RuntimeError as exc:
        # 401 通常是 token 到期或被撤销（重新登录 Cursor 会让旧 token 失效）。
        # 给可执行的提示，而不是把上一轮的旧百分比当成真值继续显示。
        status = getattr(exc, "status", None)
        if status == 401 or (status is None and "401" in str(exc)):
            raise CredentialError(
                "Cursor token 已失效（到期或在 Cursor 里重新登录过）",
                status=401)
        raise
    plan = data.get("planUsage") or {}
    return {
        "ts": time.time(),
        "tokenExp": token_expiry(token),
        "modelsPct": float(plan.get("autoPercentUsed") or 0.0),
        "otherPct": float(plan.get("apiPercentUsed") or 0.0),
        # 官方未下发时保持 None：下游据此不显示合计，而不是兜底成 0.0%
        "totalPct": (float(plan["totalPercentUsed"])
                     if plan.get("totalPercentUsed") is not None else None),
        "cycleStart": int(data.get("billingCycleStart") or 0),
        "cycleEnd": int(data.get("billingCycleEnd") or 0),
        "message": data.get("displayMessage") or "",
        "includedSpend": int(plan.get("includedSpend") or 0),
        "planLimit": int(plan.get("limit") or 0),
        "bonusSpend": int(plan.get("bonusSpend") or 0),
        "credId": cred_id(token),
        "grok": fetch_grok_bot(token),
    }


def parse_time(value):
    """接口时间：秒、毫秒，或 ISO-8601。解析不了返回 0。"""
    if value is None or value == "":
        return 0
    if isinstance(value, (int, float)):
        number = float(value)
        return number / 1000.0 if number > 1e12 else number
    text = str(value).strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0


def fetch_grok_bot(token):
    """独立的一周额度。没有额度或请求失败时返回 None，不影响 Cursor 主额度。"""
    try:
        data = http_json(
            CURSOR_GROK_URL,
            method="POST",
            headers={
                "Authorization": "Bearer " + token,
                "Connect-Protocol-Version": "1",
            },
            payload={},
        )
    except Exception:
        return None
    if data.get("includedLimitZero") is True or data.get("included_limit_zero") is True:
        return None
    if (data.get("hasNonZeroIncludedLimit") is False
            or data.get("has_non_zero_included_limit") is False):
        return None
    raw = data.get("usagePercent")
    if raw is None:
        raw = data.get("usage_percent")
    if raw is None:
        return None
    try:
        pct = float(raw)
    except (TypeError, ValueError):
        return None
    reset = data.get("nextResetTimestampUtc") or data.get("next_reset_timestamp_utc")
    return {"pct": pct, "resetsAt": parse_time(reset)}


# --------------------------------------------------------------------------
# DeepSeek
# --------------------------------------------------------------------------

def cred_id(secret):
    """凭证指纹。只放进本地缓存用来判断「还是不是这一份」，不写 token 本身。"""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def current_cred_id(reader):
    """当前 Keychain 凭证的指纹。缺失或读失败返回 None，缓存不得当成新鲜。"""
    try:
        return cred_id(reader())
    except (CredentialError, RuntimeError):
        return None


def read_keychain_secret(service):
    """读取用户自己写入的 Keychain 通用密码。未配置和空值都按凭证错误处理。"""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", service, "-w"],
            capture_output=True, text=True, timeout=8,
        )
    except Exception as exc:
        raise CredentialError("无法调用 Keychain（%s）" % exc)
    if result.returncode != 0:
        raise CredentialError("未配置密钥")
    key = (result.stdout or "").strip()
    if not key:
        raise CredentialError("密钥为空")
    return key


def read_deepseek_key(service):
    return read_keychain_secret(service)


def verify_cursor_token(raw):
    """校验一个「待配置」的 token（CLI 脚本与 App 配置弹窗共用同一实现）。

    只发一次请求，返回可序列化结果；不写 Keychain、不碰缓存，
    所以校验失败不会覆盖掉当前仍可用的凭证。
    """
    token = normalize_token(raw)
    if not token:
        return {"ok": False, "error": "没有读到内容，请粘贴 token"}
    if token.count(".") != 2:
        return {"ok": False, "error": "格式不对：token 应是三段式 JWT（含两个点）"}
    try:
        data = http_json(
            CURSOR_USAGE_URL,
            method="POST",
            headers={
                "Authorization": "Bearer " + token,
                "Connect-Protocol-Version": "1",
            },
            payload={},
        )
    except RuntimeError as exc:
        if "401" in str(exc):
            return {"ok": False, "error": "token 无效或已过期（HTTP 401）"}
        return {"ok": False, "error": str(exc)}
    plan = data.get("planUsage") or {}
    models = float(plan.get("autoPercentUsed") or 0.0)
    others = float(plan.get("apiPercentUsed") or 0.0)
    expiry = token_expiry(token)
    # summary 由这里拼好，Swift 端只负责显示——避免两处格式化逻辑不一致
    summary = "Cursor Models %.1f%% · Others %.1f%%" % (models, others)
    if expiry:
        summary += "\n有效期至 %s" % time.strftime("%Y-%m-%d", time.localtime(expiry))
    return {
        "ok": True,
        "exp": expiry,
        "modelsPct": models,
        "otherPct": others,
        "summary": summary,
    }


def verify_deepseek_key(raw):
    """校验待配置的 DeepSeek Key（与 Cursor 的校验同构：只验证，不写库）。"""
    key = normalize_token(raw)  # 同一个规范化：去引号/空白，取第一段
    if not key:
        return {"ok": False, "error": "没有读到内容，请粘贴 API Key"}
    if not key.startswith("sk-"):
        return {"ok": False, "error": "格式不对：DeepSeek 的 Key 以 sk- 开头"}
    try:
        data = http_json(DEEPSEEK_BALANCE_URL,
                         headers={"Authorization": "Bearer " + key})
    except RuntimeError as exc:
        if "401" in str(exc):
            return {"ok": False, "error": "密钥无效（HTTP 401）"}
        return {"ok": False, "error": str(exc)}
    infos = data.get("balance_infos") or []
    info = infos[0] if infos else {}
    available = bool(data.get("is_available"))
    symbol = currency_symbol((info.get("currency") or "").upper())
    summary = "余额 %s%s" % (symbol, info.get("total_balance") or "0")
    if not available:
        summary += "（余额不足，已无法发起请求）"
    return {
        "ok": True,
        "total": info.get("total_balance") or "",
        "available": available,
        "summary": summary,
    }


def fetch_deepseek(service):
    key = read_deepseek_key(service)
    try:
        data = http_json(
            DEEPSEEK_BALANCE_URL,
            headers={"Authorization": "Bearer " + key},
        )
    except RuntimeError as exc:
        # 401 = 密钥被删除/重建，或账号异常。这属于凭证问题，不能拿上一次的
        # 余额继续显示（那会让人以为钱还在）。
        status = getattr(exc, "status", None)
        if status == 401 or (status is None and "401" in str(exc)):
            raise CredentialError(
                "DeepSeek 密钥已失效（可能被删除或重建）：见 README「配置 DeepSeek 密钥」",
                status=401)
        raise
    infos = data.get("balance_infos") or []
    info = infos[0] if infos else {}
    return {
        "ts": time.time(),
        "error": None,
        "available": bool(data.get("is_available")),
        "currency": (info.get("currency") or "").upper(),
        "total": info.get("total_balance") or "",
        "granted": info.get("granted_balance") or "",
        "toppedUp": info.get("topped_up_balance") or "",
        "credId": cred_id(key),
    }


# --------------------------------------------------------------------------
# Claude（claude.ai 订阅用量）
# --------------------------------------------------------------------------

_CLAUDE_SESSION_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")


def normalize_claude_session(raw):
    """取出 sessionKey 本身。兼容带引号、Cookie 头、sessionKey= 前缀和后面的其它 cookie。"""
    text = (raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    lower = text.lower()
    if lower.startswith("cookie:"):
        text = text.split(":", 1)[1].strip()
        lower = text.lower()
    marker = lower.rfind("sessionkey=")
    if marker >= 0:
        text = text[marker + len("sessionkey="):]
    if ";" in text:
        text = text.split(";", 1)[0]
    text = text.strip().strip('"').strip("'").strip()
    parts = text.split()
    return parts[0] if parts else ""


def claude_session_format_error(secret):
    if not secret:
        return "没有读到内容，请粘贴 sessionKey"
    if not secret.startswith(CLAUDE_SESSION_PREFIX):
        return "sessionKey 应以 sk-ant-sid 开头"
    if any(ch not in _CLAUDE_SESSION_CHARS for ch in secret):
        return "sessionKey 应以 sk-ant-sid 开头"
    return None


def read_claude_key(service):
    secret = normalize_claude_session(read_keychain_secret(service))
    error = claude_session_format_error(secret)
    if error:
        if error.startswith("没有读到"):
            raise CredentialError("密钥为空")
        raise CredentialError(error)
    return secret


def claude_org_uuid(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > 80:
        return None
    for ch in text:
        if ch not in "0123456789abcdefABCDEF-":
            return None
    return text


def iter_claude_orgs(payload):
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = None
        for key in ("organizations", "data"):
            if isinstance(payload.get(key), list):
                items = payload[key]
                break
        if items is None:
            return []
    else:
        return []
    return [item for item in items if isinstance(item, dict)]


def select_claude_org(orgs):
    """挑订阅聊天组织。API 控制台组织没有 chat，打 /usage 会被拒绝。"""
    chat = []
    for org in orgs or []:
        if not isinstance(org, dict):
            continue
        uuid = claude_org_uuid(org.get("uuid") or org.get("id"))
        caps = org.get("capabilities") or []
        if not uuid or not isinstance(caps, list) or "chat" not in caps:
            continue
        chat.append((org, uuid))
    if not chat:
        return None
    for org, uuid in chat:
        if "subscription" in str(org.get("billing_type") or ""):
            return uuid
    return chat[0][1]


def _window_from_pct(pct, resets_at):
    try:
        number = float(pct)
    except (TypeError, ValueError):
        return None
    if number != number or number < 0 or number in (float("inf"), float("-inf")):
        return None
    return {"pct": number, "resetsAt": parse_time(resets_at)}


def claude_bucket(value):
    """已用百分比。utilization 和 limits[].percent 是同一单位（0–100），缺失不当成 0。"""
    if not isinstance(value, dict):
        return None
    raw = value.get("utilization")
    if raw is None:
        raw = value.get("percent")
    resets = value.get("resets_at")
    if resets is None:
        resets = value.get("resetsAt")
    return _window_from_pct(raw, resets)


def _clean_label(text, fallback):
    raw = " ".join(str(text or "").replace("\t", " ").split())
    if not raw:
        return fallback
    if len(raw) > 32:
        return raw[:31] + "…"
    return raw


def _model_alert_key(label):
    digest = hashlib.sha256(label.encode("utf-8")).hexdigest()[:12]
    slug = "".join(ch.lower() if ch.isascii() and ch.isalnum() else "-" for ch in label)
    slug = "-".join(part for part in slug.split("-") if part)[:24]
    if slug:
        return "claude.model.%s.%s" % (slug, digest)
    return "claude.model.%s" % digest


def parse_claude_usage(data):
    """把用量页 JSON 收成 session / week / models / extra。没有百分比则抛错，不写成 0%。"""
    if not isinstance(data, dict):
        raise RuntimeError("当前账号没有订阅额度数据")
    session = claude_bucket(data.get("five_hour"))
    week = claude_bucket(data.get("seven_day"))
    scoped = []
    limits = data.get("limits") if isinstance(data.get("limits"), list) else []
    for entry in limits:
        if not isinstance(entry, dict):
            continue
        window = claude_bucket(entry)
        if window is None:
            continue
        kind = entry.get("kind") or entry.get("type")
        if kind in ("session", "five_hour") and session is None:
            session = window
        elif kind in ("weekly_all", "seven_day", "weekly") and week is None:
            week = window
        elif kind == "weekly_scoped":
            scope = entry.get("scope") if isinstance(entry.get("scope"), dict) else {}
            model = scope.get("model") if isinstance(scope.get("model"), dict) else {}
            name = model.get("display_name") or model.get("name") or entry.get("display_name")
            label = _clean_label(name, "模型")
            scoped.append({
                "label": label,
                "pct": window["pct"],
                "resetsAt": window["resetsAt"],
                "key": _model_alert_key(label),
            })
    if scoped:
        models = scoped
    else:
        models = []
        for key, label in (("seven_day_opus", "Opus"), ("seven_day_sonnet", "Sonnet")):
            window = claude_bucket(data.get(key))
            if window is None:
                continue
            models.append({
                "label": label,
                "pct": window["pct"],
                "resetsAt": window["resetsAt"],
                "key": _model_alert_key(label),
            })
    extra = None
    raw_extra = data.get("extra_usage")
    if isinstance(raw_extra, dict) and raw_extra.get("is_enabled") is True:
        extra = claude_bucket(raw_extra)
    if session is None and week is None and not models and extra is None:
        raise RuntimeError("当前账号没有订阅额度数据")
    return {"session": session, "week": week, "models": models, "extra": extra}


def claude_interpret(status, data):
    """把 HTTP 结果收成 JSON，或抛出凭证错误 / 普通错误。权限错误先于 401/403。"""
    err_type = None
    err_message = ""
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            err_type = err.get("type")
            err_message = err.get("message") or ""
        elif data.get("type") == "error":
            err_type = "error"
    auth_status = status if status in (401, 403) else None
    if err_type == "permission_error":
        raise CredentialError(
            "没有订阅用量权限（%s）" % (err_message or "该组织不能查询用量"),
            status=auth_status)
    if err_type in ("authentication_error", "unauthorized") or status in (401, 403):
        raise CredentialError(
            "Claude 密钥已失效（登录已过期或已退出）",
            status=auth_status)
    if err_type:
        raise RuntimeError(err_message or "Claude 接口返回错误")
    if status >= 400:
        raise RuntimeError("HTTP %s" % status)
    if data is None:
        raise CredentialError("Claude 密钥已失效（接口没有返回额度数据）")
    return data


def claude_request(url, session_key):
    headers = {
        "Accept": "application/json",
        "Cookie": "sessionKey=" + session_key,
        "User-Agent": "Wane",
    }
    request = urllib.request.Request(url, headers=headers, method="GET")
    retry_after = None
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            raw = response.read().decode("utf-8", errors="replace")
            status = getattr(response, "status", 200)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        status = exc.code
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
    except urllib.error.URLError as exc:
        raise RuntimeError("网络不可达（%s）" % exc.reason)
    try:
        data = json.loads(raw) if raw.strip() else None
    except ValueError:
        data = None
    try:
        return claude_interpret(status, data)
    except CredentialError as exc:
        if exc.status is None and status in (401, 403):
            exc.status = status
        raise
    except RuntimeError as exc:
        if status in (401, 403, 429):
            raise HttpStatusError(status, str(exc), retry_after=retry_after)
        raise


def fetch_claude_usage(session_key, request=None):
    request = request or claude_request
    orgs = request(CLAUDE_ORGS_URL, session_key)
    uuid = select_claude_org(iter_claude_orgs(orgs))
    if not uuid:
        raise CredentialError(
            "未找到订阅组织（需要 claude.ai 的 chat 组织，不是 API 控制台）")
    usage = request(CLAUDE_USAGE_URL % uuid, session_key)
    return parse_claude_usage(usage)


def claude_summary(parsed):
    parts = []
    if parsed.get("session"):
        parts.append("5小时 %.1f%%" % parsed["session"]["pct"])
    if parsed.get("week"):
        parts.append("周额度 %.1f%%" % parsed["week"]["pct"])
    for model in parsed.get("models") or []:
        parts.append("%s %.1f%%" % (model["label"], model["pct"]))
    if parsed.get("extra"):
        parts.append("额外用量 %.1f%%" % parsed["extra"]["pct"])
    return " · ".join(parts) if parts else "已连通，但没有百分比"


def verify_claude_key(raw):
    """校验待配置的 sessionKey。只验证，不写 Keychain。"""
    secret = normalize_claude_session(raw)
    error = claude_session_format_error(secret)
    if error:
        return {"ok": False, "error": error}
    try:
        parsed = fetch_claude_usage(secret)
    except CredentialError as exc:
        return {"ok": False, "error": str(exc)}
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "summary": claude_summary(parsed)}


def fetch_claude(service):
    key = read_claude_key(service)
    parsed = fetch_claude_usage(key)
    parsed["ts"] = time.time()
    parsed["error"] = None
    parsed["credId"] = cred_id(key)
    return parsed


# --------------------------------------------------------------------------
# Command Code（5 小时 / 每周滚动窗口与月度限额）
# --------------------------------------------------------------------------

def _commandcode_unwrap(payload):
    """兼容顶层字段和 ``{"data": {...}}`` 包装；没有 dict 包装时原样返回。"""
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        return payload["data"]
    return payload


def _commandcode_subscription(payload):
    """取订阅对象。允许 data 包装或 subscriptions 列表，优先 active 项。"""
    if not isinstance(payload, dict):
        return {}
    raw = payload.get("data", payload)
    if isinstance(raw, list):
        items = [item for item in raw if isinstance(item, dict)]
        for item in items:
            if str(item.get("status") or "").strip().lower() == "active":
                return item
        return items[0] if items else {}
    if isinstance(raw, dict):
        if not raw and any(key in payload for key in ("planId", "status")):
            return payload
        nested = raw.get("subscription")
        return nested if isinstance(nested, dict) else raw
    return {}


def _parse_commandcode_window(raw, now):
    if not isinstance(raw, dict):
        return None
    cap = _finite_number(raw.get("cap"))
    used = _finite_number(raw.get("used"))
    if cap is None or cap <= 0 or used is None or used < 0:
        return None
    raw_pct = used / cap * 100.0
    exceeded = raw.get("exceeded") is True or used >= cap or raw_pct > 100.0
    reset = parse_time(raw.get("resetAt"))
    if not reset or reset <= now:
        # 滚动窗口重置后、下次使用前接口会返回 used=0 且 resetAt=0/缺失：
        # 这是有效的空闲 0.0% 窗口，保留数值但不带重置时间。
        # resetAt 已过期且 used>0 时仍按旧值过期处理，不展示旧消耗。
        if used > 0:
            return None
    window = {
        "pct": min(raw_pct, 100.0),
        "rawPct": raw_pct,
        "used": used,
        "cap": cap,
        "exceeded": bool(exceeded),
    }
    if reset and reset > now:
        window["resetsAt"] = reset
    return window


def _parse_commandcode_monthly(credits, subscription, now):
    # 真实响应把额度字段放在顶层 credits 对象里；兼容旧的扁平 fixture。
    values = credits.get("credits")
    if not isinstance(values, dict):
        values = credits
    monthly = _finite_number(values.get("monthlyCredits"))
    purchased = _finite_number(values.get("purchasedCredits"))
    free = _finite_number(values.get("freeCredits"))

    def plan_id(value):
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None

    plan_raw = plan_id(subscription.get("planId")) or plan_id(values.get("planId"))
    plan_key = plan_raw.lower() if plan_raw else None
    plan_cap = COMMANDCODE_PLAN_MONTHLY_CREDITS.get(plan_key) if plan_key else None
    status = str(subscription.get("status") or "").strip().lower()
    if (status == "active" and plan_cap is not None
            and monthly is not None and purchased is not None and free is not None):
        total_remaining = (
            max(monthly, 0.0) + max(purchased, 0.0) + max(free, 0.0))
        total_pool = (
            max(float(plan_cap), monthly) + max(purchased, 0.0) + max(free, 0.0))
        if total_pool > 0:
            pct = (total_pool - total_remaining) / total_pool * 100.0
            pct = min(max(pct, 0.0), 100.0)
            entry = {
                "kind": "percent",
                "pct": pct,
                "exceeded": pct >= 100.0,
                "planId": plan_key,
            }
            # 订阅周期结束时间只在 active 且为有效未来时间时作为月度「月结时间」；
            # 它是当前订阅周期的结束/月结时刻，不声称下一次一定重置；缺失、
            # 无法解析或已过期都不展示，也不编造。
            period_end = parse_time(subscription.get("currentPeriodEnd"))
            if period_end > now:
                entry["resetsAt"] = period_end
            return entry
    if monthly is not None:
        return {"kind": "balance", "remaining": monthly}
    return None


def parse_commandcode(credits_payload, subscriptions_payload, now=None):
    """解析 credits / subscriptions 响应。窗口或月度都不可用时抛错，不编造 0%。"""
    credits = _commandcode_unwrap(credits_payload)
    if not isinstance(credits, dict):
        raise RuntimeError("接口返回异常")
    now_value = time.time() if now is None else float(now)
    limits = credits.get("windowLimits")
    if not isinstance(limits, dict):
        limits = {}
    parsed = {"fiveHour": None, "weekly": None}
    for key, _label in COMMANDCODE_WINDOWS:
        parsed[key] = _parse_commandcode_window(limits.get(key), now_value)
    subscription = _commandcode_subscription(subscriptions_payload)
    monthly = _parse_commandcode_monthly(credits, subscription, now_value)
    if monthly is None and not any(
            parsed.get(key) for key, _label in COMMANDCODE_WINDOWS):
        raise RuntimeError("没有可展示的额度")
    parsed["monthly"] = monthly
    parsed["error"] = None
    return parsed


def commandcode_service_name(cfg):
    section = cfg.get("commandcode") if isinstance(cfg, dict) else None
    name = section.get("keychainService") if isinstance(section, dict) else None
    if isinstance(name, str) and name.strip():
        return name.strip()
    return COMMANDCODE_KEYCHAIN_SERVICE


def read_commandcode_key(service):
    key = normalize_token(read_keychain_secret(service))
    if not key:
        raise CredentialError("密钥为空")
    return key


def _commandcode_get(url, key):
    headers = {
        "Authorization": "Bearer " + key,
        "Accept": "application/json",
        # 默认 Python-urllib UA 会被 Cloudflare 403，必须固定为应用 UA。
        "User-Agent": COMMANDCODE_USER_AGENT,
    }
    try:
        return http_json(url, headers=headers)
    except HttpStatusError as exc:
        if exc.status in (401, 403):
            raise CredentialError(
                "Command Code 密钥无效或已失效（HTTP %d）" % exc.status,
                status=exc.status)
        raise
    except ValueError:
        raise RuntimeError("Command Code 接口返回格式异常")


def fetch_commandcode_usage(key, request=None, now=None):
    request = request or _commandcode_get
    credits = request(COMMANDCODE_CREDITS_URL, key)
    subscriptions = request(COMMANDCODE_SUBSCRIPTIONS_URL, key)
    parsed = parse_commandcode(credits, subscriptions, now=now)
    parsed["ts"] = time.time()
    parsed["error"] = None
    parsed["credId"] = cred_id(key)
    return parsed


def fetch_commandcode(service):
    key = read_commandcode_key(service)
    return fetch_commandcode_usage(key)


def format_credits(value):
    number = _finite_number(value)
    if number is None:
        return "--"
    if number == 0:
        return "0"
    text = ("%.6f" % number).rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def commandcode_summary(parsed):
    parts = []
    if parsed.get("fiveHour"):
        parts.append("5小时 %.1f%%" % parsed["fiveHour"]["pct"])
    if parsed.get("weekly"):
        parts.append("周额度 %.1f%%" % parsed["weekly"]["pct"])
    monthly = parsed.get("monthly")
    if isinstance(monthly, dict):
        if monthly.get("kind") == "percent":
            parts.append("月度额度 %.1f%%" % monthly["pct"])
        elif monthly.get("kind") == "balance":
            parts.append("月度余额 %s" % format_credits(monthly.get("remaining")))
    return " · ".join(parts) if parts else "已连通，但没有额度数据"


def verify_commandcode_key(raw, request=None):
    """校验待配置的 API Key。只验证，不写 Keychain，不在返回值里回显密钥。"""
    key = normalize_token(raw)
    if not key:
        return {"ok": False, "error": "没有读到内容，请粘贴 API Key"}
    try:
        parsed = fetch_commandcode_usage(key, request=request)
    except (CredentialError, RuntimeError) as exc:
        return {"ok": False, "error": str(exc)}
    except Exception:
        return {"ok": False, "error": "验证失败，请检查网络后重试"}
    return {"ok": True, "summary": commandcode_summary(parsed)}


def commandcode_active_window(window, now=None):
    if not isinstance(window, dict):
        return None
    pct = _finite_number(window.get("pct"))
    if pct is None or pct < 0:
        return None
    now_value = time.time() if now is None else float(now)
    reset = _finite_number(window.get("resetsAt"))
    if reset is not None and reset > 0 and reset > now_value:
        return {
            "pct": min(pct, 100.0),
            "resetsAt": reset,
            "exceeded": window.get("exceeded") is True or pct >= 100.0,
        }
    # 没有活跃重置窗口时，只有真实 0% 的空闲窗口可展示（无重置时间行）；
    # used>0 的过期旧值仍隐藏。
    used = _finite_number(window.get("used"))
    if pct == 0.0 and used == 0.0:
        return {"pct": 0.0, "exceeded": False}
    return None


def commandcode_active_windows(data, now=None):
    if not isinstance(data, dict) or data.get("error"):
        return []
    now_value = time.time() if now is None else float(now)
    rows = []
    for key, label in COMMANDCODE_WINDOWS:
        window = commandcode_active_window(data.get(key), now_value)
        if window is not None:
            rows.append((key, label, window))
    return rows


def commandcode_trend_suppressed(window):
    """超限但未满 100% 的窗口跳过趋势预测；满 100% 保留「额度已用尽」语义。"""
    if not isinstance(window, dict) or window.get("exceeded") is not True:
        return False
    pct = _finite_number(window.get("pct"))
    return pct is not None and pct < 100.0


def normalize_source_order(raw):
    """只保留已知数据源，去重，缺的按默认顺序补在后面。"""
    ordered = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item in SOURCE_ORDER_DEFAULT and item not in ordered:
                ordered.append(item)
    for item in SOURCE_ORDER_DEFAULT:
        if item not in ordered:
            ordered.append(item)
    return ordered


def source_order(cfg):
    display = cfg.get("display") if isinstance(cfg, dict) else None
    raw = display.get("sourceOrder") if isinstance(display, dict) else None
    return normalize_source_order(raw)


def usage_panel_order(cfg):
    """用量面板子菜单没有 Antigravity，其余跟同一顺序。"""
    return [item for item in source_order(cfg) if item != "agy"]


def _column_source_id(column):
    label = column.get("label") or ""
    if label == "ChatGPT":
        return "codex"
    if label == "Claude":
        return "claude"
    if label == "Antigravity":
        return "agy"
    if label == "Cursor" or label.startswith("Cursor /"):
        return "cursor"
    if label == "DeepSeek":
        return "deepseek"
    if label in ("CommandCode", "Command Code"):
        return "commandcode"
    return None


def _reorder_columns(columns, order):
    rank = {key: index for index, key in enumerate(order)}
    indexed = list(enumerate(columns))
    indexed.sort(key=lambda item: (rank.get(_column_source_id(item[1]), len(rank)), item[0]))
    return [column for _, column in indexed]


def source_places(cfg, key, default=True):
    """返回 (菜单栏, 详情)。旧配置只有 enabled 时，两处跟着它。"""
    section = cfg.get(key) if isinstance(cfg, dict) else None
    if not isinstance(section, dict):
        section = {}
    fallback = bool(section["enabled"]) if "enabled" in section else default
    menu = bool(section["menu"]) if "menu" in section else fallback
    detail = bool(section["detail"]) if "detail" in section else fallback
    return menu, detail


def claude_service_name(cfg):
    section = cfg.get("claude") if isinstance(cfg, dict) else None
    name = section.get("keychainService") if isinstance(section, dict) else None
    if isinstance(name, str) and name.strip():
        return name.strip()
    return CLAUDE_KEYCHAIN_SERVICE


def _window_pct(window):
    if not isinstance(window, dict) or window.get("pct") is None:
        return None
    try:
        pct = float(window.get("pct"))
    except (TypeError, ValueError):
        return None
    if pct != pct or pct < 0 or pct in (float("inf"), float("-inf")):
        return None
    return pct


def claude_primary_pcts(claude):
    """菜单栏上展示的百分比。优先 5 小时和周额度；都没有时才退到模型或额外用量。"""
    if not isinstance(claude, dict) or claude.get("error"):
        return []
    pcts = []
    for key in ("session", "week"):
        pct = _window_pct(claude.get(key))
        if pct is not None:
            pcts.append(pct)
    if pcts:
        return pcts
    for model in claude.get("models") or []:
        pct = _window_pct(model)
        if pct is not None:
            pcts.append(pct)
        if len(pcts) == 2:
            break
    if pcts:
        return pcts
    extra = _window_pct(claude.get("extra"))
    return [] if extra is None else [extra]


def claude_column_value(pcts):
    if len(pcts) >= 2:
        return "%d%%\u200a/\u200a%d%%" % (int(round(pcts[0])), int(round(pcts[1])))
    if pcts:
        return "%d%%" % int(round(pcts[0]))
    return "--"


# --------------------------------------------------------------------------
# ChatGPT Codex（本地会话记录解析）
# --------------------------------------------------------------------------

def apply_reset_inference(codex):
    """重置推断：数据只在 Codex turn 结束时落盘，不实时。窗口重置时刻
    已过时用量必然已清零（重置即归 0），据此修正过期百分比——
    否则窗口刚重置后会一直显示旧值，直到下次 Codex 活动写入新数据。
    fetch 与缓存两条路径都要过这道修正。"""
    if not codex:
        return codex
    now = time.time()
    out = dict(codex)
    for pct_key, reset_key in (
            ("primaryPct", "primaryResetsAt"),
            ("secondaryPct", "secondaryResetsAt")):
        try:
            resets_at = int(out.get(reset_key) or 0)
        except (TypeError, ValueError):
            resets_at = 0
        out[reset_key] = resets_at
        if resets_at and now > resets_at:
            out[pct_key] = 0.0
    return out


def _epoch_from_iso(ts):
    if not isinstance(ts, str) or not ts:
        return None
    text = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def newest_codex_limits(files):
    """files 是 (mtime, path)，从新到旧。返回 (最新一份 rate_limits, 快照时间)。

    会话文件被续写时 mtime 会更新，里面的额度行可能还是旧的，
    不能见到第一个含额度的文件就停。文件的 mtime 不会早于它里面
    任何一行的写入时间；一旦 mtime 已经早于目前找到的额度时间，后面的更老。

    选取顺序沿用原有记录新旧逻辑：带合法时间戳的记录优先于缺失时间戳的记录；
    都缺时间戳时，同文件内以较晚读到的行为准，不同文件以文件 mtime 较新为准。
    mtime 只在「最终选中的记录缺时间戳」时用于补齐快照时间，不参与选行，
    否则同文件里先写的无时间戳旧行会被误判成最新。

    第二项是该记录的原始时间（epoch 秒），缺失时退回其文件 mtime；
    没有额度时返回 (None, None)。
    """
    best_epoch = None   # 选中记录的有效时间戳；缺失为 None
    best_rl = None
    best_mtime = None   # 选中记录所在文件的 mtime（仅缺时间戳时用于排序/兜底）
    best_order = None   # 同文件内后读到的行序号
    order = 0
    for mtime, path in files:
        if best_epoch is not None and mtime < best_epoch:
            break
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                for line in handle:
                    if '"rate_limits"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    limits = (obj.get("payload") or {}).get("rate_limits") or {}
                    if not (limits.get("primary")):
                        continue
                    order += 1
                    ts = obj.get("timestamp") or ""
                    epoch = _epoch_from_iso(ts)
                    if best_rl is None:
                        take = True
                    elif epoch is not None and best_epoch is not None:
                        # 两条都有合法时间戳：取时间更晚的
                        take = epoch > best_epoch
                    elif epoch is not None:
                        # 新记录有时间戳、旧的无：有时间戳的记录优先
                        take = True
                    elif best_epoch is not None:
                        # 新记录无时间戳、旧的有：保留旧的
                        take = False
                    elif mtime != best_mtime:
                        # 都缺时间戳且不同文件：文件 mtime 较新的优先
                        take = mtime > best_mtime
                    else:
                        # 同文件都缺时间戳：较晚读到的行为准
                        take = order > best_order
                    if take:
                        best_rl = limits
                        best_epoch = epoch
                        best_mtime = mtime
                        best_order = order
        except OSError:
            continue
    if best_rl is None:
        return None, None
    snapshot = best_epoch if best_epoch is not None else best_mtime
    return best_rl, snapshot


def fetch_codex():
    """扫描 ~/.codex/sessions 下最近修改的 rollout jsonl，
    取时间戳最新的一条有效 rate_limits（订阅登录直连时才非 null）。"""
    if not os.path.isdir(CODEX_SESSIONS_DIR):
        raise RuntimeError("未找到 ~/.codex/sessions，请确认已安装 Codex CLI")
    files = []
    for dirpath, _, filenames in os.walk(CODEX_SESSIONS_DIR):
        for name in filenames:
            if not name.endswith(".jsonl"):
                continue
            path = os.path.join(dirpath, name)
            try:
                files.append((os.path.getmtime(path), path))
            except OSError:
                continue
    if not files:
        raise RuntimeError("~/.codex/sessions 下没有会话记录")
    files.sort(reverse=True)
    best_rl, snapshot_epoch = newest_codex_limits(files[:30])
    if best_rl is None:
        raise RuntimeError("Codex 会话中没有额度数据（需 ChatGPT 订阅登录且直连）")

    primary = best_rl["primary"]
    secondary = best_rl.get("secondary") or {}
    return apply_reset_inference({
        "ts": time.time(),
        "snapshotAt": int(snapshot_epoch) if snapshot_epoch else 0,
        "primaryPct": float(primary.get("used_percent") or 0.0),
        "primaryResetsAt": int(primary.get("resets_at") or 0),
        "secondaryPct": float(secondary.get("used_percent") or 0.0),
        "secondaryResetsAt": int(secondary.get("resets_at") or 0),
    })


# --------------------------------------------------------------------------
# agy（官方 CLI 的 /usage，5 分钟一档）
# --------------------------------------------------------------------------

def apply_agy_reset(agy, now=None):
    """两次查询之间窗口重置了，已用百分比按归零显示。"""
    if not agy:
        return agy
    now = time.time() if now is None else now
    out = dict(agy)
    buckets = []
    for item in agy.get("buckets") or []:
        if not isinstance(item, dict):
            continue
        bucket = dict(item)
        try:
            resets_at = int(bucket.get("resetsAt") or 0)
        except (TypeError, ValueError):
            resets_at = 0
        bucket["resetsAt"] = resets_at
        if resets_at and now > resets_at and bucket.get("usedPct") is not None:
            bucket["usedPct"] = 0.0
        buckets.append(bucket)
    out["buckets"] = buckets
    return out


def _agy_reset_epoch(value):
    if not isinstance(value, str) or not value:
        return 0
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if parsed.tzinfo is None:
        return 0
    return int(parsed.timestamp())


def find_agy():
    """登录项的 PATH 只有系统目录。官方安装在 ~/.local/bin，Homebrew 在另外两处。"""
    candidates = []
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if directory:
            candidates.append(os.path.join(directory, "agy"))
    candidates.append(os.path.join(HOME, ".local", "bin", "agy"))
    candidates.extend(("/opt/homebrew/bin/agy", "/usr/local/bin/agy"))
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def parse_agy_usage(stdout, now=None):
    """解析 `agy --print /usage --output-format json`。不认识的桶丢掉。"""
    try:
        data = json.loads(stdout)
    except ValueError:
        raise RuntimeError("没有返回额度")
    if not isinstance(data, dict) or data.get("status") != "SUCCESS":
        raise RuntimeError("没有返回额度")
    command = data.get("command") if isinstance(data.get("command"), dict) else {}
    payload = command.get("data") if isinstance(command.get("data"), dict) else {}
    groups = payload.get("groups") if isinstance(payload.get("groups"), list) else []
    found = {}
    for group in groups:
        if not isinstance(group, dict):
            continue
        for bucket in group.get("buckets") or []:
            if not isinstance(bucket, dict):
                continue
            bucket_id = bucket.get("id")
            label = dict(AGY_LABELS).get(bucket_id)
            if not label:
                continue
            fraction = bucket.get("remaining_fraction")
            if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
                continue
            fraction = min(1.0, max(0.0, float(fraction)))
            item = {
                "id": bucket_id,
                "label": label,
                "usedPct": (1.0 - fraction) * 100.0,
            }
            resets_at = _agy_reset_epoch(bucket.get("reset_time"))
            if resets_at:
                item["resetsAt"] = resets_at
            found[bucket_id] = item
    buckets = [found[bucket_id] for bucket_id, _label in AGY_LABELS if bucket_id in found]
    if not buckets:
        raise RuntimeError("没有返回额度")
    return apply_agy_reset({"ts": time.time(), "buckets": buckets}, now)


def _stop_agy(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    proc.wait()


def _run_agy_usage(bin_path):
    env = dict(os.environ)
    env.pop("GEMINI_API_KEY", None)
    env.pop("GOOGLE_GEMINI_BASE_URL", None)
    env["AGY_CLI_DISABLE_AUTO_UPDATE"] = "true"
    proc = subprocess.Popen(
        [bin_path, "--print", "/usage", "--output-format", "json"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=HOME,
        start_new_session=True,
    )
    stdout = b""
    stderr = b""
    streams = [proc.stdout, proc.stderr]
    deadline = time.time() + AGY_TIMEOUT
    try:
        while streams:
            # 没登录时官方命令会打出登录链接并干等 60 秒。看到这行就停，链接不留下。
            if b"authentication required" in (stdout + stderr).lower():
                raise CredentialError("未登录")
            remaining = deadline - time.time()
            if remaining <= 0:
                raise RuntimeError("查询超时")
            ready, _, _ = select.select(streams, [], [], remaining)
            for stream in ready:
                chunk = os.read(stream.fileno(), 65536)
                if not chunk:
                    streams.remove(stream)
                elif stream is proc.stdout:
                    stdout += chunk
                else:
                    stderr += chunk
        if b"authentication required" in (stdout + stderr).lower():
            raise CredentialError("未登录")
        proc.wait(timeout=max(0.0, deadline - time.time()))
    except subprocess.TimeoutExpired:
        raise RuntimeError("查询超时")
    finally:
        if proc.poll() is None:
            _stop_agy(proc)
        proc.stdout.close()
        proc.stderr.close()
    if proc.returncode != 0:
        raise RuntimeError("没有返回额度")
    return stdout.decode("utf-8", "replace")


def fetch_agy(run=None):
    if run is None:
        bin_path = find_agy()
        if not bin_path:
            raise RuntimeError("未安装")
        run = lambda: _run_agy_usage(bin_path)
    return parse_agy_usage(run())


# --------------------------------------------------------------------------
# 格式化
# --------------------------------------------------------------------------

def level(pct, warn, danger):
    if pct >= danger:
        return "danger"
    if pct >= warn:
        return "warn"
    return "ok"


def deepseek_balance_state(deepseek, low_balance):
    """DeepSeek 要不要标红。通知和菜单栏共用，避免两套比较。

    返回 (low, unavailable)。余额等于阈值算低。
    total 为空或解析不了时不算低；available 不是 false 时不算不可用。
    """
    unavailable = bool(deepseek) and deepseek.get("available") is False
    low = False
    if deepseek and deepseek.get("total"):
        try:
            low = float(deepseek["total"]) <= float(low_balance)
        except (TypeError, ValueError):
            low = False
    return low, unavailable


def meter_geometry(pct, cells):
    """细进度轨要画的百分比和宽度（pt）。

    一格仍对应设置里的「进度条格数」，只是不再排成整行方块字符。
    格数 <= 0 时不带进度：调用方留下的文字和 tab 原样不动。
    """
    try:
        count = int(cells)
        value = float(pct)
    except (TypeError, ValueError):
        return None
    if count <= 0:
        return None
    value = max(0.0, min(100.0, value))
    return {"progress": value, "meter": count * METER_CELL_PT}


def currency_symbol(code):
    return "\u00a5" if (code or "").upper() == "CNY" else "$"


def fmt_clock(epoch):
    if not epoch:
        return "--"
    return datetime.fromtimestamp(epoch).strftime("%m/%d %H:%M")


def countdown(ms_end, with_minutes=True):
    """距重置的剩余时长（纯时长，不含"重置"字样，上下文由调用方补）。
    with_minutes=False 时超 1 天只到小时（ChatGPT 合并行用，控制菜单宽度）；
    默认带分钟（Cursor 独立行，宽度无压力）。"""
    if not ms_end:
        return ""
    delta = ms_end / 1000.0 - time.time()
    if delta <= 0:
        return "已重置"
    days = int(delta // 86400)
    hours = int((delta % 86400) // 3600)
    minutes = int((delta % 3600) // 60)
    if days > 0:
        if not with_minutes:
            return "%d 天 %d 小时" % (days, hours)
        return "%d 天 %d 小时 %d 分钟" % (days, hours, minutes)
    if hours > 0:
        return "%d 小时 %d 分钟" % (hours, minutes)
    return "%d 分钟" % max(1, minutes)


def text_width(s, size):
    """非等宽字号下的宽度估算：CJK = 1em（苹方方块字准确值），
    数字/字母 ≈ 0.6em（SF Pro），空格/标点 ≈ 0.3em。
    用于计算右对齐停靠位，防叠字。"""
    width = 0.0
    for ch in s:
        if ord(ch) > 0x2E80:
            width += size
        elif ch.isalnum():
            width += size * 0.6
        else:
            width += size * 0.3
    return width


# --------------------------------------------------------------------------
# 本地用量历史与预计耗尽
# --------------------------------------------------------------------------

HISTORY_VERSION = 1
HISTORY_SOURCES = ("codex", "claude", "agy", "cursor", "deepseek", "commandcode")
# 每个数据源单独一个文件；按系列存当前计费窗口的点。
# 容量与过期都在每次写入时清理：每个系列最多保留最近 240 点，最多 32 个系列，
# 超过 7 天的点丢弃。读取展示时也按同样的上限过滤。
HISTORY_RETENTION_SECONDS = 7 * 24 * 3600
HISTORY_MAX_POINTS_PER_SERIES = 240
HISTORY_MAX_SERIES_PER_SOURCE = 32
HISTORY_RESET_SLACK_SECONDS = 300
# 预计耗尽至少需要 2 个样本且跨度达到 5 分钟；最近 1 小时有足够样本时优先用近 1 小时。
HISTORY_MIN_SAMPLES = 2
HISTORY_MIN_SPAN_SECONDS = 5 * 60
HISTORY_RATE_WINDOW_SECONDS = 60 * 60
HISTORY_CHART_POINTS = 24


def _finite_number(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _normalize_history_reset(value):
    number = _finite_number(value)
    if number is None or number <= 0:
        return 0
    nearest = round(number)
    if abs(number - nearest) < 1e-6 and abs(nearest) <= 2 ** 53:
        return int(nearest)
    return number


def _same_history_reset(left, right):
    left = _normalize_history_reset(left)
    right = _normalize_history_reset(right)
    if left == 0 or right == 0:
        return left == right
    return abs(float(left) - float(right)) <= HISTORY_RESET_SLACK_SECONDS


def _claude_model_series_key(model):
    raw = model.get("key") if isinstance(model, dict) else None
    if isinstance(raw, str) and raw.strip():
        return "model:" + raw.strip()[:128]
    label = model.get("label") if isinstance(model, dict) else None
    return "model:" + _clean_label(label, "模型")[:64]


def _agy_bucket_series_key(bucket):
    raw = bucket.get("id") if isinstance(bucket, dict) else None
    if not (isinstance(raw, str) and raw.strip()):
        raw = bucket.get("label") if isinstance(bucket, dict) else None
    return "bucket:" + _clean_label(raw, "bucket")[:64]


def _clean_history_point(point):
    if not isinstance(point, (list, tuple)) or len(point) < 2:
        return None
    ts = _finite_number(point[0])
    value = _finite_number(point[1])
    if ts is None or value is None:
        return None
    return [ts, value]


def _merge_history_points(existing, extra=None):
    points = []
    for item in existing or []:
        clean = _clean_history_point(item)
        if clean is not None:
            points.append(clean)
    if extra is not None:
        clean_extra = _clean_history_point(extra)
        if clean_extra is not None:
            points.append(clean_extra)
    points.sort(key=lambda pair: pair[0])
    merged = []
    for ts, value in points:
        if merged and merged[-1][0] == ts:
            merged[-1] = [ts, value]
        else:
            merged.append([ts, value])
    if len(merged) > HISTORY_MAX_POINTS_PER_SERIES:
        merged = merged[-HISTORY_MAX_POINTS_PER_SERIES:]
    return merged


def cleanup_history_document(doc, now=None, source=None):
    """清理损坏项、过期点和空系列，并把容量收在常量范围内。"""
    source_name = source
    if not isinstance(source_name, str) or not source_name:
        source_name = doc.get("source") if isinstance(doc, dict) else ""
    if not isinstance(source_name, str):
        source_name = ""
    raw_series = doc.get("series") if isinstance(doc, dict) else None
    if not isinstance(raw_series, dict):
        raw_series = {}
    cutoff = None
    now_value = _finite_number(now)
    if now_value is not None:
        cutoff = now_value - HISTORY_RETENTION_SECONDS
    kept = []
    for key, entry in raw_series.items():
        if not isinstance(key, str) or not key or not isinstance(entry, dict):
            continue
        kind = entry.get("kind")
        if kind not in ("percent", "balance"):
            continue
        points = _merge_history_points(entry.get("points"))
        if cutoff is not None:
            points = [point for point in points if point[0] >= cutoff]
        if not points:
            continue
        series = {
            "kind": kind,
            "reset": _normalize_history_reset(entry.get("reset")),
            "points": points,
        }
        if kind == "balance":
            currency = entry.get("currency")
            if isinstance(currency, str) and currency.strip():
                series["currency"] = currency.strip().upper()
        kept.append((key, points[-1][0], series))
    if len(kept) > HISTORY_MAX_SERIES_PER_SOURCE:
        kept.sort(key=lambda item: item[1], reverse=True)
        kept = kept[:HISTORY_MAX_SERIES_PER_SOURCE]
    kept.sort(key=lambda item: item[0])
    return {
        "version": HISTORY_VERSION,
        "source": source_name,
        "series": {key: series for key, _latest, series in kept},
    }


def history_path(source, history_dir=None):
    if source not in HISTORY_SOURCES:
        raise ValueError("unknown history source: %s" % source)
    return os.path.join(history_dir or HISTORY_DIR, source + ".json")


def _read_history_document(source, history_dir=None):
    doc = {"version": HISTORY_VERSION, "source": source, "series": {}}
    try:
        with open(history_path(source, history_dir), "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except Exception:
        return doc
    if not isinstance(raw, dict):
        return doc
    return cleanup_history_document(raw, now=None, source=source)


def load_history(source, now=None, history_dir=None):
    doc = _read_history_document(source, history_dir=history_dir)
    if now is None:
        return doc
    return cleanup_history_document(doc, now=now, source=source)


def save_history_document(source, doc, history_dir=None):
    path = history_path(source, history_dir)
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def append_history_samples(source, metrics, ts, history_dir=None):
    sample_ts = _finite_number(ts)
    if sample_ts is None or not isinstance(metrics, dict) or not metrics:
        return None
    doc = _read_history_document(source, history_dir=history_dir)
    series_map = doc.get("series") if isinstance(doc.get("series"), dict) else {}
    touched = False
    for key, metric in metrics.items():
        if not isinstance(key, str) or not key or not isinstance(metric, dict):
            continue
        kind = metric.get("kind")
        if kind not in ("percent", "balance"):
            continue
        value = _finite_number(metric.get("value"))
        if value is None:
            continue
        reset = _normalize_history_reset(metric.get("reset"))
        existing = series_map.get(key)
        if not isinstance(existing, dict):
            existing = None
        if existing is not None and (
                existing.get("kind") != kind
                or not _same_history_reset(existing.get("reset"), reset)):
            existing = None
        points = _merge_history_points(
            existing.get("points") if existing else None, [sample_ts, value])
        series = {"kind": kind, "reset": reset, "points": points}
        if kind == "balance":
            currency = metric.get("currency")
            if isinstance(currency, str) and currency.strip():
                series["currency"] = currency.strip().upper()
            elif existing and isinstance(existing.get("currency"), str):
                series["currency"] = existing["currency"]
        series_map[key] = series
        touched = True
    if not touched:
        return None
    reference = sample_ts
    for entry in series_map.values():
        if not isinstance(entry, dict):
            continue
        points = entry.get("points") or []
        if points:
            latest = _finite_number(points[-1][0] if isinstance(points[-1], (list, tuple)) else None)
            if latest is not None and latest > reference:
                reference = latest
    doc = cleanup_history_document(
        {"version": HISTORY_VERSION, "source": source, "series": series_map},
        now=reference, source=source)
    save_history_document(source, doc, history_dir=history_dir)
    return doc


def _percent_metric(value, reset):
    return {"kind": "percent", "value": float(value), "reset": reset}


def collect_history_metrics(source, data, now=None):
    """把一次成功取数结果收成按系列区分的指标，供历史追加和展示映射共用。"""
    if source not in HISTORY_SOURCES or not isinstance(data, dict):
        return {}
    if data.get("error"):
        return {}
    ts = _finite_number(now)
    if ts is None:
        ts = time.time()
    out = {}
    if source == "codex":
        for key, pct_key, reset_key in (
                ("primary", "primaryPct", "primaryResetsAt"),
                ("secondary", "secondaryPct", "secondaryResetsAt")):
            value = _finite_number(data.get(pct_key))
            if value is None or value < 0:
                continue
            reset = _normalize_history_reset(data.get(reset_key))
            if reset and reset <= ts:
                continue
            out[key] = _percent_metric(value, reset)
    elif source == "claude":
        for key, field in (("session", "session"), ("week", "week"), ("extra", "extra")):
            window = data.get(field)
            pct = _window_pct(window) if isinstance(window, dict) else None
            if pct is None:
                continue
            reset = _normalize_history_reset(parse_time(window.get("resetsAt")))
            if reset and reset <= ts:
                continue
            out[key] = _percent_metric(pct, reset)
        for model in data.get("models") or []:
            if not isinstance(model, dict):
                continue
            pct = _window_pct(model)
            if pct is None:
                continue
            reset = _normalize_history_reset(parse_time(model.get("resetsAt")))
            if reset and reset <= ts:
                continue
            out[_claude_model_series_key(model)] = _percent_metric(pct, reset)
    elif source == "agy":
        for bucket in data.get("buckets") or []:
            if not isinstance(bucket, dict):
                continue
            value = _finite_number(bucket.get("usedPct"))
            if value is None or value < 0:
                continue
            reset = _normalize_history_reset(bucket.get("resetsAt"))
            if reset and reset <= ts:
                continue
            out[_agy_bucket_series_key(bucket)] = _percent_metric(value, reset)
    elif source == "cursor":
        cycle_reset = _normalize_history_reset(parse_time(data.get("cycleEnd")))
        cycle_expired = bool(cycle_reset and cycle_reset <= ts)
        for key, field in (("models", "modelsPct"), ("other", "otherPct"), ("total", "totalPct")):
            value = _finite_number(data.get(field))
            if value is None or value < 0 or cycle_expired:
                continue
            out[key] = _percent_metric(value, cycle_reset)
        grok = data.get("grok")
        if isinstance(grok, dict):
            value = _finite_number(grok.get("pct"))
            reset = _normalize_history_reset(parse_time(grok.get("resetsAt")))
            if value is not None and value >= 0 and not (reset and reset <= ts):
                out["grok"] = _percent_metric(value, reset)
    elif source == "deepseek":
        total = _finite_number(data.get("total"))
        if total is None or total < 0:
            return {}
        currency = data.get("currency")
        metric = {"kind": "balance", "value": total, "reset": 0}
        if isinstance(currency, str) and currency.strip():
            metric["currency"] = currency.strip().upper()
        out["balance"] = metric
    elif source == "commandcode":
        # 只记录 5 小时 / 每周窗口；月度额度和回退余额不进入本地趋势。
        for key, _label in COMMANDCODE_WINDOWS:
            window = commandcode_active_window(data.get(key), ts)
            if window is None:
                continue
            reset = _normalize_history_reset(window.get("resetsAt"))
            if reset <= 0 or reset <= ts:
                continue
            out[key] = _percent_metric(window["pct"], reset)
    return out


def record_histories(cfg, fetched, now, history_dir=None):
    """按当前开关把各源成功取数写入各自历史；单源失败只记 False，不抛错。"""
    results = {}
    if not isinstance(fetched, dict):
        return results
    for source in HISTORY_SOURCES:
        data = fetched.get(source)
        if not isinstance(data, dict):
            continue
        try:
            menu, detail = source_places(
                cfg, source, default=(source not in ("agy", "commandcode")))
            if not (menu or detail):
                continue
            metrics = collect_history_metrics(source, data, now)
            if not metrics:
                continue
            append_history_samples(source, metrics, now, history_dir=history_dir)
            results[source] = True
        except Exception:
            results[source] = False
    return results


def _enough_history_samples(points):
    return (
        len(points) >= HISTORY_MIN_SAMPLES
        and points[-1][0] - points[0][0] >= HISTORY_MIN_SPAN_SECONDS
    )


def _select_history_rate_points(points, now):
    recent = [point for point in points if point[0] >= now - HISTORY_RATE_WINDOW_SECONDS]
    if _enough_history_samples(recent):
        return recent
    if _enough_history_samples(points):
        return points
    return recent if recent else points


def trend_summary(kind, points, reset_at, now, currency=None):
    """按速度估算耗尽时间。样本不足时只返回 insufficient，不给出数字。"""
    now_value = _finite_number(now)
    if now_value is None:
        now_value = time.time()
    reset = _normalize_history_reset(reset_at)
    merged = _merge_history_points(points)
    chosen = _select_history_rate_points(merged, now_value)
    span = chosen[-1][0] - chosen[0][0] if len(chosen) >= 2 else 0.0
    values = [round(float(point[1]), 6) for point in chosen[-HISTORY_CHART_POINTS:]]
    summary = {
        "kind": kind,
        "latest": merged[-1][1] if merged else None,
        "sampleCount": len(chosen),
        "spanSeconds": span,
        "values": values,
        "remainingSeconds": (reset - now_value) if reset > 0 else None,
    }
    if kind == "balance":
        currency = currency if isinstance(currency, str) and currency.strip() else "USD"
        summary["currency"] = currency.strip().upper()
    if reset > 0 and reset <= now_value:
        summary.update({
            "status": "reset",
            "slopePerHour": None,
            "secondsToExhaust": None,
            "enough": False,
        })
        return summary
    if not _enough_history_samples(chosen):
        summary.update({
            "status": "insufficient",
            "slopePerHour": None,
            "secondsToExhaust": None,
            "enough": None,
        })
        return summary
    first_ts, first_value = chosen[0]
    last_ts, last_value = chosen[-1]
    slope = (last_value - first_value) / (last_ts - first_ts)
    slope_per_hour = slope * 3600.0
    remaining_reset = summary["remainingSeconds"]
    if kind == "balance":
        if last_value <= 0:
            summary.update({
                "status": "empty",
                "slopePerHour": slope_per_hour,
                "secondsToExhaust": 0.0,
                "enough": False,
            })
            return summary
        if slope < 0:
            summary.update({
                "status": "deplete",
                "slopePerHour": slope_per_hour,
                "secondsToExhaust": last_value / (-slope),
                "enough": False,
            })
            return summary
        summary.update({
            "status": "stable",
            "slopePerHour": slope_per_hour,
            "secondsToExhaust": None,
            "enough": None,
        })
        return summary
    if last_value >= 100.0:
        summary.update({
            "status": "exhausted",
            "slopePerHour": slope_per_hour,
            "secondsToExhaust": 0.0,
            "enough": False,
        })
        return summary
    if slope <= 0:
        summary.update({
            "status": "flat",
            "slopePerHour": slope_per_hour,
            "secondsToExhaust": None,
            "enough": True if remaining_reset is not None else None,
        })
        return summary
    seconds = (100.0 - last_value) / slope
    enough = False
    if remaining_reset is not None:
        # 刚好在重置时刻到 100% 也算本窗口够用。
        enough = seconds >= remaining_reset - 1e-6
    summary.update({
        "status": "enough" if enough else "deplete",
        "slopePerHour": slope_per_hour,
        "secondsToExhaust": seconds,
        "enough": enough if remaining_reset is not None else None,
    })
    return summary


def format_duration(seconds):
    number = _finite_number(seconds)
    if number is None or number < 60:
        return "不足 1 分钟"
    days = int(number // 86400)
    hours = int((number % 86400) // 3600)
    minutes = int((number % 3600) // 60)
    if days > 0:
        return "%d 天 %d 小时" % (days, hours) if hours else "%d 天" % days
    if hours > 0:
        return "%d 小时 %d 分钟" % (hours, minutes) if minutes else "%d 小时" % hours
    return "%d 分钟" % max(1, minutes)


def format_trend_text(summary):
    if not isinstance(summary, dict):
        return None
    status = summary.get("status")
    kind = summary.get("kind")
    if kind == "balance":
        if status == "empty":
            return "余额已用尽"
        if status == "deplete":
            return "预计剩余 %s" % format_duration(summary.get("secondsToExhaust"))
        return None
    if kind == "percent":
        if status == "exhausted":
            return "额度已用尽"
        if status == "enough":
            return "本窗口够用"
        if status == "flat":
            if summary.get("enough"):
                return "本窗口够用"
            return None
        if status == "deplete":
            return "预计剩余 %s" % format_duration(summary.get("secondsToExhaust"))
    return None


def build_trends(cfg, data_by_source, now, history_dir=None):
    """读取本地历史，给当前展示指标生成趋势摘要；读失败或无历史只跳过该源。"""
    trends = {}
    if not isinstance(data_by_source, dict):
        return trends
    for source in HISTORY_SOURCES:
        data = data_by_source.get(source)
        if not isinstance(data, dict) or data.get("error"):
            continue
        try:
            menu, detail = source_places(
                cfg, source, default=(source not in ("agy", "commandcode")))
            if not detail:
                continue
            metrics = collect_history_metrics(source, data, now)
            if not metrics:
                continue
            doc = load_history(source, now=now, history_dir=history_dir)
            series_map = doc.get("series") if isinstance(doc.get("series"), dict) else {}
            summaries = {}
            for key, metric in metrics.items():
                if (source == "commandcode"
                        and commandcode_trend_suppressed(data.get(key))):
                    # 官方 marked 超限时速度预测会与危险色矛盾，直接跳过该窗口。
                    continue
                series = series_map.get(key)
                if not isinstance(series, dict) or series.get("kind") != metric.get("kind"):
                    continue
                if not _same_history_reset(series.get("reset"), metric.get("reset")):
                    continue
                points = series.get("points") if isinstance(series.get("points"), list) else []
                summaries[key] = trend_summary(
                    metric["kind"], points, metric.get("reset"), now,
                    currency=metric.get("currency") or series.get("currency"))
            if summaries:
                trends[source] = summaries
        except Exception:
            continue
    return trends


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------

def parse_retry_after(header_value, now=None):
    """解析 Retry-After 头（非负整数秒或 HTTP 日期），返回冷却秒数；非法返回 None。"""
    if header_value is None:
        return None
    text = str(header_value).strip()
    if not text:
        return None
    if text.isascii() and text.isdigit():
        return float(int(text))
    try:
        parsed = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    now = time.time() if now is None else float(now)
    delta = parsed.timestamp() - now
    if not math.isfinite(delta):
        return None
    return max(0.0, delta)


def compute_backoff_seconds(count, retry_after=None, now=None):
    """429 指数退避（15m → 30m → 60m 封顶）；含合法 Retry-After 时取较大值并封顶 60m。"""
    step = max(1, int(count))
    delay = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * (2 ** min(step - 1, 10)))
    parsed = parse_retry_after(retry_after, now=now)
    if parsed is not None:
        delay = max(delay, parsed)
    return min(float(BACKOFF_MAX_SECONDS), float(delay))


def _guardrails_entry(state, key):
    if not isinstance(state, dict):
        return None
    guardrails = state.get("guardrails")
    if not isinstance(guardrails, dict):
        return None
    entry = guardrails.get(key)
    return entry if isinstance(entry, dict) else None


def _read_circuit(state, key):
    entry = _guardrails_entry(state, key)
    circuit = entry.get("circuit") if entry else None
    if not isinstance(circuit, dict):
        return None
    status = circuit.get("status")
    cid = circuit.get("credId")
    error = circuit.get("error")
    if isinstance(status, bool) or status not in (401, 403):
        return None
    if not isinstance(cid, str) or not cid:
        return None
    if not isinstance(error, str) or not error:
        return None
    return {"status": status, "credId": cid, "error": error}


def _read_backoff(state, key):
    entry = _guardrails_entry(state, key)
    backoff = entry.get("backoff") if entry else None
    if not isinstance(backoff, dict):
        return None
    count = backoff.get("count")
    until = backoff.get("until")
    error = backoff.get("error")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        return None
    if isinstance(until, bool) or not isinstance(until, (int, float)) or not math.isfinite(until):
        return None
    if not isinstance(error, str) or not error:
        error = "HTTP 429"
    return {"count": count, "until": float(until), "error": error}


def _ensure_guardrails_entry(state, key):
    guardrails = state.get("guardrails")
    if not isinstance(guardrails, dict):
        guardrails = {}
        state["guardrails"] = guardrails
    entry = guardrails.get(key)
    if not isinstance(entry, dict):
        entry = {}
        guardrails[key] = entry
    return entry


def _cleanup_guardrails_entry(state, key):
    guardrails = state.get("guardrails")
    if not isinstance(guardrails, dict):
        return
    entry = guardrails.get(key)
    if isinstance(entry, dict) and not entry:
        guardrails.pop(key, None)
    if not guardrails:
        state.pop("guardrails", None)


def _set_circuit(state, key, status, cid, error, now):
    entry = _ensure_guardrails_entry(state, key)
    entry["circuit"] = {
        "status": int(status),
        "credId": cid,
        "error": error,
        "ts": now,
    }


def _clear_circuit(state, key):
    entry = _guardrails_entry(state, key)
    if entry is not None:
        entry.pop("circuit", None)
        _cleanup_guardrails_entry(state, key)


def _set_backoff(state, key, count, until, error, now):
    entry = _ensure_guardrails_entry(state, key)
    entry["backoff"] = {
        "count": int(count),
        "until": float(until),
        "error": error,
        "ts": now,
    }


def _clear_backoff(state, key):
    entry = _guardrails_entry(state, key)
    if entry is not None:
        entry.pop("backoff", None)
        _cleanup_guardrails_entry(state, key)


def resolve(enabled, fetcher, cached, fresh):
    """返回 (data, error, stale, drop_cache)。fresh 由调用方按该 provider 的 TTL 判断。

    凭证类错误（未配置 / 已失效）不降级，并要求丢掉旧缓存：否则 TTL 内下一轮
    仍会把上一次成功的数字当成本次结果。网络失败才保留缓存并标 stale。
    """
    if not enabled:
        return None, None, False, False
    if fresh and cached:
        return cached, None, False, False
    try:
        return fetcher(), None, False, False
    except CredentialError as exc:
        return None, str(exc), False, True
    except Exception as exc:
        if cached:
            return cached, str(exc), True, False
        return None, str(exc), False, False


def skipped_result(cached, *errors):
    """手动防连点命中时跳过远程请求：优先保留成功缓存，并保留上次错误提示。

    若既有成功缓存又存在上次错误（如上一次手动刷新超时降级），必须继续返回
    stale=True 与错误文本，避免连点把「数据为缓存值（刷新失败）」洗白成正常。
    返回 (data, error, stale, drop)，与 resolve_guarded / resolve 一致。
    """
    first_error = None
    for error in errors:
        if error:
            first_error = str(error)
            break
    if isinstance(cached, dict) and not cached.get("error"):
        if first_error:
            return cached, first_error, True, False
        return cached, None, False, False
    if isinstance(cached, dict) and cached.get("error"):
        return None, cached["error"], False, False
    if first_error:
        return None, first_error, False, False
    return None, None, False, False


def read_last_error(raw_entry, current_cid=None):
    """读取 lastErrors 里的错误文本。若绑定了 credId，仅在仍为同一凭据时生效。"""
    if isinstance(raw_entry, dict):
        msg = raw_entry.get("error")
        if not msg:
            return None
        if "credId" in raw_entry and raw_entry.get("credId") != current_cid:
            return None
        return str(msg)
    if isinstance(raw_entry, str) and raw_entry:
        return raw_entry
    return None


def update_last_errors(last_errors, entries, skip_network=False):
    """更新持久化错误映射：防连点跳过与 TTL 缓存命中均不修改；仅真实取数成功才清除。"""
    if skip_network:
        return
    for entry in entries:
        if len(entry) == 6:
            key, data, err, stale, cache_hit, cred_id = entry
            has_cred_id = True
        else:
            key, data, err, stale, cache_hit = entry
            cred_id = None
            has_cred_id = False
        if err:
            if has_cred_id:
                last_errors[key] = {"error": str(err), "credId": cred_id}
            else:
                last_errors[key] = err
        elif not cache_hit and not stale and data is not None and not data.get("error"):
            last_errors.pop(key, None)


def resolve_guarded(key, enabled, fetcher, cached, fresh, state,
                    current_cid=None, manual=False, now=None, skip_fetch=False,
                    last_error=None):
    """网络数据源取数：带 401/403 同凭据熔断与 429 指数退避，并就地更新 state。

    skip_fetch=True 用于手动刷新命中 10 秒防连点：不发远程请求，直接返回
    已有缓存或上次错误提示（last_error 为上一次持久化的错误）。
    """
    if not enabled:
        return None, None, False, False

    now = time.time() if now is None else float(now)
    # 手动刷新必须真正重取：绕过普通缓存 TTL。熔断/退避另在下方处理，
    # 这里只保证「没有熔断或退避时」也不会命中 is_fresh 直接返回旧值。
    if manual:
        fresh = False
    cached = cached if isinstance(cached, dict) else None
    fallback_cached = cached
    if (fallback_cached and (fallback_cached.get("error") or (
            current_cid is not None and fallback_cached.get("credId")
            and fallback_cached.get("credId") != current_cid))):
        fallback_cached = None

    circuit = _read_circuit(state, key)
    backoff = _read_backoff(state, key)

    if skip_fetch:
        # 防连点：不碰熔断/退避状态，也不发请求，只回显同凭据的已有结果。
        effective_cached_error = None
        if isinstance(cached, dict) and cached.get("error"):
            cached_cid = cached.get("credId")
            if not cached_cid or cached_cid == current_cid:
                effective_cached_error = cached.get("error")
        effective_last_error = read_last_error(last_error, current_cid=current_cid)
        effective_circuit_error = (
            circuit["error"]
            if circuit and current_cid is not None and circuit.get("credId") == current_cid
            else None
        )
        return skipped_result(
            fallback_cached,
            effective_cached_error,
            effective_last_error,
            effective_circuit_error,
            backoff["error"] if backoff else None)

    if circuit is not None:
        if current_cid is None or current_cid != circuit["credId"]:
            _clear_circuit(state, key)
            circuit = None
        elif manual:
            _clear_circuit(state, key)
            circuit = None
            fresh = False
        else:
            if fallback_cached:
                return fallback_cached, circuit["error"], True, False
            return None, circuit["error"], False, False

    if backoff is not None and now < backoff["until"]:
        if manual:
            fresh = False
        else:
            if fallback_cached:
                return fallback_cached, backoff["error"], True, False
            return None, backoff["error"], False, False

    if fresh and cached:
        return cached, None, False, False

    try:
        data = fetcher()
    except CredentialError as exc:
        status = getattr(exc, "status", None)
        if status in (401, 403) and current_cid:
            _set_circuit(state, key, status, current_cid, str(exc), now)
            _clear_backoff(state, key)
        return None, str(exc), False, True
    except Exception as exc:
        status = getattr(exc, "status", None)
        if status in (401, 403) and current_cid:
            _set_circuit(state, key, status, current_cid, str(exc), now)
            _clear_backoff(state, key)
        elif status == 429:
            prev_count = backoff["count"] if backoff is not None else 0
            count = prev_count + 1
            delay = compute_backoff_seconds(
                count, getattr(exc, "retry_after", None), now=now)
            _set_backoff(state, key, count, now + delay, str(exc), now)
        if fallback_cached:
            return fallback_cached, str(exc), True, False
        return None, str(exc), False, False

    _clear_circuit(state, key)
    _clear_backoff(state, key)
    return data, None, False, False


def manual_throttled(state, now):
    """手动刷新防连点：距上次实际手动取数在 [0, MANUAL_THROTTLE_SECONDS) 秒内返回 True。

    只拦网络类数据源（Cursor / DeepSeek / Claude / Antigravity）的重复请求；
    ChatGPT 读本地文件，成本≈0，每次手动刷新都要重扫，不受此限。

    系统时钟回拨会让 manualTs 落在未来，或 state 里出现 inf/nan；这类非有限
    或负差值一律视为未节流，避免手动刷新被永久锁死。
    """
    if not isinstance(state, dict):
        return False
    try:
        last = float(state.get("manualTs") or 0)
    except (TypeError, ValueError):
        return False
    try:
        now = float(now)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(last) or not math.isfinite(now):
        return False
    delta = now - last
    return 0 <= delta < MANUAL_THROTTLE_SECONDS


def network_manual_skip(manual, state, now):
    """把 --manual 拆成 (manual_network, skip_network)。

    manual_network=True 表示本次手动刷新可以真正重取网络数据源；
    skip_network=True 表示命中 10 秒防连点，网络类数据源必须跳过远程请求。
    ChatGPT 不在这个判断里，手动时始终重扫本地。
    """
    if not manual:
        return False, False
    if manual_throttled(state, now):
        return False, True
    return True, False


# --------------------------------------------------------------------------
# JSON 输出（供原生菜单栏 App 消费）
# --------------------------------------------------------------------------


def latest_ts(*sources):
    """最新一份成功数据的写入时间（秒）。没有成功数据时返回 None。

    DeepSeek 把「未配置密钥」也以成功结果落盘（含 ts），但那不是一次
    数据更新；只计入真正拿到余额的记录。
    """
    stamps = [
        float(item.get("ts") or 0)
        for item in sources
        if item and item.get("error") is None
    ]
    return max(stamps) if stamps else None


def short_reason(text):
    """把错误文案压成一行短标签：去掉数据源名字前缀，并截到括号或分句之前。

    用于「xxx 不可用 · 未配置 token」这类标题行——保留诊断信息但不占一整行。
    """
    text = (text or "").strip()
    # 去掉数据源名字：避免「Cursor 不可用 · 未配置 Cursor token」这种重复
    text = text.replace("Cursor ", "").replace("DeepSeek ", "").replace("Claude ", "")
    text = text.replace("Antigravity ", "").replace("Command Code ", "")
    for sep in ("（", "(", "：", "，"):
        if sep in text:
            text = text.split(sep)[0]
    return text.strip() or "不可用"


def credential_status_entry(service, has_cred=None, err=None, data=None,
                            circuit=None, current_cid=None):
    """归类单数据源凭据状态：missing（未配置）/ invalid（鉴权失效 401·403）/ configured（正常或网络临时异常）。"""
    if has_cred is False:
        status = "missing"
    else:
        msg = err or ((data or {}).get("error") if isinstance(data, dict) else None) or ""
        if "未配置" in msg or "密钥为空" in msg:
            status = "missing"
        elif (
            circuit is not None
            and circuit.get("status") in (401, 403)
            and (current_cid is None or circuit.get("credId") == current_cid)
        ):
            status = "invalid"
        elif any(token in msg for token in ("401", "403", "密钥已失效", "token 已失效", "已过期")):
            status = "invalid"
        else:
            status = "configured"
    return {"status": status, "service": service}


def build_credential_states(cfg, cursor=None, cursor_err=None,
                            deepseek=None, deepseek_err=None,
                            claude=None, claude_err=None,
                            cred_ids=None, state=None,
                            commandcode=None, commandcode_err=None):
    """按数据源输出显式凭据状态，与是否勾选「详情」无关。"""
    cred_ids = cred_ids or {}
    ds_service = cfg["deepseek"]["keychainService"]
    cl_service = claude_service_name(cfg)
    cc_service = commandcode_service_name(cfg)
    specs = (
        ("claude", cl_service, claude_err, claude),
        ("cursor", CURSOR_TOKEN_SERVICE, cursor_err, cursor),
        ("deepseek", ds_service, deepseek_err, deepseek),
        ("commandcode", cc_service, commandcode_err, commandcode),
    )
    out = {}
    for key, service, err, data in specs:
        has_cred = (cred_ids[key] is not None) if key in cred_ids else None
        current_cid = cred_ids.get(key)
        circuit = _read_circuit(state, key) if state is not None else None
        out[key] = credential_status_entry(
            service,
            has_cred=has_cred,
            err=err,
            data=data,
            circuit=circuit,
            current_cid=current_cid,
        )
    return out


def build_payload(cfg, cursor, cursor_err, cursor_stale,
                  deepseek, deepseek_err, deepseek_stale,
                  codex, codex_err, codex_stale,
                  claude=None, claude_err=None, claude_stale=False,
                  agy=None, agy_err=None, agy_stale=False,
                  credentials=None, trends=None,
                  commandcode=None, commandcode_err=None,
                  commandcode_stale=False):
    """结构化输出：菜单栏多列、下拉菜单结构，均由原生 App 按本格式渲染。"""
    warn = float(cfg["thresholds"]["warn"])
    danger = float(cfg["thresholds"]["danger"])
    low_balance = float(cfg["deepseek"]["lowBalanceThreshold"])
    width = int(cfg["display"]["barWidth"])
    show_bars = bool(cfg["display"]["showBars"])
    cursor_menu, cursor_detail = source_places(cfg, "cursor")
    codex_menu, codex_detail = source_places(cfg, "codex")
    deepseek_menu, deepseek_detail = source_places(cfg, "deepseek")
    claude_menu, claude_detail = source_places(cfg, "claude")
    agy_menu, agy_detail = source_places(cfg, "agy", default=False)
    commandcode_menu, commandcode_detail = source_places(
        cfg, "commandcode", default=False)
    commandcode_windows = commandcode_active_windows(commandcode)
    commandcode_error = commandcode_err or (
        commandcode.get("error") if isinstance(commandcode, dict) else None)

    # ---------- 菜单栏多行标题 ----------
    columns = []
    if codex_menu and codex:
        primary_pct = codex.get("primaryPct", 0.0)
        secondary_pct = codex.get("secondaryPct", 0.0)
        columns.append({
            "label": "ChatGPT",
            "value": "%d%%\u200a/\u200a%d%%" % (int(round(primary_pct)),
                                                 int(round(secondary_pct))),
            "color": COLOR[level(max(primary_pct, secondary_pct), warn, danger)],
        })
    elif codex_menu and codex_err:
        # 同 Cursor：读取失败时占位，避免菜单栏整列消失。
        columns.append({
            "label": "ChatGPT",
            "value": "--",
            "color": COLOR["danger"],
        })
    claude_pcts = claude_primary_pcts(claude) if claude_menu else []
    if claude_menu and claude_pcts:
        columns.append({
            "label": "Claude",
            "value": claude_column_value(claude_pcts),
            "color": COLOR[level(max(claude_pcts), warn, danger)],
        })
    elif claude_menu and (claude_err or (claude or {}).get("error")):
        columns.append({
            "label": "Claude",
            "value": "--",
            "color": COLOR["danger"],
        })
    if agy_menu and agy and agy.get("buckets"):
        by_id = {bucket.get("id"): bucket.get("usedPct") for bucket in agy["buckets"]}
        pcts = []
        for bucket_id in ("gemini-5h", "gemini-weekly"):
            pct = by_id.get(bucket_id)
            if pct is None:
                continue
            try:
                pcts.append(float(pct))
            except (TypeError, ValueError):
                continue
        if pcts:
            columns.append({
                "label": "Antigravity",
                "value": "\u200a/\u200a".join("%d%%" % int(round(pct)) for pct in pcts),
                "color": COLOR[level(max(pcts), warn, danger)],
            })
    elif agy_menu and agy_err:
        columns.append({
            "label": "Antigravity",
            "value": "--",
            "color": COLOR["danger"],
        })
    if cursor_menu and cursor:
        models_pct = cursor.get("modelsPct", 0.0)
        other_pct = cursor.get("otherPct", 0.0)
        grok_pct = (cursor.get("grok") or {}).get("pct")
        has_grok = grok_pct is not None
        value = "%d%%\u200a/\u200a%d%%" % (int(round(models_pct)), int(round(other_pct)))
        level_pct = max(models_pct, other_pct)
        if has_grok:
            value += "\u200a/\u200a%d%%" % int(round(float(grok_pct)))
            level_pct = max(level_pct, float(grok_pct))
        columns.append({
            "label": "Cursor / Grok Bot" if has_grok else "Cursor",
            "value": value,
            "color": COLOR[level(level_pct, warn, danger)],
        })
    elif cursor_menu and cursor_err:
        # 凭证缺失/失效：显示占位符而不是空着——菜单栏上少一整列会让人以为
        # 是程序坏了；但也不给出任何看着像真实额度的数字。
        columns.append({
            "label": "Cursor",
            "value": "--",
            "color": COLOR["danger"],
        })

    # 余额告警有两个来源：低于阈值（可继续用但该充值），以及官方 is_available
    # 明确为 false（余额已不足以发起请求）。后者比阈值更权威，两者都要显示成异常色。
    ds_low, ds_unavailable = deepseek_balance_state(deepseek, low_balance)
    if deepseek_menu and deepseek and deepseek.get("total"):
        columns.append({
            "label": "DeepSeek",
            "value": "%s%s" % (currency_symbol(deepseek.get("currency")), deepseek["total"]),
            "color": COLOR["danger"] if (ds_low or ds_unavailable) else COLOR["ok"],
        })
    elif deepseek_menu and (deepseek_err or (deepseek or {}).get("error")):
        # 同 Cursor：不可用时给占位符，避免整列消失被误判为程序故障
        columns.append({
            "label": "DeepSeek",
            "value": "--",
            "color": COLOR["danger"],
        })

    if commandcode_menu and commandcode and not commandcode_error:
        if commandcode_windows:
            pcts = [window["pct"] for _key, _label, window in commandcode_windows]
            tone = "danger" if any(
                window["exceeded"] for _key, _label, window in commandcode_windows
            ) else level(max(pcts), warn, danger)
            columns.append({
                "label": "CommandCode",
                "value": claude_column_value(pcts),
                "color": COLOR[tone],
            })
        else:
            columns.append({
                "label": "CommandCode",
                "value": "--",
                "color": COLOR["danger"],
            })
    elif commandcode_menu and commandcode_error:
        columns.append({
            "label": "CommandCode",
            "value": "--",
            "color": COLOR["danger"],
        })

    order = source_order(cfg)
    columns = _reorder_columns(columns, order)

    # ---------- 下拉菜单 ----------
    detail_blocks = {key: [] for key in SOURCE_ORDER_DEFAULT}
    menu = detail_blocks["codex"]

    def item(title, color=None, mono=False, size=None, href=None, refresh=False,
             tabs=None, tabsRight=None, action=None, service=None,
             tone=None, style=None, source=None):
        entry = {"kind": "item", "title": title}
        if color:
            entry["color"] = color
        if tone:
            entry["tone"] = tone
        if style:
            entry["style"] = style
        if mono:
            entry["mono"] = True
        if size:
            entry["size"] = size
        if href:
            entry["href"] = href
        if refresh:
            entry["refresh"] = True
        if tabs:
            # tab 停靠位（pt），title 里用 \t 分列；Swift 端据此设 NSTextTab。
            # 多列对齐必须用 tab：CJK 宽度不等于 2×ASCII，空格补齐必然错位。
            entry["tabs"] = tabs
        if tabsRight:
            # 右对齐 tab 停靠位（pt）：\t 后的文字以此位置为右缘。
            entry["tabsRight"] = tabsRight
        if action:
            # 应用内动作（如配置凭证）：Swift 端把 action 映射到选择器，
            # 与 href（打开链接）/ refresh（重取数据）并列
            entry["action"] = action
        if service:
            # 动作的附加参数（DeepSeek / Claude 的 Keychain 服务名可配置）
            entry["service"] = service
        if source:
            # 「去设置…」打开配置引导时聚焦的数据源
            entry["source"] = source
        return entry

    def meter_fields(pct):
        # 关掉进度条时不写入 progress。文字列和 tab 仍由 metric_row 保留。
        if not show_bars:
            return {}
        return meter_geometry(pct, width) or {}

    def section_title(name):
        return {
            "kind": "item",
            "style": "title",
            "segments": [{
                "text": name,
                "tone": "title",
                "emphasis": "semibold",
            }],
        }

    def metric_row(label, pct, forced_tone=None):
        tone_name = forced_tone or level(pct, warn, danger)
        entry = {
            "kind": "item",
            "style": "metric",
            "tabs": [LABEL_TAB],
            "tabsRight": [PERCENT_RIGHT],
            "segments": [
                {"text": "\t%s" % label, "tone": "label"},
                {
                    "text": "\t%.1f%%" % pct,
                    "tone": tone_name,
                    "emphasis": "semibold",
                    "tabular": True,
                },
            ],
        }
        entry.update(meter_fields(pct))
        return entry

    def balance_row(label, value_text):
        """月度余额回退：只显示一行数值，不挂进度、百分比、阈值或趋势。"""
        return {
            "kind": "item",
            "style": "metric",
            "tabs": [LABEL_TAB],
            "tabsRight": [PERCENT_RIGHT],
            "segments": [
                {"text": "\t%s" % label, "tone": "label"},
                {
                    "text": "\t%s" % value_text,
                    "tone": "label",
                    "tabular": True,
                },
            ],
        }

    def titled_meter(name, pct):
        tone_name = level(pct, warn, danger)
        entry = {
            "kind": "item",
            "style": "title",
            "tabsRight": [PERCENT_RIGHT],
            "segments": [
                {"text": name, "tone": "title", "emphasis": "semibold"},
                {
                    "text": "\t%.1f%%" % pct,
                    "tone": tone_name,
                    "emphasis": "semibold",
                    "tabular": True,
                },
            ],
        }
        entry.update(meter_fields(pct))
        return entry

    def note(title, tone="secondary"):
        return item(title, tone=tone, style="note", size=12, tabs=[LABEL_TAB])

    def reset_time_row(resets_at, label="重置时间"):
        return note("\t%s  %s · %s" % (
            label,
            fmt_clock(resets_at),
            countdown(resets_at * 1000, with_minutes=False)))

    def trend_row(source, key, tone="ok"):
        if not isinstance(trends, dict):
            return None
        source_trends = trends.get(source)
        if not isinstance(source_trends, dict):
            return None
        summary = source_trends.get(key)
        if not isinstance(summary, dict):
            return None
        text = format_trend_text(summary)
        if not text:
            return None
        entry = {
            "kind": "item",
            "style": "note",
            "size": 12,
            "tabs": [LABEL_TAB],
            "segments": [
                {"text": "\t" + text, "tone": tone, "emphasis": "semibold"},
            ],
        }
        if show_bars and width > 0:
            entry["meter"] = float(width * METER_CELL_PT)
        values = [
            float(value) for value in (summary.get("values") or [])
            if _finite_number(value) is not None
        ][-HISTORY_CHART_POINTS:]
        if len(values) >= 2:
            entry["trend"] = {"values": values, "tone": tone}
        return entry

    def unavailable(name, reason):
        return {
            "kind": "item",
            "style": "title",
            "segments": [
                {"text": name, "tone": "danger", "emphasis": "semibold"},
                {"text": " · " + short_reason(reason), "tone": "secondary"},
            ],
        }

    def empty_rows(name, reason, follow=None, action=None, service=None, source=None):
        """未读到额度时的说明。第一行是「名字 不可用 · 短原因」。

        能配置时，下一行是配置入口。只有安装或登录这类说明、没有可执行动作时，
        用同样的左缘写说明，但不挂 action。未配置或配置无效时再给一行
        「去设置…」，打开设置里的配置引导。各行都不缩进，左缘与相邻区块对齐。
        """
        rows = [unavailable(name, reason)]
        if follow:
            if action:
                rows.append(item(follow, action=action, service=service))
            else:
                rows.append(item(follow, tone="secondary"))
        if source:
            rows.append(item("去设置…", action="open-settings", source=source))
        return rows

    def separator():
        return {"kind": "sep"}

    if codex_detail and codex:
        menu.append(separator())
        primary_pct = codex.get("primaryPct", 0.0)
        secondary_pct = codex.get("secondaryPct", 0.0)
        menu.append(section_title("ChatGPT"))
        for key, label, pct, resets_at in (
                ("primary", "5小时额度", primary_pct, codex.get("primaryResetsAt", 0)),
                ("secondary", "周额度", secondary_pct, codex.get("secondaryResetsAt", 0))):
            menu.append(metric_row(label, pct))
            if resets_at:
                # resets_at 为秒级时间戳；countdown 接口按毫秒入参。
                # 重置时间与剩余时长合并一行，用「 · 」分隔（同 DeepSeek 赠金行）。
                menu.append(note(
                    "\t重置时间  %s · %s" % (fmt_clock(resets_at),
                                             countdown(resets_at * 1000,
                                                       with_minutes=False))))
            row = trend_row("codex", key, level(pct, warn, danger))
            if row:
                menu.append(row)
    elif codex_detail and codex_err:
        menu.append(separator())
        # 没有配置入口；「去设置…」打开设置里的配置引导。
        menu.extend(empty_rows("ChatGPT 不可用", codex_err, source="codex"))

    menu = detail_blocks["claude"]
    if claude_detail:
        claude_service = claude_service_name(cfg)
        claude_rows = []
        if isinstance(claude, dict) and not claude.get("error"):
            if claude.get("session"):
                claude_rows.append(("session", "5小时额度", claude["session"]))
            if claude.get("week"):
                claude_rows.append(("week", "周额度", claude["week"]))
            for model in claude.get("models") or []:
                if isinstance(model, dict) and model.get("pct") is not None:
                    claude_rows.append((
                        _claude_model_series_key(model),
                        model.get("label") or "模型", model))
            if claude.get("extra"):
                claude_rows.append(("extra", "额外用量", claude["extra"]))
        if claude_rows:
            menu.append(separator())
            menu.append(section_title("Claude"))
            for key, label, window in claude_rows:
                pct = _window_pct(window)
                if pct is None:
                    continue
                menu.append(metric_row(_clean_label(label, "额度"), pct))
                resets_at = window.get("resetsAt") or 0
                if resets_at:
                    menu.append(note(
                        "\t重置时间  %s · %s" % (fmt_clock(resets_at),
                                                 countdown(resets_at * 1000,
                                                           with_minutes=False))))
                row = trend_row("claude", key, level(pct, warn, danger))
                if row:
                    menu.append(row)
        else:
            shown_err = claude_err or (claude or {}).get("error")
            if shown_err or isinstance(claude, dict):
                menu.append(separator())
                menu.extend(empty_rows(
                    "Claude 不可用", shown_err or "读取失败",
                    "配置 Claude 密钥", action="configure-claude-key",
                    service=claude_service, source="claude"))

    menu = detail_blocks["agy"]
    if agy_detail and agy and agy.get("buckets"):
        menu.append(separator())
        menu.append(section_title("Antigravity"))
        for bucket in agy["buckets"]:
            pct = bucket["usedPct"]
            menu.append(metric_row(bucket["label"], pct))
            resets_at = bucket.get("resetsAt") or 0
            if resets_at:
                menu.append(note(
                    "\t重置时间  %s · %s" % (fmt_clock(resets_at),
                                             countdown(resets_at * 1000,
                                                       with_minutes=False))))
            row = trend_row("agy", _agy_bucket_series_key(bucket), level(pct, warn, danger))
            if row:
                menu.append(row)
    elif agy_detail and agy_err:
        menu.append(separator())
        # 下一步只是安装或登录说明，保持文字，不做成点了没反应的菜单项。
        menu.extend(empty_rows("Antigravity 不可用", agy_err, AGY_SETUP_HINT, source="agy"))

    menu = detail_blocks["cursor"]
    if cursor_detail and cursor:
        menu.append(separator())
        models_pct = cursor.get("modelsPct", 0.0)
        other_pct = cursor.get("otherPct", 0.0)

        # 计划名是标题，合计百分比是主指标。官方没下发 totalPercentUsed
        # 时 totalPct 为 None：只显示计划名，不把合计画成 0.0%。
        # 明细行用前导 \t 缩进到 LABEL_TAB，不靠 indentationLevel
        # （实测并非文档的 15pt）。百分比右缘对齐，关掉进度条时这一列还在。
        total_pct = cursor.get("totalPct")
        if total_pct is None:
            menu.append(section_title(read_cursor_plan_label()))
        else:
            menu.append(titled_meter(read_cursor_plan_label(), total_pct))
            total_trend = trend_row(
                "cursor", "total", level(float(total_pct), warn, danger))
            if total_trend:
                menu.append(total_trend)

        for key, label, pct in (("models", "Cursor Models", models_pct),
                                ("other", "Others Models", other_pct)):
            menu.append(metric_row(label, pct))
            row = trend_row("cursor", key, level(pct, warn, danger))
            if row:
                menu.append(row)
        if cursor.get("cycleEnd"):
            menu.append(note(
                "\t计费周期  %s → %s" % (fmt_clock(cursor.get("cycleStart", 0) / 1000.0),
                                        fmt_clock(cursor["cycleEnd"] / 1000.0))))
            menu.append(note("\t重置倒计时  %s" % countdown(cursor["cycleEnd"])))
        grok = cursor.get("grok") or None
        if grok and grok.get("pct") is not None:
            # 独立一周额度，放在 Cursor 月度倒计时之后，不并进上面的双池。
            pct = float(grok["pct"])
            menu.append(metric_row("Grok Bot", pct))
            if grok.get("resetsAt"):
                resets_at = float(grok["resetsAt"])
                menu.append(note(
                    "\t重置时间  %s · %s" % (
                        fmt_clock(resets_at),
                        countdown(resets_at * 1000, with_minutes=False))))
            grok_trend = trend_row("cursor", "grok", level(pct, warn, danger))
            if grok_trend:
                menu.append(grok_trend)
        # 有效期和更换放在同一行，整行可点。日期用状态色；
        # 「· 更换 token」不给颜色，悬停时才会反白（同页脚「手动刷新」）。
        expiry = cursor.get("tokenExp")
        if expiry:
            left = expiry - time.time()
            text = fmt_clock(expiry)
            if left <= 0:
                status = "Token 已过期  %s" % text
                status_tone = "danger"
            elif left < 7 * 86400:
                status = "Token %d 天后过期  %s" % (left // 86400, text)
                status_tone = "warn"
            else:
                status = "Token 有效至  %s" % text
                status_tone = "secondary"
        else:
            status = None
            status_tone = None
        segments = []
        if status:
            segments.append({"text": "\t" + status, "tone": status_tone})
            segments.append({"text": " · 更换 token"})
        else:
            segments.append({"text": "\t更换 token"})
        menu.append({
            "kind": "item",
            "action": "configure-cursor-token",
            "style": "note",
            "size": 12,
            "tabs": [LABEL_TAB],
            "segments": segments,
        })
    elif cursor_detail and cursor_err:
        menu.append(separator())
        menu.extend(empty_rows(
            "Cursor 不可用", cursor_err,
            "配置 Cursor token", action="configure-cursor-token", source="cursor"))

    menu = detail_blocks["deepseek"]
    if deepseek_detail:
        menu.append(separator())
        # 两种"凭证不可用"合并展示：fetch 抛错（deepseek is None）与 fetch 返回
        # 带 error 的字典（Keychain 未配置）。两处文案与入口保持一致。
        ds_error = deepseek_err or (deepseek or {}).get("error")
        if not deepseek and not ds_error:
            ds_error = "读取失败"
        if ds_error:
            menu.extend(empty_rows(
                "DeepSeek 不可用", ds_error,
                "配置 DeepSeek 密钥", action="configure-deepseek-key",
                service=cfg["deepseek"]["keychainService"], source="deepseek"))
        else:
            symbol = currency_symbol(deepseek.get("currency"))
            if ds_unavailable:
                amount_tone = "danger"
                label_tone = "danger"
            elif ds_low:
                amount_tone = "warn"
                label_tone = "warn"
            else:
                amount_tone = "ok"
                label_tone = "label"
            # 名称保持标题色。仅低于阈值时标预警色，官方 is_available=false 时标危险色。
            menu.append({
                "kind": "item",
                "style": "title",
                "segments": [
                    {"text": "DeepSeek", "tone": "title", "emphasis": "semibold"},
                    {"text": "  余额", "tone": label_tone},
                    {"text": "  %s%s" % (symbol, deepseek.get("total") or "--"),
                     "tone": amount_tone, "emphasis": "semibold", "tabular": True},
                ],
            })
            menu.append(note("\t赠金余额 %s%s · 充值余额 %s%s" % (
                symbol, deepseek.get("granted") or "0",
                symbol, deepseek.get("toppedUp") or "0")))
            balance_trend = trend_row("deepseek", "balance", amount_tone)
            if balance_trend:
                menu.append(balance_trend)
            if ds_unavailable:
                # 官方 is_available=false：余额已不足以发起请求，按需浮现单一救火项
                menu.append(note("\t余额不足，已无法发起请求", tone="danger"))
                menu.append(item("\t去充值 ↗",
                                 href="https://platform.deepseek.com/top_up",
                                 tabs=[LABEL_TAB]))

    menu = detail_blocks["commandcode"]
    if commandcode_detail:
        if commandcode_error:
            menu.append(separator())
            short = short_reason(commandcode_error)
            if "未配置" in commandcode_error or "密钥为空" in commandcode_error:
                # 未配置时用中性空态，不把“还没填 Key”渲染成故障。
                menu.append({
                    "kind": "item",
                    "style": "title",
                    "segments": [
                        {"text": "Command Code", "tone": "title", "emphasis": "semibold"},
                        {"text": " · " + short, "tone": "secondary"},
                    ],
                })
            else:
                menu.extend(empty_rows(
                    "Command Code 不可用", commandcode_error))
            menu.append(item("去设置…", action="open-settings", source="commandcode"))
        elif not isinstance(commandcode, dict):
            menu.append(separator())
            menu.extend(empty_rows(
                "Command Code 不可用", "读取失败", source="commandcode"))
        else:
            monthly = commandcode.get("monthly")
            monthly_row = None
            if isinstance(monthly, dict):
                if monthly.get("kind") == "percent":
                    pct = _finite_number(monthly.get("pct"))
                    if pct is not None:
                        pct = min(max(pct, 0.0), 100.0)
                        tone = "danger" if (
                            monthly.get("exceeded") is True or pct >= 100.0
                        ) else level(pct, warn, danger)
                        monthly_row = metric_row("月度额度", pct, forced_tone=tone)
                elif monthly.get("kind") == "balance":
                    remaining = _finite_number(monthly.get("remaining"))
                    if remaining is not None:
                        monthly_row = balance_row(
                            "月度余额", format_credits(remaining))
            if not commandcode_windows and monthly_row is None:
                menu.append(separator())
                menu.extend(empty_rows(
                    "Command Code 不可用", "没有可展示的额度",
                    source="commandcode"))
            else:
                menu.append(separator())
                menu.append(section_title("Command Code"))
                for key, label, window in commandcode_windows:
                    pct = window["pct"]
                    tone = "danger" if window["exceeded"] else level(pct, warn, danger)
                    menu.append(metric_row(label, pct, forced_tone=tone))
                    reset = _finite_number(window.get("resetsAt"))
                    if reset is not None and reset > 0:
                        menu.append(reset_time_row(reset))
                    if not commandcode_trend_suppressed(window):
                        row = trend_row("commandcode", key, tone)
                        if row:
                            menu.append(row)
                if monthly_row is not None:
                    menu.append(monthly_row)
                    if isinstance(monthly, dict) and monthly.get("kind") == "percent":
                        monthly_reset = _finite_number(monthly.get("resetsAt"))
                        if monthly_reset is not None and monthly_reset > time.time():
                            menu.append(reset_time_row(
                                monthly_reset, label="月结时间"))

    menu = []
    for key in order:
        menu.extend(detail_blocks[key])
    menu.append(separator())
    stale = bool(
        (cursor_menu or cursor_detail) and cursor_stale
        or (deepseek_menu or deepseek_detail) and deepseek_stale
        or (codex_menu or codex_detail) and codex_stale
        or (claude_menu or claude_detail) and claude_stale
        or (agy_menu or agy_detail) and agy_stale
        or (commandcode_menu or commandcode_detail) and commandcode_stale)
    if stale:
        menu.append(item("数据为缓存值（刷新失败）", tone="warn", style="note", size=12))
    # 刷新与上次更新时间合并为页脚一行：整行可点击触发刷新。
    # 时间用次要色；「· 手动刷新」不给颜色——可点项的无色段由系统渲染，
    # hover 自动反白（见 main.swift buildMenu 的 segments 分支）
    def shown(menu, detail, data):
        return data if menu or detail else None

    data_ts = latest_ts(
        shown(cursor_menu, cursor_detail, cursor),
        shown(deepseek_menu, deepseek_detail, deepseek),
        shown(codex_menu, codex_detail, codex),
        shown(claude_menu, claude_detail, claude),
        shown(agy_menu, agy_detail, agy),
        shown(commandcode_menu, commandcode_detail, commandcode))
    if data_ts is None:
        updated_text = "暂无数据"
    else:
        updated_text = "上次更新 %s" % datetime.fromtimestamp(data_ts).strftime("%H:%M:%S")
    menu.append({
        "kind": "item", "refresh": True,
        "segments": [
            {"text": updated_text, "tone": "secondary"},
            {"text": " · 手动刷新"},
        ],
    })

    # 通知是附加数据。模块缺失、收集抛错，都退回「没有待发通知」，菜单照常输出。
    notify_on = True
    alert_list = []
    try:
        import notify
        notify_on = notify.notifications_enabled(cfg)
        alert_list = notify.collect_alerts(
            cfg,
            shown(cursor_menu, cursor_detail, cursor),
            shown(deepseek_menu, deepseek_detail, deepseek),
            shown(codex_menu, codex_detail, codex),
            level,
            shown(claude_menu, claude_detail, claude),
            shown(agy_menu, agy_detail, agy),
            shown(commandcode_menu, commandcode_detail, commandcode))
    except Exception:
        alert_list = []

    if credentials is None:
        credentials = build_credential_states(
            cfg,
            cursor=cursor, cursor_err=cursor_err,
            deepseek=deepseek, deepseek_err=deepseek_err,
            claude=claude, claude_err=claude_err,
            commandcode=commandcode, commandcode_err=commandcode_err,
        )

    return {
        "updatedAtEpoch": time.time(),
        "stale": stale,
        "columns": columns,
        "menu": menu,
        "sourceOrder": order,
        "notificationsEnabled": notify_on,
        "alerts": alert_list,
        "credentials": credentials,
    }


def _menu_blob(payload):
    parts = []
    for entry in payload.get("menu") or []:
        if entry.get("title"):
            parts.append(entry["title"])
        for segment in entry.get("segments") or []:
            parts.append(segment.get("text") or "")
        if entry.get("action"):
            parts.append(entry["action"])
        if entry.get("href"):
            parts.append(entry["href"])
    return "\n".join(parts)


def _menu_text(entry):
    parts = []
    if entry.get("title"):
        parts.append(entry["title"])
    for segment in entry.get("segments") or []:
        parts.append(segment.get("text") or "")
    return "".join(parts)


def _menu_signature(entry):
    """比较关掉进度条前后是否同一行。进度字段不参与，文字和停靠位参与。"""
    segments = tuple(
        (segment.get("text"), segment.get("tone"), segment.get("emphasis"))
        for segment in (entry.get("segments") or [])
    )
    return (
        entry.get("kind"),
        entry.get("style"),
        entry.get("title"),
        entry.get("tone"),
        segments,
        tuple(entry.get("tabs") or []),
        tuple(entry.get("tabsRight") or []),
        entry.get("action"),
        entry.get("source"),
        entry.get("href"),
        bool(entry.get("refresh")),
    )


def _expect_menu_detail(expect):
    """下拉详情的层级、进度和可点行。不改阈值，只检查菜单怎么排。"""
    expect(meter_geometry(150, 8) == {"progress": 100.0, "meter": 112},
           "超过 100 的进度应夹到满格，8 格对应 112pt")
    expect(meter_geometry(-3, 8) == {"progress": 0.0, "meter": 112},
           "负数进度仍留一条空轨")
    expect(meter_geometry(12, 0) is None and meter_geometry(12, -2) is None,
           "格数为 0 时不留下空进度")
    expect(meter_geometry("x", 8) is None, "进度不是数字时不画轨")

    layout_src = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "native", "MenuDetailLayout.swift")
    with open(layout_src, encoding="utf-8") as handle:
        swift_layout = handle.read()
    expect("static let percentRight: Double = %d" % PERCENT_RIGHT in swift_layout,
           "百分比右缘和 Swift 绘制位置不一致")
    expect("static let meterGap: Double = 12" in swift_layout,
           "进度轨与百分比的间距应保持 12pt")
    expect("static let trendTextGap: Double = 8" in swift_layout,
           "趋势文字与曲线左缘的间距应与自测一致")
    expect("static let rowIndent: CGFloat = %d" % LABEL_TAB in open(
        os.path.join(os.path.dirname(layout_src), "main.swift"), encoding="utf-8").read(),
           "额度行缩进和进度轨右缘留白不一致")

    future = time.time() + 3 * 86400
    cfg = deep_merge(DEFAULT_CONFIG, {"agy": {"menu": True, "detail": True}})
    codex = {
        "primaryPct": 4, "secondaryPct": 60,
        "primaryResetsAt": future, "secondaryResetsAt": future,
        "snapshotAt": time.time() - 300,
    }
    claude = {
        "session": {"pct": 60, "resetsAt": future},
        "week": {"pct": 91, "resetsAt": future},
        "models": [],
        "extra": {"pct": 10, "resetsAt": 0},
        "error": None,
    }
    cursor = {
        "modelsPct": 10, "otherPct": 81, "totalPct": 55,
        "cycleStart": future * 1000, "cycleEnd": (future + 86400) * 1000,
        "tokenExp": time.time() + 30 * 86400,
        "grok": {"pct": 91, "resetsAt": future},
    }
    deepseek = {
        "total": "3.50", "currency": "CNY", "available": True,
        "granted": "1", "toppedUp": "2.50", "error": None, "ts": time.time(),
    }
    agy = {"buckets": [
        {"label": "Gemini 5h", "usedPct": 0, "resetsAt": future},
        {"label": "Claude 7d", "usedPct": 90, "resetsAt": 0},
    ]}
    shown = build_payload(
        cfg, cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False)
    menu = shown["menu"]
    blob = _menu_blob(shown)
    expect("\u2588" not in blob and "\u2591" not in blob, "详情不应再排方块字符")
    harsh = {"#FF1111", "#FFA500", "#ff1111", "#ffa500"}
    for entry in menu:
        expect(entry.get("color") not in harsh, "详情行还在用刺眼色值")
        for segment in entry.get("segments") or []:
            expect(segment.get("color") not in harsh, "详情片段还在用刺眼色值")

    def rows(needle):
        return [entry for entry in menu if needle in _menu_text(entry)]

    def percent_segment(entry):
        for segment in entry.get("segments") or []:
            if "%" in (segment.get("text") or ""):
                return segment
        return None

    title = rows("ChatGPT")[0]
    title_seg = title["segments"][0]
    expect(title_seg["tone"] == "title" and title_seg["emphasis"] == "semibold",
           "区块标题应是半粗的标题色")
    expect("progress" not in title, "没有百分比的标题不画进度")

    hour = rows("5小时额度")
    expect(len(hour) == 2, "ChatGPT 和 Claude 都应有 5 小时额度")
    tones = sorted(percent_segment(entry)["tone"] for entry in hour)
    expect(tones == ["ok", "warn"], "4%% 是正常色，60%% 是预警色：%r" % (tones,))
    for entry in hour:
        expect(entry["tabs"] == [LABEL_TAB] and entry["tabsRight"] == [PERCENT_RIGHT],
               "百分比列停靠位变了")
        expect(entry["segments"][0]["tone"] == "label", "额度名称不应跟数字同一个颜色")
        expect(entry["segments"][1]["emphasis"] == "semibold", "主数字应比名称更重")
        expect(entry.get("progress") == float(entry["segments"][1]["text"].strip().rstrip("%")),
               "进度应跟这一行的百分比一致")
        expect(entry.get("meter") == 112, "默认 8 格应是 112pt")
        expect(not (entry.get("action") or entry.get("href") or entry.get("refresh")),
               "进度行不是可点行")

    danger_weeks = [entry for entry in rows("周额度")
                    if percent_segment(entry) and percent_segment(entry)["tone"] == "danger"]
    expect(len(danger_weeks) == 1 and danger_weeks[0]["progress"] == 91.0,
           "91%% 的周额度应是危险色并带进度")
    resets = [entry for entry in menu if "重置时间" in _menu_text(entry)]
    expect(resets, "重置时间还在")
    expect(all(entry.get("tone") == "secondary" and entry.get("style") == "note"
               and entry.get("size") == 12 and "progress" not in entry
               for entry in resets),
           "重置时间应是较小的次要说明，不跟主数字抢颜色")
    expect(any("计费周期" in _menu_text(entry) and entry.get("style") == "note"
               for entry in menu), "计费周期还在，并且是次要说明")
    expect(not any("基于 Codex 会话" in _menu_text(entry) for entry in menu),
           "ChatGPT 下拉不应再显示「基于 Codex 会话」行")

    header = [entry for entry in menu
              if percent_segment(entry) and "55.0%" in _menu_text(entry)]
    expect(len(header) == 1, "Cursor 合计应跟计划名在同一行")
    expect(any(segment.get("tone") == "title" and segment.get("emphasis") == "semibold"
               for segment in header[0]["segments"]),
           "计划名保持标题层级")
    expect(percent_segment(header[0])["tone"] == "warn" and header[0]["progress"] == 55.0,
           "55%% 合计是预警，并带进度")

    zero = [entry for entry in rows("Gemini 5h")]
    expect(len(zero) == 1 and zero[0].get("progress") == 0.0 and zero[0].get("meter") == 112,
           "0%% 仍占一条进度轨，避免这一列时有时无")
    expect(percent_segment(rows("Claude 7d")[0])["tone"] == "danger",
           "90%% 的额度桶是危险色")

    balance = rows("DeepSeek")[0]
    expect(balance["segments"][0]["tone"] == "title", "DeepSeek 名称是标题")
    expect(balance["segments"][-1]["tone"] == "warn"
           and balance["segments"][-1]["emphasis"] == "semibold",
           "仅低于阈值且 available=True 时，余额数字用预警色，并且是主指标")
    expect(any("赠金余额" in _menu_text(entry) and entry.get("tone") == "secondary"
               for entry in menu), "赠金拆分还在，作为次要说明")

    def clickable(entry):
        return bool(entry.get("action") or entry.get("href") or entry.get("refresh"))

    clicks = [entry for entry in menu if clickable(entry)]
    expect(any(entry.get("refresh") for entry in clicks), "手动刷新还在")
    expect(any(entry.get("action") == "configure-cursor-token" for entry in clicks),
           "更换 token 还在")
    expect(all(entry.get("href") != "https://platform.deepseek.com/top_up" for entry in clicks),
           "正常态主菜单不再常驻去充值")
    expect(all(entry.get("action") != "configure-deepseek-key" for entry in clicks),
           "正常态主菜单不再常驻更换 DeepSeek 密钥")
    expect(all(entry.get("action") != "configure-claude-key" for entry in clicks),
           "正常态主菜单不再常驻更换 Claude 密钥")
    expect(all("progress" not in entry for entry in clicks),
           "可点行不挂进度，避免自绘把点击吃掉")
    refresh = next(entry for entry in clicks if entry.get("refresh"))
    action_text = refresh["segments"][-1]
    expect("手动刷新" in action_text["text"] and "tone" not in action_text
           and "color" not in action_text,
           "「手动刷新」留空颜色，悬停才能反白")

    hidden = build_payload(
        deep_merge(cfg, {"display": {"showBars": False}}),
        cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False)
    expect([_menu_signature(entry) for entry in menu]
           == [_menu_signature(entry) for entry in hidden["menu"]],
           "关掉进度条后文字、停靠位或可点行变了")
    expect(any("progress" in entry for entry in menu), "打开进度条时应有进度")
    expect(all("progress" not in entry and "meter" not in entry for entry in hidden["menu"]),
           "关掉进度条后不应留下空进度字段")

    zero_cells = build_payload(
        deep_merge(cfg, {"display": {"showBars": True, "barWidth": 0}}),
        cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False)
    expect(all("progress" not in entry for entry in zero_cells["menu"]),
           "格数为 0 时不画进度")
    expect([_menu_signature(entry) for entry in hidden["menu"]]
           == [_menu_signature(entry) for entry in zero_cells["menu"]],
           "格数为 0 时文字列不应塌掉")

    missing = build_payload(
        cfg, None, "未配置 token", False, None, "未配置密钥", False,
        None, "未找到会话", False, None, "未配置密钥", False, None, "未安装", False)
    missing_blob = _menu_blob(missing)
    for phrase in ("配置 Cursor token", "配置 DeepSeek 密钥", "配置 Claude 密钥",
                   "手动刷新", "ChatGPT 不可用", " · 未找到会话", "去设置…"):
        expect(phrase in missing_blob, "失败态缺少 %s" % phrase)
    expect("ChatGPT 读取失败" not in missing_blob, "ChatGPT 仍是整句红字")
    for src in ("codex", "claude", "agy", "cursor", "deepseek"):
        expect(any(_action_row_ok(entry, "去设置…", "open-settings", source=src)
                   for entry in missing["menu"]),
               "未配置/失效的 %s 应给出「去设置…」入口" % src)
    expect(all("progress" not in entry for entry in missing["menu"] if clickable(entry)),
           "失败态的配置和刷新仍不应挂进度")
    failed = next(entry for entry in missing["menu"]
                  if "ChatGPT 不可用" in _menu_text(entry))
    expect(_empty_title_ok(failed, "ChatGPT 不可用", "未找到会话"),
           "ChatGPT 读取失败应与其它空态同一行标题：%r" % (failed,))


def _empty_title_ok(entry, name, reason):
    """空态标题：半粗危险色名字，次要色短原因，不缩进，也不能点。"""
    segments = entry.get("segments") or []
    if entry.get("kind") != "item" or entry.get("style") != "title":
        return False
    if entry.get("action") or entry.get("href") or entry.get("refresh"):
        return False
    if entry.get("tabs") or entry.get("tabsRight") or entry.get("tone"):
        return False
    if len(segments) != 2:
        return False
    title, detail = segments
    return (
        title.get("text") == name
        and title.get("tone") == "danger"
        and title.get("emphasis") == "semibold"
        and detail.get("text") == " · " + reason
        and detail.get("tone") == "secondary"
        and not detail.get("emphasis")
    )


def _action_row_ok(entry, title, action, service=None, source=None):
    """配置入口 / 去设置：与标题左缘对齐，颜色留给系统，悬停才能反白。"""
    if entry.get("kind") != "item" or entry.get("title") != title:
        return False
    if entry.get("action") != action or entry.get("service") != service:
        return False
    if entry.get("source") != source:
        return False
    if entry.get("tone") or entry.get("color") or entry.get("style") or entry.get("size"):
        return False
    if entry.get("segments") or entry.get("tabs") or entry.get("tabsRight"):
        return False
    if entry.get("href") or entry.get("refresh"):
        return False
    text = entry.get("title") or ""
    return not text.startswith("\t")


def _explanation_row_ok(entry, text):
    """不能点的下一步说明。字号和左缘与配置入口相同，用次要色标明这不是按钮。"""
    if entry.get("kind") != "item" or entry.get("title") != text:
        return False
    if entry.get("tone") != "secondary":
        return False
    if entry.get("action") or entry.get("href") or entry.get("refresh"):
        return False
    if entry.get("style") or entry.get("size") or entry.get("segments"):
        return False
    if entry.get("tabs") or entry.get("tabsRight") or entry.get("color"):
        return False
    return not text.startswith("\t")


def _menu_sections(menu):
    sections = []
    current = []
    for entry in menu:
        if entry.get("kind") == "sep":
            if current:
                sections.append(current)
                current = []
        else:
            current.append(entry)
    if current:
        sections.append(current)
    return sections


def _expect_empty_states(expect):
    """未配置和读失败的下拉说明。不联网、不读 Keychain。"""
    import re

    time_mark = re.compile(
        r"\d{2}/\d{2} \d{2}:\d{2}"
        r"|\d+ 天 \d+ 小时(?: \d+ 分钟)?"
        r"|\d+ 小时 \d+ 分钟"
        r"|\d+ 分钟"
        r"|上次更新 \d{2}:\d{2}:\d{2}"
        r"|已重置"
    )

    def freeze(text):
        return time_mark.sub("TIME", text or "")

    def frozen(entry):
        segments = tuple(
            (freeze(segment.get("text")), segment.get("tone"), segment.get("emphasis"))
            for segment in (entry.get("segments") or [])
        )
        return (
            entry.get("kind"),
            entry.get("style"),
            entry.get("tone"),
            freeze(entry.get("title")),
            segments,
            tuple(entry.get("tabs") or []),
            tuple(entry.get("tabsRight") or []),
            entry.get("action"),
            entry.get("source"),
            entry.get("href"),
            entry.get("service"),
            bool(entry.get("refresh")),
            entry.get("progress"),
        )

    def shapes(menu):
        return [[frozen(entry) for entry in section] for section in _menu_sections(menu)]

    future = 4102444800
    cfg = deep_merge(DEFAULT_CONFIG, {"agy": {"enabled": True}})
    codex = {
        "primaryPct": 4, "secondaryPct": 60,
        "primaryResetsAt": future, "secondaryResetsAt": future, "ts": 100,
    }
    claude = {
        "session": {"pct": 12, "resetsAt": future},
        "week": {"pct": 34, "resetsAt": future},
        "models": [], "extra": None, "error": None, "ts": 100,
    }
    cursor = {
        "modelsPct": 10, "otherPct": 20, "totalPct": 15,
        "cycleStart": future * 1000, "cycleEnd": (future + 86400) * 1000,
        "tokenExp": future, "ts": 100,
    }
    deepseek = {
        "total": "30", "currency": "CNY", "available": True,
        "granted": "1", "toppedUp": "29", "error": None, "ts": 100,
    }
    agy = {"ts": 100, "buckets": [
        {"label": "Gemini 5h", "usedPct": 0, "resetsAt": future},
        {"label": "Gemini 7d", "usedPct": 25, "resetsAt": future},
    ]}
    # build_payload 参数：cursor, err, stale, deepseek, err, stale,
    # codex, err, stale, claude, err, stale, agy, err, stale
    success = (
        cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False,
    )
    baseline = build_payload(cfg, *success)
    base_shapes = shapes(baseline["menu"])
    expect(len(base_shapes) == 6, "正常详情应是五个数据源加页脚：%d" % len(base_shapes))

    def other_columns(payload, label):
        return [column for column in payload["columns"]
                if not column["label"].startswith(label)]

    # 区块下标，列名，success 里该数据源的起点（紧接着是错误字符串）。
    failures = (
        (0, "ChatGPT", 6, "未找到会话"),
        (1, "Claude", 9, "未配置密钥"),
        (2, "Antigravity", 12, "未安装"),
        (3, "Cursor", 0, "未配置 Cursor token"),
        (4, "DeepSeek", 3, "未配置密钥"),
    )
    for index, label, data_at, reason in failures:
        args = list(success)
        args[data_at] = None
        args[data_at + 1] = reason
        failed = build_payload(cfg, *args)
        failed_shapes = shapes(failed["menu"])
        expect(len(failed_shapes) == len(base_shapes),
               "%s 失败后区块数量变了" % label)
        for other, (left, right) in enumerate(zip(base_shapes, failed_shapes)):
            if other == index:
                continue
            expect(left == right, "%s 失败后，其它区块的排版变了（第 %d 段）" % (label, other))
        expect(other_columns(baseline, label) == other_columns(failed, label),
               "%s 失败后，其它列变了" % label)

    def section(payload, index):
        return _menu_sections(payload["menu"])[index]

    cursor_fail = build_payload(
        cfg, None, "未配置 Cursor token", False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False)
    cursor_rows = section(cursor_fail, 3)
    expect(len(cursor_rows) == 3, "Cursor 未配置应是标题加配置入口和去设置")
    expect(_empty_title_ok(cursor_rows[0], "Cursor 不可用", "未配置 token"),
           "Cursor 未配置的标题不对：%r" % (cursor_rows[0],))
    expect(_action_row_ok(cursor_rows[1], "配置 Cursor token", "configure-cursor-token"),
           "Cursor 配置入口不对：%r" % (cursor_rows[1],))
    expect(_action_row_ok(cursor_rows[2], "去设置…", "open-settings", source="cursor"),
           "Cursor 去设置入口不对：%r" % (cursor_rows[2],))

    claude_fail = build_payload(
        cfg, cursor, None, False, deepseek, None, False,
        codex, None, False, None, "未配置密钥", False, agy, None, False)
    claude_rows = section(claude_fail, 1)
    expect(len(claude_rows) == 3, "Claude 未配置应是标题加配置入口和去设置")
    expect(_empty_title_ok(claude_rows[0], "Claude 不可用", "未配置密钥"),
           "Claude 未配置的标题不对：%r" % (claude_rows[0],))
    expect(_action_row_ok(
        claude_rows[1], "配置 Claude 密钥", "configure-claude-key",
        service=CLAUDE_KEYCHAIN_SERVICE),
           "Claude 配置入口不对：%r" % (claude_rows[1],))
    expect(_action_row_ok(claude_rows[2], "去设置…", "open-settings", source="claude"),
           "Claude 去设置入口不对：%r" % (claude_rows[2],))

    deepseek_err = build_payload(
        cfg, cursor, None, False, None, "未配置密钥", False,
        codex, None, False, claude, None, False, agy, None, False)
    deepseek_dict = build_payload(
        cfg, cursor, None, False, {"error": "未配置密钥"}, None, False,
        codex, None, False, claude, None, False, agy, None, False)
    err_rows = section(deepseek_err, 4)
    dict_rows = section(deepseek_dict, 4)
    expect(len(err_rows) == 3 and [frozen(entry) for entry in err_rows]
           == [frozen(entry) for entry in dict_rows],
           "DeepSeek 抛错和结果里的 error 应是同一套空态")
    expect(_empty_title_ok(err_rows[0], "DeepSeek 不可用", "未配置密钥"),
           "DeepSeek 未配置的标题不对：%r" % (err_rows[0],))
    expect(_action_row_ok(
        err_rows[1], "配置 DeepSeek 密钥", "configure-deepseek-key",
        service=cfg["deepseek"]["keychainService"]),
           "DeepSeek 配置入口不对：%r" % (err_rows[1],))
    expect(_action_row_ok(err_rows[2], "去设置…", "open-settings", source="deepseek"),
           "DeepSeek 去设置入口不对：%r" % (err_rows[2],))

    ds_low_payload = build_payload(
        cfg, cursor, None, False,
        {"total": "5.00", "granted": "0.00", "toppedUp": "5.00", "currency": "CNY", "available": True},
        None, False, codex, None, False, claude, None, False, agy, None, False)
    ds_low_rows = section(ds_low_payload, 4)
    expect(ds_low_rows[0]["segments"][2]["tone"] == "warn",
           "仅低于阈值且 is_available=true 时，余额数字应为 warn 色：%r" % (ds_low_rows[0],))
    expect(all(entry.get("href") != "https://platform.deepseek.com/top_up" for entry in ds_low_rows)
           and all(entry.get("action") != "configure-deepseek-key" for entry in ds_low_rows),
           "仅低于阈值时不应在主菜单常驻去充值或更换密钥：%r" % (ds_low_rows,))

    ds_unavail_payload = build_payload(
        cfg, cursor, None, False,
        {"total": "0.00", "granted": "0.00", "toppedUp": "0.00", "currency": "CNY", "available": False},
        None, False, codex, None, False, claude, None, False, agy, None, False)
    ds_unavail_rows = section(ds_unavail_payload, 4)
    expect(ds_unavail_rows[0]["segments"][2]["tone"] == "danger",
           "is_available=false 时余额数字应为 danger 色：%r" % (ds_unavail_rows[0],))
    expect(any("余额不足，已无法发起请求" in _menu_text(entry) and entry.get("tone") == "danger"
               for entry in ds_unavail_rows),
           "is_available=false 时应保留红字阻断说明：%r" % (ds_unavail_rows,))
    expect(any(entry.get("href") == "https://platform.deepseek.com/top_up"
               and "去充值 ↗" in _menu_text(entry)
               for entry in ds_unavail_rows),
           "is_available=false 时应按需浮现去充值 ↗：%r" % (ds_unavail_rows,))
    expect(all(entry.get("action") != "configure-deepseek-key" for entry in ds_unavail_rows),
           "is_available=false 时也不应常驻更换密钥：%r" % (ds_unavail_rows,))

    # 显式凭据状态：不依赖菜单/详情勾选，且普通网络超时不误判为已失效
    hidden_cfg = json.loads(json.dumps(cfg))
    hidden_sources = hidden_cfg["display"].setdefault("sources", {})
    for src in ("claude", "cursor", "deepseek"):
        hidden_sources[src] = {"menu": False, "detail": False}
    hidden_cfg["deepseek"]["keychainService"] = "ds-custom"
    hidden_cfg["claude"] = {"keychainService": "cl-custom"}
    cred_state = {"guardrails": {"claude": {"circuit": {"status": 401, "credId": "cid-cl", "error": "HTTP 401"}}}}
    explicit_creds = build_credential_states(
        hidden_cfg,
        cursor=None, cursor_err="请求超时",
        deepseek=None, deepseek_err=None,
        claude=None, claude_err=None,
        cred_ids={"claude": "cid-cl", "cursor": "cid-cu", "deepseek": None},
        state=cred_state,
    )
    cred_payload = build_payload(
        hidden_cfg, None, "请求超时", False, None, None, False,
        codex, None, False, None, None, False, agy, None, False,
        credentials=explicit_creds,
    )
    creds_out = cred_payload["credentials"]
    expect(creds_out["claude"] == {"status": "invalid", "service": "cl-custom"},
           "Claude 401 熔断且关闭详情时仍应标为 invalid：%r" % (creds_out["claude"],))
    expect(creds_out["cursor"] == {"status": "configured", "service": CURSOR_TOKEN_SERVICE},
           "Cursor 普通网络超时应保持 configured：%r" % (creds_out["cursor"],))
    expect(creds_out["deepseek"] == {"status": "missing", "service": "ds-custom"},
           "DeepSeek 缺凭据且关闭详情时仍应标为 missing：%r" % (creds_out["deepseek"],))

    for agy_err in ("未安装", "未登录"):
        agy_fail = build_payload(
            cfg, cursor, None, False, deepseek, None, False,
            codex, None, False, claude, None, False, None, agy_err, False)
        agy_rows = section(agy_fail, 2)
        expect(len(agy_rows) == 3, "Antigravity %s 应是标题、说明和去设置" % agy_err)
        expect(_empty_title_ok(agy_rows[0], "Antigravity 不可用", agy_err),
               "Antigravity %s 的标题不对：%r" % (agy_err, agy_rows[0]))
        expect(_explanation_row_ok(agy_rows[1], AGY_SETUP_HINT),
               "Antigravity 说明不应变成可点项：%r" % (agy_rows[1],))
        expect(_action_row_ok(agy_rows[2], "去设置…", "open-settings", source="agy"),
               "Antigravity 去设置入口不对：%r" % (agy_rows[2],))
        expect(not any(entry.get("href") or entry.get("refresh") for entry in agy_rows),
               "Antigravity 空态不应挂链接或刷新")

    samples = (
        ("未找到会话", "未找到会话"),
        ("未找到 ~/.codex/sessions，请确认已安装 Codex CLI",
         "未找到 ~/.codex/sessions"),
        ("Codex 会话中没有额度数据（需 ChatGPT 订阅登录且直连）",
         "Codex 会话中没有额度数据"),
        ("~/.codex/sessions 下没有会话记录", "~/.codex/sessions 下没有会话记录"),
    )
    for raw, shown in samples:
        codex_fail = build_payload(
            cfg, cursor, None, False, deepseek, None, False,
            None, raw, False, claude, None, False, agy, None, False)
        codex_rows = section(codex_fail, 0)
        expect(len(codex_rows) == 2, "ChatGPT 读取失败应是标题和去设置：%r" % (codex_rows,))
        expect(_empty_title_ok(codex_rows[0], "ChatGPT 不可用", shown),
               "ChatGPT 读取失败的标题不对：%s -> %r" % (raw, codex_rows[0]))
        expect(_action_row_ok(codex_rows[1], "去设置…", "open-settings", source="codex"),
               "ChatGPT 去设置入口不对：%r" % (codex_rows[1],))
        expect(not any(entry.get("action") in ("configure-cursor-token", "configure-deepseek-key", "configure-claude-key")
                       or entry.get("href") for entry in codex_rows),
               "ChatGPT 不应有直接配置入口或外链")

    normal_title = _menu_sections(baseline["menu"])[0][0]
    expect(normal_title.get("kind") == "item" and not normal_title.get("tabs"),
           "正常区块标题本身不缩进")
    expect(all(row.get("kind") == "item" for row in (cursor_rows + agy_rows + codex_rows)),
           "空态不应再用缩进行")



def _detail_source_sequence(menu):
    """按分隔线切开下拉详情，识别每个数据源区块的先后。页脚不算。"""
    blocks = []
    current = []
    for entry in menu:
        if entry.get("kind") == "sep":
            if current:
                blocks.append(current)
                current = []
            continue
        current.append(entry)
    if current:
        blocks.append(current)
    sequence = []
    for block in blocks:
        blob = []
        for entry in block:
            if entry.get("title"):
                blob.append(entry["title"])
            for segment in entry.get("segments") or []:
                blob.append(segment.get("text") or "")
        text = " ".join(blob)
        if "上次更新" in text or "手动刷新" in text or "数据为缓存值" in text:
            continue
        if "ChatGPT" in text:
            sequence.append("codex")
        elif "Antigravity" in text:
            sequence.append("agy")
        elif "DeepSeek" in text:
            sequence.append("deepseek")
        elif "Claude" in text:
            sequence.append("claude")
        elif "Cursor" in text or "Grok Bot" in text:
            sequence.append("cursor")
    return sequence


def _expect_source_order(expect):
    expect(normalize_source_order(None) == list(SOURCE_ORDER_DEFAULT),
           "没有顺序时应是默认：ChatGPT、Claude、Antigravity、Cursor、DeepSeek、Command Code")
    expect(normalize_source_order(["deepseek", "deepseek", "nope", "codex"])
           == ["deepseek", "codex", "claude", "agy", "cursor", "commandcode"],
           "非法和重复 id 应丢掉，缺的补在后面")
    expect(usage_panel_order({"display": {"sourceOrder": ["cursor", "agy", "codex"]}})
           == ["cursor", "codex", "claude", "deepseek", "commandcode"],
           "用量面板不应出现 Antigravity")

    future = int(time.time()) + 3600
    cfg = deep_merge(DEFAULT_CONFIG, {"agy": {"menu": True, "detail": True}})
    codex = {"primaryPct": 4, "secondaryPct": 60, "ts": 100}
    claude = {
        "session": {"pct": 12, "resetsAt": future},
        "week": {"pct": 34, "resetsAt": future},
        "models": [], "extra": None, "error": None, "ts": 100,
    }
    cursor = {"modelsPct": 10, "otherPct": 20, "totalPct": 15, "ts": 100}
    deepseek = {
        "total": "30", "currency": "CNY", "available": True,
        "granted": "1", "toppedUp": "29", "error": None, "ts": 100,
    }
    agy = {"ts": 100, "buckets": [
        {"id": "gemini-5h", "label": "Gemini 5h", "usedPct": 0, "resetsAt": future},
        {"id": "gemini-weekly", "label": "Gemini 7d", "usedPct": 25, "resetsAt": future},
    ]}
    args = (
        cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False,
    )
    default_payload = build_payload(cfg, *args)
    default_columns = [column["label"] for column in default_payload["columns"]]
    expect(default_columns == ["ChatGPT", "Claude", "Antigravity", "Cursor", "DeepSeek"],
           "默认菜单栏顺序不对：%s" % default_columns)
    expect(default_payload.get("sourceOrder") == list(SOURCE_ORDER_DEFAULT),
           "payload 应带上默认顺序：%s" % default_payload.get("sourceOrder"))
    expect(_detail_source_sequence(default_payload["menu"])
           == ["codex", "claude", "agy", "cursor", "deepseek"],
           "默认详情顺序不对：%s" % _detail_source_sequence(default_payload["menu"]))

    custom = deep_merge(cfg, {"display": {"sourceOrder": ["deepseek", "cursor", "codex"]}})
    custom_payload = build_payload(custom, *args)
    custom_columns = [column["label"] for column in custom_payload["columns"]]
    expect(custom_columns == ["DeepSeek", "Cursor", "ChatGPT", "Claude", "Antigravity"],
           "自定义菜单栏顺序不对：%s" % custom_columns)
    expect(custom_payload.get("sourceOrder")
           == ["deepseek", "cursor", "codex", "claude", "agy", "commandcode"],
           "自定义顺序应补全缺失项：%s" % custom_payload.get("sourceOrder"))
    expect(_detail_source_sequence(custom_payload["menu"])
           == ["deepseek", "cursor", "codex", "claude", "agy"],
           "自定义详情顺序不对：%s" % _detail_source_sequence(custom_payload["menu"]))


def _expect_guardrails(expect):
    """401/403 同凭据熔断、429 指数退避、state 容错与 fetch 缓存 60s 下限。"""
    import shutil
    import tempfile

    # 1. display.cacheSeconds.fetch 下限 60 秒，默认仍 300 秒
    expect(clamp_fetch_cache_seconds(0) == 60, "0 秒应钳制到 60")
    expect(clamp_fetch_cache_seconds(10) == 60, "10 秒应钳制到 60")
    expect(clamp_fetch_cache_seconds(-5) == 60, "负数应钳制到 60")
    expect(clamp_fetch_cache_seconds(59) == 60, "59 秒应钳制到 60")
    expect(clamp_fetch_cache_seconds(59.9) == 60, "59.9 秒应钳制到 60")
    expect(clamp_fetch_cache_seconds(60) == 60, "60 秒应保留")
    expect(clamp_fetch_cache_seconds(300) == 300, "默认 300 秒应保留")
    expect(clamp_fetch_cache_seconds(600) == 600, "大于 60 的值应保留")
    expect(clamp_fetch_cache_seconds("bad") == 300, "非法字符串应回退 300")
    expect(clamp_fetch_cache_seconds(None) == 300, "缺失值应回退 300")
    expect(clamp_fetch_cache_seconds(True) == 300, "布尔值不应按数字处理")
    expect(clamp_fetch_cache_seconds(float("nan")) == 300, "NaN 应回退 300")
    expect(normalize_config({})["display"]["cacheSeconds"]["fetch"] == 300,
           "空配置默认 fetch 缓存应为 300")
    expect(normalize_config({"display": {"cacheSeconds": {"fetch": 10}}})
           ["display"]["cacheSeconds"]["fetch"] == 60,
           "config 中小于 60 的 fetch 缓存应钳制到 60")

    # 2. 401/403 状态传递与同凭据熔断
    for code in (401, 403):
        try:
            claude_interpret(code, None)
            expect(False, "Claude %d 应抛出 CredentialError" % code)
        except CredentialError as exc:
            expect(exc.status == code, "Claude %d 应保留状态码：%r" % (code, exc.status))

    raw_secret_a = "sk-ant-sid01-SUPER-SECRET-TOKEN-A"
    raw_secret_b = "sk-ant-sid01-SUPER-SECRET-TOKEN-B"
    cid_a = cred_id(raw_secret_a)
    cid_b = cred_id(raw_secret_b)
    state = {}
    calls = {"n": 0}

    def claude_403():
        calls["n"] += 1
        raise CredentialError("Claude 密钥已失效（登录已过期或已退出）", status=403)

    data, err, stale, drop = resolve_guarded(
        "claude", True, claude_403, {"ts": 1, "credId": cid_a, "session": {"pct": 10}},
        False, state, current_cid=cid_a, manual=False, now=1000.0)
    expect(calls["n"] == 1 and data is None and drop and not stale and "密钥已失效" in err,
           "首次 403 应抛错并丢弃旧缓存")
    dumped_state = json.dumps(state, ensure_ascii=False)
    expect(raw_secret_a not in dumped_state and cid_a in dumped_state,
           "state.json 只能存凭据哈希指纹，严禁出现原文")
    expect(_read_circuit(state, "claude")["status"] == 403, "应记录 403 熔断状态")

    # 后台定时刷新同 credId：跳过远程请求，维持原错误提示
    data, err, stale, drop = resolve_guarded(
        "claude", True, claude_403, None, False, state,
        current_cid=cid_a, manual=False, now=1060.0)
    expect(calls["n"] == 1 and data is None and not stale and not drop and "密钥已失效" in err,
           "同 credId 熔断期间后台刷新应跳过远程请求并维持错误提示")

    # 手动刷新：绕过/解除熔断并重新请求一次；若仍 403 则继续熔断
    data, err, stale, drop = resolve_guarded(
        "claude", True, claude_403, None, False, state,
        current_cid=cid_a, manual=True, now=1120.0)
    expect(calls["n"] == 2 and data is None and drop and _read_circuit(state, "claude") is not None,
           "手动刷新应重新请求一次，仍 403 时维持熔断")

    # 更换凭据（credId 变化）：自动解除熔断并重新请求
    def claude_ok():
        calls["n"] += 1
        return {"ts": 1200.0, "credId": cid_b, "session": {"pct": 22}, "error": None}

    data, err, stale, drop = resolve_guarded(
        "claude", True, claude_ok, None, False, state,
        current_cid=cid_b, manual=False, now=1200.0)
    expect(calls["n"] == 3 and err is None and data["session"]["pct"] == 22,
           "更换凭据后应自动解除熔断并成功取数")
    expect(_read_circuit(state, "claude") is None and "guardrails" not in state,
           "成功后应清除熔断记录")

    # DeepSeek 401 同样触发同凭据熔断，后台跳过，更换凭据解除
    ds_auth_state = {}
    ds_auth_calls = {"n": 0}

    def ds_401():
        ds_auth_calls["n"] += 1
        raise CredentialError("DeepSeek 密钥已失效", status=401)

    data, err, stale, drop = resolve_guarded(
        "deepseek", True, ds_401, {"ts": 1, "credId": cid_a, "total": "9.0"},
        False, ds_auth_state, current_cid=cid_a, manual=False, now=1500.0)
    expect(ds_auth_calls["n"] == 1 and data is None and drop and not stale
           and _read_circuit(ds_auth_state, "deepseek")["status"] == 401,
           "DeepSeek 401 应丢缓存并记录 401 熔断")
    data, err, stale, drop = resolve_guarded(
        "deepseek", True, ds_401, None, False, ds_auth_state,
        current_cid=cid_a, manual=False, now=1560.0)
    expect(ds_auth_calls["n"] == 1 and data is None and "密钥已失效" in err,
           "DeepSeek 401 同凭据后台刷新应跳过远程请求")

    # Cursor / DeepSeek 返回 403（如 Cloudflare/风控拦截）同样熔断并跳过后台刷新
    cursor_calls = {"n": 0}
    cursor_cached = {"ts": 100.0, "credId": cid_a, "modelsPct": 12.0}

    def cursor_403():
        cursor_calls["n"] += 1
        raise HttpStatusError(403)

    data, err, stale, drop = resolve_guarded(
        "cursor", True, cursor_403, cursor_cached, False, state,
        current_cid=cid_a, manual=False, now=2000.0)
    expect(cursor_calls["n"] == 1 and stale and not drop and err == "HTTP 403",
           "Cursor 403 应记录熔断并保留降级缓存")
    data, err, stale, drop = resolve_guarded(
        "cursor", True, cursor_403, cursor_cached, False, state,
        current_cid=cid_a, manual=False, now=2060.0)
    expect(cursor_calls["n"] == 1 and stale and data == cursor_cached and err == "HTTP 403",
           "Cursor 403 熔断期内后台刷新应跳过远程请求")

    # 手动刷新成功解除熔断
    def cursor_ok():
        cursor_calls["n"] += 1
        return {"ts": 2100.0, "credId": cid_a, "modelsPct": 15.0}

    data, err, stale, drop = resolve_guarded(
        "cursor", True, cursor_ok, cursor_cached, False, state,
        current_cid=cid_a, manual=True, now=2100.0)
    expect(cursor_calls["n"] == 2 and err is None and not stale and data["modelsPct"] == 15.0,
           "手动刷新成功后应解除 Cursor 熔断")
    expect(_read_circuit(state, "cursor") is None, "Cursor 熔断应已清除")

    # 3. 429 指数退避与 Retry-After 解析
    base_now = 1700000000.0
    expect(parse_retry_after("120", now=base_now) == 120.0, "秒数 Retry-After 应正确解析")
    expect(parse_retry_after(" 0 ", now=base_now) == 0.0, "0 秒 Retry-After 应解析为 0")
    future_http_date = email.utils.formatdate(base_now + 2400, usegmt=True)
    parsed_date = parse_retry_after(future_http_date, now=base_now)
    expect(parsed_date is not None and abs(parsed_date - 2400.0) <= 1.0,
           "HTTP 日期 Retry-After 应正确解析：%r" % (parsed_date,))
    past_http_date = email.utils.formatdate(base_now - 60, usegmt=True)
    expect(parse_retry_after(past_http_date, now=base_now) == 0.0, "过去时间的 HTTP 日期应归 0")
    for bad_header in (None, "", "   ", "-10", "abc", "12.5"):
        expect(parse_retry_after(bad_header, now=base_now) is None,
               "非法 Retry-After 应返回 None：%r" % (bad_header,))

    expect(compute_backoff_seconds(1, now=base_now) == 900.0, "第 1 次 429 应退避 15m")
    expect(compute_backoff_seconds(2, now=base_now) == 1800.0, "第 2 次 429 应退避 30m")
    expect(compute_backoff_seconds(3, now=base_now) == 3600.0, "第 3 次 429 应退避 60m")
    expect(compute_backoff_seconds(4, now=base_now) == 3600.0, "第 4 次 429 应封顶 60m")
    expect(compute_backoff_seconds(1, retry_after="60", now=base_now) == 900.0,
           "Retry-After 小于退避值时应取较大值 15m")
    expect(compute_backoff_seconds(1, retry_after="2400", now=base_now) == 2400.0,
           "Retry-After 大于退避值时应取较大值")
    expect(compute_backoff_seconds(1, retry_after="7200", now=base_now) == 3600.0,
           "Retry-After 超过 60m 时应封顶 60m")
    too_far_date = email.utils.formatdate(base_now + 9000, usegmt=True)
    expect(compute_backoff_seconds(1, retry_after=too_far_date, now=base_now) == 3600.0,
           "HTTP 日期 Retry-After 超过 60m 时应封顶 60m")

    # 429 冷却期跳过、手动绕过、递增与成功后重置
    ds_state = {}
    ds_cached = {"ts": 100.0, "credId": cid_a, "total": "12.0", "currency": "CNY", "error": None}
    ds_calls = {"n": 0}

    def ds_429(retry_after=None):
        def _run():
            ds_calls["n"] += 1
            raise HttpStatusError(429, retry_after=retry_after)
        return _run

    data, err, stale, drop = resolve_guarded(
        "deepseek", True, ds_429("1200"), ds_cached, False, ds_state,
        current_cid=cid_a, manual=False, now=base_now)
    backoff = _read_backoff(ds_state, "deepseek")
    expect(ds_calls["n"] == 1 and stale and not drop and data == ds_cached and err == "HTTP 429",
           "首次 429 应降级展示缓存")
    expect(backoff and backoff["count"] == 1 and backoff["until"] == base_now + 1200.0,
           "应按 Retry-After 取较大值 1200s 冷却：%r" % (backoff,))

    # 冷却期内后台刷新跳过远程请求
    data, err, stale, drop = resolve_guarded(
        "deepseek", True, ds_429(), ds_cached, False, ds_state,
        current_cid=cid_a, manual=False, now=base_now + 600.0)
    expect(ds_calls["n"] == 1 and stale and data == ds_cached and err == "HTTP 429",
           "冷却期内后台刷新应跳过远程请求并继续降级缓存")

    # 手动刷新可绕过一次；若仍 429 则继续递增退避（30m）
    data, err, stale, drop = resolve_guarded(
        "deepseek", True, ds_429(), ds_cached, False, ds_state,
        current_cid=cid_a, manual=True, now=base_now + 660.0)
    backoff = _read_backoff(ds_state, "deepseek")
    expect(ds_calls["n"] == 2 and backoff["count"] == 2
           and backoff["until"] == base_now + 660.0 + 1800.0,
           "手动刷新绕过仍 429 时应递增到 30m：%r" % (backoff,))

    # 冷却期满后再次 429：封顶 60m
    t3 = base_now + 660.0 + 1800.0
    data, err, stale, drop = resolve_guarded(
        "deepseek", True, ds_429(), ds_cached, False, ds_state,
        current_cid=cid_a, manual=False, now=t3)
    backoff = _read_backoff(ds_state, "deepseek")
    expect(ds_calls["n"] == 3 and backoff["count"] == 3
           and backoff["until"] == t3 + 3600.0,
           "第 3 次 429 应封顶 60m：%r" % (backoff,))

    # 冷却期满后成功取数：重置退避计数
    def ds_ok():
        ds_calls["n"] += 1
        return {"ts": t3 + 3600.0, "credId": cid_a, "total": "10.0", "currency": "CNY", "error": None}

    data, err, stale, drop = resolve_guarded(
        "deepseek", True, ds_ok, ds_cached, False, ds_state,
        current_cid=cid_a, manual=False, now=t3 + 3600.0)
    expect(ds_calls["n"] == 4 and err is None and not stale and data["total"] == "10.0",
           "冷却期满后成功取数应返回新数据")
    expect(_read_backoff(ds_state, "deepseek") is None and "guardrails" not in ds_state,
           "成功后应重置退避计数")

    # 重置后再次 429 从 15m 重新起算
    data, err, stale, drop = resolve_guarded(
        "deepseek", True, ds_429(), ds_cached, False, ds_state,
        current_cid=cid_a, manual=False, now=t3 + 4000.0)
    backoff = _read_backoff(ds_state, "deepseek")
    expect(backoff["count"] == 1 and backoff["until"] == t3 + 4000.0 + 900.0,
           "重置后再次 429 应从 15m 起算：%r" % (backoff,))

    # 手动刷新绕过普通缓存 TTL：缓存新鲜时也必须真正重取（#54）
    ttl_state = {}
    ttl_cached = {"ts": 100.0, "credId": cid_a, "modelsPct": 12.0}
    ttl_calls = {"n": 0}

    def ttl_ok():
        ttl_calls["n"] += 1
        return {"ts": 200.0, "credId": cid_a, "modelsPct": 33.0}

    data, err, stale, drop = resolve_guarded(
        "cursor", True, ttl_ok, ttl_cached, True, ttl_state,
        current_cid=cid_a, manual=False, now=150.0)
    expect(ttl_calls["n"] == 0 and data == ttl_cached,
           "自动刷新在缓存期内应命中缓存不发请求")

    data, err, stale, drop = resolve_guarded(
        "cursor", True, ttl_ok, ttl_cached, True, ttl_state,
        current_cid=cid_a, manual=True, now=160.0)
    expect(ttl_calls["n"] == 1 and err is None and data["modelsPct"] == 33.0,
           "手动刷新应绕过 TTL 并真正重取：%r" % (data,))

    # 10 秒手动防连点 + 时钟回拨/非有限值保护
    throttle_state = {"manualTs": 1000.0}
    expect(manual_throttled(throttle_state, 1005.0) is True,
           "10 秒内应判定为连点并跳过网络请求")
    expect(manual_throttled(throttle_state, 1010.0) is False,
           "满 10 秒后应允许再次手动取数")
    expect(manual_throttled({}, 1005.0) is False, "没有记录时不应节流")
    expect(manual_throttled({"manualTs": "bad"}, 1005.0) is False,
           "损坏记录应按未节流处理")
    # 时钟回拨（manualTs 在未来）与非有限值不得锁死手动刷新
    expect(manual_throttled({"manualTs": 1000.0}, 1000.0 - 3600.0) is False,
           "时钟回拨导致 manualTs 在未来时不应节流")
    expect(manual_throttled({"manualTs": "inf"}, 1000.0) is False,
           "inf 不应节流")
    expect(manual_throttled({"manualTs": "nan"}, 1000.0) is False,
           "nan 不应节流")
    expect(manual_throttled({"manualTs": float("inf")}, 1000.0) is False,
           "浮点 inf 不应节流")
    expect(manual_throttled({"manualTs": 1000.0}, float("nan")) is False,
           "now 为 nan 时不应节流")

    # 命中防连点时网络源跳过 fetcher，只回显缓存；ChatGPT 仍重扫本地
    expect(network_manual_skip(True, {"manualTs": 1000.0}, 1002.0) == (False, True),
           "2 秒内连点应标记跳过网络请求")
    expect(network_manual_skip(True, {"manualTs": 1000.0}, 1010.0) == (True, False),
           "满 10 秒应允许网络重取")
    expect(network_manual_skip(False, {"manualTs": 1000.0}, 1002.0) == (False, False),
           "自动刷新不走手动防连点")
    skip_calls = {"n": 0}

    def skip_fetch_fn():
        skip_calls["n"] += 1
        return {"ts": 200.0, "credId": cid_a, "modelsPct": 99.0}

    skip_state = {}
    skip_cached = {"ts": 100.0, "credId": cid_a, "modelsPct": 12.0}
    data, err, stale, drop = resolve_guarded(
        "cursor", True, skip_fetch_fn, skip_cached, False, skip_state,
        current_cid=cid_a, manual=False, skip_fetch=True, now=1002.0)
    expect(skip_calls["n"] == 0 and data == skip_cached and err is None and not stale,
           "防连点应跳过 fetcher 并回显缓存：%r" % (data,))
    error_cached = {"ts": 100.0, "credId": cid_a, "error": "上次失败"}
    data, err, stale, drop = resolve_guarded(
        "cursor", True, skip_fetch_fn, error_cached, False, skip_state,
        current_cid=cid_a, manual=False, skip_fetch=True, now=1002.0)
    expect(skip_calls["n"] == 0 and data is None and err == "上次失败",
           "防连点应回显上次错误且不发请求")
    data, err, stale, drop = resolve_guarded(
        "cursor", True, skip_fetch_fn, None, False, skip_state,
        current_cid=cid_a, manual=False, skip_fetch=True,
        last_error="上次超时", now=1002.0)
    expect(skip_calls["n"] == 0 and data is None and err == "上次超时",
           "防连点无缓存时应回显持久化的上次错误")

    # 过期缓存 -> 第 1 次 --manual 超时 stale=True -> 2 秒内再点 --manual 仍保持 stale=True 与失败提示
    timeout_calls = {"n": 0}

    def timeout_then_ok_fetcher():
        timeout_calls["n"] += 1
        if timeout_calls["n"] == 1:
            raise RuntimeError("请求超时")
        return {"ts": 1015.0, "credId": cid_a, "modelsPct": 55.0}

    stale_state = {}
    stale_last_errors = {}
    expired_cached = {"ts": 100.0, "credId": cid_a, "modelsPct": 12.0}
    manual_1, skip_1 = network_manual_skip(True, stale_state, 1000.0)
    expect(manual_1 is True and skip_1 is False, "首次手动不应被节流")
    data1, err1, stale1, _ = resolve_guarded(
        "cursor", True, timeout_then_ok_fetcher, expired_cached, False, stale_state,
        current_cid=cid_a, manual=manual_1, skip_fetch=skip_1,
        last_error=stale_last_errors.get("cursor"), now=1000.0)
    stale_state["manualTs"] = 1000.0
    update_last_errors(
        stale_last_errors,
        [("cursor", data1, err1, stale1, False)],
        skip_network=skip_1)
    expect(timeout_calls["n"] == 1 and data1 == expired_cached
           and stale1 is True and err1 == "请求超时"
           and stale_last_errors.get("cursor") == "请求超时",
           "首次手动超时应降级为 stale=True 并持久化 lastErrors")

    manual_2, skip_2 = network_manual_skip(True, stale_state, 1002.0)
    expect(manual_2 is False and skip_2 is True, "2 秒内连点应命中防连点")
    data2, err2, stale2, _ = resolve_guarded(
        "cursor", True, timeout_then_ok_fetcher, expired_cached, False, stale_state,
        current_cid=cid_a, manual=manual_2, skip_fetch=skip_2,
        last_error=stale_last_errors.get("cursor"), now=1002.0)
    update_last_errors(
        stale_last_errors,
        [("cursor", data2, err2, stale2, False)],
        skip_network=skip_2)
    expect(timeout_calls["n"] == 1 and data2 == expired_cached
           and stale2 is True and err2 == "请求超时"
           and stale_last_errors.get("cursor") == "请求超时",
           "防连点回显缓存时不得丢失 stale=True 与上次错误：%r %r %r" % (stale2, err2, stale_last_errors))

    manual_3, skip_3 = network_manual_skip(True, stale_state, 1015.0)
    data3, err3, stale3, _ = resolve_guarded(
        "cursor", True, timeout_then_ok_fetcher, expired_cached, False, stale_state,
        current_cid=cid_a, manual=manual_3, skip_fetch=skip_3,
        last_error=stale_last_errors.get("cursor"), now=1015.0)
    update_last_errors(
        stale_last_errors,
        [("cursor", data3, err3, stale3, False)],
        skip_network=skip_3)
    expect(timeout_calls["n"] == 2 and data3["modelsPct"] == 55.0
           and stale3 is False and err3 is None and "cursor" not in stale_last_errors,
           "满 10 秒真实取数成功后应清除 lastErrors")

    # TTL 内缓存 -> 手动超时写入 lastErrors -> 自动刷新命中 TTL 缓存（不清除）-> 手动连点仍保留 stale=True 与失败提示 -> 满 10 秒真实取数成功后清除
    ttl_edge_calls = {"n": 0}

    def ttl_edge_fetcher():
        ttl_edge_calls["n"] += 1
        if ttl_edge_calls["n"] == 1:
            raise RuntimeError("请求超时")
        return {"ts": 1015.0, "credId": cid_a, "modelsPct": 66.0}

    ttl_edge_state = {}
    ttl_edge_errors = {}
    fresh_cached = {"ts": 940.0, "credId": cid_a, "modelsPct": 22.0}
    m1, s1 = network_manual_skip(True, ttl_edge_state, 1000.0)
    d1, e1, st1, _ = resolve_guarded(
        "cursor", True, ttl_edge_fetcher, fresh_cached, True, ttl_edge_state,
        current_cid=cid_a, manual=m1, skip_fetch=s1,
        last_error=ttl_edge_errors.get("cursor"), now=1000.0)
    ttl_edge_state["manualTs"] = 1000.0
    update_last_errors(
        ttl_edge_errors,
        [("cursor", d1, e1, st1, False)],
        skip_network=s1)
    expect(ttl_edge_calls["n"] == 1 and st1 is True and e1 == "请求超时"
           and ttl_edge_errors.get("cursor") == "请求超时",
           "TTL 内手动超时应写入 lastErrors")

    # 1 秒后自动刷新命中 TTL 缓存（fresh=True, manual=False）：未真正取数，不得清除 lastErrors
    m_auto, s_auto = network_manual_skip(False, ttl_edge_state, 1001.0)
    d_auto, e_auto, st_auto, _ = resolve_guarded(
        "cursor", True, ttl_edge_fetcher, fresh_cached, True, ttl_edge_state,
        current_cid=cid_a, manual=m_auto, skip_fetch=s_auto,
        last_error=ttl_edge_errors.get("cursor"), now=1001.0)
    update_last_errors(
        ttl_edge_errors,
        [("cursor", d_auto, e_auto, st_auto, True and not m_auto)],
        skip_network=s_auto)
    expect(ttl_edge_calls["n"] == 1 and e_auto is None and st_auto is False
           and ttl_edge_errors.get("cursor") == "请求超时",
           "自动刷新命中 TTL 缓存时不得清除 lastErrors")

    # 2 秒内手动连点：仍保留 stale=True 与失败提示
    m2, s2 = network_manual_skip(True, ttl_edge_state, 1002.0)
    d2, e2, st2, _ = resolve_guarded(
        "cursor", True, ttl_edge_fetcher, fresh_cached, True, ttl_edge_state,
        current_cid=cid_a, manual=m2, skip_fetch=s2,
        last_error=ttl_edge_errors.get("cursor"), now=1002.0)
    update_last_errors(
        ttl_edge_errors,
        [("cursor", d2, e2, st2, True and not m2)],
        skip_network=s2)
    expect(ttl_edge_calls["n"] == 1 and d2 == fresh_cached
           and st2 is True and e2 == "请求超时"
           and ttl_edge_errors.get("cursor") == "请求超时",
           "自动刷新命中 TTL 后手动连点仍应保留 stale=True 与上次错误")

    # 满 10 秒手动刷新真实取数成功后清除 lastErrors
    m3, s3 = network_manual_skip(True, ttl_edge_state, 1015.0)
    d3, e3, st3, _ = resolve_guarded(
        "cursor", True, ttl_edge_fetcher, fresh_cached, True, ttl_edge_state,
        current_cid=cid_a, manual=m3, skip_fetch=s3,
        last_error=ttl_edge_errors.get("cursor"), now=1015.0)
    update_last_errors(
        ttl_edge_errors,
        [("cursor", d3, e3, st3, True and not m3)],
        skip_network=s3)
    expect(ttl_edge_calls["n"] == 2 and d3["modelsPct"] == 66.0
           and st3 is False and e3 is None and "cursor" not in ttl_edge_errors,
           "满 10 秒真实取数成功后应清除 lastErrors")

    # 旧凭据 401 写入 lastErrors -> 更换新凭据/服务名 -> 2 秒内手动刷新命中防连点 -> credentials 不得误标 invalid
    cid_b = "cred-b-hash"
    rotate_state = {}
    rotate_errors = {}

    def claude_401_old():
        raise CredentialError("Claude 密钥已失效（HTTP 401）", status=401)

    rm1, rs1 = network_manual_skip(True, rotate_state, 2000.0)
    rd1, re1, rst1, _ = resolve_guarded(
        "claude", True, claude_401_old, None, False, rotate_state,
        current_cid=cid_a, manual=rm1, skip_fetch=rs1,
        last_error=rotate_errors.get("claude"), now=2000.0)
    rotate_state["manualTs"] = 2000.0
    update_last_errors(
        rotate_errors,
        [("claude", rd1, re1, rst1, False, cid_a)],
        skip_network=rs1)
    expect(rotate_errors.get("claude") == {"error": "Claude 密钥已失效（HTTP 401）", "credId": cid_a},
           "lastErrors 应绑定对应凭据指纹 credId：%r" % (rotate_errors.get("claude"),))

    rm2, rs2 = network_manual_skip(True, rotate_state, 2002.0)
    expect(rm2 is False and rs2 is True, "2 秒内手动刷新应命中防连点")
    rd2, re2, rst2, _ = resolve_guarded(
        "claude", True, claude_401_old, None, False, rotate_state,
        current_cid=cid_b, manual=rm2, skip_fetch=rs2,
        last_error=rotate_errors.get("claude"), now=2002.0)
    expect(rd2 is None and re2 is None and rst2 is False,
           "更换新凭据后 2 秒内防连点不得回显旧凭据 401：%r %r" % (rd2, re2))
    rotate_creds = build_credential_states(
        DEFAULT_CONFIG,
        claude=rd2, claude_err=re2,
        cred_ids={"claude": cid_b, "cursor": cid_b, "deepseek": cid_b},
        state=rotate_state,
    )
    expect(rotate_creds["claude"]["status"] == "configured",
           "新凭据在防连点期间不得被旧 401 误标为 invalid：%r" % (rotate_creds["claude"],))
    expect(read_last_error("旧字符串错误", current_cid=cid_b) == "旧字符串错误"
           and read_last_error({"error": "HTTP 401", "credId": cid_a}, current_cid=cid_a) == "HTTP 401"
           and read_last_error({"error": "HTTP 401", "credId": cid_a}, current_cid=cid_b) is None,
           "read_last_error 应兼容旧字符串格式并隔离不同 credId")
    # ChatGPT 手动时始终 fresh=False，本地重扫不受节流影响
    codex_calls = {"n": 0}

    def codex_fetch():
        codex_calls["n"] += 1
        return {"ts": 1.0, "snapshotAt": 1}

    resolve(True, codex_fetch, {"ts": 0.0, "snapshotAt": 1}, False)
    expect(codex_calls["n"] == 1, "手动刷新 ChatGPT 应重扫本地文件")

    inferred = apply_reset_inference({
        "snapshotAt": 123, "primaryPct": 5, "primaryResetsAt": 0,
        "secondaryPct": 5, "secondaryResetsAt": 0})
    expect(inferred["snapshotAt"] == 123, "重置推断应保留快照时间")

    # 4. 损坏/缺字段 state 容错
    bad_states = [
        {},
        {"guardrails": "broken"},
        {"guardrails": {"claude": "broken"}},
        {"guardrails": {"claude": {"circuit": {"status": 500, "credId": cid_a, "error": "x"}}}},
        {"guardrails": {"claude": {"circuit": {"status": 401, "error": "x"}}}},
        {"guardrails": {"claude": {"backoff": {"count": True, "until": 9999999999}}}},
        {"guardrails": {"claude": {"backoff": {"count": 1, "until": "bad"}}}},
        {"guardrails": {"claude": {"backoff": {"count": 0, "until": 9999999999}}}},
    ]
    for bad_state in bad_states:
        expect(_read_circuit(bad_state, "claude") is None,
               "损坏熔断记录应按无记录处理：%r" % (bad_state,))
        expect(_read_backoff(bad_state, "claude") is None,
               "损坏退避记录应按无记录处理：%r" % (bad_state,))

    tmp = tempfile.mkdtemp()
    old_state_path = STATE_PATH
    old_config_path = CONFIG_PATH
    try:
        globals()["STATE_PATH"] = os.path.join(tmp, "state.json")
        globals()["CONFIG_PATH"] = os.path.join(tmp, "config.json")
        with open(STATE_PATH, "w", encoding="utf-8") as handle:
            handle.write("[]")
        expect(load_state() == {}, "顶层非对象的 state.json 应回退空字典")
        with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
            json.dump({"display": {"cacheSeconds": {"fetch": 5}}}, handle)
        expect(load_config()["display"]["cacheSeconds"]["fetch"] == 60,
               "load_config 应将低于 60 秒的 fetch 缓存钳制到 60")
    finally:
        globals()["STATE_PATH"] = old_state_path
        globals()["CONFIG_PATH"] = old_config_path
        shutil.rmtree(tmp)


def _expect_trend_history(expect):
    import shutil
    import tempfile

    tmp = tempfile.mkdtemp()
    try:
        hist = os.path.join(tmp, "history")
        now = 1800000000.0

        def read_doc(source, directory=hist):
            with open(history_path(source, directory), encoding="utf-8") as handle:
                return json.load(handle)

        codex_data = {
            "primaryPct": 20.0, "primaryResetsAt": now + 3600,
            "secondaryPct": 5.0, "secondaryResetsAt": now + 86400,
        }
        results = record_histories(
            DEFAULT_CONFIG, {"codex": codex_data}, now, history_dir=hist)
        expect(results.get("codex") is True, "成功取数应写入历史")
        doc = read_doc("codex")
        expect(doc["version"] == HISTORY_VERSION and doc["source"] == "codex",
               "历史文件头不对")
        expect(set(doc["series"]) == {"primary", "secondary"},
               "Codex 两个窗口应分别记录：%r" % (doc.get("series"),))
        expect(doc["series"]["primary"]["points"] == [[now, 20.0]],
               "首个样本应保存百分比：%r" % (doc["series"]["primary"],))
        expect(not os.path.exists(history_path("deepseek", hist)),
               "未取数的源不应生成历史文件")

        deepseek_data = {"total": "12.50", "currency": "CNY",
                         "available": True, "error": None}
        results = record_histories(
            DEFAULT_CONFIG,
            {"codex": codex_data, "deepseek": deepseek_data},
            now + 300, history_dir=hist)
        expect(results.get("codex") is True and results.get("deepseek") is True,
               "多源应各自写入成功：%r" % (results,))
        doc = read_doc("codex")
        expect(len(doc["series"]["primary"]["points"]) == 2
               and doc["series"]["primary"]["points"][-1] == [now + 300, 20.0],
               "同窗口新样本应追加：%r" % (doc["series"]["primary"],))
        ds = read_doc("deepseek")
        balance = ds["series"]["balance"]
        expect(balance["kind"] == "balance" and balance["currency"] == "CNY"
               and balance["points"] == [[now + 300, 12.5]],
               "余额历史应独立保存数值与币种：%r" % (balance,))

        append_history_samples(
            "deepseek", {"balance": {"kind": "balance", "value": 11.75,
                                     "currency": "CNY", "reset": 0}},
            now + 300, history_dir=hist)
        ds = read_doc("deepseek")
        expect(ds["series"]["balance"]["points"] == [[now + 300, 11.75]],
               "同时间戳样本应替换而不是重复：%r" % (ds["series"]["balance"],))

        codex_new = {
            "primaryPct": 3.0, "primaryResetsAt": now + 3600 + 5 * 3600,
            "secondaryPct": 6.0, "secondaryResetsAt": now + 86400,
        }
        record_histories(DEFAULT_CONFIG, {"codex": codex_new}, now + 600, history_dir=hist)
        doc = read_doc("codex")
        expect(doc["series"]["primary"]["reset"] == now + 3600 + 5 * 3600,
               "新窗口 reset 应更新")
        expect(doc["series"]["primary"]["points"] == [[now + 600, 3.0]],
               "新计费窗口应丢弃旧点：%r" % (doc["series"]["primary"],))
        expect(len(doc["series"]["secondary"]["points"]) == 3,
               "同窗口另一系列应继续追加：%r" % (doc["series"]["secondary"],))

        codex_jitter = dict(codex_new)
        codex_jitter["secondaryResetsAt"] = now + 86400 + 45
        codex_jitter["secondaryPct"] = 8.0
        record_histories(DEFAULT_CONFIG, {"codex": codex_jitter}, now + 900, history_dir=hist)
        doc = read_doc("codex")
        expect(len(doc["series"]["secondary"]["points"]) == 4,
               "重置时间小幅抖动不应切开同一窗口：%r" % (doc["series"]["secondary"],))

        old_doc = {
            "version": 1, "source": "claude",
            "series": {"session": {
                "kind": "percent", "reset": now + 3600,
                "points": [
                    [now - HISTORY_RETENTION_SECONDS - 60, 10.0],
                    [now - HISTORY_RETENTION_SECONDS + 10, 11.0],
                    [now - 300, 12.0], [now, 13.0],
                ],
            }},
        }
        cleaned = cleanup_history_document(old_doc, now=now, source="claude")
        pts = cleaned["series"]["session"]["points"]
        expect(pts == [[now - HISTORY_RETENTION_SECONDS + 10, 11.0],
                       [now - 300, 12.0], [now, 13.0]],
               "超过 7 天的点应被清理：%r" % (pts,))
        save_history_document("claude", old_doc, history_dir=hist)
        loaded = load_history("claude", now=now, history_dir=hist)
        expect([p[0] for p in loaded["series"]["session"]["points"]]
               == [now - HISTORY_RETENTION_SECONDS + 10, now - 300, now],
               "读取展示时也应过滤过期点：%r" % (loaded["series"]["session"]["points"],))

        many = {"version": 1, "source": "cursor", "series": {"models": {
            "kind": "percent", "reset": now + 3600,
            "points": [[now - 3000 + i, float(i % 100)] for i in range(300)],
        }}}
        cleaned = cleanup_history_document(many, now=now, source="cursor")
        pts = cleaned["series"]["models"]["points"]
        expect(len(pts) == HISTORY_MAX_POINTS_PER_SERIES,
               "每系列应限制在 %d 点：%d" % (HISTORY_MAX_POINTS_PER_SERIES, len(pts)))
        expect(pts[0][0] == now - 3000 + 60 and pts[-1][0] == now - 3000 + 299,
               "容量清理应保留最近的点：%r .. %r" % (pts[0], pts[-1]))
        cap_doc = {"version": 1, "source": "agy", "series": {}}
        for i in range(40):
            cap_doc["series"]["bucket:%d" % i] = {
                "kind": "percent", "reset": now + 3600,
                "points": [[now - 100 + i, float(i)]],
            }
        cleaned = cleanup_history_document(cap_doc, now=now, source="agy")
        expect(len(cleaned["series"]) == HISTORY_MAX_SERIES_PER_SOURCE,
               "每源系列数应限制在 %d 个：%d" % (
                   HISTORY_MAX_SERIES_PER_SOURCE, len(cleaned["series"])))
        expect("bucket:0" not in cleaned["series"] and "bucket:39" in cleaned["series"],
               "系列超限时应丢掉最旧的系列")

        with open(history_path("claude", hist), "w", encoding="utf-8") as handle:
            handle.write("{bad json")
        expect(load_history("claude", now=now, history_dir=hist)["series"] == {},
               "损坏历史应回退为空而不是崩溃")
        record_histories(
            DEFAULT_CONFIG, {"claude": {
                "session": {"pct": 22.0, "resetsAt": now + 3600},
                "week": None, "models": [], "extra": None}},
            now + 60, history_dir=hist)
        doc = read_doc("claude")
        expect(doc["series"]["session"]["points"] == [[now + 60, 22.0]],
               "损坏文件后应能从新样本恢复写入：%r" % (doc,))

        off_cfg = deep_merge(DEFAULT_CONFIG, {"claude": {"menu": False, "detail": False}})
        results = record_histories(
            off_cfg,
            {"claude": {"session": {"pct": 50.0, "resetsAt": now + 3600},
                        "week": None, "models": [], "extra": None},
             "cursor": {"modelsPct": 1.0, "otherPct": 2.0, "totalPct": 3.0,
                        "cycleEnd": (now + 3600) * 1000, "grok": None}},
            now + 1000, history_dir=hist)
        expect("claude" not in results, "关闭的源不应写入历史：%r" % (results,))
        expect(results.get("cursor") is True, "其它开启的源应照常写入")
        cursor_doc = read_doc("cursor")
        expect(cursor_doc["series"]["models"]["points"][-1] == [now + 1000, 1.0]
               and cursor_doc["series"]["models"]["reset"] == now + 3600,
               "Cursor cycleEnd 毫秒应换成秒并记录：%r" % (cursor_doc,))
        detail_cfg = deep_merge(DEFAULT_CONFIG, {"claude": {"menu": False, "detail": True}})
        results = record_histories(
            detail_cfg,
            {"claude": {"session": {"pct": 55.0, "resetsAt": now + 3600},
                        "week": None, "models": [], "extra": None}},
            now + 1200, history_dir=hist)
        expect(results.get("claude") is True,
               "只开详情（仍取数）的源应记录历史：%r" % (results,))

        expect(collect_history_metrics(
            "codex", {"primaryPct": 1, "primaryResetsAt": now - 1}, now) == {},
               "已过重置时间的窗口不应记录为当前窗口")
        expect(collect_history_metrics(
            "deepseek", {"total": "0.00", "currency": "USD"}, now)["balance"]
               == {"kind": "balance", "value": 0.0, "reset": 0, "currency": "USD"},
               "0 余额应保留并带币种")
        expect(collect_history_metrics("deepseek", {"total": "", "error": None}, now) == {},
               "无余额数值时不记录")
        expect(collect_history_metrics(
            "deepseek", {"total": "1", "error": "未配置密钥"}, now) == {},
               "带 error 的结果不记录")

        bad_dir = os.path.join(tmp, "bad-history")
        os.makedirs(os.path.join(bad_dir, "claude.json"))
        results = record_histories(
            DEFAULT_CONFIG,
            {"claude": {"session": {"pct": 10.0, "resetsAt": now + 3600},
                        "week": None, "models": [], "extra": None},
             "deepseek": {"total": "9.00", "currency": "CNY", "error": None}},
            now + 1300, history_dir=bad_dir)
        expect(results.get("claude") is False and results.get("deepseek") is True,
               "单源历史写入失败应独立返回 False：%r" % (results,))
        expect(read_doc("deepseek", bad_dir)["series"]["balance"]["points"]
               == [[now + 1300, 9.0]], "失败源不应拖垮其它源的写入")
        blocked_parent = os.path.join(tmp, "file-not-dir")
        with open(blocked_parent, "w", encoding="utf-8") as handle:
            handle.write("x")
        results = record_histories(
            DEFAULT_CONFIG,
            {"deepseek": {"total": "9.00", "currency": "CNY", "error": None}},
            now + 1400, history_dir=os.path.join(blocked_parent, "history"))
        expect(results.get("deepseek") is False,
               "历史目录不可写时应返回 False 而不抛错：%r" % (results,))
    finally:
        shutil.rmtree(tmp)


def _expect_trend_calc(expect):
    now = 1800000000.0

    def near(value, target, tol=1e-3):
        return value is not None and abs(float(value) - float(target)) <= tol

    for points, reset in (
            ([], now + 3600),
            ([[now - 600, 40.0]], now + 3600),
            ([[now - 120, 40.0], [now, 50.0]], now + 3600)):
        summary = trend_summary("percent", points, reset, now)
        expect(summary["status"] == "insufficient",
               "样本不足应返回 insufficient：%r" % (summary,))
        expect(summary["secondsToExhaust"] is None and summary["slopePerHour"] is None,
               "样本不足不应给出估算数字：%r" % (summary,))
        text = format_trend_text(summary)
        expect(text is None, "样本不足不应生成趋势行文案：%r" % (text,))

    summary = trend_summary(
        "percent", [[now - 1800, 40.0], [now, 70.0]], now + 3600, now)
    expect(summary["status"] == "deplete" and near(summary["slopePerHour"], 60.0)
           and near(summary["secondsToExhaust"], 1800.0)
           and summary["enough"] is False,
           "速度与预计耗尽时间算错：%r" % (summary,))
    text = format_trend_text(summary)
    expect(text and text == "预计剩余 30 分钟",
           "耗尽预计文案不对：%r" % (text,))

    enough = trend_summary(
        "percent", [[now - 1800, 20.0], [now, 20.1]], now + 3 * 86400, now)
    expect(enough["status"] == "enough" and enough["enough"] is True
           and format_trend_text(enough) == "本窗口够用",
           "慢速用量应显示本窗口够用：%r" % (enough,))

    boundary_points = [[now - 1800, 20.0], [now, 40.0]]
    just = trend_summary("percent", boundary_points, now + 5400, now)
    expect(just["status"] == "enough" and near(just["secondsToExhaust"], 5400.0)
           and just["enough"] is True,
           "刚好在重置时刻到 100%% 应算本窗口够用：%r" % (just,))
    late_reset = trend_summary("percent", boundary_points, now + 5401, now)
    expect(late_reset["status"] == "deplete" and late_reset["enough"] is False,
           "耗尽早于重置时刻才算本窗口不够用：%r" % (late_reset,))

    exhausted = trend_summary(
        "percent", [[now - 1800, 80.0], [now, 100.0]], now + 3600, now)
    expect(exhausted["status"] == "exhausted"
           and format_trend_text(exhausted) == "额度已用尽",
           "100%% 应是额度已用尽：%r" % (exhausted,))

    flat = trend_summary("percent", [[now - 600, 20.0], [now, 20.0]], now + 3600, now)
    expect(flat["status"] == "flat" and flat["enough"] is True
           and format_trend_text(flat) == "本窗口够用",
           "零增速且窗口未结束应显示本窗口够用：%r" % (flat,))
    flat_no_reset = trend_summary(
        "percent", [[now - 600, 20.0], [now, 20.0]], 0, now)
    expect(flat_no_reset["status"] == "flat"
           and format_trend_text(flat_no_reset) is None,
           "没有重置时间时不生成趋势行：%r" % (flat_no_reset,))
    expect(format_trend_text({"kind": "percent", "status": "flat", "enough": False}) is None,
           "非 enough 的 flat 状态不应生成趋势行")

    reset_passed = trend_summary(
        "percent", [[now - 1800, 40.0], [now, 70.0]], now - 10, now)
    expect(reset_passed["status"] == "reset"
           and format_trend_text(reset_passed) is None,
           "已过重置时间不生成趋势行：%r" % (reset_passed,))

    recent = trend_summary(
        "percent",
        [[now - 7200, 10.0], [now - 4000, 10.0], [now - 900, 40.0], [now, 50.0]],
        now + 3600, now)
    expect(recent["sampleCount"] == 2 and near(recent["slopePerHour"], 40.0)
           and recent["values"] == [40.0, 50.0],
           "近 1 小时有足够样本时应优先用近 1 小时：%r" % (recent,))
    fallback = trend_summary(
        "percent",
        [[now - 7200, 10.0], [now - 5000, 20.0], [now - 100, 30.0]],
        0, now)
    expect(fallback["sampleCount"] == 3 and fallback["status"] != "insufficient",
           "近 1 小时不足时应退回本窗口样本：%r" % (fallback,))

    noisy = trend_summary(
        "percent",
        [[now, 50.0], [now - 1800, 40.0], [now - 900, float("nan")]],
        now + 3600, now)
    expect(noisy["sampleCount"] == 2 and near(noisy["slopePerHour"], 20.0)
           and noisy["status"] == "enough",
           "乱序与非法点应被清洗后计算：%r" % (noisy,))

    short_balance = trend_summary(
        "balance", [[now - 100, 10.0], [now, 9.0]], 0, now, currency="CNY")
    expect(short_balance["status"] == "insufficient"
           and format_trend_text(short_balance) is None,
           "余额采样不足不生成趋势行：%r" % (short_balance,))
    stable = trend_summary(
        "balance", [[now - 600, 10.0], [now, 10.0]], 0, now, currency="CNY")
    expect(stable["status"] == "stable"
           and format_trend_text(stable) is None,
           "余额不变不生成趋势行：%r" % (stable,))
    rising = trend_summary(
        "balance", [[now - 3600, 10.0], [now, 11.0]], 0, now, currency="CNY")
    expect(rising["status"] == "stable" and near(rising["slopePerHour"], 1.0)
           and format_trend_text(rising) is None,
           "余额上升不生成趋势行：%r" % (rising,))
    falling = trend_summary(
        "balance", [[now - 1800, 10.0], [now, 8.0]], 0, now, currency="CNY")
    expect(falling["status"] == "deplete" and near(falling["slopePerHour"], -4.0)
           and near(falling["secondsToExhaust"], 7200.0),
           "余额消耗速度与耗尽时间算错：%r" % (falling,))
    expect(format_trend_text(falling) == "预计剩余 2 小时",
           "余额耗尽文案不对：%r" % (format_trend_text(falling),))
    falling_usd = trend_summary(
        "balance", [[now - 1800, 10.0], [now, 8.0]], 0, now, currency="USD")
    expect(falling_usd.get("currency") == "USD"
           and format_trend_text(falling_usd) == "预计剩余 2 小时",
           "余额币种应保留在摘要中：%r" % (falling_usd,))
    empty = trend_summary(
        "balance", [[now - 600, 0.5], [now, 0.0]], 0, now, currency="CNY")
    expect(empty["status"] == "empty"
           and format_trend_text(empty) == "余额已用尽",
           "0 余额应显示余额已用尽：%r" % (empty,))

    expect(format_duration(30) == "不足 1 分钟"
           and format_duration(60) == "1 分钟"
           and format_duration(3600) == "1 小时"
           and format_duration(3900) == "1 小时 5 分钟"
           and format_duration(86400) == "1 天"
           and format_duration(90000) == "1 天 1 小时",
           "时长格式化边界不对")


def _expect_trend_display(expect):
    import shutil
    import tempfile

    now = time.time()
    near_reset = now + 3600
    far_reset = now + 3 * 86400
    cycle_reset = now + 86400
    cfg = deep_merge(DEFAULT_CONFIG, {"agy": {"menu": True, "detail": True, "enabled": True}})
    codex = {
        "primaryPct": 30, "secondaryPct": 10.1,
        "primaryResetsAt": far_reset, "secondaryResetsAt": far_reset, "ts": now,
    }
    claude = {
        "session": {"pct": 60, "resetsAt": far_reset},
        "week": {"pct": 40.2, "resetsAt": far_reset},
        "models": [{"label": "Fable", "pct": 30, "resetsAt": far_reset,
                    "key": "claude.model.fable.abc"}],
        "extra": {"pct": 20, "resetsAt": 0},
        "error": None, "ts": now,
    }
    cursor = {
        "modelsPct": 10, "otherPct": 81, "totalPct": 55,
        "cycleStart": now * 1000, "cycleEnd": cycle_reset * 1000,
        "tokenExp": now + 30 * 86400,
        "grok": {"pct": 91, "resetsAt": cycle_reset}, "ts": now,
    }
    deepseek = {
        "total": "8.00", "currency": "CNY", "available": True,
        "granted": "1", "toppedUp": "7", "error": None, "ts": now,
    }
    agy = {"ts": now, "buckets": [
        {"id": "gemini-5h", "label": "Gemini 5h", "usedPct": 0, "resetsAt": far_reset},
        {"id": "gemini-weekly", "label": "Gemini 7d", "usedPct": 25, "resetsAt": far_reset},
    ]}

    def pct(first, last, reset, duration=1800):
        return trend_summary(
            "percent", [[now - duration, first], [now, last]], reset, now)

    trends = {
        "codex": {
            "primary": pct(20.0, 30.0, far_reset),
            "secondary": pct(10.0, 10.1, far_reset),
        },
        "claude": {
            "session": trend_summary("percent", [[now, 60.0]], far_reset, now),
            "week": pct(40.0, 40.2, far_reset),
            "model:claude.model.fable.abc": pct(10.0, 30.0, far_reset),
            "extra": pct(10.0, 20.0, 0),
        },
        "cursor": {
            "total": pct(30.0, 30.5, cycle_reset),
            "models": pct(5.0, 10.0, cycle_reset),
            "other": trend_summary(
                "percent", [[now - 600, 40.0], [now, 40.0]], cycle_reset, now),
            "grok": pct(60.0, 61.0, cycle_reset),
        },
        "deepseek": {
            "balance": trend_summary(
                "balance", [[now - 1800, 10.0], [now, 8.0]], 0, now, currency="CNY"),
        },
        "agy": {
            "bucket:gemini-5h": trend_summary("percent", [[now, 0.0]], near_reset, now),
            "bucket:gemini-weekly": trend_summary(
                "percent", [[now - 1800, 80.0], [now, 100.0]], far_reset, now),
        },
    }
    baseline = build_payload(
        cfg, cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False)
    shown = build_payload(
        cfg, cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False,
        trends=trends)
    def is_trend_row(entry):
        segments = entry.get("segments") or []
        return (
            entry.get("kind") == "item"
            and entry.get("style") == "note"
            and entry.get("size") == 12
            and entry.get("tabs") == [LABEL_TAB]
            and not entry.get("title")
            and not (entry.get("action") or entry.get("href") or entry.get("refresh"))
            and len(segments) == 1
        )

    trend_rows = [entry for entry in shown["menu"] if is_trend_row(entry)]
    expect(trend_rows, "详情里应出现趋势行")
    expect(all(
        entry.get("size") == 12
        and entry.get("tabs") == [LABEL_TAB]
        and not entry.get("title")
        and not (entry.get("action") or entry.get("href") or entry.get("refresh"))
        and "progress" not in entry
        and len(entry.get("segments") or []) == 1
        and entry["segments"][0].get("text").startswith("\t")
        and entry["segments"][0].get("text").count("\t") == 1
        and not entry["segments"][0].get("text")[1:].startswith("\t")
        and (
            entry["segments"][0].get("text")[1:] == "本窗口够用"
            or entry["segments"][0].get("text")[1:] == "额度已用尽"
            or entry["segments"][0].get("text")[1:] == "余额已用尽"
            or entry["segments"][0].get("text")[1:].startswith("预计剩余 ")
        )
        and entry["segments"][0].get("tone") in ("ok", "warn", "danger")
        and entry["segments"][0].get("emphasis") == "semibold"
        for entry in trend_rows),
        "趋势行应只显示以单个 tab 开头的结论，按等级主色加粗：%r" % (trend_rows[:2],))
    blob = "\n".join(_menu_text(entry).replace("\t", "") for entry in trend_rows)
    expect("趋势" not in blob, "趋势行不应再显示「趋势」标签：%s" % blob)
    expect("采样不足" not in blob and "余额未下降" not in blob
           and "计费窗口已重置" not in blob and "用量未增长" not in blob,
           "非展示状态不应生成趋势行：%s" % blob)
    expect("预计剩余 3 小时 30 分钟" in blob,
           "预计耗尽时间应展示：%s" % blob)
    expect("\t预计剩余 2 小时" in [_menu_text(entry) for entry in trend_rows],
           "余额消耗趋势应展示：%s" % blob)
    expect("预计剩余 1 小时 45 分钟" in blob,
           "Claude 模型周额度趋势应展示：%s" % blob)
    expect(blob.count("本窗口够用") >= 3,
           "enough 和 flat+enough 应显示本窗口够用：%s" % blob)
    expect("额度已用尽" in blob and "余额已用尽" not in blob,
           "100%% 应显示额度已用尽：%s" % blob)
    max_content_width = PERCENT_RIGHT + 12 + 112
    trend_text_limit = PERCENT_RIGHT + 12 - 8
    expect(all(
        LABEL_TAB + text_width(_menu_text(entry).lstrip("\t"), 12) <= trend_text_limit
        for entry in trend_rows),
        "趋势行结论不应压到右侧曲线：%r" % ([_menu_text(e) for e in trend_rows],))
    expect(all(
        LABEL_TAB + text_width(_menu_text(entry).lstrip("\t"), 12) <= max_content_width
        for entry in trend_rows),
        "趋势行文字不应撑宽菜单：%r" % ([_menu_text(e) for e in trend_rows],))
    chart_rows = [entry for entry in trend_rows if isinstance(entry.get("trend"), dict)]
    expect(len(chart_rows) == len(trend_rows) and len(chart_rows) >= 11,
           "可展示趋势行都应带曲线数据：%d" % len(chart_rows))
    expect(all(2 <= len(entry["trend"].get("values") or []) <= HISTORY_CHART_POINTS
               and entry["trend"].get("tone") in ("ok", "warn", "danger")
               and entry["trend"].get("tone") == entry["segments"][0].get("tone")
               for entry in chart_rows),
           "曲线数据或颜色不对：%r" % ([e.get("trend") for e in chart_rows[:2]],))
    expect(shown["alerts"] == baseline["alerts"] and shown["columns"] == baseline["columns"],
           "趋势不应改变菜单栏和通知")

    hidden_statuses = {
        "codex": {
            "primary": trend_summary("percent", [[now, 30.0]], far_reset, now),
            "secondary": trend_summary(
                "percent", [[now - 1800, 40.0], [now, 70.0]], now - 10, now),
        },
        "claude": {
            "session": trend_summary(
                "percent", [[now - 600, 20.0], [now, 20.0]], 0, now),
        },
        "deepseek": {
            "balance": trend_summary(
                "balance", [[now - 600, 10.0], [now, 10.0]], 0, now, currency="CNY"),
        },
    }
    no_rows = build_payload(
        cfg, cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False,
        trends=hidden_statuses)
    expect([_menu_signature(entry) for entry in no_rows["menu"]]
           == [_menu_signature(entry) for entry in baseline["menu"]],
           "样本不足/已重置/余额未下降/无重置时间的零增长不应生成趋势行")

    empty_payload = build_payload(
        cfg, cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False,
        trends={"deepseek": {"balance": trend_summary(
            "balance", [[now - 600, 0.5], [now, 0.0]], 0, now, currency="CNY")}})
    empty_rows = [entry for entry in empty_payload["menu"]
                  if "余额已用尽" in _menu_text(entry)]
    expect(empty_rows and empty_rows[0]["segments"][0].get("text") == "\t余额已用尽"
           and empty_rows[0]["segments"][0].get("emphasis") == "semibold"
           and isinstance(empty_rows[0].get("trend"), dict),
           "0 余额应显示余额已用尽并带曲线：%r" % (empty_rows,))

    hidden_cfg = deep_merge(cfg, {
        key: {"menu": True, "detail": False}
        for key in ("codex", "claude", "cursor", "deepseek", "agy")
    })
    hidden = build_payload(
        hidden_cfg, cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False,
        trends=trends)
    expect(not any(is_trend_row(entry) for entry in hidden["menu"]),
           "详情关闭后不应出现趋势行")

    no_bars = build_payload(
        deep_merge(cfg, {"display": {"showBars": False}}),
        cursor, None, False, deepseek, None, False,
        codex, None, False, claude, None, False, agy, None, False,
        trends=trends)
    no_bars_rows = [entry for entry in no_bars["menu"] if is_trend_row(entry)]
    no_bars_charts = [entry.get("trend") for entry in no_bars_rows]
    expect(no_bars_charts == [entry.get("trend") for entry in chart_rows],
           "关闭进度条不应影响趋势曲线")
    expect(all("meter" not in entry for entry in no_bars_rows)
           and all(LABEL_TAB + text_width(_menu_text(entry).lstrip("\t"), 12)
                   <= trend_text_limit for entry in no_bars_rows),
           "关闭进度条时趋势行不应撑宽或压到曲线：%r" % (
               [_menu_text(entry) for entry in no_bars_rows],))

    for bar_width in (4, 8, 12):
        variant = build_payload(
            deep_merge(cfg, {"display": {"showBars": True, "barWidth": bar_width}}),
            cursor, None, False, deepseek, None, False,
            codex, None, False, claude, None, False, agy, None, False,
            trends=trends)
        variant_rows = [entry for entry in variant["menu"]
                        if entry.get("style") == "note" and isinstance(entry.get("trend"), dict)]
        expect(len(variant_rows) == len(chart_rows)
               and all(entry.get("meter") == bar_width * METER_CELL_PT
                       and LABEL_TAB + text_width(_menu_text(entry).lstrip("\t"), 12)
                       <= trend_text_limit for entry in variant_rows),
               "不同进度条宽度下趋势曲线应同宽且文字不撑宽：%d" % bar_width)
        no_bar_variant = build_payload(
            deep_merge(cfg, {"display": {"showBars": False, "barWidth": bar_width}}),
            cursor, None, False, deepseek, None, False,
            codex, None, False, claude, None, False, agy, None, False,
            trends=trends)
        no_bar_variant_rows = [entry for entry in no_bar_variant["menu"]
                               if entry.get("style") == "note"
                               and isinstance(entry.get("trend"), dict)]
        expect(len(no_bar_variant_rows) == len(chart_rows)
               and all("meter" not in entry
                       and LABEL_TAB + text_width(_menu_text(entry).lstrip("\t"), 12)
                       <= trend_text_limit for entry in no_bar_variant_rows),
               "关闭进度条并改变宽度后趋势行不应撑宽：%d" % bar_width)

    tmp = tempfile.mkdtemp()
    try:
        hist = os.path.join(tmp, "history")
        t0 = now - 1800
        data1 = {
            "primaryPct": 20.0, "primaryResetsAt": far_reset,
            "secondaryPct": 10.0, "secondaryResetsAt": far_reset, "ts": t0,
        }
        data2 = {
            "primaryPct": 30.0, "primaryResetsAt": far_reset,
            "secondaryPct": 10.1, "secondaryResetsAt": far_reset, "ts": now,
        }
        ds1 = {"total": "10.00", "currency": "CNY", "error": None, "ts": t0}
        ds2 = {"total": "8.00", "currency": "CNY", "error": None, "ts": now}
        record_histories(cfg, {"codex": data1, "deepseek": ds1}, t0, history_dir=hist)
        record_histories(cfg, {"codex": data2, "deepseek": ds2}, now, history_dir=hist)
        built = build_trends(
            cfg, {"codex": data2, "deepseek": ds2}, now, history_dir=hist)
        expect(built.get("codex", {}).get("primary", {}).get("status") == "deplete"
               and built.get("codex", {}).get("secondary", {}).get("status") == "enough",
               "build_trends 应从历史算出各窗口趋势：%r" % (built.get("codex"),))
        expect(built.get("deepseek", {}).get("balance", {}).get("status") == "deplete",
               "build_trends 应算出余额趋势：%r" % (built.get("deepseek"),))
        expect("claude" not in built, "没有数据的源不应生成趋势")
        with_trends = build_payload(
            cfg, cursor, None, False, deepseek, None, False,
            codex, None, False, claude, None, False, agy, None, False,
            trends=built)
        expect(any(is_trend_row(entry) for entry in with_trends["menu"]),
               "build_trends 的结果应进入详情")

        blocked = os.path.join(tmp, "blocked-file")
        with open(blocked, "w", encoding="utf-8") as handle:
            handle.write("x")
        broken = build_trends(
            cfg, {"codex": data2, "deepseek": ds2}, now,
            history_dir=os.path.join(blocked, "history"))
        expect(broken == {}, "历史目录读失败应返回空趋势而不抛错：%r" % (broken,))
        no_trend = build_payload(
            cfg, cursor, None, False, deepseek, None, False,
            codex, None, False, claude, None, False, agy, None, False,
            trends=broken)
        expect([_menu_signature(entry) for entry in no_trend["menu"]]
               == [_menu_signature(entry) for entry in baseline["menu"]]
               and no_trend["alerts"] == baseline["alerts"],
               "历史读失败不应改变取数显示与通知")
    finally:
        shutil.rmtree(tmp)


def _expect_commandcode(expect):
    """Command Code 合成 fixture 自测：解析、口径、渲染、趋势、通知与请求纪律。"""
    import shutil
    import tempfile

    cfg_default = normalize_config({})
    expect(cfg_default["commandcode"] == {
        "enabled": False, "menu": False, "detail": False,
        "keychainService": COMMANDCODE_KEYCHAIN_SERVICE,
    }, "Command Code 默认配置不对：%r" % (cfg_default.get("commandcode"),))
    expect(cfg_default["display"]["sourceOrder"][-1] == "commandcode",
           "默认 sourceOrder 末尾应追加 commandcode")
    old_cfg = normalize_config({
        "display": {"sourceOrder": ["deepseek", "cursor", "codex", "claude", "agy"]},
        "cursor": {"enabled": True},
    })
    expect(old_cfg["display"]["sourceOrder"]
           == ["deepseek", "cursor", "codex", "claude", "agy", "commandcode"],
           "旧配置顺序应补上 commandcode：%r" % (old_cfg["display"]["sourceOrder"],))
    expect(source_places(old_cfg, "commandcode", default=False) == (False, False),
           "旧配置缺 commandcode 时应默认关闭")
    expect(clamp_fetch_cache_seconds(10) == 60
           and normalize_config({"display": {"cacheSeconds": {"fetch": 5}}})
           ["display"]["cacheSeconds"]["fetch"] == 60
           and normalize_config({})["display"]["cacheSeconds"]["fetch"] == 300,
           "Command Code 也使用 fetch 档缓存，下限 60 秒、默认 300 秒")

    now = time.time()
    future = int(now + 7200)
    period_start_ts = int(now - 86400)
    period_end_ts = int(now + 20 * 86400)
    credits_fixture = {
        "credits": {
            "monthlyCredits": 8.3308,
            "purchasedCredits": 0,
            "freeCredits": 0,
        },
        "windowLimits": {
            "fiveHour": {"used": 12, "cap": 100, "exceeded": False,
                         "resetAt": future * 1000},
            "weekly": {"used": 34, "cap": 100, "exceeded": False,
                       "resetAt": (future + 3600) * 1000},
        },
    }
    subs_fixture = {
        "success": True,
        "data": {
            "status": "active",
            "planId": "individual-go-v1",
            "currentPeriodStart": datetime.fromtimestamp(
                period_start_ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "currentPeriodEnd": datetime.fromtimestamp(
                period_end_ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "cancelAtPeriodEnd": False,
            "cancelAt": None,
            "canceledAt": None,
        },
    }
    expected_monthly = (10.0 - 8.3308) / 10.0 * 100.0
    parsed = parse_commandcode(credits_fixture, subs_fixture, now=now)
    expect(parsed["fiveHour"]["pct"] == 12.0 and parsed["weekly"]["pct"] == 34.0,
           "5 小时 / 周百分比不对：%r" % (parsed,))
    expect(parsed["fiveHour"]["resetsAt"] == future,
           "resetAt 毫秒应换算为秒：%r" % (parsed["fiveHour"],))
    expect(parsed["monthly"].get("kind") == "percent"
           and abs(parsed["monthly"].get("pct", -1) - expected_monthly) < 1e-6
           and parsed["monthly"].get("exceeded") is False
           and parsed["monthly"].get("planId") == "individual-go-v1"
           and abs(parsed["monthly"].get("resetsAt", 0) - period_end_ts) < 0.01,
           "真实结构/individual-go-v1 月度百分比或 ISO-8601 月结时间不对：%r" % (
               parsed.get("monthly"),))

    # 滚动窗口重置后、下次使用前接口返回 used=0、resetAt=0：5 小时与周
    # 都应显示有效 0.0%，只是不带重置时间；另一个窗口和月度不受影响。
    idle_credits = {
        "credits": {"monthlyCredits": 8.3308254103,
                    "purchasedCredits": 0, "freeCredits": 0},
        "windowLimits": {
            "fiveHour": {"used": 0, "cap": 3, "exceeded": False, "resetAt": 0},
            "weekly": {"used": 1.6691745897, "cap": 6, "exceeded": False,
                       "resetAt": (future + 3600) * 1000},
        },
    }
    idle_parsed = parse_commandcode(idle_credits, subs_fixture, now=now)
    expect(idle_parsed["fiveHour"] is not None
           and idle_parsed["fiveHour"]["pct"] == 0.0
           and "resetsAt" not in idle_parsed["fiveHour"]
           and idle_parsed["fiveHour"]["exceeded"] is False,
           "used=0 且 resetAt=0 的 5 小时窗口应显示 0%% 且无重置时间：%r"
           % (idle_parsed.get("fiveHour"),))
    expect(abs(idle_parsed["weekly"]["pct"] - 1.6691745897 / 6 * 100) < 1e-6
           and idle_parsed["weekly"]["resetsAt"] == future + 3600,
           "周额度不应受 5 小时空闲窗口影响：%r" % (idle_parsed.get("weekly"),))
    expected_idle_monthly = (10.0 - 8.3308254103) / 10.0 * 100.0
    expect(idle_parsed["monthly"]["kind"] == "percent"
           and abs(idle_parsed["monthly"]["pct"] - expected_idle_monthly) < 1e-6
           and abs(idle_parsed["monthly"]["resetsAt"] - period_end_ts) < 0.01,
           "月度不应受 5 小时空闲窗口影响：%r" % (idle_parsed.get("monthly"),))
    expect(commandcode_active_window(
        {"pct": 0.0, "used": 10, "resetsAt": 0}, now=now) is None,
        "used>0 的过期窗口即使 pct 被改成 0 也不能展示旧值")
    expect(commandcode_active_window(
        {"pct": 0.0, "resetsAt": 0}, now=now) is None,
        "缺少 used 的窗口不能当作空闲 0% 展示")
    for reset_value in (0, None, "missing", (int(now) - 60) * 1000):
        no_reset_zero = parse_commandcode({
            "credits": {"monthlyCredits": 8.3308,
                        "purchasedCredits": 0, "freeCredits": 0},
            "windowLimits": {
                "fiveHour": {"used": 0, "cap": 3,
                             "resetAt": reset_value},
                "weekly": {"used": 0, "cap": 6,
                           "resetAt": reset_value},
            },
        }, subs_fixture, now=now)
        for key in ("fiveHour", "weekly"):
            window = no_reset_zero.get(key)
            expect(window is not None
                   and window["pct"] == 0.0
                   and "resetsAt" not in window
                   and window["exceeded"] is False,
                   "%s: used=0 且 resetAt 缺失/0/过期时应显示 0%% 且无重置时间：%r / %r"
                   % (key, reset_value, window))
        no_reset_windows = commandcode_active_windows(no_reset_zero, now=now)
        expect([key for key, _label, _window in no_reset_windows]
               == ["fiveHour", "weekly"]
               and all("resetsAt" not in w and w["pct"] == 0.0
                       for _key, _label, w in no_reset_windows),
               "两个空闲窗口都应进入活动窗口列表且不带重置时间：%r / %r"
               % (reset_value, no_reset_windows))
    both_idle_parsed = parse_commandcode({
        "credits": {"monthlyCredits": 8.3308254103,
                    "purchasedCredits": 0, "freeCredits": 0},
        "windowLimits": {
            "fiveHour": {"used": 0, "cap": 3, "exceeded": False, "resetAt": 0},
            "weekly": {"used": 0, "cap": 6, "exceeded": False, "resetAt": 0},
        },
    }, subs_fixture, now=now)
    both_idle_windows = commandcode_active_windows(both_idle_parsed, now=now)
    expect([key for key, _label, _window in both_idle_windows]
           == ["fiveHour", "weekly"]
           and all(w["pct"] == 0.0 and "resetsAt" not in w
                   for _key, _label, w in both_idle_windows),
           "5 小时与周同时空闲时应都展示 0%% 且无重置时间：%r"
           % (both_idle_windows,))
    expect(collect_history_metrics("commandcode", both_idle_parsed, now) == {},
           "无重置时间的空闲窗口不应写入历史趋势")
    idle_windows = commandcode_active_windows(idle_parsed, now=now)
    expect([key for key, _label, _window in idle_windows]
           == ["fiveHour", "weekly"]
           and "resetsAt" not in idle_windows[0][2]
           and idle_windows[0][2]["pct"] == 0.0,
           "空闲 5 小时窗口应进入活动窗口列表但不带重置时间：%r" % (idle_windows,))

    # Studio 公式：plan cap 与当前 monthly 取较大值作池，购入/赠送都计入。
    studio = parse_commandcode({
        "monthlyCredits": 58.8, "purchasedCredits": 1.2, "freeCredits": 0,
        "windowLimits": {},
    }, {
        "planId": "individual-goat", "status": "active",
        "currentPeriodEnd": (now + 86400) * 1000,
    }, now=now)
    expect(studio["monthly"]["kind"] == "percent"
           and abs(studio["monthly"]["pct"] - (1 - 60.0 / 71.2) * 100) < 1e-6
           and abs(studio["monthly"].get("resetsAt", 0) - (now + 86400)) < 0.01,
           "购入 credits 应同时计入上限和剩余，active 应带月结时间：%r" % (
               studio["monthly"],))
    over_plan = parse_commandcode({
        "monthlyCredits": 12, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {},
    }, {"planId": "individual-go", "status": "active"}, now=now)
    expect(over_plan["monthly"]["kind"] == "percent"
           and over_plan["monthly"]["pct"] == 0.0
           and "resetsAt" not in over_plan["monthly"],
           "monthlyCredits 高于套餐上限时池子应取较大值，缺 currentPeriodEnd 不显示月结时间：%r"
           % (over_plan["monthly"],))
    no_plan = parse_commandcode({
        "monthlyCredits": 7.5, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {},
    }, {"planId": "individual-unknown", "status": "active",
        "currentPeriodEnd": (now + 86400) * 1000}, now=now)
    expect(no_plan["monthly"] == {"kind": "balance", "remaining": 7.5},
           "未知套餐应回退月度余额：%r" % (no_plan.get("monthly"),))
    inactive = parse_commandcode({
        "monthlyCredits": 7.5, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {},
    }, {"planId": "individual-go", "status": "canceled",
        "currentPeriodEnd": (now + 86400) * 1000}, now=now)
    expect(inactive["monthly"] == {"kind": "balance", "remaining": 7.5},
           "非 active 订阅应回退月度余额且不带月结时间：%r" % (inactive["monthly"],))
    missing_sub = parse_commandcode({
        "monthlyCredits": 7.5, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {},
    }, {}, now=now)
    expect(missing_sub["monthly"] == {"kind": "balance", "remaining": 7.5},
           "订阅缺失应回退月度余额：%r" % (missing_sub["monthly"],))
    missing_purchased = parse_commandcode({
        "monthlyCredits": 7.5, "freeCredits": 0, "windowLimits": {},
    }, {"planId": "individual-go", "status": "active",
        "currentPeriodEnd": (now + 86400) * 1000}, now=now)
    expect(missing_purchased["monthly"]["kind"] == "balance"
           and "resetsAt" not in missing_purchased["monthly"],
           "字段缺失应回退月度余额而不是编造：%r" % (missing_purchased["monthly"],))

    # currentPeriodEnd 无法解析、已过期或等于 now 时不生成月度月结时间，
    # 但仍按 active + 套餐表展示 Form A 百分比。
    base_monthly = {
        "monthlyCredits": 5, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {},
    }
    for end_value in ("not-a-date", "0", (int(now) - 60) * 1000):
        no_reset = parse_commandcode(
            base_monthly,
            {"planId": "individual-go", "status": "active",
             "currentPeriodEnd": end_value},
            now=now)
        expect(no_reset["monthly"]["kind"] == "percent"
               and "resetsAt" not in no_reset["monthly"],
               "无法解析/已过期 currentPeriodEnd 不应显示月结时间：%r"
               % (no_reset["monthly"],))
    exact_now = int(now)
    equal_reset = parse_commandcode(
        base_monthly,
        {"planId": "individual-go", "status": "active",
         "currentPeriodEnd": exact_now * 1000},
        now=exact_now)
    expect(equal_reset["monthly"]["kind"] == "percent"
           and "resetsAt" not in equal_reset["monthly"],
           "currentPeriodEnd 等于 now 不应显示月结时间：%r"
           % (equal_reset["monthly"],))

    # ISO-8601 常见形式：无毫秒 Z、时区偏移；过期/非法同样不显示月结时间。
    iso_end_ts = int(now) + 24 * 3600
    iso_no_ms = datetime.fromtimestamp(
        iso_end_ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    iso_offset = datetime.fromtimestamp(
        iso_end_ts + 8 * 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    for iso_value in (iso_no_ms, iso_offset):
        iso_future = parse_commandcode(
            base_monthly,
            {"planId": "individual-go-v1", "status": "active",
             "currentPeriodEnd": iso_value},
            now=now)
        expect(iso_future["monthly"]["kind"] == "percent"
               and abs(iso_future["monthly"].get("resetsAt", 0) - iso_end_ts) < 0.01,
               "ISO-8601 currentPeriodEnd 应解析为未来月结时间：%r / %r"
               % (iso_value, iso_future["monthly"]))
    iso_expired = datetime.fromtimestamp(
        int(now) - 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    for iso_value in (iso_expired, "2027-13-40T99:99:99Z"):
        iso_bad = parse_commandcode(
            base_monthly,
            {"planId": "individual-go-v1", "status": "active",
             "currentPeriodEnd": iso_value},
            now=now)
        expect(iso_bad["monthly"]["kind"] == "percent"
               and "resetsAt" not in iso_bad["monthly"],
               "过期/非法 ISO currentPeriodEnd 不应显示月结时间：%r / %r"
               % (iso_value, iso_bad["monthly"]))

    # 取消相关字段存在时不改变当前规则：仍按 active + 有效未来 currentPeriodEnd 展示月结时间。
    cancel_fields = parse_commandcode(
        base_monthly,
        {"planId": "individual-go-v1", "status": "active",
         "currentPeriodEnd": iso_no_ms,
         "cancelAtPeriodEnd": False,
         "cancelAt": "2099-01-01T00:00:00.000Z",
         "canceledAt": "2020-01-01T00:00:00.000Z"},
        now=now)
    expect(cancel_fields["monthly"]["kind"] == "percent"
           and abs(cancel_fields["monthly"].get("resetsAt", 0) - iso_end_ts) < 0.01,
           "取消相关字段不应隐藏 active + 未来 currentPeriodEnd 月结时间：%r"
           % (cancel_fields["monthly"],))
    no_monthly = parse_commandcode({
        "windowLimits": {"fiveHour": {"used": 1, "cap": 2, "resetAt": future * 1000}},
    }, {}, now=now)
    expect(no_monthly["monthly"] is None and "weekly" in no_monthly
           and no_monthly["weekly"] is None,
           "月度字段缺失时应省略月度项：%r" % (no_monthly,))
    for bad_credits, bad_subs in (
            ({}, {}),
            ({"windowLimits": {}}, {"planId": "individual-go", "status": "active"}),
            ([], {})):
        try:
            parse_commandcode(bad_credits, bad_subs, now=now)
            expect(False, "全部数据缺失应解析失败：%r" % (bad_credits,))
        except RuntimeError:
            pass

    # 窗口封顶、exceeded、过期/0/缺失 resetAt、cap<=0 都按规则处理。
    windows = parse_commandcode({
        "monthlyCredits": 5, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {
            "fiveHour": {"used": 120, "cap": 100, "exceeded": False,
                         "resetAt": future * 1000},
            "weekly": {"used": 40, "cap": 100, "exceeded": True,
                       "resetAt": future * 1000},
        },
    }, {"planId": "individual-go", "status": "active"}, now=now)
    expect(windows["fiveHour"]["pct"] == 100.0 and windows["fiveHour"]["exceeded"] is True
           and windows["weekly"]["pct"] == 40.0 and windows["weekly"]["exceeded"] is True,
           "超过 100 应封顶 100，exceeded 或 used>=cap 应标记超限：%r" % (
               (windows["fiveHour"], windows["weekly"]),))
    expired = parse_commandcode({
        "monthlyCredits": 5, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {
            "fiveHour": {"used": 10, "cap": 100, "resetAt": (int(now) - 10) * 1000},
            "weekly": {"used": 10, "cap": 100, "resetAt": 0},
        },
    }, {}, now=now)
    expect(expired["fiveHour"] is None and expired["weekly"] is None,
           "resetAt 过期或为 0 且 used>0 的旧值窗口应隐藏：%r" % (expired,))
    bad_windows = parse_commandcode({
        "monthlyCredits": 5, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {
            "fiveHour": {"used": 10, "cap": 0, "resetAt": future * 1000},
            "weekly": {"used": 10, "resetAt": future * 1000},
        },
    }, {}, now=now)
    expect(bad_windows["fiveHour"] is None and bad_windows["weekly"] is None,
           "cap<=0 或字段缺失应隐藏窗口：%r" % (bad_windows,))

    # 错误映射、请求范围与密钥不回显。
    original_http_json = globals()["http_json"]
    http_calls = []
    try:
        def fake_http_json(url, method="GET", headers=None, payload=None, timeout=12):
            http_calls.append((url, method, dict(headers or {}), payload))
            if url == COMMANDCODE_CREDITS_URL:
                return credits_fixture
            if url == COMMANDCODE_SUBSCRIPTIONS_URL:
                return subs_fixture
            raise AssertionError("unexpected URL: " + url)

        globals()["http_json"] = fake_http_json
        fetched_cc = fetch_commandcode_usage("cc-secret-key-value")
        expect([call[0] for call in http_calls]
               == [COMMANDCODE_CREDITS_URL, COMMANDCODE_SUBSCRIPTIONS_URL],
               "只应 GET credits 和 subscriptions：%r" % ([c[0] for c in http_calls],))
        expect(all(call[1] == "GET" and call[2].get("Authorization")
                   == "Bearer cc-secret-key-value" and call[3] is None
                   for call in http_calls),
               "必须是只读 GET 且带 Bearer：%r" % (http_calls,))
        expect(all(call[2].get("User-Agent") == COMMANDCODE_USER_AGENT
                   and not str(call[2].get("User-Agent", "")).startswith("Python-urllib/")
                   and "cc-secret-key-value" not in str(call[2].get("User-Agent", ""))
                   for call in http_calls),
               "Command Code 所有请求必须带固定自定义 User-Agent 且不泄露 Key：%r"
               % ([call[2].get("User-Agent") for call in http_calls],))
        expect("cc-secret-key-value" not in json.dumps(fetched_cc),
               "取数结果不能包含密钥明文")

        for status in (401, 403):
            def raise_status(url, key, _status=status):
                raise HttpStatusError(_status)
            globals()["http_json"] = lambda *args, **kwargs: (_ for _ in ()).throw(
                HttpStatusError(status))
            try:
                _commandcode_get(COMMANDCODE_CREDITS_URL, "cc-secret-key-value")
                expect(False, "Command Code HTTP %d 应抛凭证错误" % status)
            except CredentialError as exc:
                expect(exc.status == status and "cc-secret-key-value" not in str(exc),
                       "HTTP %d 错误状态或脱敏不对：%r" % (status, exc))
        globals()["http_json"] = lambda *args, **kwargs: (_ for _ in ()).throw(
            HttpStatusError(429, retry_after="120"))
        try:
            _commandcode_get(COMMANDCODE_CREDITS_URL, "cc-secret-key-value")
            expect(False, "Command Code 429 应抛 HttpStatusError")
        except HttpStatusError as exc:
            expect(exc.status == 429 and exc.retry_after == "120",
                   "429 应保留状态和 Retry-After：%r" % (exc,))

        globals()["http_json"] = fake_http_json
        verified = verify_commandcode_key("cc-secret-key-value")
        expect(verified.get("ok") is True and "16.7%" in (verified.get("summary") or "")
               and "cc-secret-key-value" not in json.dumps(verified),
               "验证成功摘要不应回显密钥：%r" % (verified,))
        verified_bad = verify_commandcode_key(
            "cc-secret-key-value",
            request=lambda url, key: (_ for _ in ()).throw(
                CredentialError("Command Code 密钥无效或已失效（HTTP 401）", status=401)))
        expect(verified_bad.get("ok") is False and "401" in (verified_bad.get("error") or "")
               and "cc-secret-key-value" not in json.dumps(verified_bad),
               "验证失败应给出明确错误且不回显密钥：%r" % (verified_bad,))
        no_input = verify_commandcode_key("   ", request=lambda url, key: expect(False, "空输入不应请求"))
        expect(no_input.get("ok") is False and "没有读到" in (no_input.get("error") or ""),
               "空 API Key 应直接拒绝：%r" % (no_input,))
    finally:
        globals()["http_json"] = original_http_json

    # 未启用 / 无 Key 不得发任何请求。
    original_reader = globals()["read_commandcode_key"]
    network_probe = {"n": 0}
    http_calls.clear()
    try:
        globals()["read_commandcode_key"] = lambda service: (_ for _ in ()).throw(
            CredentialError("未配置密钥"))
        try:
            fetch_commandcode(COMMANDCODE_KEYCHAIN_SERVICE)
            expect(False, "无 Key 应抛凭证错误")
        except CredentialError:
            pass
        expect(http_calls == [], "无 Key 时不得发出 Command Code 请求")
    finally:
        globals()["read_commandcode_key"] = original_reader
    probe_calls = {"n": 0}

    def probe_fetch():
        probe_calls["n"] += 1
        return {"ts": 1}

    resolve_guarded("commandcode", False, probe_fetch, None, False, {},
                    current_cid=None, now=now)
    expect(probe_calls["n"] == 0, "未启用时不得调用 Command Code 取数")

    # 401/403 同凭据熔断与 429 退避。
    cid_a = cred_id("cc-secret-a")
    guard_state = {}
    auth_calls = {"n": 0}

    def cc_403():
        auth_calls["n"] += 1
        raise CredentialError("Command Code 密钥无效或已失效（HTTP 403）", status=403)

    data, err, stale, drop = resolve_guarded(
        "commandcode", True, cc_403, {"ts": 1, "credId": cid_a, "fiveHour": {"pct": 10}},
        False, guard_state, current_cid=cid_a, now=now)
    expect(auth_calls["n"] == 1 and data is None and drop and not stale
           and _read_circuit(guard_state, "commandcode")["status"] == 403,
           "Command Code 403 应丢缓存并熔断")
    data, err, stale, drop = resolve_guarded(
        "commandcode", True, cc_403, None, False, guard_state,
        current_cid=cid_a, now=now + 10)
    expect(auth_calls["n"] == 1 and "密钥无效" in err,
           "Command Code 同凭据熔断期应跳过请求")
    rate_state = {}
    rate_calls = {"n": 0}

    def cc_429():
        rate_calls["n"] += 1
        raise HttpStatusError(429, retry_after="240")

    resolve_guarded(
        "commandcode", True, cc_429, {"ts": 1, "credId": cid_a}, False,
        rate_state, current_cid=cid_a, now=now)
    backoff = _read_backoff(rate_state, "commandcode")
    expect(rate_calls["n"] == 1 and backoff and backoff["until"] == now + 900.0,
           "Command Code 429 应按 15 分钟起退避：%r" % (backoff,))
    resolve_guarded(
        "commandcode", True, cc_429, {"ts": 1, "credId": cid_a}, False,
        rate_state, current_cid=cid_a, now=now + 10)
    expect(rate_calls["n"] == 1, "Command Code 429 退避期内应跳过请求")

    # 详情 / 菜单栏渲染。
    cfg = deep_merge(DEFAULT_CONFIG, {
        "cursor": {"enabled": False}, "deepseek": {"enabled": False},
        "codex": {"enabled": False}, "claude": {"enabled": False},
        "agy": {"enabled": False},
        "commandcode": {"enabled": True, "menu": True, "detail": True},
    })
    payload = build_payload(cfg, None, None, False, None, None, False,
                            None, None, False, None, None, False,
                            None, None, False, commandcode=fetched_cc)
    cc_cols = [col for col in payload["columns"] if col["label"] == "CommandCode"]
    expect(len(cc_cols) == 1
           and cc_cols[0]["value"] == "12%\u200a/\u200a34%"
           and cc_cols[0]["color"] == COLOR["ok"]
           and not any(col["label"] == "Command Code" for col in payload["columns"]),
           "CommandCode 菜单列不对：%r" % (cc_cols,))
    sections = _menu_sections(payload["menu"])
    cc_section = next((sec for sec in sections
                       if sec and any("Command Code" in _menu_text(e) for e in sec)), [])
    texts = [_menu_text(entry) for entry in cc_section]
    expect(any("Command Code" in text for text in texts)
           and "\t5小时额度\t12.0%" in texts
           and "\t周额度\t34.0%" in texts
           and texts.index("\t5小时额度\t12.0%") < texts.index("\t周额度\t34.0%")
           and not any("每周额度" in text for text in texts),
           "详情顺序或标签不对：%r" % (texts,))
    expect(sum("重置时间" in text for text in texts) == 2
           and sum("月结时间" in text for text in texts) == 1
           and sum("月度额度" in text for text in texts) == 1,
           "5 小时 / 每周应展示重置时间，active Form A 月度应展示月结时间：%r"
           % (texts,))
    monthly_rows = [entry for entry in cc_section if "月度额度" in _menu_text(entry)]
    monthly_index = next(
        (i for i, entry in enumerate(cc_section) if "月度额度" in _menu_text(entry)),
        -1)
    expect(len(monthly_rows) == 1
           and abs(float(monthly_rows[0].get("progress", -1)) - expected_monthly) < 1e-6
           and "16.7%" in _menu_text(monthly_rows[0]),
           "月度额度 Form A 应显示百分比与进度：%r" % (monthly_rows,))
    expect(monthly_index >= 0 and monthly_index + 1 < len(cc_section)
           and _menu_text(cc_section[monthly_index + 1]).startswith("\t月结时间  ")
           and " · " in _menu_text(cc_section[monthly_index + 1])
           and cc_section[monthly_index + 1].get("style") == "note"
           and cc_section[monthly_index + 1].get("size") == 12
           and all(seg.get("tone") == "secondary"
                   for seg in cc_section[monthly_index + 1].get("segments") or []),
           "月度 Form A 月结时间应紧跟月度额度行且格式与窗口一致：%r"
           % (cc_section[monthly_index:monthly_index + 3],))
    expect(not any("预计剩余" in text or "本窗口够用" in text or "额度已用尽" in text
                   for text in texts),
           "样本不足时不显示趋势结论：%r" % (texts,))
    expect("commandcode" in payload["credentials"]
           and payload["credentials"]["commandcode"]["service"]
           == COMMANDCODE_KEYCHAIN_SERVICE,
           "凭据状态应包含 Command Code：%r" % (payload["credentials"],))
    expect(all(item["key"].startswith("commandcode.")
               for item in payload["alerts"])
           if payload["alerts"] else True,
           "默认未越线时不应有额外通知")

    idle_data = dict(idle_parsed)
    idle_data.update({"ts": now, "credId": "cid"})
    idle_payload = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False, commandcode=idle_data)
    idle_cols = [col for col in idle_payload["columns"]
                 if col["label"] == "CommandCode"]
    expect(len(idle_cols) == 1
           and idle_cols[0]["value"] == "0%\u200a/\u200a28%"
           and idle_cols[0]["color"] == COLOR["ok"],
           "空闲 5 小时窗口菜单栏应恢复两格 0%%/28%%：%r" % (idle_cols,))
    idle_sections = _menu_sections(idle_payload["menu"])
    idle_cc = next((sec for sec in idle_sections
                    if sec and any("Command Code" in _menu_text(e) for e in sec)), [])
    idle_texts = [_menu_text(entry) for entry in idle_cc]
    idle_hour_index = next(
        (i for i, text in enumerate(idle_texts)
         if "\t5小时额度\t" in text), -1)
    expect(idle_hour_index >= 0
           and idle_texts[idle_hour_index] == "\t5小时额度\t0.0%"
           and idle_hour_index + 1 < len(idle_texts)
           and idle_texts[idle_hour_index + 1] == "\t周额度\t27.8%"
           and not any("每周额度" in text for text in idle_texts)
           and sum("重置时间" in text for text in idle_texts) == 1
           and sum("月结时间" in text for text in idle_texts) == 1
           and any("\t月度额度\t" in text and "16.7%" in text
                   for text in idle_texts),
           "空闲 5 小时窗口详情应显示 0.0%%、不显示其重置时间，周额度/月度不变：%r"
           % (idle_texts,))
    expect(any("Command Code" in text for text in idle_texts)
           and "CommandCode" not in "\n".join(idle_texts),
           "详情标题仍应是 Command Code：%r" % (idle_texts,))

    both_idle_data = dict(both_idle_parsed)
    both_idle_data.update({"ts": now, "credId": "cid"})
    both_idle_payload = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False, commandcode=both_idle_data)
    both_idle_cols = [col for col in both_idle_payload["columns"]
                      if col["label"] == "CommandCode"]
    expect(len(both_idle_cols) == 1
           and both_idle_cols[0]["value"] == "0%\u200a/\u200a0%"
           and both_idle_cols[0]["color"] == COLOR["ok"],
           "5 小时与周同时空闲时菜单栏应显示两格 0%%/0%%：%r" % (both_idle_cols,))
    both_idle_sections = _menu_sections(both_idle_payload["menu"])
    both_idle_cc = next((sec for sec in both_idle_sections
                         if sec and any("Command Code" in _menu_text(e)
                                        for e in sec)), [])
    both_idle_texts = [_menu_text(entry) for entry in both_idle_cc]
    both_idle_hour = next(
        (i for i, text in enumerate(both_idle_texts)
         if "\t5小时额度\t" in text), -1)
    expect(both_idle_hour >= 0
           and both_idle_texts[both_idle_hour] == "\t5小时额度\t0.0%"
           and both_idle_hour + 1 < len(both_idle_texts)
           and both_idle_texts[both_idle_hour + 1] == "\t周额度\t0.0%"
           and not any("每周额度" in text for text in both_idle_texts)
           and not any("重置时间" in text for text in both_idle_texts)
           and sum("月结时间" in text for text in both_idle_texts) == 1
           and any("\t月度额度\t" in text and "16.7%" in text
                   for text in both_idle_texts),
           "两个窗口同时空闲时详情应各显示 0.0%% 且无重置时间，月度不变：%r"
           % (both_idle_texts,))

    # 超限 / 过期 / 只有月度余额 / 套餐回退的详情和菜单栏。
    exceed_credits = {
        "monthlyCredits": 7.5, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {
            "fiveHour": {"used": 120, "cap": 100, "exceeded": True,
                         "resetAt": future * 1000},
            "weekly": {"used": 10, "cap": 100, "resetAt": 0},
        },
    }
    exceed_parsed = parse_commandcode(
        exceed_credits, {"planId": "unknown", "status": "active"}, now=now)
    exceed_parsed.update({"ts": now, "credId": "cid"})
    exceed_payload = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False, commandcode=exceed_parsed)
    exceed_col = [c for c in exceed_payload["columns"] if c["label"] == "CommandCode"]
    expect(exceed_col and exceed_col[0]["value"] == "100%"
           and exceed_col[0]["color"] == COLOR["danger"],
           "超限窗口菜单栏应封顶 100%% 并危险色：%r" % (exceed_col,))
    hour_row = next((e for e in exceed_payload["menu"]
                     if "5小时额度" in _menu_text(e)), None)
    expect(hour_row and hour_row.get("progress") == 100.0
           and "100.0%" in _menu_text(hour_row)
           and any(seg.get("tone") == "danger" for seg in hour_row.get("segments") or []),
           "超限详情应封顶 100.0%% 并危险色：%r" % (hour_row,))
    expect(not any("周额度" in _menu_text(e) for e in exceed_payload["menu"]),
           "resetAt=0 的周窗口不应展示旧值或 0%%")
    balance_rows = [e for e in exceed_payload["menu"] if "月度余额" in _menu_text(e)]
    exceed_blob = _menu_blob(exceed_payload)
    expect(len(balance_rows) == 1 and "7.5" in _menu_text(balance_rows[0])
           and "progress" not in balance_rows[0] and "%" not in _menu_text(balance_rows[0])
           and all(seg.get("tone") in ("label", "title")
                   for seg in balance_rows[0].get("segments") or []),
           "月度余额只应显示一行中性数值：%r" % (balance_rows,))
    balance_index = next(
        (i for i, e in enumerate(exceed_payload["menu"])
         if "月度余额" in _menu_text(e)), -1)
    next_after_balance = (
        exceed_payload["menu"][balance_index + 1]
        if 0 <= balance_index < len(exceed_payload["menu"]) - 1 else {})
    expect(balance_index >= 0
           and "重置时间" not in _menu_text(next_after_balance)
           and "月结时间" not in _menu_text(next_after_balance)
           and sum("重置时间" in _menu_text(e) for e in exceed_payload["menu"]) == 1
           and "月结时间" not in exceed_blob
           and not any("预计剩余" in _menu_text(e) or "本窗口够用" in _menu_text(e)
                       for e in exceed_payload["menu"]),
           "月度余额不显示月结时间或趋势（仅 5 小时窗口有重置时间）：%s" % exceed_blob)

    # 只有月度且没有可展示窗口：菜单占位 --，详情只显示月度；全部缺失失败。
    only_month = parse_commandcode({
        "monthlyCredits": 3.25, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {
            "fiveHour": {"used": 10, "cap": 100, "resetAt": 0},
            "weekly": {"used": 10, "cap": 100, "resetAt": (int(now) - 5) * 1000},
        },
    }, {}, now=now)
    only_month.update({"ts": now, "credId": "cid"})
    only_payload = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False, commandcode=only_month)
    only_col = [c for c in only_payload["columns"] if c["label"] == "CommandCode"]
    expect(only_col and only_col[0]["value"] == "--"
           and only_col[0]["color"] == COLOR["danger"],
           "没有可展示窗口时菜单应占位 --：%r" % (only_col,))
    only_blob = _menu_blob(only_payload)
    expect("月度余额" in only_blob and "3.25" in only_blob
           and "重置时间" not in only_blob and "月结时间" not in only_blob
           and "5小时额度" not in only_blob and "周额度" not in only_blob,
           "只有月度余额时详情不对且不应有重置/月结时间：%s" % only_blob)

    # active Form A 但 currentPeriodEnd 缺失/已过期：仍显示月度额度，不显示月结时间。
    no_reset_month = parse_commandcode({
        "monthlyCredits": 8.0, "purchasedCredits": 0, "freeCredits": 0,
        "windowLimits": {},
    }, {"planId": "individual-go", "status": "active",
        "currentPeriodEnd": (int(now) - 60) * 1000}, now=now)
    no_reset_month.update({"ts": now, "credId": "cid"})
    no_reset_payload = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False, commandcode=no_reset_month)
    no_reset_blob = _menu_blob(no_reset_payload)
    expect("月度额度" in no_reset_blob and "20.0%" in no_reset_blob
           and "重置时间" not in no_reset_blob and "月结时间" not in no_reset_blob
           and not any("预计剩余" in _menu_text(e) or "本窗口够用" in _menu_text(e)
                       for e in no_reset_payload["menu"]),
           "Form A 缺少有效未来 currentPeriodEnd 时只显示月度行与百分比：%s"
           % no_reset_blob)

    # ISO-8601 字符串在详情中的月结时间渲染：未来显示，缺失/无效/过期不显示。
    iso_future_end = datetime.fromtimestamp(
        int(now) + 20 * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    iso_future_month = parse_commandcode({
        "credits": {"monthlyCredits": 8.3308, "purchasedCredits": 0,
                    "freeCredits": 0},
        "windowLimits": {},
    }, {"success": True, "data": {
        "status": "active", "planId": "individual-go-v1",
        "currentPeriodEnd": iso_future_end,
    }}, now=now)
    iso_future_month.update({"ts": now, "credId": "cid"})
    iso_future_payload = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False, commandcode=iso_future_month)
    iso_future_blob = _menu_blob(iso_future_payload)
    expect("月度额度" in iso_future_blob and "16.7%" in iso_future_blob
           and "\t月结时间  " in iso_future_blob
           and "重置时间" not in iso_future_blob,
           "ISO-8601 未来 currentPeriodEnd 应显示月结时间：%s" % iso_future_blob)
    iso_expired_end = datetime.fromtimestamp(
        int(now) - 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    for bad_end in (None, "not-a-date", iso_expired_end):
        iso_bad_month = parse_commandcode({
            "credits": {"monthlyCredits": 8.3308, "purchasedCredits": 0,
                        "freeCredits": 0},
            "windowLimits": {},
        }, {"success": True, "data": {
            "status": "active", "planId": "individual-go-v1",
            "currentPeriodEnd": bad_end,
        }}, now=now)
        iso_bad_month.update({"ts": now, "credId": "cid"})
        iso_bad_payload = build_payload(
            cfg, None, None, False, None, None, False, None, None, False,
            None, None, False, None, None, False, commandcode=iso_bad_month)
        iso_bad_blob = _menu_blob(iso_bad_payload)
        expect("月度额度" in iso_bad_blob
               and "月结时间" not in iso_bad_blob
               and "重置时间" not in iso_bad_blob,
               "缺失/无效/过期 ISO currentPeriodEnd 不应显示月结时间：%r / %s"
               % (bad_end, iso_bad_blob))

    missing_cred = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False,
        commandcode=None, commandcode_err="未配置密钥")
    missing_blob = _menu_blob(missing_cred)
    expect("Command Code" in missing_blob and "未配置密钥" in missing_blob
           and "Command Code 不可用" not in missing_blob
           and any(_action_row_ok(e, "去设置…", "open-settings", source="commandcode")
                   for e in missing_cred["menu"]),
           "未配置应是中性空态加去设置：%s" % missing_blob)
    fail_cred = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False,
        commandcode=None, commandcode_err="HTTP 500")
    fail_blob = _menu_blob(fail_cred)
    expect("Command Code 不可用" in fail_blob and "HTTP 500" in fail_blob
           and any(_action_row_ok(e, "去设置…", "open-settings", source="commandcode")
                   for e in fail_cred["menu"]),
           "读取失败应是现有失败空态加去设置：%s" % fail_blob)
    disabled = deep_merge(DEFAULT_CONFIG, {"commandcode": {"enabled": False}})
    hidden_payload = build_payload(
        disabled, None, None, False, None, None, False, None, None, False,
        None, None, False, None, None, False, commandcode=fetched_cc)
    expect(not any(c["label"] == "CommandCode" for c in hidden_payload["columns"])
           and "Command Code" not in _menu_blob(hidden_payload),
           "默认关闭时菜单和详情都不应出现 CommandCode / Command Code")

    # 本地历史与趋势：只记录 5 小时 / 每周，不记录月度；跨周期隔离。
    hist = tempfile.mkdtemp()
    try:
        t0 = now - 1800
        old_data = dict(fetched_cc)
        old_data["fiveHour"] = dict(fetched_cc["fiveHour"], pct=10.0, resetsAt=now + 7200)
        old_data["weekly"] = dict(fetched_cc["weekly"], pct=20.0, resetsAt=now + 10800)
        old_data["monthly"] = {"kind": "percent", "pct": 50.0, "exceeded": False}
        new_data = dict(fetched_cc)
        new_data["fiveHour"] = dict(fetched_cc["fiveHour"], pct=20.0, resetsAt=now + 7200)
        new_data["weekly"] = dict(fetched_cc["weekly"], pct=25.0, resetsAt=now + 10800)
        record_histories(cfg, {"commandcode": old_data}, t0, history_dir=hist)
        record_histories(cfg, {"commandcode": new_data}, now, history_dir=hist)
        built = build_trends(cfg, {"commandcode": new_data}, now, history_dir=hist)
        expect(built.get("commandcode", {}).get("fiveHour", {}).get("status")
               in ("enough", "deplete", "flat")
               and built.get("commandcode", {}).get("weekly", {}).get("status")
               in ("enough", "deplete", "flat")
               and "monthly" not in built.get("commandcode", {}),
               "Command Code 趋势应只含 5 小时 / 每周：%r" % (built.get("commandcode"),))
        hist_doc = load_history("commandcode", now=now, history_dir=hist)
        expect(set((hist_doc.get("series") or {}).keys()) == {"fiveHour", "weekly"},
               "历史文件不应写入月度系列：%r" % (hist_doc,))
        next_data = dict(new_data)
        next_data["fiveHour"] = dict(new_data["fiveHour"], pct=2.0,
                                     resetsAt=now + 7200 + 18000)
        next_data["weekly"] = dict(new_data["weekly"], pct=3.0,
                                   resetsAt=now + 10800 + 18000)
        record_histories(cfg, {"commandcode": next_data}, now + 60, history_dir=hist)
        after = load_history("commandcode", now=now + 60, history_dir=hist)
        for key in ("fiveHour", "weekly"):
            points = after["series"][key]["points"]
            expect(len(points) == 1 and points[0][0] == now + 60,
                   "窗口重置后旧周期趋势点不得串入：%r" % (points,))
        reset_trend = build_trends(
            cfg, {"commandcode": next_data}, now + 60, history_dir=hist)
        summaries = reset_trend.get("commandcode", {})
        expect(summaries and all(
            summary.get("status") == "insufficient"
            and format_trend_text(summary) is None
            for summary in summaries.values()),
               "新周期只有一个样本时不应显示旧周期趋势：%r" % (reset_trend,))
    finally:
        shutil.rmtree(hist)

    # 超限窗口跳过趋势预测；颜色、重置时间和其他窗口趋势不受影响。
    over_hist = tempfile.mkdtemp()
    try:
        over_reset = now + 7200
        over_old = parse_commandcode({
            "credits": {"monthlyCredits": 8.0, "purchasedCredits": 0,
                        "freeCredits": 0},
            "windowLimits": {
                "fiveHour": {"used": 20, "cap": 100, "exceeded": False,
                             "resetAt": over_reset * 1000},
                "weekly": {"used": 20, "cap": 100, "exceeded": False,
                           "resetAt": over_reset * 1000},
            },
        }, subs_fixture, now=now - 600)
        over_new = parse_commandcode({
            "credits": {"monthlyCredits": 8.0, "purchasedCredits": 0,
                        "freeCredits": 0},
            "windowLimits": {
                "fiveHour": {"used": 40, "cap": 100, "exceeded": False,
                             "resetAt": over_reset * 1000},
                "weekly": {"used": 40, "cap": 100, "exceeded": True,
                           "resetAt": over_reset * 1000},
            },
        }, subs_fixture, now=now)
        record_histories(cfg, {"commandcode": over_old}, now - 600,
                         history_dir=over_hist)
        record_histories(cfg, {"commandcode": over_new}, now,
                         history_dir=over_hist)
        over_trends = build_trends(
            cfg, {"commandcode": over_new}, now, history_dir=over_hist)
        over_summary = over_trends.get("commandcode", {})
        expect("fiveHour" in over_summary and "weekly" not in over_summary
               and over_summary["fiveHour"].get("status") == "deplete"
               and format_trend_text(over_summary["fiveHour"])
               == "预计剩余 30 分钟",
               "超限周窗口应跳过趋势预测，5 小时正常窗口不受影响：%r"
               % (over_trends,))
        over_new.update({"ts": now, "credId": "cid"})
        over_payload = build_payload(
            cfg, None, None, False, None, None, False, None, None, False,
            None, None, False, None, None, False, commandcode=over_new,
            trends=over_trends)
        over_cols = [c for c in over_payload["columns"]
                     if c["label"] == "CommandCode"]
        expect(over_cols and over_cols[0]["value"] == "40%\u200a/\u200a40%"
               and over_cols[0]["color"] == COLOR["danger"],
               "超限周窗口菜单栏仍应标红：%r" % (over_cols,))
        over_sections = _menu_sections(over_payload["menu"])
        over_cc = next((sec for sec in over_sections
                        if sec and any("Command Code" in _menu_text(e)
                                       for e in sec)), [])
        over_texts = [_menu_text(entry) for entry in over_cc]
        over_week_index = next(
            (i for i, text in enumerate(over_texts)
             if "\t周额度\t40.0%" in text), -1)
        expect(over_week_index >= 0
               and over_week_index + 1 < len(over_texts)
               and over_texts[over_week_index + 1].startswith("\t重置时间  ")
               and sum("预计剩余 30 分钟" in text for text in over_texts) == 1
               and not any("本窗口够用" in text for text in over_texts)
               and (over_week_index + 2 >= len(over_texts)
                    or not any(k in over_texts[over_week_index + 2]
                               for k in ("预计剩余", "本窗口够用", "额度已用尽"))),
               "超限周窗口不得显示趋势预测，且保留危险色与重置时间：%r"
               % (over_texts,))
        full_hist = tempfile.mkdtemp()
        try:
            full_reset = (now + 10800) * 1000
            full_old = parse_commandcode({
                "credits": {"monthlyCredits": 8.0, "purchasedCredits": 0,
                            "freeCredits": 0},
                "windowLimits": {
                    "weekly": {"used": 80, "cap": 100, "exceeded": False,
                               "resetAt": full_reset},
                },
            }, subs_fixture, now=now - 600)
            full_new = parse_commandcode({
                "credits": {"monthlyCredits": 8.0, "purchasedCredits": 0,
                            "freeCredits": 0},
                "windowLimits": {
                    "weekly": {"used": 120, "cap": 100, "exceeded": True,
                               "resetAt": full_reset},
                },
            }, subs_fixture, now=now)
            record_histories(cfg, {"commandcode": full_old}, now - 600,
                             history_dir=full_hist)
            record_histories(cfg, {"commandcode": full_new}, now,
                             history_dir=full_hist)
            full_trends = build_trends(
                cfg, {"commandcode": full_new}, now, history_dir=full_hist)
            full_summary = full_trends.get("commandcode", {}).get("weekly")
            expect(full_summary and full_summary.get("status") == "exhausted"
                   and format_trend_text(full_summary) == "额度已用尽",
                   "100%% 超限窗口保留额度已用尽趋势语义：%r"
                   % (full_trends,))
        finally:
            shutil.rmtree(full_hist)
    finally:
        shutil.rmtree(over_hist)

    # 通知接入：只用 5 小时 / 每周，exceeded 危险，月度/过期不通知。
    import notify
    alert_data = {
        "error": None,
        "fiveHour": {"pct": 60.0, "resetsAt": now + 3600, "exceeded": False},
        "weekly": {"pct": 95.0, "resetsAt": now + 7200, "exceeded": False},
        "monthly": {
            "kind": "percent", "pct": 100.0, "exceeded": True,
            "resetsAt": now + 86400,
        },
    }
    alerts = notify.collect_alerts(
        DEFAULT_CONFIG, None, None, None, level, commandcode=alert_data)
    by_key = {item["key"]: item for item in alerts}
    expect(set(by_key) == {"commandcode.fiveHour", "commandcode.weekly"},
           "Command Code 通知不应包含月度：%r" % (by_key,))
    expect(by_key["commandcode.fiveHour"]["level"] == "warn"
           and by_key["commandcode.weekly"]["level"] == "danger"
           and by_key["commandcode.fiveHour"]["source"] == "Command Code",
           "Command Code 阈值级别不对：%r" % (by_key,))
    high_cfg = deep_merge(DEFAULT_CONFIG, {"thresholds": {"warn": 50, "danger": 150}})
    exceeded_alerts = notify.collect_alerts(
        high_cfg, None, None, None, level, commandcode={
            "error": None,
            "fiveHour": {"pct": 100.0, "resetsAt": now + 3600, "exceeded": True},
            "weekly": {"pct": 10.0, "resetsAt": 0, "exceeded": False},
        })
    expect([a["key"] for a in exceeded_alerts] == ["commandcode.fiveHour"]
           and exceeded_alerts[0]["level"] == "danger",
           "exceeded 应按危险处理，过期窗口不通知：%r" % (exceeded_alerts,))
    expired_alerts = notify.collect_alerts(
        DEFAULT_CONFIG, None, None, None, level, commandcode={
            "error": None,
            "fiveHour": {"pct": 60.0, "resetsAt": now - 1, "exceeded": False},
        })
    expect(not expired_alerts, "已过期窗口不应触发通知：%r" % (expired_alerts,))
    newer_alerts = notify.collect_alerts(
        DEFAULT_CONFIG, None, None, None, level, commandcode={
            "error": None,
            "fiveHour": {"pct": 60.0, "resetsAt": now + 3600 + 7200, "exceeded": False},
            "weekly": {"pct": 95.0, "resetsAt": now + 7200 + 7200, "exceeded": False},
        })
    expect(notify.same_notice(by_key["commandcode.fiveHour"]["id"],
                              newer_alerts[0]["id"]) is False,
           "窗口重置后通知去重指纹应进入新周期")


def self_test():
    """不联网、不读 Keychain。覆盖未配置、关闭数据源，以及单源失败不影响其它列。"""
    global HOME
    failures = []

    def expect(condition, message):
        if not condition:
            failures.append(message)

    cfg = deep_merge(DEFAULT_CONFIG, {})
    expect(source_places(cfg, "claude") == (True, True), "缺省 Claude 两处都显示")
    expect(claude_service_name(cfg) == CLAUDE_KEYCHAIN_SERVICE, "缺省钥匙串服务名不对")
    expect(source_places({"claude": {"enabled": False}}, "claude") == (False, False),
           "旧的 enabled false 两处都关")
    expect(source_places({}, "claude") == (True, True), "没有 claude 段时按打开处理")
    expect(source_places({"claude": {"enabled": True, "menu": False, "detail": True}}, "claude")
           == (False, True), "menu 和 detail 各自生效")
    expect(source_places({}, "agy", default=False) == (False, False), "agy 缺省两处都关")
    expect(claude_service_name({"claude": {"keychainService": "  custom  "}}) == "custom",
           "钥匙串服务名应去掉空白")

    raw = "Cookie: sessionKey=sk-ant-sid01-abc_DEF-123; other=nope"
    expect(normalize_claude_session(raw) == "sk-ant-sid01-abc_DEF-123",
           "应从 Cookie 头里取出 sessionKey")
    expect(normalize_claude_session("  'sk-ant-sid01-plain'  ") == "sk-ant-sid01-plain",
           "应去掉引号")
    bad = verify_claude_key("sessionKey=sk-ant-api01-SECRETVALUE")
    expect(bad.get("ok") is False and "sk-ant-sid" in (bad.get("error") or ""),
           "API Key 应在发请求前被拒绝：%r" % (bad,))
    expect("SECRETVALUE" not in json.dumps(bad, ensure_ascii=False), "格式错误不应回显密钥")
    empty = verify_claude_key("   ")
    expect(empty.get("ok") is False and "没有读到" in (empty.get("error") or ""),
           "空白应提示没有内容")

    import shutil
    import tempfile
    codex_dir = tempfile.mkdtemp()
    stale = os.path.join(codex_dir, "stale.jsonl")
    fresh = os.path.join(codex_dir, "fresh.jsonl")

    def codex_line(ts, pct):
        return json.dumps({
            "timestamp": ts,
            "payload": {"rate_limits": {
                "primary": {"used_percent": pct, "resets_at": 1},
            }},
        }) + "\n"

    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(codex_line("2026-12-03T08:22:54.451Z", 51))
    with open(fresh, "w", encoding="utf-8") as handle:
        handle.write(codex_line("2026-12-09T01:44:25.843Z", 10))
    os.utime(stale, (time.time(), time.time()))
    os.utime(fresh, (time.time() - 3600, time.time() - 3600))
    picked, picked_at = newest_codex_limits(sorted(
        ((os.path.getmtime(path), path) for path in (stale, fresh)),
        reverse=True))
    expect(picked and picked["primary"]["used_percent"] == 10,
           "后被续写的旧会话不能盖过更新的额度行：%r" % (picked,))
    expect(picked_at and abs(
        picked_at - _epoch_from_iso("2026-12-09T01:44:25.843Z")) < 1,
           "应取到额度行的原始时间戳：%r" % (picked_at,))
    no_ts = os.path.join(codex_dir, "nots.jsonl")
    with open(no_ts, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"payload": {"rate_limits": {
            "primary": {"used_percent": 7, "resets_at": 1}}}}) + "\n")
    no_ts_mtime = time.time() - 120
    os.utime(no_ts, (no_ts_mtime, no_ts_mtime))
    rl_no_ts, at_no_ts = newest_codex_limits([(no_ts_mtime, no_ts)])
    expect(rl_no_ts and at_no_ts == no_ts_mtime,
           "缺失时间戳时应退回文件 mtime：%r" % (at_no_ts,))
    # 同文件：无时间戳旧行 + 合法时间戳新行 → 选合法时间戳新行
    mixed = os.path.join(codex_dir, "mixed.jsonl")
    with open(mixed, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"payload": {"rate_limits": {
            "primary": {"used_percent": 11, "resets_at": 1}}}}) + "\n")
        handle.write(codex_line("2026-12-10T02:00:00.000Z", 73))
    mixed_mtime = time.time()
    os.utime(mixed, (mixed_mtime, mixed_mtime))
    rl_mixed, at_mixed = newest_codex_limits([(mixed_mtime, mixed)])
    expect(rl_mixed and rl_mixed["primary"]["used_percent"] == 73,
           "同文件无时间戳旧行不能盖过合法时间戳新行：%r" % (rl_mixed,))
    expect(at_mixed and abs(
        at_mixed - _epoch_from_iso("2026-12-10T02:00:00.000Z")) < 1,
           "选中合法时间戳行时应取其原始时间：%r" % (at_mixed,))
    # 同文件：两行都缺时间戳 → 选后读到的较新行，并用文件 mtime 补快照时间
    both_nots = os.path.join(codex_dir, "both_nots.jsonl")
    with open(both_nots, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"payload": {"rate_limits": {
            "primary": {"used_percent": 11, "resets_at": 1}}}}) + "\n")
        handle.write(json.dumps({"payload": {"rate_limits": {
            "primary": {"used_percent": 73, "resets_at": 1}}}}) + "\n")
    both_mtime = time.time() - 60
    os.utime(both_nots, (both_mtime, both_mtime))
    rl_both, at_both = newest_codex_limits([(both_mtime, both_nots)])
    expect(rl_both and rl_both["primary"]["used_percent"] == 73,
           "同文件都缺时间戳时应取后读到的较新行：%r" % (rl_both,))
    expect(at_both == both_mtime,
           "都缺时间戳时应以文件 mtime 补齐快照时间：%r" % (at_both,))
    shutil.rmtree(codex_dir)

    expect(claude_bucket({"utilization": None, "resets_at": "2026-01-01T00:00:00Z"}) is None,
           "缺失的百分比不能当成 0")
    expect(claude_bucket({"percent": 0, "resets_at": None})["pct"] == 0, "真实的 0% 要保留")
    expect(select_claude_org([
        {"uuid": "11111111-1111-1111-1111-111111111111", "capabilities": ["api"]},
        {"uuid": "../not-a-uuid", "capabilities": ["chat"]},
        {"uuid": "22222222-2222-2222-2222-222222222222", "capabilities": ["chat"],
         "billing_type": "stripe_subscription"},
        {"uuid": "33333333-3333-3333-3333-333333333333", "capabilities": ["chat"]},
    ]) == "22222222-2222-2222-2222-222222222222", "应选带 chat 的订阅组织，跳过 API 组织和非法 id")
    expect(select_claude_org([{"uuid": "11111111-1111-1111-1111-111111111111",
                               "capabilities": ["api"]}]) is None, "只有 API 组织时不硬选")
    wrapped = iter_claude_orgs({"data": [{"uuid": "abc"}]})
    expect(len(wrapped) == 1 and wrapped[0]["uuid"] == "abc", "组织列表可以包在 data 里")

    try:
        parse_claude_usage({"five_hour": None, "seven_day": None,
                            "extra_usage": {"is_enabled": False, "utilization": 80}})
        expect(False, "没有窗口时应失败，而不是显示 0%")
    except RuntimeError as exc:
        expect("没有订阅额度数据" in str(exc), "空用量的文案不对：%s" % exc)

    parsed = parse_claude_usage({
        "five_hour": None,
        "seven_day": {"utilization": 1, "resets_at": None},
        "seven_day_opus": {"utilization": 9, "resets_at": "2026-11-12T00:00:00Z"},
        "limits": [
            {"kind": "session", "percent": 15, "resets_at": "2026-11-10T01:00:00Z"},
            {"kind": "weekly_scoped", "percent": 7, "resets_at": "2026-11-16T00:00:00Z",
             "scope": {"model": {"display_name": "Fable"}}},
        ],
        "extra_usage": {"is_enabled": False, "utilization": 99},
    })
    expect(parsed["session"]["pct"] == 15, "five_hour 缺失时用 limits.session")
    expect(parsed["week"]["pct"] == 1, "已有的 seven_day 不被 limits 覆盖")
    expect([item["label"] for item in parsed["models"]] == ["Fable"],
           "有 weekly_scoped 时不再重复旧的 Opus 字段")
    expect(parsed["extra"] is None, "未开启的额外用量不展示")
    expect(parsed["session"]["resetsAt"] > 0, "session 重置时间应能解析")

    legacy = parse_claude_usage({
        "five_hour": {"utilization": 4, "resets_at": None},
        "seven_day": {"utilization": 5, "resets_at": None},
        "seven_day_sonnet": {"utilization": 0, "resets_at": None},
        "seven_day_opus": None,
    })
    expect(legacy["models"][0]["label"] == "Sonnet" and legacy["models"][0]["pct"] == 0,
           "没有 limits 时保留旧的模型周额度，0% 也要")

    seen = []

    def fake_request(url, key):
        seen.append((url, key))
        if url == CLAUDE_ORGS_URL:
            return [
                {"uuid": "11111111-1111-1111-1111-111111111111", "capabilities": ["api"]},
                {"uuid": "22222222-2222-2222-2222-222222222222", "capabilities": ["chat"],
                 "billing_type": "stripe_subscription"},
            ]
        return {
            "five_hour": {"utilization": 12, "resets_at": "2026-11-10T00:00:00Z"},
            "seven_day": {"utilization": 34, "resets_at": "2026-11-16T00:00:00Z"},
        }

    usage = fetch_claude_usage("sk-ant-sid01-secret", request=fake_request)
    expect(len(seen) == 2 and seen[1][0].endswith(
        "/22222222-2222-2222-2222-222222222222/usage"), "应请求选中的组织用量")
    expect(all("secret" not in url for url, _key in seen), "请求地址不能带上密钥")
    expect("secret" not in json.dumps(usage), "解析结果不能带上密钥")
    expect(usage["session"]["pct"] == 12 and usage["week"]["pct"] == 34, "用量百分比不对")

    def interpret_error(status, data):
        try:
            claude_interpret(status, data)
        except Exception as exc:
            return type(exc), str(exc)
        return None, ""

    kind, text = interpret_error(401, None)
    expect(kind is CredentialError and "密钥已失效" in text, "401 应是密钥失效")
    kind, text = interpret_error(403, {
        "type": "error",
        "error": {"type": "permission_error", "message": "Invalid authorization"},
    })
    expect(kind is CredentialError and text.startswith("没有订阅用量权限"),
           "权限错误不能写成密钥失效：%s" % text)
    kind, text = interpret_error(429, {"error": "slow down"})
    expect(kind is RuntimeError and text == "HTTP 429", "429 应留给缓存降级：%s" % text)
    expect(claude_interpret(200, [{"uuid": "ok"}]) == [{"uuid": "ok"}], "200 的 JSON 应原样返回")

    def raise_auth():
        raise CredentialError("未配置密钥")

    def raise_down():
        raise RuntimeError("HTTP 429")

    missing, missing_err, missing_stale, missing_drop = resolve(
        True, raise_auth, {"ts": 1, "session": {"pct": 8}}, False)
    expect(missing is None and missing_drop and not missing_stale and "未配置" in missing_err,
           "未配置不能继续显示旧百分比")
    cached, down_err, down_stale, down_drop = resolve(
        True, raise_down,
        {"ts": 1, "session": {"pct": 8}, "week": {"pct": 9}, "models": [], "extra": None},
        False)
    expect(down_stale and not down_drop and cached["session"]["pct"] == 8,
           "网络失败应降级到这份缓存")
    sibling, sibling_err, _, _ = resolve(
        True, lambda: {"total": "8.5", "currency": "CNY", "available": True}, None, False)
    expect(sibling_err is None and sibling["total"] == "8.5", "前一个源失败后，下一个源仍要取数")
    state = {"cursor": {"keep": True}, "claude": {"session": {"pct": 1}}}
    if missing_drop:
        state.pop("claude", None)
    expect("cursor" in state and "claude" not in state, "丢掉 Claude 缓存时不能动其它源")

    codex = {"primaryPct": 4, "secondaryPct": 5, "primaryResetsAt": 0, "secondaryResetsAt": 0}
    deepseek = {"total": "30", "currency": "CNY", "available": True, "error": None, "ts": 3}
    unconfigured = build_payload(
        cfg, None, None, False, deepseek, None, False, codex, None, False,
        None, "未配置密钥", False)
    labels = [column["label"] for column in unconfigured["columns"]]
    claude_col = [column for column in unconfigured["columns"] if column["label"] == "Claude"]
    expect(labels[:2] == ["ChatGPT", "Claude"] and "DeepSeek" in labels,
           "未配置时 Claude 列仍占位，其它列还在：%r" % (labels,))
    expect(len(claude_col) == 1 and claude_col[0]["value"] == "--"
           and claude_col[0]["color"] == COLOR["danger"], "未配置不能显示成百分比")
    blob = _menu_blob(unconfigured)
    expect("Claude 不可用" in blob and "未配置密钥" in blob and "configure-claude-key" in blob,
           "未配置提示或入口不对：%s" % blob)
    expect("ChatGPT" in blob and "余额" in blob, "未配置 Claude 时其它区块应还在")
    expect("用量面板" not in blob and "settings/usage" not in blob,
           "用量页不在数据源区块里：%s" % blob)

    off = deep_merge(cfg, {"claude": {"enabled": False}})
    hidden = build_payload(
        off, None, None, False, deepseek, None, False, codex, None, False,
        {"session": {"pct": 90, "resetsAt": 1}, "week": {"pct": 91, "resetsAt": 2},
         "models": [], "extra": None},
        "未配置密钥", False)
    hidden_labels = [column["label"] for column in hidden["columns"]]
    expect("Claude" not in hidden_labels, "关掉之后菜单栏不能再出现 Claude：%r" % (hidden_labels,))
    hidden_blob = _menu_blob(hidden)
    expect("configure-claude-key" not in hidden_blob and "Claude 不可用" not in hidden_blob,
           "关掉之后下拉不能再出现 Claude 区块")
    expect(not any(segment.get("text") == "Claude"
                   for entry in hidden["menu"]
                   for segment in (entry.get("segments") or [])),
           "关掉之后不能再出现 Claude 标题")
    expect("ChatGPT" in hidden_blob and "settings/usage" not in hidden_blob,
           "关掉 Claude 只拿掉它自己的区块：%s" % hidden_blob)
    detail_only = deep_merge(cfg, {"claude": {"menu": False, "detail": True}})
    detail_payload = build_payload(
        detail_only, None, None, False, deepseek, None, False, codex, None, False,
        {"session": {"pct": 60, "resetsAt": 111}, "week": {"pct": 91, "resetsAt": 222},
         "models": [], "extra": None},
        None, False)
    expect("Claude" not in [column["label"] for column in detail_payload["columns"]],
           "只开详情时菜单栏不出现 Claude")
    detail_blob = _menu_blob(detail_payload)
    expect("5小时额度" in detail_blob and "settings/usage" not in detail_blob,
           "只开详情时下拉还在：%s" % detail_blob)
    expect(any(item["key"] == "claude.week" for item in detail_payload["alerts"]),
           "只开详情时仍通知：%r" % (detail_payload["alerts"],))
    expect(all(item["key"].startswith("codex.") for item in hidden["alerts"]),
           "关掉之后不能再为 Claude 产生通知：%r" % (hidden["alerts"],))

    high = {
        "session": {"pct": 60, "resetsAt": 111},
        "week": {"pct": 91, "resetsAt": 222},
        "models": [{"label": "Fable", "pct": 80, "resetsAt": 333, "key": "claude.model.fable.test"}],
        "extra": {"pct": 10, "resetsAt": 0},
        "error": None,
        "ts": 50,
    }
    shown = build_payload(
        cfg, None, "未配置 Cursor token", False, deepseek, None, False,
        codex, None, False, high, None, True)
    shown_labels = [(column["label"], column["value"]) for column in shown["columns"]]
    expect(shown_labels[0][0] == "ChatGPT" and shown_labels[1] == (
        "Claude", "60%\u200a/\u200a91%"), "菜单栏应是 5 小时 / 周额度：%r" % (shown_labels,))
    expect(shown["columns"][1]["color"] == COLOR["danger"], "较高的一格达到危险阈值")
    expect(any(column["label"] == "Cursor" and column["value"] == "--"
               for column in shown["columns"]), "Cursor 失败时仍占位")
    codex_menu_only = deep_merge(cfg, {"codex": {"menu": True, "detail": False}})
    codex_down = build_payload(
        codex_menu_only, None, None, False, deepseek, None, False,
        None, "未找到会话", False)
    expect(any(column["label"] == "ChatGPT" and column["value"] == "--"
               and column["color"] == COLOR["danger"]
               for column in codex_down["columns"]),
           "只开菜单栏且读取失败时 ChatGPT 仍占位：%r" % (
               [(column["label"], column["value"]) for column in codex_down["columns"]],))
    expect("ChatGPT" not in _menu_blob(codex_down),
           "详情关掉后，读取失败也不出现 ChatGPT 区块")
    expect(any(column["label"] == "DeepSeek" for column in shown["columns"]),
           "DeepSeek 不应被 Cursor 或 Claude 的状态影响")
    shown_blob = _menu_blob(shown)
    expect("5小时额度" in shown_blob and "周额度" in shown_blob and "Fable" in shown_blob
           and "额外用量" in shown_blob and "重置时间" in shown_blob
           and "\u2588" not in shown_blob and "\u2591" not in shown_blob,
           "下拉进度或模型行缺失：%s" % shown_blob)
    expect("Cursor 不可用" in shown_blob and "数据为缓存值" in shown_blob,
           "其它源的失败和缓存提示应还在")
    alert_keys = [item["key"] for item in shown["alerts"]]
    expect("claude.session" in alert_keys and "claude.week" in alert_keys
           and "claude.model.fable.test" in alert_keys and "claude.extra" not in alert_keys,
           "只提醒越线的 Claude 窗口：%r" % (alert_keys,))
    by_key = {item["key"]: item for item in shown["alerts"]}
    expect(by_key["claude.session"]["level"] == "warn" and by_key["claude.session"]["cycle"] == "111",
           "5 小时 60%% 走原来的预警阈值")
    expect(by_key["claude.week"]["level"] == "danger" and by_key["claude.week"]["source"] == "Claude",
           "周额度 91%% 走原来的危险阈值")

    only_week = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        {"week": {"pct": 12.2, "resetsAt": 0}, "session": None, "models": [], "extra": None},
        None, False)
    week_col = [column for column in only_week["columns"] if column["label"] == "Claude"]
    only_blob = _menu_blob(only_week)
    expect(len(week_col) == 1 and week_col[0]["value"] == "12%",
           "只有周额度时不补一格 0%%：%r" % (week_col,))
    expect("周额度" in only_blob and "5小时额度" not in only_blob,
           "没有的 5 小时额度不应画出来")

    agy_on = deep_merge(cfg, {"agy": {"enabled": True}})
    missing_agy = build_payload(
        agy_on, None, None, False, None, None, False, None, None, False,
        None, None, False, None, "未安装", False)
    agy_col = [column for column in missing_agy["columns"] if column["label"] == "Antigravity"]
    missing_blob = _menu_blob(missing_agy)
    expect(len(agy_col) == 1 and agy_col[0]["value"] == "--",
           "没有 Antigravity 时列应占位：%r" % (agy_col,))
    expect("Antigravity 不可用" in missing_blob and AGY_SETUP_HINT in missing_blob,
           "没有 Antigravity 时应提示先登录：%s" % missing_blob)
    expect("retrieveUserQuota" not in missing_blob and "status line" not in missing_blob,
           "菜单不能引导去自己请求 Google：%s" % missing_blob)

    sample = """{
      "conversation_id": "secret-session", "status": "SUCCESS", "response": "secret reply",
      "command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "buckets": [
          {"id": "gemini-weekly", "remaining_fraction": 0.75, "reset_time": "2099-01-02T00:00:00Z"},
          {"id": "gemini-5h", "remaining_fraction": 1, "reset_time": "2099-01-01T00:00:00Z"},
          {"id": "gemini-argon-wtu-weekly", "remaining_fraction": 0.8, "reset_time": "2099-01-03T00:00:00Z"}
        ]},
        {"name": "Claude and GPT models", "buckets": [
          {"id": "3p-weekly", "remaining_fraction": 0.1, "reset_time": "2099-01-04T00:00:00Z"},
          {"id": "3p-5h", "remaining_fraction": 0, "reset_time": "2099-01-01T01:00:00Z"},
          {"id": "future-bucket", "remaining_fraction": 0.5}
        ]}
      ]}}
    }"""
    parsed = parse_agy_usage(sample)
    parsed_ids = [bucket["id"] for bucket in parsed["buckets"]]
    parsed_used = [int(round(bucket["usedPct"])) for bucket in parsed["buckets"]]
    expect(parsed_ids == ["gemini-5h", "gemini-weekly", "gemini-argon-wtu-weekly", "3p-5h", "3p-weekly"],
           "额度桶顺序不对：%r" % (parsed_ids,))
    expect(parsed_used == [0, 25, 20, 100, 90], "剩余比例应换成已用：%r" % (parsed_used,))
    dumped = json.dumps(parsed)
    expect("secret reply" not in dumped and "secret-session" not in dumped,
           "解析结果不能带上回复或会话")
    try:
        parse_agy_usage('{"status":"SUCCESS","command":{"data":{"groups":[]}}}')
        expect(False, "空额度应失败")
    except RuntimeError as exc:
        expect(str(exc) == "没有返回额度", "空额度的错误不对：%s" % exc)

    past_iso = datetime.utcfromtimestamp(int(time.time()) - 10).strftime("%Y-%m-%dT%H:%M:%SZ")
    reset = parse_agy_usage(json.dumps({
        "status": "SUCCESS",
        "command": {"data": {"groups": [{"buckets": [{
            "id": "gemini-5h",
            "remaining_fraction": 0.2,
            "reset_time": past_iso,
        }]}]}},
    }))
    expect(reset["buckets"][0]["usedPct"] == 0.0, "重置时刻已过应把已用归零")

    shown_agy = build_payload(
        agy_on, None, None, False, None, None, False, None, None, False,
        None, None, False, parsed, None, False)
    shown_agy_col = [column for column in shown_agy["columns"] if column["label"] == "Antigravity"]
    expect(len(shown_agy_col) == 1 and shown_agy_col[0]["value"] == "0%\u200a/\u200a25%",
           "agy 菜单栏只显示 Gemini 两格：%r" % (shown_agy_col,))
    expect(shown_agy_col[0]["color"] == COLOR["ok"], "菜单栏颜色只看 Gemini 两格")
    menu_only = build_payload(
        deep_merge(agy_on, {"agy": {"menu": True, "detail": False}}),
        None, None, False, None, None, False, None, None, False,
        None, None, False, parsed, None, False)
    menu_only_blob = _menu_blob(menu_only)
    expect("Gemini 5h" not in menu_only_blob and "Claude 7d" not in menu_only_blob,
           "关掉详情后下拉不列额度桶：%s" % menu_only_blob)
    expect([item["key"] for item in menu_only["alerts"]] == ["agy.3p-5h", "agy.3p-weekly"],
           "只关详情时越线的桶仍通知")
    off_agy = build_payload(
        cfg, None, None, False, None, None, False, None, None, False,
        None, None, False, parsed, "未安装", False)
    expect(not any(column["label"] == "Antigravity" for column in off_agy["columns"]),
           "两处都关时菜单栏不出现 Antigravity")
    expect("Antigravity" not in _menu_blob(off_agy) and not off_agy["alerts"],
           "两处都关时不显示详情、也不通知")
    agy_blob = _menu_blob(shown_agy)
    expect("Gemini 5h" in agy_blob and "Claude 7d" in agy_blob and "future-bucket" not in agy_blob,
           "下拉应使用额度名称并丢掉不认识的桶：%s" % agy_blob)
    agy_keys = [item["key"] for item in shown_agy["alerts"]]
    expect(agy_keys == ["agy.3p-5h", "agy.3p-weekly"],
           "只提醒越线的 agy 额度桶：%r" % (agy_keys,))

    import shutil
    import tempfile
    probe = tempfile.mkdtemp()
    old_home = HOME
    old_path = os.environ.get("PATH")
    try:
        local_bin = os.path.join(probe, ".local", "bin")
        path_bin = os.path.join(probe, "path")
        os.makedirs(local_bin)
        os.makedirs(path_bin)
        local_agy = os.path.join(local_bin, "agy")
        path_agy = os.path.join(path_bin, "agy")
        for path in (local_agy, path_agy):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\nexit 0\n")
            os.chmod(path, 0o755)
        HOME = probe
        os.environ["PATH"] = "/usr/bin" + os.pathsep + "/bin"
        expect(find_agy() == local_agy,
               "登录项 PATH 应找到官方安装：%s" % find_agy())
        os.environ["PATH"] = path_bin + os.pathsep + "/usr/bin"
        expect(find_agy() == path_agy,
               "PATH 里的 agy 应优先于官方安装位置：%s" % find_agy())

        waiting = os.path.join(probe, "waiting")
        with open(waiting, "w", encoding="utf-8") as handle:
            handle.write(
                "#!/bin/sh\n"
                "echo 'Authentication required. Please visit the URL to log in:' >&2\n"
                "echo 'https://accounts.google.com/o/oauth2/auth?code=secret' >&2\n"
                "/bin/sleep 30\n")
        os.chmod(waiting, 0o755)
        started = time.time()
        try:
            _run_agy_usage(waiting)
            expect(False, "未登录应失败")
        except CredentialError as exc:
            expect(str(exc) == "未登录", "未登录的错误不对：%s" % exc)
            expect("accounts.google.com" not in str(exc), "错误里不能带登录链接")
            expect(time.time() - started < 5, "看到未登录应马上结束")
        ok_bin = os.path.join(probe, "ok")
        with open(ok_bin, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nprintf '%s\\n' '{\"status\":\"SUCCESS\"}'\n")
        os.chmod(ok_bin, 0o755)
        expect(_run_agy_usage(ok_bin).strip() == '{"status":"SUCCESS"}',
               "正常输出应原样返回")
        late_bin = os.path.join(probe, "late")
        with open(late_bin, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho ok\nexec >&- 2>&-\n/bin/sleep 0.5\n")
        os.chmod(late_bin, 0o755)
        expect(_run_agy_usage(late_bin).strip() == "ok",
               "先关输出再退出的进程不能被当成失败")
        json_auth = os.path.join(probe, "json-auth")
        with open(json_auth, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n"
                         "echo '{\"status\":\"ERROR\",\"error\":\"authentication required\"}'\n"
                         "exit 1\n")
        os.chmod(json_auth, 0o755)
        try:
            _run_agy_usage(json_auth)
            expect(False, "JSON 里的未登录应失败")
        except CredentialError as exc:
            expect(str(exc) == "未登录", "JSON 里的未登录错误不对：%s" % exc)
        bad_bin = os.path.join(probe, "bad")
        with open(bad_bin, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho boom >&2\nexit 1\n")
        os.chmod(bad_bin, 0o755)
        try:
            _run_agy_usage(bad_bin)
            expect(False, "非零退出应失败")
        except RuntimeError as exc:
            expect(str(exc) == "没有返回额度", "非零退出的错误不对：%s" % exc)
    finally:
        HOME = old_home
        if old_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = old_path
        shutil.rmtree(probe)

    _expect_guardrails(expect)
    _expect_source_order(expect)
    _expect_empty_states(expect)
    _expect_menu_detail(expect)
    _expect_trend_history(expect)
    _expect_trend_calc(expect)
    _expect_trend_display(expect)
    _expect_commandcode(expect)

    if failures:
        sys.stderr.write("\n".join(failures) + "\n")
        return 1
    sys.stdout.write("report self-test ok\n")
    return 0


def main():
    # 校验模式：凭证从 stdin 读入，输出一行 JSON。
    # App 的配置弹窗与 scripts/*.sh 都走这里，避免出现两套判断。
    argv = sys.argv[1:]
    if argv == ["--self-test"]:
        sys.exit(self_test())
    for flag, verifier in (("--verify-cursor-token", verify_cursor_token),
                           ("--verify-deepseek-key", verify_deepseek_key),
                           ("--verify-claude-key", verify_claude_key),
                           ("--verify-commandcode-key", verify_commandcode_key)):
        if flag in argv:
            result = verifier(sys.stdin.read())
            sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
            return
    if "--store-keychain" in argv:
        idx = argv.index("--store-keychain")
        try:
            service = argv[idx + 1]
        except IndexError:
            sys.stderr.write("缺少 Keychain 服务名\n")
            sys.exit(2)
        try:
            store_keychain(service, sys.stdin.read())
        except Exception as exc:
            sys.stderr.write("%s\n" % exc)
            sys.exit(1)
        return

    manual = "--manual" in argv
    cfg = load_config()
    state = load_state()
    now = time.time()
    # 网络类数据源的手动重取同样要防连点；ChatGPT 是本地扫描，不受此限。
    # 命中防连点时 skip_network=True，网络源直接跳过远程请求。
    manual_network, skip_network = network_manual_skip(manual, state, now)
    # 上一次失败的错误提示（持久化），供防连点跳过时回显，避免连点后列直接消失。
    last_errors = state.get("lastErrors")
    if not isinstance(last_errors, dict):
        last_errors = {}
    ttl = cfg["display"]["cacheSeconds"]
    cred_ids = {}

    def cached_entry(key):
        value = state.get(key)
        return value if isinstance(value, dict) else None

    def provider_cred_id(key):
        if key in cred_ids:
            return cred_ids[key]
        if key == "cursor":
            cid = current_cred_id(read_cursor_token)
        elif key == "claude":
            cid = current_cred_id(
                lambda: read_claude_key(claude_service_name(cfg)))
        elif key == "deepseek":
            service = cfg["deepseek"]["keychainService"]
            cid = current_cred_id(lambda: read_deepseek_key(service))
        elif key == "commandcode":
            menu, detail = source_places(cfg, "commandcode", default=False)
            if menu or detail:
                service = commandcode_service_name(cfg)
                cid = current_cred_id(lambda: read_commandcode_key(service))
            else:
                cid = None
        else:
            cid = None
        cred_ids[key] = cid
        return cid

    # 每个 provider 独立判定新鲜度：fetch 档（网络，含 agy 的 /usage）TTL 长，
    # local 档（ChatGPT 扫本地文件）TTL 短。App 每 60s 调用一次时 fetch 档命中缓存不发请求。
    def is_fresh(key, local=False):
        cached = cached_entry(key) or {}
        # 带 error 的条目一律不算新鲜：它不是"成功的取数结果"，缓存它会让
        # 「刚配置好凭证」也要等一个 TTL 才生效（实测卡了 5 分钟）。
        if cached.get("error"):
            return False
        # 网络缓存只在「还是同一份凭证」时有效。Keychain 被删、换掉或读失败
        # 时必须立刻重取，否则 TTL 内会一直显示上一份成功数字。
        # 同一份凭证被服务端 401 拒绝，要等这次缓存过期后的下一次请求才能发现。
        # agy 的登录留在官方 CLI 里，这里没有凭证可比。
        if not local and key != "agy":
            current = provider_cred_id(key)
            if not current or cached.get("credId") != current:
                return False
            # 旧缓存没有 Grok Bot 字段时重取一次，否则要等整个 TTL。
            if key == "cursor" and "grok" not in cached:
                return False
        limit = ttl["local"] if local else ttl["fetch"]
        return (now - float(cached.get("ts") or 0)) < limit

    def active(key, default=True):
        menu, detail = source_places(cfg, key, default)
        return menu or detail

    cred_snapshot = {
        key: provider_cred_id(key)
        for key in ("claude", "cursor", "deepseek", "commandcode")
    }
    cursor_on = active("cursor")
    cursor_fresh = is_fresh("cursor") if cursor_on else False
    cursor_cache_hit = bool(
        cursor_on and not skip_network and not manual_network
        and cursor_fresh and cached_entry("cursor") is not None)
    cursor, cursor_err, cursor_stale, drop_cursor = resolve_guarded(
        "cursor", cursor_on, fetch_cursor, cached_entry("cursor"),
        cursor_fresh,
        state, current_cid=cred_snapshot["cursor"] if cursor_on else None,
        manual=manual_network, skip_fetch=skip_network,
        last_error=last_errors.get("cursor"), now=now)
    deepseek_on = active("deepseek")
    deepseek_fresh = is_fresh("deepseek") if deepseek_on else False
    deepseek_cache_hit = bool(
        deepseek_on and not skip_network and not manual_network
        and deepseek_fresh and cached_entry("deepseek") is not None)
    deepseek, deepseek_err, deepseek_stale, drop_deepseek = resolve_guarded(
        "deepseek", deepseek_on,
        lambda: fetch_deepseek(cfg["deepseek"]["keychainService"]),
        cached_entry("deepseek"),
        deepseek_fresh,
        state, current_cid=cred_snapshot["deepseek"] if deepseek_on else None,
        manual=manual_network, skip_fetch=skip_network,
        last_error=last_errors.get("deepseek"), now=now)
    claude_on = active("claude")
    claude_fresh = is_fresh("claude") if claude_on else False
    claude_cache_hit = bool(
        claude_on and not skip_network and not manual_network
        and claude_fresh and cached_entry("claude") is not None)
    claude, claude_err, claude_stale, drop_claude = resolve_guarded(
        "claude", claude_on,
        lambda: fetch_claude(claude_service_name(cfg)),
        cached_entry("claude"),
        claude_fresh,
        state, current_cid=cred_snapshot["claude"] if claude_on else None,
        manual=manual_network, skip_fetch=skip_network,
        last_error=last_errors.get("claude"), now=now)
    commandcode_on = active("commandcode", default=False)
    commandcode_fresh = is_fresh("commandcode") if commandcode_on else False
    commandcode_cache_hit = bool(
        commandcode_on and not skip_network and not manual_network
        and commandcode_fresh and cached_entry("commandcode") is not None)
    commandcode, commandcode_err, commandcode_stale, drop_commandcode = resolve_guarded(
        "commandcode", commandcode_on,
        lambda: fetch_commandcode(commandcode_service_name(cfg)),
        cached_entry("commandcode"),
        commandcode_fresh,
        state, current_cid=cred_snapshot["commandcode"] if commandcode_on else None,
        manual=manual_network, skip_fetch=skip_network,
        last_error=last_errors.get("commandcode"), now=now)
    # ChatGPT 读本地文件，手动刷新每次都要重扫，不受 TTL 与防连点限制。
    codex_on = active("codex")
    codex_fresh = is_fresh("codex", local=True) if codex_on else False
    codex_cached = cached_entry("codex")
    codex_cache_hit = bool(
        codex_on and not manual and codex_fresh
        and codex_cached is not None and not codex_cached.get("error"))
    codex, codex_err, codex_stale, drop_codex = resolve(
        codex_on, fetch_codex, codex_cached, codex_fresh and not manual)
    # 每次都要拉起整个 agy，失败也按 fetch 档等满再试，不能每分钟重跑。
    # 手动刷新绕过冷却，但同样受 10 秒防连点约束。
    agy_on = active("agy", default=False)
    agy_fresh = is_fresh("agy") if agy_on else False
    agy_failed = cached_entry("agyFailed") or {}
    agy_cache_hit = False
    if not agy_on:
        agy, agy_err, agy_stale, drop_agy = None, None, False, False
    elif skip_network:
        # 防连点：不拉起 agy，回显已有额度或上次错误。
        agy, agy_err, agy_stale, drop_agy = skipped_result(
            cached_entry("agy"), agy_failed.get("error"), last_errors.get("agy"))
    else:
        agy_cooldown = (agy_on and not manual_network
                        and now - float(agy_failed.get("ts") or 0) < ttl["fetch"])
        if agy_cooldown:
            agy = cached_entry("agy")
            agy_err, agy_stale, drop_agy = agy_failed.get("error") or "读取失败", agy is not None, False
        else:
            agy_cache_hit = bool(
                agy_fresh and not manual_network and cached_entry("agy") is not None)
            agy, agy_err, agy_stale, drop_agy = resolve(
                agy_on, fetch_agy, cached_entry("agy"),
                agy_fresh and not manual_network)
            # 未安装只是查文件，下一分钟再看。其余失败都要拉起 agy，等满 5 分钟。
            if agy_err and agy_err != "未安装":
                state["agyFailed"] = {"ts": now, "error": agy_err}
            else:
                state.pop("agyFailed", None)
    if manual_network:
        # 记录本次真正发起的手动刷新，供 10 秒防连点判断。
        state["manualTs"] = now
    # 缓存命中路径也要过重置推断（否则 TTL 内仍显示过期百分比）
    codex = apply_reset_inference(codex)
    agy = apply_agy_reset(agy)

    # 凭证失效时丢掉旧缓存。网络失败才保留上一次成功数据，供降级显示。
    # 带 error 的结果（如未配置密钥）不写入，避免挡住刚配好的凭证。
    for key, data, drop in (
            ("cursor", cursor, drop_cursor),
            ("deepseek", deepseek, drop_deepseek),
            ("codex", codex, drop_codex),
            ("claude", claude, drop_claude),
            ("agy", agy, drop_agy),
            ("commandcode", commandcode, drop_commandcode)):
        if drop:
            state.pop(key, None)
        elif data is not None and not data.get("error"):
            state[key] = data
    # 记住上一次取数错误，供 10 秒防连点跳过时回显；防连点跳过与 TTL 缓存命中均不修改，仅真实取数成功后清除。
    update_last_errors(
        last_errors,
        (
            ("cursor", cursor, cursor_err, cursor_stale,
             cursor_fresh and not manual_network, cred_snapshot["cursor"]),
            ("deepseek", deepseek, deepseek_err, deepseek_stale,
             deepseek_fresh and not manual_network, cred_snapshot["deepseek"]),
            ("claude", claude, claude_err, claude_stale,
             claude_fresh and not manual_network, cred_snapshot["claude"]),
            ("agy", agy, agy_err, agy_stale,
             agy_fresh and not manual_network),
            ("commandcode", commandcode, commandcode_err, commandcode_stale,
             commandcode_fresh and not manual_network, cred_snapshot["commandcode"]),
        ),
        skip_network=skip_network,
    )
    if last_errors:
        state["lastErrors"] = last_errors
    else:
        state.pop("lastErrors", None)
    state.pop("ts", None)
    save_state(state)

    def fetched_successfully(source, enabled, cache_hit, data, err, stale):
        if not enabled or cache_hit or stale or err:
            return False
        if source != "codex" and skip_network:
            return False
        return isinstance(data, dict) and not data.get("error")

    fetched = {}
    for source, enabled, cache_hit, data, err, stale in (
            ("cursor", cursor_on, cursor_cache_hit, cursor, cursor_err, cursor_stale),
            ("deepseek", deepseek_on, deepseek_cache_hit, deepseek, deepseek_err, deepseek_stale),
            ("claude", claude_on, claude_cache_hit, claude, claude_err, claude_stale),
            ("commandcode", commandcode_on, commandcode_cache_hit,
             commandcode, commandcode_err, commandcode_stale),
            ("codex", codex_on, codex_cache_hit, codex, codex_err, codex_stale),
            ("agy", agy_on, agy_cache_hit, agy, agy_err, agy_stale)):
        if fetched_successfully(source, enabled, cache_hit, data, err, stale):
            fetched[source] = data
    # 历史读写完全独立于取数和菜单：任何失败都只影响趋势，不影响本轮输出。
    try:
        record_histories(cfg, fetched, now)
    except Exception:
        pass
    trends = {}
    try:
        trends = build_trends(cfg, {
            "cursor": cursor if cursor_on else None,
            "deepseek": deepseek if deepseek_on else None,
            "claude": claude if claude_on else None,
            "codex": codex if codex_on else None,
            "agy": agy if agy_on else None,
            "commandcode": commandcode if commandcode_on else None,
        }, now)
    except Exception:
        trends = {}

    credentials = build_credential_states(
        cfg,
        cursor=cursor, cursor_err=cursor_err,
        deepseek=deepseek, deepseek_err=deepseek_err,
        claude=claude, claude_err=claude_err,
        commandcode=commandcode, commandcode_err=commandcode_err,
        cred_ids=cred_snapshot,
        state=state,
    )
    payload = build_payload(cfg, cursor, cursor_err, cursor_stale,
                            deepseek, deepseek_err, deepseek_stale,
                            codex, codex_err, codex_stale,
                            claude, claude_err, claude_stale,
                            agy, agy_err, agy_stale,
                            commandcode=commandcode,
                            commandcode_err=commandcode_err,
                            commandcode_stale=commandcode_stale,
                            credentials=credentials, trends=trends)
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
