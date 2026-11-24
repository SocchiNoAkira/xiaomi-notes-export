# 常见问题（FAQ）

## 登录 / Cookie

- **首次登录**：`node scripts/login.js`，须在本机图形界面完成扫码/密码登录。
- **需要二步验证 / 短信验证码**：正常流程就是如此。登录窗口**不会被程序自动关闭**，请照常输入验证码；凭据会在验证完成后自动跟踪更新并保存，写完自己关窗即可。
- **怎么确认登录成功**：`node scripts/login.js --status`（读缓存凭据校验，打印账号），不打开浏览器。
- **只装了 Edge、没有 Chrome？** 直接用 `node scripts/login.js`——它按 Chrome → Edge 顺序复用**系统已装的浏览器**，不会要求你装 Chrome，也不会下载 Chromium。
  上游原生的 `mi-note-cli login` 只认 Chrome，缺失时会回退到 Playwright 自带 Chromium（~150MB），所以**不要用它登录**。
- **报错"未检测到系统 Chrome / Executable doesn't exist ... chromium-1248"**：这是用了上游原生 `login` 的典型症状。改用 `node scripts/login.js` 即可，无需下载任何东西。
- **远程会话无法登录**：登录必须有图形界面；无 TTY 的会话做不了。
- **Cookie 过期**：轨 A 由长效登录态静默续期，通常无需重登；轨 B 数天过期，重跑即可。
- **清除登录态**：轨 A `mi-note-cli logout`；轨 B `--clear-cache`。

## 导出失败 / 为空

- **导出为空**：确认手机端已开启云同步；空笔记（无标题无内容）会被上游自动跳过，属正常。
- **轨 B 部分失败但退出码为 0**：上游固有行为，本 Skill 的 `report.py` 通过磁盘差异校验捕获（`disk_discrepancy > 0`）。
- **网络中断**：轨 A 增量缓存可断点续传，重跑即可；轨 B 需 `--force` 才补回本地缺失文件。

## 轨 B 的破坏性清理

- 轨 B 每次同步会把「云端已删除」的本地 .md 文件**删除**。
- 本 Skill 在轨 B 导出前自动 rsync 快照到 `.state/snapshots/`（保留 5 份），作为恢复来源。
- 仍建议优先用轨 A（默认）：`export` 不删本地文件。

## 同名笔记

- 轨 A：同名冲突确定性去重，创建最早保留原名，其余加 `_<笔记id>.md` 后缀（不覆盖）。
- 轨 B：**直接覆盖**（数据丢失风险）——又一原因优先用轨 A。

## 整理层

- **索引里出现 `无标题 · 日期`**：无标题笔记（文件名为创建时间戳）的正常显示。
- **附件链接断开**：轨 B 子目录笔记的附件链接固定 `assets/` 会断链（上游缺陷），轨 A 已修正为 `../assets/`。整理层如实记录 `missing_attachments`。
- **重复项在哪**：`organized/duplicates/`（符号链接指向 raw/ 原文件，不复制数据）。

## 分发

- **默认不推送**：`dispatch.enabled=false`。预演：设 `enabled=true` + `dry_run=true`。
- **真推前**：先 `--dry-run` 预览，配置 `space_id`/`parent_node_id`，确认后设 `dry_run=false`。
- **重复运行会重复推送吗**：不会。状态文件记录已推 nodeId，未变内容直接 skip。

## 删除云端笔记

- **本 Skill 禁止删除操作**。如确需删除，须先完整展示笔记内容并获得用户确认，由用户手动执行。
