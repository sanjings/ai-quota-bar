#!/bin/bash
# Wane 安装脚本：从 GitHub 最新正式 Release 下载、校验并安装到本机。
#
# 用法：
#   curl -fsSL https://raw.githubusercontent.com/sanjings/wane/main/scripts/install.sh | bash
#   bash scripts/install.sh [选项]
#
# 选项（也可用对应环境变量）：
#   --install-dir DIR   安装目录，默认 ~/Applications/Wane（WANE_INSTALL_DIR）
#   --version VERSION   指定正式版本，如 0.4.0 或 v0.4.0；默认最新正式 Release（WANE_VERSION）
#   --zip FILE          使用本地 zip（默认配合同名 .sha256，离线/排查用）（WANE_ZIP）
#   --sha256 FILE       指定本地校验文件，默认 <zip>.sha256（WANE_SHA256）
#   --no-open           安装后不自动打开 Wane.app（WANE_NO_OPEN=1）
#   -h, --help          显示此帮助
#
# 只使用 macOS 自带工具（curl、shasum、unzip、ditto、plutil、xattr、open 等）
# 与 Wane 已要求的 /usr/bin/python3（仅在在线查询 Release 信息时用来解析 JSON）。

set -euo pipefail

REPO="sanjings/wane"
API_BASE="https://api.github.com/repos/$REPO"
DOWNLOAD_BASE="https://github.com/$REPO/releases/download"

if [[ -n "${WANE_INSTALL_DIR:-}" ]]; then
  INSTALL_DIR="$WANE_INSTALL_DIR"
else
  INSTALL_DIR="${HOME:-}/Applications/Wane"
fi
VERSION="${WANE_VERSION:-}"
ZIP_PATH="${WANE_ZIP:-}"
SHA_PATH="${WANE_SHA256:-}"
NO_OPEN=0
if [[ "${WANE_NO_OPEN:-0}" == "1" ]]; then
  NO_OPEN=1
fi
WORK=""
KEEP_WORK=0

usage() {
  cat <<'EOF'
Wane 安装脚本

用法：
  curl -fsSL https://raw.githubusercontent.com/sanjings/wane/main/scripts/install.sh | bash
  bash scripts/install.sh [选项]

默认查询最新正式 Release（不含预发布和草稿），下载 Wane-<版本>-macos.zip
与同名的 .sha256，校验通过后解压到 ~/Applications/Wane/，去掉隔离属性并打开
Wane.app。重复安装或升级会替换程序文件，保留同目录的 config.json 与 cache/。
校验不匹配、下载失败或 zip 结构异常时报错退出，不改动现有安装。

选项：
  --install-dir DIR   安装目录，默认 ~/Applications/Wane
  --version VERSION   指定正式版本，如 0.4.0 或 v0.4.0；默认最新正式 Release
  --zip FILE          使用本地 zip（默认校验文件为 FILE.sha256）
  --sha256 FILE       指定本地校验文件，配合 --zip 使用
  --no-open           安装后不自动打开 Wane.app
  -h, --help          显示此帮助

环境变量（命令行参数优先）：
  WANE_INSTALL_DIR    同 --install-dir
  WANE_VERSION        同 --version
  WANE_ZIP            同 --zip
  WANE_SHA256         同 --sha256
  WANE_NO_OPEN=1      同 --no-open
EOF
}

fail() {
  echo "安装失败：$*" >&2
  exit 1
}

# 判断目录是否是完整的 Wane 安装：只有四项齐全才允许覆盖非空目录。
is_complete_wane_install() {
  local dir="$1"
  [[ -x "$dir/Wane.app/Contents/MacOS/wane" ]] \
    && [[ -f "$dir/Wane.app/Contents/Info.plist" ]] \
    && [[ -x "$dir/quota.1m.sh" ]] \
    && [[ -f "$dir/lib/report.py" ]]
}

