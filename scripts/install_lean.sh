#!/usr/bin/env bash
#
# install_lean.sh — 幂等安装并验证 Lean 4 工具链（elan + leanprover/lean4:stable）
#
# 用法:
#   ./scripts/install_lean.sh                     # 幂等安装 + 验证（已装则跳过下载）
#   ./scripts/install_lean.sh --verify-only       # 只验证，不联网、不安装
#   ./scripts/install_lean.sh --toolchain leanprover/lean4:v4.35.0
#   ./scripts/install_lean.sh --expect-version 4.35.0
#   ./scripts/install_lean.sh --update-profile    # 把 elan 环境写入当前 shell 配置文件
#   ./scripts/install_lean.sh -h
#
# 环境变量:
#   ELAN_HOME             elan 根目录（默认 $HOME/.elan）
#   LEAN_TOOLCHAIN        工具链（默认 leanprover/lean4:stable）
#   LEAN_EXPECT_VERSION   期望的 Lean 版本（默认只校验 4.x；例: 4.35.0）
#   ELAN_INIT_URL         安装器 URL（默认官方地址，可替换为镜像）
#   HTTPS_PROXY 等        标准代理变量会透传给 curl
#
# 退出码:
#   0  工具链就绪且验证通过
#   1  用法错误或缺少基础命令（curl/sh）
#   2  安装失败（下载/网络/安装器/工具链安装失败）
#   3  安装完成但验证失败（lean/lake 不可用或版本不符）
#
# 说明:
#   * 无交互、可重复执行；已装 elan 时不会重新下载。
#   * 首次安装使用 elan 官方安装器 -y 模式（默认会向 shell 配置文件追加 PATH）。
#   * 自定义 ELAN_HOME 时请加 --update-profile，或手动 source "$ELAN_HOME/env"。
set -uo pipefail

ELAN_HOME="${ELAN_HOME:-$HOME/.elan}"
TOOLCHAIN="${LEAN_TOOLCHAIN:-leanprover/lean4:stable}"
EXPECT_VERSION="${LEAN_EXPECT_VERSION:-}"
ELAN_INIT_URL="${ELAN_INIT_URL:-https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh}"
TOOLCHAIN_EXPLICIT=0
[ -n "${LEAN_TOOLCHAIN:-}" ] && TOOLCHAIN_EXPLICIT=1
VERIFY_ONLY=0
UPDATE_PROFILE=0
TMP_FILE=""
LEAN_VERSION_OUT=""
LAKE_VERSION_OUT=""
GITHASH_OUT=""

info() { printf '[install_lean] %s\n' "$*"; }
ok()   { printf '  [ OK ] %s\n' "$*"; }
warn() { printf '  [WARN] %s\n' "$*" >&2; }
die()  { local code="$1"; shift; printf '  [FAIL] %s\n' "$*" >&2; exit "$code"; }
have() { command -v "$1" >/dev/null 2>&1; }

usage() {
  cat <<'EOF'
install_lean.sh — 幂等安装并验证 Lean 4 工具链（elan + leanprover/lean4:stable）

用法:
  ./scripts/install_lean.sh                     # 幂等安装 + 验证（已装则跳过下载）
  ./scripts/install_lean.sh --verify-only       # 只验证，不联网、不安装
  ./scripts/install_lean.sh --toolchain <name>  # 指定工具链（默认 leanprover/lean4:stable）
  ./scripts/install_lean.sh --expect-version <x.y.z>   # 校验精确版本（如 4.35.0）
  ./scripts/install_lean.sh --update-profile    # 把 elan 环境写入 shell 配置文件（幂等）
  ./scripts/install_lean.sh -h                  # 本帮助

环境变量:
  ELAN_HOME             elan 根目录（默认 ~/.elan）
  LEAN_TOOLCHAIN        工具链（默认 leanprover/lean4:stable）
  LEAN_EXPECT_VERSION   期望的 Lean 版本（默认只校验 4.x）
  ELAN_INIT_URL         安装器 URL（默认官方 raw.githubusercontent.com 地址）
  HTTPS_PROXY/HTTP_PROXY/ALL_PROXY  标准代理变量透传给 curl

退出码:
  0  工具链就绪且验证通过
  1  用法错误或缺少基础命令（curl/sh）
  2  安装失败（下载/网络/安装器/工具链安装失败）
  3  安装完成但验证失败（lean/lake 不可用或版本不符）

安装位置:
  elan/lean/lake 可执行文件: ~/.elan/bin
  工具链:                    ~/.elan/toolchains/leanprover--lean4---v<版本>
  环境脚本:                  ~/.elan/env

注意:
  * 脚本自身会临时把 ~/.elan/bin 加入 PATH；要让「新开的终端」也能直接
    使用 lean/lake，需要 PATH 持久化（--update-profile 或手动 source）。
  * 非交互 shell（CI、bash -c、本仓库其他脚本）不会读取 .zprofile/.zshrc，
    因此本仓库脚本都会显式 export PATH。详见 docs/06-lean-toolchain.md。
EOF
}

