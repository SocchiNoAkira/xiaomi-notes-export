# 导出层（export-layer）

双轨导出，由 `scripts/export.py` 调度，`scripts/export.sh` 为 bash 入口。规格依据 `references/upstream-spec.md`（源码审计）。

## 轨 A：mi-note-cli（默认）

```bash
mi-note-cli --json export -o <dir> [-f]     # 全局 --json 置于子命令前
```
- 全局安装：`npm install -g mi-note-cli@~0.4.0`；未安装时适配器自动 `npx -y mi-note-cli@0.4.0`（已实测可用）
- stdout 纯 JSON：`{"ok":true,"data":{...}}` / `{"ok":false,"error":"..."}`
- 退出码：0 全部成功 / 2 部分失败（`data.errors` 非空）/ 1 整体失败
- `export` 永不修改云端、不删本地文件、导出目录内不写状态文件
- 增量缓存：`~/Library/Caches/mi-note-cli/export/<sha1(outputDir)[:16]>.json`，工具版本或模板变化即作废
- 文件名模板：适配器经 `MI_NOTE_CLI_CONFIG_DIR` 注入 `${YYYY}-${MM}-${DD}_${HH}-${mm}-${ss}[_${title}]`
- 认证：**用 `node scripts/login.js` 登录**（复用系统 Chrome / Edge，不下载 Chromium）；serviceToken 过期由长效登录态静默续期

## 轨 B：mi-note-export（fallback，已停维护）

```bash
mi-note -o <dir> [--force]                 # bin 名 mi-note（≠ 包名）
```
- 未全局安装时：`npx -y --package=mi-note-export@0.1.10 mi-note ...`
- 无 `--json`；结果解析 stdout「同步完成报告」文本块 + stderr 逐条错误
- 退出码：0 正常（**单条失败仍为 0**）/ 1 整体失败 → 完整性校验不可依赖退出码
- **破坏性**：每次同步删除「云端已不存在」的本地 .md 文件 → 适配器导出前自动 rsync 快照（`.state/snapshots/<ts>/`，保留 5 份）
- 本地文件被误删后**不会**补导（除非 `--force`）
- 状态文件 `<output>/.sync-state.json`（整理层遍历时排除）

## 统一结果契约

两轨经适配器归一为同构 dict，落盘 `.state/export-result.json`：

```jsonc
{ "backend":"cli", "status":"success|partial|failed",
  "total":N, "written":N, "skipped":N, "empty":N, "failed_count":N,
  "errors":[{"id","error"}], "output_dir":"...", "exit_code":0,
  "fallback_used":false, ... }
```

主轨整体失败且 `export.fallback_enabled=true` 时自动切备轨重试一次。
