---
name: xiaomi-notes-export
version: 0.2.0
description: 小米便签（小米笔记）导出、整理、校验与分发 Skill。双轨导出（mi-note-cli / mi-note-export）→ 整理（路径推导元数据、去重隔离）→ 完整性校验 → 可选分发到 WorkBuddy 资料库。将云笔记安全迁移为本地 Markdown。
license: MIT
type: tool
triggers:
  - "导出小米笔记"
  - "同步小米便签"
  - "备份小米笔记"
  - "小米笔记导出"
  - "mi-note-export"
  - "mi-note-cli"
  - "小米便签整理"
requires:
  bins:
    - node
    - npm
    - python3
  packages:
    - "mi-note-cli (npm, 经 npx 锁定 ~0.4.0 调用，默认轨)"
    - "mi-note-export (npm, 经 npx --package 调用，仅 fallback)"
---

# 小米便签导出整理 Skill（xiaomi-notes-export）

> 让 Agent 自动完成小米笔记「导出 → 整理 → 校验 → 分发」全流程。
> 双轨导出：轨 A `ceynri/mi-note-cli@0.4.0`（默认，维护中、非破坏性 export、`--json`）；
> 轨 B `ceynri/mi-note-export@0.1.10`（已停维护，仅 fallback，导出前自动快照防护）。
> 整理 / 校验 / 分发层为本 Skill 自研。详细规格见 `references/upstream-spec.md`。

## 一、能力边界

| 能力 | 支持 | 说明 |
|------|------|------|
| 增量导出全部笔记 → Markdown | ✅ | 双轨均支持；轨 A 增量缓存在全局缓存目录 |
| **E2EE 账号（端到端加密）导出** | ✅ | API 只返回密文；自动改走浏览器读取解密后的 `.ProseMirror` 正文，详见 `references/e2ee-browser-export.md` |
| 保留格式（标题/列表/复选框/引用/分割线） | ✅ | 由上游 converter 保证 |
| 下载附件（图片/音频/视频） | ✅ | 存于 `raw/assets/`，平铺 |
| 按文件夹分目录存放 | ✅ | 单层（云端嵌套文件夹被上游扁平化） |
| 整理：分类 / 去重隔离 / 索引 | ✅ | 自研（`organize.py`） |
| 完整性校验：云端数 vs 本地数差异 | ✅ | 自研（`report.py`），差异 > 0 标记数据缺失 |
| 分发到 WorkBuddy 资料库 | ⚠️ 默认关闭 | `dispatch.py`，需显式开启 + 授权；文件夹镜像留待 v0.2 |
| 私密笔记 / 待办 / 思维导图 | ❌ | 上游不支持；报告中定性提示（数量不可得） |

## 二、端到端流程

```
1. 体检    → scripts/doctor.sh           （Node/npm/python3/两轨可用性/登录态）
2. 导出    → scripts/export.sh           （双轨调度，主轨失败自动切备轨；产出 raw/）
3. 整理    → scripts/organize.py         （路径推导元数据、去重隔离、INDEX.md；产出 organized/）
4. 校验    → scripts/report.py           （跨层完整性、元数据可信度；覆写 organized/report.json）
5. 分发    → scripts/dispatch.py         （默认关闭；启用后推送到资料库，幂等）
```

### 2.1 首次使用前置（用户一次性操作，须在本机图形界面完成）

- 手机端：确保小米笔记已开启云同步。
- PC 端：`node scripts/login.js` —— 会**用系统已装的浏览器**（优先 Chrome，无则用 Edge）打开登录页，扫码一次即可，凭据缓存在 `~/Library/Caches/mi-note-cli/`（权限 600）。
- ⚠️ **浏览器策略：只用系统已安装的 Chrome / Edge，不下载 Playwright Chromium。** 上游 `mi-note-cli login` 只认 Chrome、缺失时要求下载 ~150MB Chromium；本 Skill 用 `scripts/login.js` 绕开该限制，向用户环境零安装。
- ⚠️ 登录必须在有图形界面的本机会话完成；远程 / 无 TTY 会话无法完成登录。

## 三、使用方式

### 3.0 先判定账号类型（决定走哪条导出路径）

```
导出后用一行判断：内容是否以 ARES 开头（URL-safe base64 编码的密文）
  ├─ 否 → 普通账号：正文为明文，走 3.1（CLI 路径，全自动）
  └─ 是 → E2EE 账号：正文端到端加密，走 3.2（浏览器路径，需用户验证一次）
```

判据与完整技术细节见 `references/e2ee-browser-export.md` §1。
**重要**：E2EE 与「是否完成二次验证」无关；完成验证也不会变明文，不要据此误导用户。

### 3.1 普通账号（CLI 路径）

```bash
# 0) 首次登录（用系统 Chrome / Edge，不下载任何浏览器；仅一次）
node scripts/login.js
node scripts/login.js --status       # 登录状态鉴权：读缓存凭据并校验，不开浏览器
node scripts/login.js --check        # 只检测可用浏览器，不开窗口

# 0.1) 体检
bash scripts/doctor.sh

# 1) 导出（默认轨 A 增量；主轨失败自动切轨 B）
bash scripts/export.sh                      # 或 python3 scripts/export.py
bash scripts/export.sh --backend export      # 强制轨 B
bash scripts/export.sh --force               # 全量重下
bash scripts/export.sh --dry-run             # 只看计划，不导出

# 2) 整理（读 raw/，写 organized/）
python3 scripts/organize.py

# 3) 校验（消费 organized/report.json + .state/export-result.json）
python3 scripts/report.py

# 4) 分发（默认全局关闭；预演计划）
python3 scripts/dispatch.py                  # 提示如何开启
```

