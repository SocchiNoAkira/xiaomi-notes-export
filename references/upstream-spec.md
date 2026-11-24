# 上游输出规格（upstream-spec）v0

> **产出阶段**：M0（静态规格推导）
> **产出日期**：2026-10-28
> **审计对象**：`ceynri/mi-note-cli@0.4.0`（轨 A）、`ceynri/mi-note-export@0.1.10`（轨 B），均为 main 分支
> **方法**：直接阅读上游源码（cli / sync / converter / utils / types / config / output / export）与 README，**未执行任何真实导出**
> **可信度约定**：每条规格标注证据来源 —— `[A:src/文件:行]`、`[B:src/文件:行]`、`[A/B:README]`、`[未实测]`（待 M5 门禁校准）

---

## 1. 共同规格（两轨一致）

### 1.1 目录结构

```
<output>/
├── assets/                        # 全部附件平铺（不按笔记分子目录）
│   └── img_2025-01-01_12-00-00_abcdefgh.jpg
├── <文件夹名>/                     # 云端文件夹 → 一级子目录（仅一层）
│   └── <笔记名>.md
├── <笔记名>.md                     # 无文件夹的笔记
└── .sync-state.json 或（无）        # 见 §3.3 / §2.5，两轨状态管理不同
```

- 文件夹仅一层：`getNoteFilePath` 只取云端 folderId 对应的 folder subject 作为一级目录，**不递归父级**。云端若存在嵌套文件夹，导出后将被扁平化 `[未实测-云端是否支持嵌套]`。`[A:src/converter.ts:761-775]` `[B:src/converter.ts:394-407]`

### 1.2 Markdown 内容格式（关键结论）

**两轨均不写 YAML front-matter，.md 文件只含正文。**

- 轨 B：`noteToMarkdown` 输出纯正文 `[B:src/converter.ts:135-168]`
- 轨 A：`xmlToMarkdown` 输出纯正文 `[A:src/converter.ts:165-214]`

→ **原 `organize.py` 从 front-matter 读 `title/folder/created` 的假设在源码级被坐实为错误（P0-2）。** 整理层元数据契约见 §5。

内容语义映射（两轨基本一致）：

| 小米 XML 元素 | Markdown 产出 |
|---|---|
| `<size>`/`<mid-size>`/`<h3-size>` 独占行 | `#` / `##` / `###` |
| 行内标题标签 | `**粗体**` |
| `<b>` `<i>` `<delete>` | `**b**` `*i*` `~~delete~~` |
| `<u>`（下划线） | 保留 HTML `<u>` |
| `<background color>` | 保留 HTML `<mark style="background:...">`（BGR→RGB 换算） |
| `<checkbox>`（含 indent 属性） | `- [x]` / `- [ ]` + 双空格缩进 |
| `<bullet>` / `<order>`（含 indent） | `-` / `1.` + 缩进；轨 A 额外维护有序列表真实序号（链断重置） |
| `<quote>` | `>` 引用（轨 A 支持多行 quote 合并） |
| `<hr/>` | `---` |
| `<align align="center">` | `<div align="center">`（保留 HTML） |
| `<new-format/>` 等格式标记 | 移除 |

- 轨 A 独有：未登记在 `setting.data` 的图片保留为 `![](minote://image/{fileId})` 引用，避免丢图 `[A:src/converter.ts:176-179]`

### 1.3 文件名 sanitize 规则（两轨一致）

`[A:src/utils.ts:10-19]` `[B:src/utils.ts:10-18]`

```
1. [<>:"/\\|?*\x00-\x1f] → "_"
2. 连续空白 → 单空格
3. 去掉开头的连续 "."
4. 去掉结尾的连续 "." 与空白
5. 截断至 200 字符
```

- 中文字符全部原样保留；`:` `?` `*` 被替换为 `_`（对 macOS 无影响，但意味着**标题中的冒号在文件名中不可恢复**）。

### 1.4 附件命名（两轨一致）

`[A:src/converter.ts:133-155]` `[B:src/converter.ts:100-130]`

```
{type}_{YYYY-MM-DD_HH-mm-ss}_{id末8位}.{suffix}
```

