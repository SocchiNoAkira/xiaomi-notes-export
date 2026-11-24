# 整理层（organize-layer）

`scripts/organize.py`。读 `raw/`、写 `organized/`，**绝不向 raw/ 写入**。规格依据 `references/upstream-spec.md §5`。

## 核心修正（相对旧草案）

- **无 front-matter 假设**（源码坐实）：上游 .md 只含正文，元数据从文件系统推导。
- **目录分离**：输入 `raw/` 与输出 `organized/` 彻底分离，避免索引自我吞噬（P0-3）。

## 元数据推导契约

| 字段 | 来源 | 可信度标注 |
|------|------|-----------|
| `folder` | 相对 `raw/` 的父目录名（单层） | 高 |
| `title` | 文件名 stem，剥离时间戳前缀；同名冲突 `_<id>` 后缀经两趟检测剥离（仅当存在同名兄弟） | 高 |
| `created` | 文件名时间戳 > 轨 B `.sync-state.json`.modifyDate > 文件 mtime | `created_source`: filename / state_modifydate / mtime |
| `content_hash` | 正文 sha256 截断 16 位 | 高 |
| `attachments` | 解析 `![]()`/`[]()` 链接，区分 image/audio/video/cloud_image/file，核对本地存在性 | 高（规则） |
| `note_id` | 仅同名冲突 `_<id>` 后缀可恢复；其余 None | 中 |

## 处理步骤

1. **遍历** `collect_notes`：跳过 `.sync-state.json`、`INDEX.md`、`report.json`、`.DS_Store`。**不跳过 `assets/`**——上游附件平铺于此且永远是图片/音视频（非 `.md`），靠扩展名过滤即可排除；若云端存在同名文件夹 `assets`，跳过目录反而会漏掉其中的笔记。
2. **解析** `parse_note`：folder←父目录、title←文件名、created←时间戳、hash←正文、attachments←正文链接。
3. **同名后缀检测** `detect_id_suffixes`：两趟，仅当同文件夹存在未带后缀的同名兄弟才剥离 `_<id>`（避免误剥「报告_2026」）。
4. **created 补全** `enrich_created`：无文件名时间戳时，轨 B state.modifyDate → mtime。
5. **去重** `dedup`：按 content_hash 分组，保留最早；默认 `isolate` 模式 → 重复项以符号链接隔离到 `organized/duplicates/`（不删原文件、不复制数据）。可选 `report`（仅报告）/ `off`。
6. **产物**：`INDEX.md`（按文件夹分组，链接用 `<path>` 包裹兼容特殊字符）+ `report.json`（统计 + notes + duplicates）。

## 幂等性

每次运行先清理旧 `INDEX.md`/`report.json`/`duplicates/`，再重生。连跑两次结果一致（除 `generated_at` 时间戳）。