> **登录窗口不会自动关闭**：程序绝不主动关闭浏览器，以免打断二步验证。
> 登录（含短信验证码）完成后自行关窗；凭据会自动跟踪更新并落盘。

### 3.2 E2EE 账号（浏览器路径）

```bash
# 1) 启动常驻会话并抓取（首次会打开浏览器，用户完成一次设备验证即可）
node scripts/browser-export.js --out raw

#    抓完浏览器保持常驻；进程挂起不退出。之后再次导出直接复用同一会话：
node scripts/browser-export.js --out raw     # 应输出「🔗 已连接常驻浏览器会话（无需重新验证）」

# 2) 只诊断、不写文件（抓前 4 条并打印页面结构）
node scripts/browser-export.js --out raw --probe
```

导出后继续走整理与校验（与 3.1 的第 2、3 步相同）：

```bash
python3 scripts/organize.py
python3 scripts/report.py
```

**五条硬约束**（违反任一都会失败或丢数据，详见 `references/e2ee-browser-export.md` §4）：

1. 必须 `headless:false` —— 无头必被判定为新设备，拦在设备验证码页。
2. **绝不让程序关闭浏览器** —— 复用会话时只退出进程，禁止 `browser.close()`。
3. **绝不点击「私密笔记」** —— 会触发 `onetime_forceLogin` 把会话踢回登录页。
4. 正文只取 `.ProseMirror`；列表是虚拟滚动，导出前须把 `scrollTop` 归零。
5. **无标题笔记的正文就是那一句话**，不得伪造 `# 标题` 把正文变成标题。

## 四、关键设计决策

1. **双轨**：轨 A 非破坏性、有 `--json`、Cookie 自动续期、维护中 → 默认；轨 B 已停维护且会自动删除云端已删笔记的本地文件 → 仅 fallback，且导出前对 `raw/*.md` 打 rsync 快照防护。
2. **输出默认仅本地**：分发层默认 `enabled=false` + `dry_run=true` 双保险，需用户显式开启并配置 `space_id`/`parent_node_id` 后才真正推送。
3. **元数据从文件系统推导**：上游不写 front-matter（源码坐实），故 folder←父目录、title←文件名、created←文件名时间戳 > 轨 B 状态文件 modifyDate > mtime，每条标注 `created_source` 溯源。
4. **去重默认隔离**：重复项以符号链接隔离到 `organized/duplicates/`，**不删原文件、不复制数据**。
5. **私密笔记**：导出层无法覆盖，报告末尾定性提示（不尝试获取内容，不谎报数量）。

## 五、安全约束

- **删除操作禁止**：本 Skill 不调用上游的删除/回收站功能（轨 A `delete`、轨 B `--delete-id` 均不封装）。
- **Cookie 安全**：由上游管理于本机缓存目录；不读取、不转发、不写入日志。
- **轨 B 破坏性清理防护**：`cleanDeletedNotes` 会删本地文件，本 Skill 在轨 B 导出前自动快照（`export.pre_snapshot`）。
- **`raw/` 只读**：整理 / 校验 / 分发层绝不向 `raw/` 写入任何文件；所有产物落 `organized/` 与 `.state/`。
- **分发云端写入**：属外部动作，默认关闭；真实推送前建议先 `--dry-run` 预览。

## 六、依赖与下游

```
xiaomi-notes-export (本 Skill)
  ├── ceynri/mi-note-cli   (轨 A，默认，~0.4.0)
  ├── ceynri/mi-note-export (轨 B，fallback，0.1.10)
  ├── Node.js / npm         (>= 18)
  ├── python3              (>= 3.9，零外部 Python 依赖)
  ├── rsync                 (轨 B 快照防护)
  └── 下游（可选，默认关闭）
        └── WorkBuddy 资料库  (内置，零第三方授权；调 create_doc.py)
```

## 七、目录布局

```
<工作区>/
├── raw/                 上游导出原样输出（只读）
├── organized/           整理产物：INDEX.md、report.json、duplicates/
├── .state/              机器状态：export-result.json、dispatch-*.json、轨 A 运行配置、轨 B 快照
└── config.yaml          单一配置来源（或用 skill 自带 assets/config.yaml）
```

## 八、参考文档

- `references/upstream-spec.md` — 两轨上游真实输出规格（M0 源码审计，每条标注出处）
- `references/export-layer.md` — 导出层双轨命令手册
- `references/e2ee-browser-export.md` — **E2EE 账号的浏览器抓取**：判定方法、会话复用、页面元素契约、六条硬约束
- `references/organize-layer.md` — 整理层算法与元数据契约
- `references/output-adapters.md` — 分发层适配器
- `references/faq.md` — 常见问题

## 九、安装

将本目录（含 `SKILL.md`）放入用户级 Skill 目录即可被识别：

```bash
cp -r xiaomi-notes-export ~/.workbuddy/skills/
```

或作为项目级 Skill 放入 `<workspace>/.workbuddy/skills/`。