- `type`：由 MIME 大类推导 —— `image/*→img`、`audio/*→audio`、`video/*→video`、其他→`file`
- `suffix`：MIME subtype（`jpeg→jpg`），未知类别→`bin`
- 时间戳取**笔记 createDate**（非附件上传时间）；无 createDate 时回退 `Date.now()`（不可靠）
- 附件引用格式（正文内）：
  - 图片：`![{name}](assets/xxx)`
  - 音频：`[🔊 {name}](assets/xxx)`
  - 视频：`[🎬 {name}](assets/xxx)`

### 1.5 能力边界（两轨一致）

| 类型 | 处理 |
|---|---|
| 空笔记（无标题无正文） | 跳过、不落盘 `[A:src/sync.ts:292-295]` `[B:src/sync.ts:115-124]` |
| 思维导图 | `extraInfo.mind_content` 直接作为正文尽力转换 `[A/B:parseNoteEntry]` |
| 私密笔记 / 待办 | 不导出 `[A/B:README]` |
| 待办 | 不导出 |
| Node 要求 | `>=18.0.0` `[A/B:package.json engines]` |

---

## 2. 轨 A 规格：`mi-note-cli@0.4.0` export 命令

### 2.1 命令与退出码

```bash
mi-note-cli export [-o <dir>] [-f|--force]   # 全局可加 --json
```

| 退出码 | 含义 | 输出 |
|---|---|---|
| 0 | 全部成功 | stdout: `{"ok": true, "data": {ExportResult}}` |
| 2 | **部分条目失败**（整体仍算成功） | stdout: `{"ok": true, "data": {..., "errors": [...]}}` |
| 1 | 整体失败 | stdout: `{"ok": false, "error": "..."}` |

`[A:src/output.ts:29-59,86]` `[A:src/commands/export.ts:12-29]`

- JSON 走 **stdout**（pretty-print，2 空格缩进）；日志/进度走 **stderr**，互不污染 → 可靠解析 `[A:src/output.ts:1-46]`

### 2.2 ExportResult JSON Schema

```jsonc
{
  "total":   123,          // 云端笔记总数
  "written": 45,           // 本次写入/移动的条数
  "skipped": 70,           // 内容未变跳过的条数
  "empty":   3,            // 空笔记数
  "failed":  5,            // 失败条数
  "errors":  [ { "id": "...", "error": "..." } ],
  "outputDir": "/abs/path"
}
```

`[A:src/sync.ts:143-156,371-379]`

- 附件下载失败：**正文已写入**，但该条计 error、不进增量缓存，下次导出自动重试 `[A:src/sync.ts:344-347]`

### 2.3 文件名与模板

- 模板配置：`<cwd>/.mi-note-cli/config.json` → `fileNameTemplate`；**默认等价 `${subject}`** `[A:src/types.ts:249-268]`
- 占位符：`${YYYY} ${YY} ${MM} ${DD} ${HH} ${mm} ${ss}`（createDate 本地时区）、`${title}`（真标题，可空）、`${subject}`（永非空）、`${id}`
- 条件段 `[...]`：内部所有 `${var}` 非空才渲染，否则整块丢弃；`\[` `\]` 转义 `[A:src/converter.ts:801-851]`
- `subject` 回退链：`extraInfo.title > subject字段 > 内容首行 > datetime`；`rawTitle`（`${title}` 用）**不含**内容首行回退 `[A:src/converter.ts:72-103]`
- **本 Skill 统一模板（决策）**：`${YYYY}-${MM}-${DD}_${HH}-${mm}-${ss}[_${title}]` —— 每条笔记文件名都带创建时间，使整理层解析规则在两轨间统一

### 2.4 同名冲突处理（轨 A 独有，确定性）

`[A:src/sync.ts:70-137]`

- 期望路径相同（**大小写不敏感**比较，macOS/Windows 语义）的笔记分组
- 组内按 `createDate` 升序、id 字典序排序：**最早的保留原名，其余加 `_<笔记id>.md` 后缀**
- 结果确定性：与拉取顺序无关 → 幂等
- 副作用：冲突集合变化时，已缓存笔记可能被移动到新路径（旧文件删除，属工具自产文件的安全移动）`[A:src/sync.ts:308-328]`

### 2.5 增量缓存（不在导出目录内）

`[A:src/sync.ts:158-199]`

