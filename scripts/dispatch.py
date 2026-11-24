#!/usr/bin/env python3
"""dispatch.py — 分发层调度器（M4）。

消费整理层报告（organized/report.json 的 notes），按 config.dispatch 配置
分发到已启用目标。首发目标为 WorkBuddy 资料库。

安全默认（config.yaml）：
  dispatch.enabled = false      全局关闭
  dispatch.dry_run = true       即使开启也默认只预演
→ 实际写入云端需同时满足 dispatch.enabled=true 且 dry_run=false 且目标 enabled=true。

用法：
  python3 dispatch.py [--config PATH] [--workspace DIR] [--force-run]
        # --force-run 覆盖 dry_run=true，强制真实推送（仍需 dispatch.enabled=true）
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.config import load_config, cfg_get  # noqa: E402
from dispatch import ADAPTERS, PLANNED  # noqa: E402


def resolve_path(base: Path, p: str) -> Path:
    p = Path(p)
    return p if p.is_absolute() else (base / p).resolve()


def main() -> int:
    ap = argparse.ArgumentParser(description="小米笔记分发层")
    default_cfg = Path(__file__).resolve().parent.parent / "assets" / "config.yaml"
    ap.add_argument("--config", default=str(default_cfg))
    ap.add_argument("--workspace", default=None)
    ap.add_argument("--force-run", action="store_true", help="覆盖 dry_run=true，强制真实推送")
    args = ap.parse_args()

    try:
        cfg = load_config(args.config)
    except (FileNotFoundError, ValueError) as e:
        print(f"✗ 配置加载失败: {e}", file=sys.stderr)
        return 1

    workspace = Path(args.workspace).resolve() if args.workspace else Path.cwd()
    notes_path = resolve_path(workspace, cfg_get(cfg, "report.output", "./organized/report.json"))
    if not notes_path.exists():
        print(f"✗ 整理层报告不存在: {notes_path}", file=sys.stderr)
        print("  请先运行整理：python3 scripts/organize.py", file=sys.stderr)
        return 1
    notes = (json.loads(notes_path.read_text(encoding="utf-8"))).get("notes") or []

    dispatch_cfg = cfg_get(cfg, "dispatch", {}) or {}
    global_enabled = dispatch_cfg.get("enabled", False)
    dry_run = False if args.force_run else dispatch_cfg.get("dry_run", True)

    if not global_enabled:
        print("分发全局关闭（dispatch.enabled=false）。")
        print("  预演：设 dispatch.enabled=true + dry_run=true")
        print("  真推：设 dispatch.enabled=true + dry_run=false")
        return 0

    targets_cfg = dispatch_cfg.get("targets", {}) or {}
    targets_to_run = []
    skipped_planned: list[str] = []
    for name in ("library", "tencent_docs", "ima", "notion"):
        tc = targets_cfg.get(name, {}) or {}
        if not tc.get("enabled"):
            continue
        if name in ADAPTERS:
            targets_to_run.append((name, ADAPTERS[name], tc))
        else:
            skipped_planned.append(name)

    if not targets_to_run:
        print("无已启用的分发目标。")
        if skipped_planned:
            print(f"  已启用但未实装（v0.2）：{', '.join(skipped_planned)}")
        print("  首发 target：library")
        return 0

    results = []
    for name, cls, tc in targets_to_run:
        adapter = cls(tc, workspace, dry_run=dry_run)
        problems = adapter.preflight()
        if problems and not dry_run:
            results.append({"target": name, "status": "failed", "reason": "preflight 失败", "problems": problems})
            print(f"✗ [{name}] preflight 失败：{'; '.join(problems)}", file=sys.stderr)
            continue
        results.append(adapter.dispatch(notes))

    out_path = workspace / ".state" / "dispatch-result.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "dry_run": dry_run,
        "note_count": len(notes),
        "targets": results,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    mode = "预演（dry-run）" if dry_run else "真实推送"
    print(f"分发完成（{mode}）：{len(results)} 个目标")
    from collections import Counter
    for r in results:
        t = r["target"]
        if "results" not in r:
            print(f"  [{t}] {r.get('status', 'failed')}: {r.get('reason')}")
            continue
        if r.get("dry_run"):
            acts = r.get("actions") or []
            c = Counter(a["action"] for a in acts)
            print(f"  [{t}] 计划 {len(acts)} 条：create={c.get('create', 0)} "
                  f"overwrite={c.get('overwrite', 0)} skip={c.get('skip', 0)}（未写入）")
        else:
            res = r["results"]
            print(f"  [{t}] create={res['created']} overwrite={res['overwritten']} "
                  f"skip={res['skipped']} fail={res['failed']}")
    if skipped_planned:
        print(f"  已启用但未实装（v0.2）：{', '.join(skipped_planned)}")
    print(f"结果已保存: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
