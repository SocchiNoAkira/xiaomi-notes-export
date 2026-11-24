#!/usr/bin/env python3
"""export.py — 双轨导出调度器。

用法：
  python3 export.py [--config PATH] [--workspace DIR] [--backend cli|export]
                    [--force] [--dry-run] [--json]

约定：
- 工作区根目录（--workspace，默认当前目录）：raw/、organized/、.state/ 相对其解析
- 结果落盘：config.export.result_file（默认 ./.state/export-result.json）
- 退出码：0 success / 2 partial / 1 failed（与轨 A 语义对齐）
- 主轨整体失败且 export.fallback_enabled 为 true 时，自动切换备轨重试一次
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.config import load_config, cfg_get, validate_config  # noqa: E402
from backends import get_backend  # noqa: E402

STATUS_EXIT = {"success": 0, "partial": 2, "failed": 1}


def resolve_path(base: Path, p: str) -> Path:
    p = Path(p)
    return p if p.is_absolute() else (base / p).resolve()


def human_summary(result: dict) -> str:
    lines = [
        f"后端: {result['backend']}",
        f"状态: {result['status']}",
        f"总数: {result.get('total')}  写入: {result.get('written')}  "
        f"跳过: {result.get('skipped')}  空笔记: {result.get('empty')}",
        f"失败: {result.get('failed_count')}",
        f"输出: {result.get('output_dir')}",
    ]
    if result.get("fallback_used"):
        lines.append("（主轨失败，本次由备轨完成）")
    for n in result.get("notes") or []:
        lines.append(n)
    if result.get("error"):
        lines.append(f"错误: {result['error']}")
    if result.get("errors"):
        lines.append("失败明细（前5条）:")
        for e in result["errors"][:5]:
            lines.append(f"  - [{e['id']}] {e['error']}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="小米便签双轨导出调度器")
    default_cfg = Path(__file__).resolve().parent.parent / "assets" / "config.yaml"
    ap.add_argument("--config", default=str(default_cfg), help="配置文件路径")
    ap.add_argument("--workspace", default=None, help="工作区根目录（默认当前目录）")
    ap.add_argument("--backend", choices=["cli", "export"], help="覆盖配置中的后端选择")
    ap.add_argument("--force", action="store_true", help="全量导出（等同向上游传 --force）")
    ap.add_argument("--dry-run", action="store_true", help="仅打印执行计划，不实际导出")
    ap.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    args = ap.parse_args()

    try:
        cfg = load_config(args.config)
    except (FileNotFoundError, ValueError) as e:
        print(f"✗ 配置加载失败: {e}", file=sys.stderr)
        return 1
    problems = validate_config(cfg)
    if problems:
        for p in problems:
            print(f"✗ 配置问题: {p}", file=sys.stderr)
        return 1

    workspace = Path(args.workspace).resolve() if args.workspace else Path.cwd()
    backend_name = args.backend or cfg_get(cfg, "export.backend", "cli")
    raw_dir = resolve_path(workspace, cfg_get(cfg, "export.output_dir", "./raw"))
    result_file = resolve_path(workspace, cfg_get(cfg, "export.result_file", "./.state/export-result.json"))
    force = args.force or (cfg_get(cfg, "export.incremental", True) is False)
    fallback_enabled = cfg_get(cfg, "export.fallback_enabled", True)

    ctx = {"cfg": cfg, "raw_dir": raw_dir, "workspace": workspace, "force": force}

    if args.dry_run:
        cmd = get_backend(backend_name).command_for(cfg)
        print("执行计划（--dry-run，不实际导出）:")
        print(f"  后端: {backend_name}")
        print(f"  命令: {' '.join(cmd)}")
        print(f"  输出目录: {raw_dir}")
        print(f"  全量模式: {force}")
        print(f"  备轨兜底: {fallback_enabled}")
        print(f"  结果文件: {result_file}")
        return 0

    result = get_backend(backend_name).run(ctx)
    primary = result

    if result["status"] == "failed" and fallback_enabled:
        other = "export" if backend_name == "cli" else "cli"
        fallback = get_backend(other).run(ctx)
        fallback["fallback_used"] = True
        fallback["primary_result"] = {
            k: primary.get(k) for k in ("backend", "status", "error", "exit_code")
        }
        notes = list(fallback.get("notes") or [])
        notes.append(
            "⚠ 已切换备轨：主轨可能已向 raw/ 写入部分文件，两轨文件名规约不同，"
            "raw/ 可能含混合产物；建议核对或清空 raw/ 后重跑"
        )
        fallback["notes"] = notes
        result = fallback

    result["dispatched_at"] = datetime.now().isoformat(timespec="seconds")
    result["workspace"] = str(workspace)

    result_file.parent.mkdir(parents=True, exist_ok=True)
    result_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(human_summary(result))
        print(f"结果已保存: {result_file}")

    return STATUS_EXIT.get(result["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