- 路径：`~/Library/Caches/mi-note-cli/export/<sha1(绝对outputDir)前16位>.json`
- 缓存内容：`{version: 工具版本, template: 文件名模板, notes: {id: {modifyDate, folderId, folderName, empty, createDate, desired, filePath, hash}}}`
- 命中条件（全部满足才跳过拉取）：云端 `modifyDate` 未变 **且** 文件夹 id/名称未变 **且** 本地文件仍存在 **且** 文件哈希与缓存一致
- 缓存作废条件：工具版本变化 或 模板变化；`--force` 全量重来
- **导出目录内不写任何状态文件**（与轨 B 的本质区别）
- **本地文件被删除 → 会重新导出**（与轨 B 相反）

### 2.6 快照语义（重要约束）

- **本地文件被用户手动修改 → 下次导出会被云端内容覆盖**（hash 不匹配触发重拉）`[A:src/sync.ts:333-342]`
- → `raw/` 必须视为只读；本 Skill 的任何改写只发生在 `organized/`
- 云端删除笔记 → 本地文件**保留**（export 无任何清理逻辑）`[A:src/sync.ts 全文无清理调用]`

### 2.7 认证与数据目录

| 项 | 值 | 出处 |
|---|---|---|
| 登录 | `mi-note-cli login`（浏览器交互） | `[A:README]` |
| 登录态查询 | `mi-note-cli whoami` | `[A:README]` |
| Cookie 续期 | 短效 serviceToken 过期后由长效登录态静默续期，通常无需重登 | `[A:README 未实测]` |
| 非交互环境 | 未登录直接报错（不弹浏览器） | `[A:README]` |
| 缓存目录 (macOS) | `~/Library/Caches/mi-note-cli/` | `[A:src/utils.ts:92-106]` |
| 用户配置 | `<cwd>/.mi-note-cli/config.json`（`syncMode`/`output`/`fileNameTemplate`） | `[A:src/config.ts:14-32]` |
| output 优先级 | `-o`（cwd 基准）> config.output（项目根基准）> `<root>/.mi-note-cli/output/` | `[A:src/config.ts:139-159]` |

---

## 3. 轨 B 规格：`mi-note-export@0.1.10`

### 3.1 命令与退出码（含已坐实缺陷）

```bash
mi-note [-o <dir>] [-f|--force] [--login] [-y] [--clear-cache] [--delete-id <id>] [-v]
```

| 退出码 | 含义 |
|---|---|
| 0 | 正常结束 —— **⚠️ 包括「部分笔记同步失败」的情况** |
| 1 | 未捕获异常（整体失败） |

`[B:src/cli.ts:35-52]` `[B:src/sync.ts:177-180]`（单条 catch 后仅计数继续）

- **缺陷 R3（源码坐实）**：单条失败只 `failed++` 并打印 stderr，不置退出码 → **上层无法用退出码判断完整性，必须解析 stdout 文本报告块**
- 结果信息为人类可读文本（`━━━ 同步完成报告 ━━━` 块，含 总数/本次同步/未修改/空笔记/失败/输出目录）`[B:src/sync.ts:189-198]`

### 3.2 文件名规则（无模板）

- `<subject>.md`，subject 回退链：`extraInfo.title > subject字段 > formatDateTime(createDate)` —— **无「内容首行」回退**，与轨 A 不同 `[B:src/converter.ts:62-66]`
- 无标题笔记文件名即 `YYYY-MM-DD_HH-mm-ss.md`（创建时间编码在文件名中）

### 3.3 状态文件 `.sync-state.json`（写在导出目录内）

`[B:src/types.ts:60-76]` `[B:src/utils.ts:96-98]`

```jsonc
{
  "notes": {
    "<笔记id>": {
      "id": "...",
      "subject": "已sanitize的标题",
      "modifyDate": 1712345678,     // ⚠️ 修改时间，不是创建时间
      "filePath": "/绝对路径/x.md",  // ⚠️ 绝对路径（轨A为相对路径）
      "empty": false,
      "contentHash": "sha256全文"
    }
  },
  "folders": { "<folderId>": { "id": ..., "subject": "文件夹名" } },
  "lastSync": 1719999999,
  "syncTag": "..."
}
```

- **关键限制：state 不存 createDate** → 整理层无法从轨 B 状态文件获得创建时间；只能用文件名（无标题笔记）或 mtime
- `folders` 映射可用于把 folderId → 文件夹名对上（但导出目录结构已体现文件夹，整理层直接用路径即可）

### 3.4 增量逻辑

`[B:src/sync.ts:57-94]`