cleanup() { [ -n "${TMP_FILE:-}" ] && rm -f "$TMP_FILE"; return 0; }
trap cleanup EXIT HUP INT TERM

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --verify-only) VERIFY_ONLY=1 ;;
    --update-profile) UPDATE_PROFILE=1 ;;
    --toolchain)
      [ $# -ge 2 ] || die 1 "--toolchain 需要一个参数"
      TOOLCHAIN="$2"; TOOLCHAIN_EXPLICIT=1; shift ;;
    --toolchain=*) TOOLCHAIN="${1#*=}"; TOOLCHAIN_EXPLICIT=1 ;;
    --expect-version)
      [ $# -ge 2 ] || die 1 "--expect-version 需要一个参数"
      EXPECT_VERSION="$2"; shift ;;
    --expect-version=*) EXPECT_VERSION="${1#*=}" ;;
    *) die 1 "未知参数: $1（用 --help 查看用法）" ;;
  esac
  shift
done

ELAN_HOME="${ELAN_HOME%/}"
BIN_DIR="$ELAN_HOME/bin"
export ELAN_HOME
export PATH="$BIN_DIR:$PATH"

# ---------------------------------------------------------------------------
# 1) elan 本体
# ---------------------------------------------------------------------------
install_elan() {
  if [ -x "$BIN_DIR/elan" ]; then
    ok "elan 已安装: $BIN_DIR/elan"
    return 0
  fi
  if [ "$VERIFY_ONLY" -eq 1 ]; then
    die 3 "未找到 $BIN_DIR/elan（--verify-only 模式不安装）"
  fi
  have curl || die 1 "缺少 curl：无法下载 elan 安装器"
  have sh || die 1 "缺少 sh：无法执行 elan 安装器"
  info "下载 elan 安装器: $ELAN_INIT_URL"
  TMP_FILE="$(mktemp "${TMPDIR:-/tmp}/elan-init.XXXXXX")" || die 2 "无法创建临时文件"
  if ! curl -fsSL --connect-timeout 20 --max-time 180 "$ELAN_INIT_URL" -o "$TMP_FILE"; then
    warn "下载 elan 安装器失败（检查网络/代理；离线环境请手动安装 elan 后重跑 --verify-only）"
    exit 2
  fi
  [ -s "$TMP_FILE" ] || die 2 "下载的安装器为空: $ELAN_INIT_URL"
  info "执行 elan 安装器: -y --default-toolchain $TOOLCHAIN"
  if ! sh "$TMP_FILE" -y --default-toolchain "$TOOLCHAIN"; then
    warn "elan 安装器执行失败"
    exit 2
  fi
  [ -x "$BIN_DIR/elan" ] || die 2 "安装器已结束，但仍未找到 $BIN_DIR/elan"
  ok "elan 安装完成: $BIN_DIR/elan"
}

# ---------------------------------------------------------------------------
# 2) 工具链
# ---------------------------------------------------------------------------
ensure_toolchain() {
  if "$BIN_DIR/lean" --version >/dev/null 2>&1; then
    ok "Lean 工具链已可用，跳过下载"
    if [ "$TOOLCHAIN_EXPLICIT" -eq 1 ]; then
      info "确保指定工具链已安装并设为默认: $TOOLCHAIN"
      if ! "$BIN_DIR/elan" toolchain install "$TOOLCHAIN"; then
        warn "elan toolchain install $TOOLCHAIN 失败"
        exit 2
      fi
      if ! "$BIN_DIR/elan" default "$TOOLCHAIN" >/dev/null; then
        warn "elan default $TOOLCHAIN 失败"
        exit 2
      fi
    fi
    return 0
  fi
  if [ "$VERIFY_ONLY" -eq 1 ]; then
    die 3 "lean --version 执行失败（--verify-only 模式不下载工具链）"
  fi
  info "安装工具链: $TOOLCHAIN（首次可能需要下载数百 MB）"
  if ! "$BIN_DIR/elan" toolchain install "$TOOLCHAIN"; then
    warn "elan toolchain install $TOOLCHAIN 失败"
    exit 2
  fi
  if ! "$BIN_DIR/elan" default "$TOOLCHAIN" >/dev/null; then
    warn "elan default $TOOLCHAIN 失败"
    exit 2
  fi
  ok "工具链安装完成: $TOOLCHAIN"
}