cleanup() {
  if [[ "$KEEP_WORK" == "0" && -n "$WORK" && -d "$WORK" ]]; then
    rm -rf "$WORK" 2>/dev/null || true
  fi
}
trap cleanup EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install-dir)
      [[ $# -ge 2 ]] || fail "--install-dir 需要一个目录参数"
      INSTALL_DIR="$2"
      shift 2
      ;;
    --install-dir=*)
      INSTALL_DIR="${1#*=}"
      shift
      ;;
    --version)
      [[ $# -ge 2 ]] || fail "--version 需要一个版本号"
      VERSION="$2"
      shift 2
      ;;
    --version=*)
      VERSION="${1#*=}"
      shift
      ;;
    --zip)
      [[ $# -ge 2 ]] || fail "--zip 需要一个文件路径"
      ZIP_PATH="$2"
      shift 2
      ;;
    --zip=*)
      ZIP_PATH="${1#*=}"
      shift
      ;;
    --sha256)
      [[ $# -ge 2 ]] || fail "--sha256 需要一个文件路径"
      SHA_PATH="$2"
      shift 2
      ;;
    --sha256=*)
      SHA_PATH="${1#*=}"
      shift
      ;;
    --no-open)
      NO_OPEN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      fail "未知参数：$1（用 --help 查看用法）"
      ;;
  esac
done

if [[ "$(uname -s)" != "Darwin" ]]; then
  fail "本脚本只支持 macOS。"
fi

if [[ -z "${HOME:-}" ]]; then
  fail "HOME 未设置，请用 --install-dir 指定安装目录。"
fi

case "$INSTALL_DIR" in
  "~")
    INSTALL_DIR="$HOME"
    ;;
  "~/"*)
    INSTALL_DIR="$HOME/${INSTALL_DIR#~/}"
    ;;
esac
if [[ -z "$INSTALL_DIR" ]]; then
  fail "安装目录不能为空。"
fi
case "$INSTALL_DIR" in
  /*) ;;
  *) INSTALL_DIR="$PWD/$INSTALL_DIR" ;;
esac
while [[ "$INSTALL_DIR" == */ && "$INSTALL_DIR" != "/" ]]; do
  INSTALL_DIR="${INSTALL_DIR%/}"
done
if [[ "$INSTALL_DIR" == "/" ]]; then
  fail "安装目录不能是根目录。"
fi
if [[ -e "$INSTALL_DIR" && ! -d "$INSTALL_DIR" ]]; then
  fail "安装路径已存在但不是目录：$INSTALL_DIR"