- 依据：state 中的 `contentHash` + `modifyDate` 对比
- **缺陷 R4（源码坐实）**：「有 contentHash 则信任记录，跳过——**即使本地文件不存在也不重导**」`[B:src/sync.ts:68-78 注释]` → 用户误删本地文件后，普通重跑**不会**补回，必须 `--force`

### 3.5 破坏性行为（P0-5 源码坐实）

`[B:src/sync.ts:204-223 cleanDeletedNotes]`

- 每次同步时：state 中存在、但云端笔记列表中已消失的条目 → **本地 .md 文件被无条件 `rm`，state 记录删除**
- → 云端误删 = 本地备份同步消失。**轨 B 作为备份通道必须启用 `pre_snapshot`（导出前快照）**

### 3.6 缺陷清单（轨 B 源码级坐实）

| 编号 | 缺陷 | 出处 | 影响 |
|---|---|---|---|
| R1 | **同名笔记互相覆盖**：`writeFile` 前无冲突检查，同目录同标题后者覆盖前者 | `[B:src/sync.ts:141-151]` | 数据丢失（轨 A 有 `assignUniquePaths`，轨 B 无） |
| R2 | **子目录笔记的附件链接断链**：正文内附件路径固定为 `assets/`，而轨 A 按笔记深度用 `../assets/` 修正 | `[B:src/converter.ts:361-389]` vs `[A:src/sync.ts:82-85]` | 文件夹内笔记的图片在 Markdown 查看器中无法显示 |
| R3 | 单条失败退出码仍为 0 | `[B:src/cli.ts]` `[B:src/sync.ts:177-180]` | 完整性校验不可依赖退出码 |
| R4 | 本地文件缺失不补导 | `[B:src/sync.ts:68-78]` | 误删后静默缺数据 |
| R5 | 云端删除联动删除本地文件 | `[B:src/sync.ts:204-223]` | 备份可靠性被破坏 |

### 3.7 其他

| 项 | 值 | 出处 |
|---|---|---|
| bin 名 | `mi-note`（包名 mi-note-export，`npx mi-note-export` 依赖 npm exec 的单 bin 推断 `[风险-未实测]`） | `[B:package.json]` |
| 配置文件 | `<cwd>/.mi-note-export.json` → `{"output": "..."}` | `[B:src/utils.ts:100-119]` |
| output 优先级 | `-o` > config > `./output` | `[B:src/cli.ts:38]` |
| 缓存目录 (macOS) | `~/Library/Caches/mi-note-export/`（cookie + browser-data） | `[B:src/utils.ts:81-91]` |
| 请求节流 | 每条笔记 `randomDelay(400ms)`（±50% 抖动） | `[B:src/sync.ts:176]` |
| 维护状态 | **已停止维护**，README 明示 | `[B:README]` |

---

## 4. 两轨差异对照总表

| 维度 | 轨 A `mi-note-cli@0.4.0` | 轨 B `mi-note-export@0.1.10` |
|---|---|---|
| 维护状态 | 维护中（实验期，需锁版本 `~0.4.0`） | **已停维护** |
| bin 名 | `mi-note-cli`（与包名一致） | `mi-note`（与包名不一致） |
| 结果输出 | `--json` 结构化（stdout 纯 JSON） | 人类可读文本 |
| 部分失败退出码 | **2**（可感知） | **0**（不可感知） |
| 状态/缓存位置 | 全局缓存目录（导出目录干净） | `.sync-state.json` 写入导出目录 |
| 同名冲突 | 确定性去重 + `_<id>` 后缀 | **直接覆盖** |
| 子目录附件链接 | `../assets/`（正确） | `assets/`（**断链**） |
| 云端删除 → 本地 | 保留 | **删除** |
| 本地缺失 → 重导 | 会 | **不会** |
| 文件名模板 | 支持（本 Skill 配统一模板） | 不支持 |
| 无标题笔记命名 | 标题 > 内容首行 > datetime | 标题 > datetime |
| state 中 createDate | 缓存文件有（但不可依赖） | **无** |
| Cookie | 长效续期 | 数天过期 |

---

## 5. 整理层输入契约（M2 实现依据）

基于以上规格，整理层从 `raw/` 推导元数据的**确定性规则**：

