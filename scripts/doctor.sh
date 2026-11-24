#!/usr/bin/env bash
# doctor.sh — 环境体检：Node/npm、python3、rsync、配置、两轨可用性与登录态
# 不执行任何安装或登录动作（不触发下载）。
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
CONFIG="$SKILL_ROOT/assets/config.yaml"
PY="${PYTHON:-python3}"
RC=0

ok()   { echo "✓ $*"; }
warn() { echo "⚠ $*"; }
bad()  { echo "✗ $*"; RC=1; }
sec()  { echo; echo "==> $*"; }

sec "Node.js / npm"
if command -v node >/dev/null 2>&1; then
  VER="$(node -v | tr -d 'v')"
  MAJOR="${VER%%.*}"
  if [ "$MAJOR" -ge 18 ]; then
    ok "node $(node -v)"
  else
    bad "Node 版本过低: $(node -v)（需 >= 18）"
  fi
else
  bad "未找到 node（https://nodejs.org）"
fi
if command -v npm >/dev/null 2>&1; then
  ok "npm $(npm -v)"
else
  bad "未找到 npm"
fi

sec "Python"
if command -v "$PY" >/dev/null 2>&1; then
  ok "$($PY --version 2>&1)（配置加载器零依赖，无需 PyYAML）"
else
  bad "未找到 python3"
fi

sec "配置"
if [ -f "$CONFIG" ]; then
  ok "配置文件: $CONFIG"
  if "$PY" "$SCRIPT_DIR/lib/config.py" validate --config "$CONFIG"; then
    :
  else
    bad "配置校验未通过"
  fi
  BACKEND="$("$PY" "$SCRIPT_DIR/lib/config.py" get export.backend --config "$CONFIG" cli)"
  ok "默认后端: $BACKEND"
else
  bad "缺少配置文件: $CONFIG"
  BACKEND="cli"
fi

sec "rsync（轨 B 导出前快照依赖）"
if command -v rsync >/dev/null 2>&1; then
  ok "$(rsync --version | head -1)"
else
  warn "未找到 rsync —— 轨 B 的快照保护将不可用（建议安装）"
fi

sec "轨 A: mi-note-cli"
if command -v mi-note-cli >/dev/null 2>&1; then
  ok "已全局安装: $(mi-note-cli -v 2>/dev/null || echo 未知版本)"
else
  warn "未全局安装 —— 将经 npx 锁定版本调用（仅拉取 CLI 包，不下载浏览器）"
  echo "   可选全局安装: npm install -g mi-note-cli@~0.4.0"
fi

sec "登录状态鉴权"
if command -v node >/dev/null 2>&1 && [ -f "$SCRIPT_DIR/login.js" ]; then
  STATUS_OUT="$(node "$SCRIPT_DIR/login.js" --status 2>&1)"
  STATUS_RC=$?
  if [ "$STATUS_RC" -eq 0 ]; then
    ok "$(echo "$STATUS_OUT" | grep '登录态有效' | sed 's/^✓ *//' || echo '登录态有效')"
  else
    warn "未登录或凭据失效 —— 执行: node scripts/login.js"
  fi
else
  warn "无法鉴权（缺少 node 或 login.js）"
fi

sec "登录用浏览器（系统 Chrome / Edge，不下载任何浏览器）"
if command -v node >/dev/null 2>&1 && [ -f "$SCRIPT_DIR/login.js" ]; then
  if ! node "$SCRIPT_DIR/login.js" --check; then
    warn "未检测到 Chrome 或 Edge —— 登录需要一个 Chromium 系浏览器（安装任一个即可）"
  fi
else
  warn "无法检测浏览器（缺少 node 或 login.js）"
fi

sec "Playwright 模块（登录 / E2EE 浏览器路径依赖）"
PW_DIR="$(ls -d "$HOME"/.npm/_npx/*/node_modules/playwright 2>/dev/null | head -1)"
if [ -n "$PW_DIR" ]; then
  ok "已就绪: $PW_DIR"
else
  echo "ℹ 未找到 playwright 模块。首次使用前执行一次（仅拉取 npm 包，不下载浏览器）："
  echo "   npx -y mi-note-cli@0.4.0 --help"
fi

sec "E2EE 常驻会话（浏览器导出路径）"
CDP_PORT="$("$PY" "$SCRIPT_DIR/lib/config.py" get export.browser.cdp_port --config "$CONFIG" 9222 2>/dev/null || echo 9222)"
if curl -s --max-time 3 "http://127.0.0.1:${CDP_PORT:-9222}/json/version" >/dev/null 2>&1; then
  ok "调试端口 ${CDP_PORT} 在线 —— 后续导出复用该会话，无需重新验证"
else
  echo "ℹ 调试端口未就绪：首次浏览器导出会打开窗口，需用户完成一次设备验证"
  echo "   之后脚本保持浏览器常驻，再次导出不会再要验证码"
fi

sec "轨 B: mi-note-export（仅 fallback，已停止维护）"
if command -v mi-note >/dev/null 2>&1; then
  ok "已全局安装: $(mi-note -v 2>/dev/null || echo 未知版本)"
else
  warn "未全局安装 —— 将经 npx --package=mi-note-export@0.1.10 mi-note 调用"
  echo "   注意: 轨 B 首次运行或 Cookie 过期会弹浏览器登录（需图形界面）"
fi

sec "总结"
if [ "$RC" -eq 0 ]; then
  echo "✓ 环境可用。执行导出: bash $SCRIPT_DIR/export.sh"
else
  echo "✗ 存在未满足项，请先按上面提示处理。"
fi
exit "$RC"