# ---------------------------------------------------------------------------
# 3) 版本与可用性验证
# ---------------------------------------------------------------------------
verify() {
  local elan_version_out
  info "验证 lean / lake / elan"
  LEAN_VERSION_OUT="$("$BIN_DIR/lean" --version 2>&1)" || die 3 "lean --version 失败"
  LAKE_VERSION_OUT="$("$BIN_DIR/lake" --version 2>&1)" || die 3 "lake --version 失败"
  elan_version_out="$("$BIN_DIR/elan" --version 2>&1)" || die 3 "elan --version 失败"
  ok "lean: $LEAN_VERSION_OUT"
  ok "lake: $LAKE_VERSION_OUT"
  ok "elan: $elan_version_out"

  if [ -n "$EXPECT_VERSION" ]; then
    case "$LEAN_VERSION_OUT" in
      *"version $EXPECT_VERSION,"*) ok "Lean 版本符合预期: $EXPECT_VERSION" ;;
      *) die 3 "Lean 版本不符：期望 $EXPECT_VERSION，实际: $LEAN_VERSION_OUT" ;;
    esac
    case "$LAKE_VERSION_OUT" in
      *"Lean version $EXPECT_VERSION)"*) ok "Lake 对应的 Lean 版本符合预期: $EXPECT_VERSION" ;;
      *) warn "Lake 版本串未包含 'Lean version $EXPECT_VERSION)': $LAKE_VERSION_OUT" ;;
    esac
  else
    case "$LEAN_VERSION_OUT" in
      *"version 4."*) ok "Lean 主版本 4.x" ;;
      *) die 3 "无法识别的 Lean 版本: $LEAN_VERSION_OUT" ;;
    esac
  fi

  GITHASH_OUT="$("$BIN_DIR/lean" --githash 2>&1)" || { warn "lean --githash 失败（不影响使用）"; GITHASH_OUT=""; }
  [ -n "$GITHASH_OUT" ] && ok "githash: $GITHASH_OUT"
}

# ---------------------------------------------------------------------------
# 4) PATH 持久化检查
# ---------------------------------------------------------------------------
find_profile_with_elan() {
  local f
  for f in "$HOME/.zshrc" "$HOME/.zprofile" "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile"; do
    if [ -f "$f" ] && grep -qsE '(\.elan/(env|bin))' "$f"; then
      printf '%s\n' "$f"; return 0
    fi
  done
  return 1
}

detect_rc() {
  case "$(basename "${SHELL:-/bin/sh}")" in
    zsh) printf '%s\n' "$HOME/.zshrc" ;;
    bash)
      if [ -f "$HOME/.bashrc" ]; then printf '%s\n' "$HOME/.bashrc"
      elif [ -f "$HOME/.bash_profile" ]; then printf '%s\n' "$HOME/.bash_profile"
      else printf '%s\n' "$HOME/.profile"; fi ;;
    *) printf '%s\n' "$HOME/.profile" ;;
  esac
}

write_profile() {
  local rc begin end
  rc="$(detect_rc)"
  begin="# >>> elan (lean4agent scripts/install_lean.sh) >>>"
  end="# <<< elan <<<"
  if grep -qF "$begin" "$rc" 2>/dev/null; then
    ok "shell 配置已包含 elan 片段: $rc"
    return 0
  fi
  if ! { printf '\n%s\n' "$begin"
         printf 'export ELAN_HOME="%s"\n' "$ELAN_HOME"
         printf 'export PATH="$ELAN_HOME/bin:$PATH"\n'
         printf '%s\n' "$end"; } >> "$rc"; then
    warn "无法写入 $rc"
    return 1
  fi
  ok "已把 elan 环境写入 $rc（新开终端生效）"
}

check_path_persistence() {
  local found rc
  if found="$(find_profile_with_elan)"; then
    ok "PATH 持久化: $found 已包含 elan 配置"
    return 0
  fi
  if [ "$UPDATE_PROFILE" -eq 1 ]; then
    write_profile || return 0
    if found="$(find_profile_with_elan)"; then
      ok "PATH 持久化: $found 已包含 elan 配置"
    fi
    return 0
  fi
  rc="$(detect_rc)"
  warn "$BIN_DIR 未出现在已知 shell 配置中：新开的终端可能找不到 lean/lake"
  printf '        修复方式一: 在 %s 末尾加入一行: source "%s/env"\n' "$rc" "$ELAN_HOME"
  printf '        修复方式二: 重跑本脚本并加 --update-profile\n'
}

summary() {
  printf '\n'
  printf '==== Lean 工具链就绪 ====\n'
  printf '  ELAN_HOME : %s\n' "$ELAN_HOME"
  printf '  BIN_DIR   : %s\n' "$BIN_DIR"
  printf '  lean      : %s\n' "$LEAN_VERSION_OUT"
  printf '  lake      : %s\n' "$LAKE_VERSION_OUT"
  printf '  githash   : %s\n' "${GITHASH_OUT:-(未采集)}"
  printf '\n  下一步: ./scripts/lean_smoke.sh      # 冒烟验证 leanenv 项目\n'
  printf '  手动验证: cd leanenv && lake env lean LeanEnv/Smoke.lean\n'
}

info "ELAN_HOME=$ELAN_HOME  TOOLCHAIN=$TOOLCHAIN  VERIFY_ONLY=$VERIFY_ONLY"
install_elan
ensure_toolchain
verify
check_path_persistence
summary
exit 0