| 字段 | 推导规则 | 可信度 |
|---|---|---|
| `folder` | 相对 `raw/` 的父目录名（仅一层）；根目录 = `""`（未分类） | 高（源码保证单层） |
| `title` | 文件名 stem，依次剥离：① `_<id>` 冲突后缀（可顺带恢复 noteId）② 统一模板的 `YYYY-MM-DD_HH-mm-ss` 前缀 ③ 剩余即标题；纯时间戳文件名 = 无标题 | 高 |
| `created` | 优先级：文件名时间戳（轨 A 配模板后**每条都有**；轨 B 仅无标题笔记有）> 轨 B `.sync-state.json`（⚠️ 只有 modifyDate，标注为修改时间）> 文件 mtime（标注低可信） | 分级标注 |
| `content_hash` | 正文 sha256 截断 16 位（沿用原设计） | 高 |
| `attachments` | 正文匹配 `!\[...\]\((\.\./)?assets/[^)]+\)` 与 `[🔊/🎬 ...]` 链接，逐条核对文件存在性 | 高（规则）／`[未实测]`（真实覆盖面） |
| `noteId` | 仅冲突后缀 `_<id>.md` 的笔记可恢复；其余不可得 | 中 |

**必须遵守的解析边界：**

1. **不得假设 front-matter 存在**（源码坐实不存在）
2. **不得假设嵌套文件夹**（两轨均单层）
3. **轨 B 的 `raw/` 内存在 `.sync-state.json`**，遍历时必须排除；INDEX.md/report.json 一律写入 `organized/`（P0-3）
4. 轨 A 配模板后文件名含 `:` 的标题已被 sanitize 为 `_`，**标题从文件名恢复是有损的**（冒号/问号等不可还原）→ 索引中的 title 供人读，不做回写云端的依据

---

## 6. 新增风险登记（并入设计文档 §8）

| 编号 | 风险 | 等级 | 缓解 |
|---|---|---|---|
| R6 | 轨 A 实验期版本漂移：README 的锁版建议 `~0.1.0` 已过期（当前 0.4.0），说明 minor 内确有破坏性变更 | 中 | 锁 `~0.4.0`；适配层隔离；升级前跑 fixture 回归 |
| R7 | 轨 B 五项源码级缺陷（R1–R5）使其作为备份通道不可靠 | 高 | 轨 B 仅作 fallback；启用 `pre_snapshot`；完整性校验解析 stdout 文本 |
| R8 | 标题 sanitize 有损（`:`→`_` 且截断 200 字符） | 低 | 整理层标注 title 来源为「文件名推导」 |
| R9 | 轨 A 本地改动被云端覆盖（快照语义） | 低 | 文档明示 `raw/` 只读；所有改写只进 `organized/` |

---

## 7. 未实测假设清单（M5 校准点）

以下结论来自静态推导，**必须**在 M5 实测门禁用真实数据验证：

| 编号 | 假设 | 校准方法 |
|---|---|---|
| U1 | 输出结构与文件名规则与源码推导一致 | 抽 20 条笔记人工比对 |
| U2 | 云端是否存在嵌套文件夹（两轨均扁平化） | 检查云端文件夹树 |
| U3 | `npx mi-note-export` 在 npm 当前版本下的 bin 解析行为 | 实际执行一次 |
| U4 | 轨 A Cookie 长效续期的实际有效期 | 观察多次导出是否要求重登 |
| U5 | 附件 MIME 缺失时 `file.bin` 的出现比例 | 检查 assets/ 后缀分布 |
| U6 | `mind_content`（思维导图）转换质量 | 抽样人工检查 |
| U7 | 真实笔记量下的耗时（轨 A 每条 ~300ms 抖动 + 详情拉取） | 首次全量导出计时 |
| U8 | 同名笔记在真实数据中的出现频率 | 统计 `_<id>` 后缀文件数 |

---

## 8. 对设计文档的修订意见（待并入）

1. **§2.1 核对总表**：补「轨 A 0.4.0 / 锁版建议改为 `~0.4.0`」「轨 B 状态文件 schema 已确认」
2. **§6.2 双轨适配层**：轨 B 结果解析策略明确为「stdout 文本报告块解析 + 退出码仅作整体失败判断」
3. **§6.3 整理层**：`created` 来源优先级按本文件 §5 执行；轨 B 状态文件仅提供 modifyDate
4. **P0-2 状态**：由「待验证」升级为「源码坐实」，修复方案即本文件 §5 契约
5. **新增**：轨 B 五项缺陷（R1–R5）并入 §4.2 P1 清单；`raw/` 只读原则由建议升级为硬约束
