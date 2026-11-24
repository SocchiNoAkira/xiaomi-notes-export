# 分发层（output-adapters）

`scripts/dispatch.py` 调度，`scripts/dispatch/base.py` 适配器基类，`scripts/dispatch/library.py` 资料库适配器。**默认全局关闭**（`dispatch.enabled=false` + `dry_run=true` 双保险）。

## 首发目标：WorkBuddy 资料库（内置，零第三方授权）

| 项 | 说明 |
|----|------|
| 落点 | 资料库 `doc` 节点，链接 `/space/d/{nodeId}` |
| 推送方式 | 调 `create_doc.py`：新建 `--title/--parent-id/--content-file`；覆盖 `--node-block-id/--confirm-overwrite`（保留 nodeId、链接、标题，仅替换正文） |
| 幂等 | 状态 `.state/dispatch-library.json` 按 `(folder, stem)` 存 `node_id + last_hash`；未变→skip，内容变→overwrite，新→create |
| 检索 | 写入后天然被 `library_search` 语义检索覆盖（满足「知识库问答」） |
| 约束 | 单文件 ≤100 MiB；文档为块级结构，遵循 Markdown 内容契约 |
| **未实装** | 文件夹镜像（当前文档全落单一 `parent_node_id` 下，不复刻小米文件夹层级）→ v0.2 |

## 四条强制约束

1. **幂等**：重复执行不产生重复文档（状态映射生效）。
2. **失败隔离**：单条失败不中断批次；失败项进 `errors`，成功项仍更新状态。
3. **默认关闭**：`dispatch.enabled=false`；真实推送需同时 `enabled=true` + `dry_run=false` + 目标 `enabled=true`。
4. **可预演**：`--dry-run` 只产计划，不调任何云端接口、不落盘状态。

## 启用真实推送

```yaml
dispatch:
  enabled: true
  dry_run: false
  targets:
    library:
      enabled: true
      parent_node_id: "<资料库目标文件夹节点 ID>"
      space_id: "<空间 ID，覆盖模式必填>"
      mode: "per_note"
```

预演：`python3 scripts/dispatch.py`（dry-run）；强制真推：`--force-run`（仍需 `dispatch.enabled=true`）。

## v0.2 占位目标

`tencent_docs` / `ima` / `notion` 在 `ADAPTERS.PLANNED` 中占位，未实装。连接器现状：腾讯文档与 ima 已安装但 disabled，Notion 未安装。
