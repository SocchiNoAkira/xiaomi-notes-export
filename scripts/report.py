#!/usr/bin/env python3
"""report.py — 报告与完整性校验层（M3）。

职责：消费 M2 整理层报告（organized/report.json）与 M1 导出结果
（.state/export-result.json），产出跨层统一报告，落盘回 organized/report.json。

新增能力（相对 M2 的整理层报告）：
- 跨层完整性校验：云端导出数 vs 本地落盘数，差异 > 0 → 标记可能的本地数据缺失
  （轨 B 同名覆盖 / 用户误删未补导 等场景）
- 元数据可信度统计：created 来源分布（filename / state_modifydate / mtime）
- 失败聚合：导出层 errors + 整理层缺失附件 + 磁盘差异
- 退出码语义：0 干净 / 2 有告警（部分失败、缺附件、磁盘差异）/ 1 导出失败

用法：
  python3 report.py [--config PATH] [--workspace DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.config import load_config, cfg_get  # noqa: E402

STATUS_EXIT = {"clean": 0, "warning": 2, "failed": 1}


def resolve_path(base: Path, p: str) -> Path:
    p = Path(p)
    return p if p.is_absolute() else (base / p).resolve()


def _read_org_counts(org: dict) -> tuple:
    """兼容两种输入格式，保证本层幂等（report.json 会被自己覆写）：

    - M2 整理层格式：total / unique / duplicates_count 在顶层
    - M3 报告层格式（第二次运行读到自己）：同名数据在 summary 下
    """
    if "total" in org or "unique" in org:
        return org.get("total"), org.get("unique"), org.get("duplicates_count")
    s = org.get("summary") or {}
    return s.get("local_total_files"), s.get("local_unique"), s.get("duplicates")


def build_report(org: dict, exp: dict | None, input_path: Path, output_path: Path) -> dict:
    notes = org.get("notes") or []
    org_total, org_unique, org_dups = _read_org_counts(org)

    conf = Counter(n.get("created_source") or "unknown" for n in notes)
    titled = sum(1 for n in notes if not n.get("is_untitled"))
    untitled = len(notes) - titled
    with_id = sum(1 for n in notes if n.get("note_id"))

    missing_att: list[dict] = []
    for n in notes:
        for a in n.get("attachments") or []:
            if a.get("exists") is False:
                missing_att.append({
                    "note": n.get("rel_path"), "ref": a.get("ref"), "kind": a.get("kind"),
                })

    if exp:
        exp_status = exp.get("status", "unknown")
        backend = exp.get("backend")
        cloud_total = exp.get("total")
        written = exp.get("written") or 0
        skipped = exp.get("skipped") or 0
        failed = exp.get("failed_count") or 0
        exp_errors = exp.get("errors") or []
        fallback_used = bool(exp.get("fallback_used"))
        expected_on_disk = (written + skipped) if isinstance(written, int) and isinstance(skipped, int) else None
    else:
        exp_status = "none"
        backend = cloud_total = expected_on_disk = None
        failed = 0
        exp_errors = []
        fallback_used = False

    actual_on_disk = org_total
    discrepancy = None
    if expected_on_disk is not None and isinstance(actual_on_disk, int):
        discrepancy = expected_on_disk - actual_on_disk

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_organize_report": str(input_path),
        "source_export_result": str(output_path) if exp else None,
        "summary": {
            "export_status": exp_status,
            "backend": backend,
            "fallback_used": fallback_used,
            "cloud_total": cloud_total,
            "local_unique": org_unique,
            "local_total_files": actual_on_disk,
            "duplicates": org_dups,
            "missing_attachments": len(missing_att),
            "expected_on_disk": expected_on_disk,
            "disk_discrepancy": discrepancy,
        },
        "metadata_confidence": {
            "created_source": dict(conf),
            "titled": titled,
            "untitled": untitled,
            "notes_with_id": with_id,
        },
        "by_folder": org.get("by_folder"),
        "failures": {
            "export_errors": exp_errors,
            "export_failed_count": failed,
            "missing_attachments": missing_att,
            "disk_discrepancy": discrepancy,
        },
        "unsupported_hint": org.get("unsupported_hint"),
        "dedup_mode": org.get("dedup_mode"),
        "notes": notes,
        "duplicates": org.get("duplicates"),
    }


def classify(report: dict) -> str:
    s = report["summary"]
    if s["export_status"] == "failed":
        return "failed"
    if (s.get("disk_discrepancy") or 0) > 0:
        return "warning"
    if s.get("missing_attachments", 0) > 0:
        return "warning"
    if s["export_status"] == "partial":
        return "warning"
    return "clean"


def human_summary(report: dict) -> str:
    s = report["summary"]
    c = report["metadata_confidence"]
    lines = [
        f"导出状态: {s['export_status']}" + (f"（后端 {s['backend']}）" if s["backend"] else ""),
        f"云端总数: {s['cloud_total']}  本地文件: {s['local_total_files']}  去重后: {s['local_unique']}",
        f"重复: {s['duplicates']}  缺失附件: {s['missing_attachments']}"
        + (f"  磁盘差异: {s['disk_discrepancy']}" if s["disk_discrepancy"] is not None else ""),
        f"元数据来源: {c['created_source']}（有标题 {c['titled']} / 无标题 {c['untitled']} / 可恢复 id {c['notes_with_id']}）",
    ]
    f = report["failures"]
    if f["export_errors"]:
        lines.append(f"导出失败明细（前3条）:")
        for e in f["export_errors"][:3]:
            lines.append(f"  - [{e.get('id')}] {e.get('error')}")
    if f["missing_attachments"]:
        lines.append(f"缺失附件（前3条）:")
        for m in f["missing_attachments"][:3]:
            lines.append(f"  - {m['note']} ← {m['ref']}")
    if (f.get("disk_discrepancy") or 0) > 0:
        lines.append(f"⚠ 磁盘差异 {f['disk_discrepancy']}：云端应落盘 {s['expected_on_disk']}，实际 {s['local_total_files']}"
                     "（可能为轨 B 同名覆盖或本地误删未补导）")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="小米笔记报告与完整性校验")
    default_cfg = Path(__file__).resolve().parent.parent / "assets" / "config.yaml"
    ap.add_argument("--config", default=str(default_cfg))
    ap.add_argument("--workspace", default=None)
    args = ap.parse_args()

    try:
        cfg = load_config(args.config)
    except (FileNotFoundError, ValueError) as e:
        print(f"✗ 配置加载失败: {e}", file=sys.stderr)
        return 1

    workspace = Path(args.workspace).resolve() if args.workspace else Path.cwd()
    report_path = resolve_path(workspace, cfg_get(cfg, "report.output", "./organized/report.json"))
    export_result_path = resolve_path(workspace, cfg_get(cfg, "export.result_file", "./.state/export-result.json"))

    if not report_path.exists():
        print(f"✗ 整理层报告不存在: {report_path}", file=sys.stderr)
        print("  请先运行整理：python3 scripts/organize.py", file=sys.stderr)
        return 1

    org = json.loads(report_path.read_text(encoding="utf-8"))
    exp = None
    if export_result_path.exists():
        try:
            exp = json.loads(export_result_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            exp = None

    report = build_report(org, exp, report_path, export_result_path)
    status = classify(report)

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(human_summary(report))
    print(f"报告已保存: {report_path}")
    return STATUS_EXIT[status]


if __name__ == "__main__":
    sys.exit(main())