fi
if [[ -d "$INSTALL_DIR" ]]; then
  shopt -s dotglob nullglob
  existing_entries=("$INSTALL_DIR"/*)
  shopt -u dotglob nullglob
  if [[ ${#existing_entries[@]} -gt 0 ]] && ! is_complete_wane_install "$INSTALL_DIR"; then
    fail "安装目录非空且不是完整的 Wane 安装（需要 Wane.app/Contents/MacOS/wane、Wane.app/Contents/Info.plist、quota.1m.sh 和 lib/report.py）：${INSTALL_DIR}。现有内容未被改动。"
  fi
fi
if [[ -n "$SHA_PATH" && -z "$ZIP_PATH" ]]; then
  fail "--sha256 只能和 --zip 一起使用。"
fi

if [[ -n "$ZIP_PATH" ]]; then
  [[ -f "$ZIP_PATH" ]] || fail "找不到本地 zip：$ZIP_PATH"
  if [[ -z "$SHA_PATH" ]]; then
    SHA_PATH="$ZIP_PATH.sha256"
  fi
  [[ -f "$SHA_PATH" ]] || fail "找不到校验文件：${SHA_PATH}（可用 --sha256 指定）"
  if [[ -n "$VERSION" ]]; then
    VERSION="${VERSION#v}"
  else
    base="$(basename "$ZIP_PATH")"
    if [[ "$base" =~ ^Wane-(.+)-macos\.zip$ ]]; then
      VERSION="${BASH_REMATCH[1]}"
    else
      VERSION="local"
    fi
  fi
fi

PARENT="$(dirname "$INSTALL_DIR")"
mkdir -p "$PARENT" || fail "无法创建上级目录：$PARENT"
WORK="$(mktemp -d "$PARENT/.wane-install.XXXXXX")" || fail "无法在 $PARENT 创建临时目录（请检查写权限）。"

if [[ -z "$ZIP_PATH" ]]; then
  if ! command -v curl >/dev/null 2>&1; then
    fail "找不到 curl，无法在线下载安装包。"
  fi
  if [[ -n "$VERSION" ]]; then
    tag="v${VERSION#v}"
    [[ "$tag" =~ ^v[0-9A-Za-z][0-9A-Za-z._+-]*$ ]] || fail "版本号格式不正确：$VERSION"
    echo "==> 查询 Release $tag"
    url="$API_BASE/releases/tags/$tag"
  else
    tag=""
    echo "==> 查询最新正式 Release"
    url="$API_BASE/releases/latest"
  fi
  if ! curl -fsSL --connect-timeout 15 --max-time 60 --retry 2 \
      -H "Accept: application/vnd.github+json" \
      -o "$WORK/release.json" "$url"; then
    fail "无法查询 Release 信息（网络错误、版本不存在或 GitHub API 限流）。也可以从 Release 页面手动下载，或用 --zip 指定本地安装包。"
  fi
  if [[ ! -x /usr/bin/python3 ]]; then
    fail "需要 /usr/bin/python3 解析 Release 信息（安装 Xcode 命令行工具后就有）。"
  fi
  if ! tag="$(/usr/bin/python3 - "$WORK/release.json" <<'PY'
import json
import sys

path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
except Exception as exc:
    print("无法解析 Release 信息：%s" % exc, file=sys.stderr)
    sys.exit(1)
if not isinstance(data, dict):
    print("Release 信息格式异常。", file=sys.stderr)
    sys.exit(1)
if data.get("draft"):
    print("该 Release 是草稿，不是正式版本。", file=sys.stderr)
    sys.exit(2)
if data.get("prerelease"):
    print("该 Release 是预发布版本，不是正式版本。", file=sys.stderr)
    sys.exit(2)
tag = data.get("tag_name")
if not isinstance(tag, str) or not tag.strip():
    print("Release 信息缺少 tag_name。", file=sys.stderr)
    sys.exit(1)
print(tag.strip())
PY
)"; then
    fail "未找到可安装的正式 Release。"
  fi
  if [[ ! "$tag" =~ ^v[0-9A-Za-z][0-9A-Za-z._+-]*$ ]]; then
    fail "Release tag 格式异常：$tag"
  fi
  VERSION="${tag#v}"
  asset="Wane-$VERSION-macos.zip"
  zip_url="$DOWNLOAD_BASE/$tag/$asset"
  sha_url="$zip_url.sha256"
  ZIP_PATH="$WORK/$asset"
  SHA_PATH="$WORK/$asset.sha256"

  echo "==> 下载 Wane $VERSION"
  if ! curl -fsSL --connect-timeout 15 --max-time 300 --retry 2 -o "$ZIP_PATH" "$zip_url"; then
    fail "下载安装包失败：${zip_url}（请检查网络，或到 Release 页面手动下载）"
  fi
  if ! curl -fsSL --connect-timeout 15 --max-time 60 --retry 2 -o "$SHA_PATH" "$sha_url"; then
    fail "下载校验文件失败：$sha_url"
  fi
else
  if [[ "$VERSION" == "local" ]]; then
    echo "==> 使用本地安装包：$ZIP_PATH"
  else
    echo "==> 使用本地安装包：${ZIP_PATH}（版本 ${VERSION}）"
  fi
fi

echo "==> 校验 SHA-256"
[[ -f "$ZIP_PATH" ]] || fail "找不到安装包：$ZIP_PATH"
[[ -f "$SHA_PATH" ]] || fail "找不到校验文件：$SHA_PATH"
expected="$(awk 'NR == 1 { print $1 }' "$SHA_PATH" | tr 'A-F' 'a-f')"
if [[ ! "$expected" =~ ^[0-9a-f]{64}$ ]]; then
  fail "校验文件格式不正确：${SHA_PATH}（第一列应为 64 位 SHA-256）。现有安装未被改动。"
fi
actual="$(shasum -a 256 "$ZIP_PATH" | awk '{ print $1 }' | tr 'A-F' 'a-f')"
if [[ "$expected" != "$actual" ]]; then
  fail "SHA-256 校验不匹配（期望 ${expected}，实际 ${actual}）。现有安装未被改动。"
fi

echo "==> 解压并检查安装包"
EXTRACT="$WORK/extract"
mkdir -p "$EXTRACT"
if ! unzip -tq "$ZIP_PATH" >/dev/null 2>"$WORK/tool.log"; then
  detail="$(sed -n '1p' "$WORK/tool.log" 2>/dev/null || true)"
  fail "zip 文件损坏或不完整${detail:+（${detail}）}。现有安装未被改动。"
fi
if ! ditto -x -k "$ZIP_PATH" "$EXTRACT" >/dev/null 2>"$WORK/tool.log"; then
  detail="$(sed -n '1p' "$WORK/tool.log" 2>/dev/null || true)"
  fail "解压 zip 失败${detail:+（${detail}）}。现有安装未被改动。"
fi

shopt -s dotglob nullglob
entries=("$EXTRACT"/*)
shopt -u dotglob nullglob
count=${#entries[@]}
if [[ "$count" -ne 1 ]] || [[ ! -d "${entries[0]}" ]]; then
  fail "zip 结构异常：应只包含一个 Wane-<版本>-macos 顶层目录。现有安装未被改动。"
fi
root="${entries[0]}"
root_name="$(basename "$root")"
if [[ ! "$root_name" =~ ^Wane-[0-9A-Za-z._+-]+-macos$ ]]; then
  fail "zip 结构异常：顶层目录为 ${root_name}，应为 Wane-<版本>-macos。现有安装未被改动。"
fi
for rel in \
  "Wane.app/Contents/MacOS/wane" \
  "Wane.app/Contents/Info.plist" \
  "quota.1m.sh" \
  "lib/report.py" \
  "lib/notify.py" \
  "lib/release_check.py" \
  "config.json"; do
  if [[ ! -f "$root/$rel" ]]; then
    fail "zip 结构异常：缺少 ${rel}。现有安装未被改动。"
  fi
done
if [[ ! -x "$root/Wane.app/Contents/MacOS/wane" ]]; then
  fail "zip 结构异常：Wane.app/Contents/MacOS/wane 不可执行。现有安装未被改动。"
fi
if [[ ! -x "$root/quota.1m.sh" ]]; then
  fail "zip 结构异常：quota.1m.sh 不可执行。现有安装未被改动。"
fi
if ! plutil -lint "$root/Wane.app/Contents/Info.plist" >/dev/null 2>&1; then
  fail "zip 结构异常：Wane.app/Contents/Info.plist 不是有效的 plist。现有安装未被改动。"
fi

NEW="$WORK/new"
mv "$root" "$NEW" || fail "整理解压目录失败。现有安装未被改动。"

preserved=""
if [[ -d "$INSTALL_DIR" ]]; then
  if [[ -e "$INSTALL_DIR/config.json" ]]; then
    if [[ ! -f "$INSTALL_DIR/config.json" ]]; then
      fail "现有 config.json 不是普通文件，无法保留：$INSTALL_DIR/config.json"
    fi
    rm -f "$NEW/config.json"
    cp -p "$INSTALL_DIR/config.json" "$NEW/config.json" || fail "保留现有 config.json 失败（权限不足或磁盘已满）。现有安装未被改动。"
    preserved="config.json"
  fi
  if [[ -e "$INSTALL_DIR/cache" ]]; then
    if [[ ! -d "$INSTALL_DIR/cache" ]]; then
      fail "现有 cache 不是目录，无法保留：$INSTALL_DIR/cache"
    fi
    rm -rf "$NEW/cache"
    cp -Rp "$INSTALL_DIR/cache" "$NEW/cache" || fail "保留现有 cache/ 失败（权限不足或磁盘已满）。现有安装未被改动。"
    if [[ -n "$preserved" ]]; then
      preserved="${preserved}、cache/"
    else
      preserved="cache/"
    fi
  fi
fi

if [[ -d "$INSTALL_DIR" ]]; then
  mv "$INSTALL_DIR" "$WORK/old" || fail "无法移走旧安装目录：${INSTALL_DIR}（可能正被占用或权限不足）。现有安装未被改动。"
  if ! mv "$NEW" "$INSTALL_DIR"; then
    if ! mv "$WORK/old" "$INSTALL_DIR" >/dev/null 2>&1; then
      KEEP_WORK=1
      echo "安装失败：替换安装目录失败，且旧安装恢复失败。旧安装备份保留在：$WORK/old" >&2
      exit 1
    fi
    fail "替换安装目录失败，已恢复旧安装：$INSTALL_DIR"
  fi
else
  mv "$NEW" "$INSTALL_DIR" || fail "写入安装目录失败：$INSTALL_DIR"
fi

xattr -dr com.apple.quarantine "$INSTALL_DIR" >/dev/null 2>&1 || true

echo "==> 安装完成：Wane $VERSION"
echo "    安装目录：$INSTALL_DIR"
if [[ -n "$preserved" ]]; then
  echo "    已保留：$preserved"
fi
if [[ "$NO_OPEN" == "0" ]]; then
  if ! open "$INSTALL_DIR/Wane.app"; then
    echo "警告：Wane.app 已安装，但自动打开失败。请手动运行：open \"$INSTALL_DIR/Wane.app\"" >&2
  fi
else
  echo "    已跳过自动打开（--no-open）。手动打开：open \"$INSTALL_DIR/Wane.app\""
fi
