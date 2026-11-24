"""轨 B 适配器：ceynri/mi-note-export（npm 包 mi-note-export，bin 名 mi-note）。

事实依据（upstream-spec.md §3，审计版本 mi-note-export@0.1.10）：
- 命令形态：`mi-note -o <dir> [--force]`；无 --json 支持
- 退出码：0 正常结束（**单条失败时仍为 0**）；1 未捕获异常
- 结果：stdout 输出人类可读「同步完成报告」块；逐条错误在 stderr
- 破坏性：每次同步会把「云端已删除」的本地 .md 文件无条件删除（cleanDeletedNotes）
  → 本适配器在导出前对 raw/ 中的 .md 与 .sync-state.json 做 rsync 快照（pre_snapshot）
- Cookie 过期/首次运行会弹浏览器登录（需在图形界面环境执行）
- 仅作 fallback；主轨见 cli_backend.py
"""
from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from lib.config import cfg_get

NAME = "export"

REPORT_PATTERNS = {
    "total": re.compile(r"总笔记数[:：]\s*(\d+)"),
    "written": re.compile(r"本次同步[:：]\s*(\d+)"),
    "skipped": re.compile(r"未修改[:：]\s*(\d+)"),
    "empty": re.compile(r"空笔记[:：]\s*(\d+)"),
    "failed_count": re.compile(r"失败[:：]\s*(\d+)"),
}
ERROR_LINE = re.compile(r"同步失败\s*\[([^\]]+)\]:\s*(.+)")
FATAL_LINE = re.compile(r"出错了[:：]\s*(.+)")


def command_for(cfg: dict) -> list[str]:
    """全局安装优先；否则经 npx --package 显式指定包与 bin（bin 名 ≠ 包名）。"""
    if shutil.which("mi-note"):
        return ["mi-note"]
    pkg = cfg_get(cfg, "export.track_b.package", "mi-note-export")
    ver = cfg_get(cfg, "export.track_b.version", "0.1.10")
    return ["npx", "-y", f"--package={pkg}@{ver}", "mi-note"]


def parse_export_stdout(text: str) -> tuple[dict, bool]:
    """解析「同步完成报告」块中的计数；返回 (计数, 是否找到报告块)。纯函数，可单测。"""
    counts = {"total": None, "written": None, "skipped": None, "empty": None, "failed_count": None}
    found = False
    for key, pat in REPORT_PATTERNS.items():
        m = pat.search(text)
        if m:
            counts[key] = int(m.group(1))
            found = True
    return counts, found


def parse_export_stderr(text: str) -> list[dict]:
    """从 stderr 提取逐条失败记录 [{id, error}]。纯函数，可单测。"""
    return [{"id": m.group(1), "error": m.group(2)} for m in ERROR_LINE.finditer(text)]


def pre_snapshot(raw_dir: Path, snapshots_dir: Path, keep: int = 5) -> str | None:
    """导出前快照 .md 与 .sync-state.json，防上游 cleanDeletedNotes 删除唯一备份。

    仅快照文本与状态文件（附件不被上游删除，且体量大，故不入快照）。
    返回快照目录字符串；无内容可快照时返回 None。
    """
    if not raw_dir.exists():
        return None
    if not any(raw_dir.rglob("*.md")) and not (raw_dir / ".sync-state.json").exists():
        return None

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = snapshots_dir / ts
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    argv = [
        "rsync", "-a",
        "--include=*/", "--include=*.md", "--include=.sync-state.json", "--exclude=*",
        f"{raw_dir}/", f"{dest}/",
    ]
    proc = subprocess.run(argv, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"快照失败: {proc.stderr.strip()[:300]}")

    snaps = sorted([d for d in snapshots_dir.iterdir() if d.is_dir()], key=lambda d: d.name)
    if keep > 0 and len(snaps) > keep:
        for old in snaps[:len(snaps) - keep]:
            if old != dest:  # 绝不删除刚生成的快照
                shutil.rmtree(old, ignore_errors=True)
    return str(dest)


def run(ctx: dict) -> dict:
    """执行轨 B 导出。ctx: {cfg, raw_dir(绝对), workspace(绝对), force}"""
    cfg = ctx["cfg"]
    raw_dir = Path(ctx["raw_dir"])
    workspace = Path(ctx["workspace"])
    force = bool(ctx.get("force"))
    notes: list[str] = []

    if cfg_get(cfg, "export.pre_snapshot", True):
        keep = int(cfg_get(cfg, "export.snapshots_keep", 5) or 5)
        try:
            snap = pre_snapshot(raw_dir, workspace / ".state" / "snapshots", keep)
            if snap:
                notes.append(f"导出前快照: {snap}")
        except RuntimeError as e:
            notes.append(f"⚠ 快照未成功（仍继续导出）: {e}")

    started = datetime.now().isoformat(timespec="seconds")
    argv = [*command_for(cfg), "-o", str(raw_dir)]
    if force:
        argv.append("--force")

    try:
        proc = subprocess.run(argv, capture_output=True, text=True)
    except FileNotFoundError as e:
        return {
            "backend": NAME, "status": "failed", "error": f"无法启动命令: {e}",
            "total": None, "written": None, "skipped": None, "empty": None,
            "failed_count": 0, "errors": [], "output_dir": str(raw_dir),
            "command": argv, "exit_code": -1, "stdout_tail": "", "stderr_tail": str(e),
            "started_at": started, "finished_at": datetime.now().isoformat(timespec="seconds"),
            "notes": notes,
        }

    counts, found = parse_export_stdout(proc.stdout)
    errors = parse_export_stderr(proc.stderr)
    error: str | None = None

    if proc.returncode != 0:
        status = "failed"
        m = FATAL_LINE.search(proc.stderr)
        error = m.group(1) if m else (proc.stderr.strip()[-500:] or f"退出码 {proc.returncode}")
    elif not found:
        status = "failed"
        error = "无法从 stdout 解析同步报告（上游输出格式可能已变化）"
    else:
        fc = counts["failed_count"] or 0
        if len(errors) > fc:
            fc = len(errors)
        counts["failed_count"] = fc
        status = "partial" if fc > 0 else "success"
        if errors:
            notes.append(f"退出码为 0 但存在 {len(errors)} 条失败记录（轨 B 固有行为，见 upstream-spec R3）")

    return {
        "backend": NAME, "status": status, "error": error,
        **counts,
        "errors": errors, "output_dir": str(raw_dir),
        "command": argv, "exit_code": proc.returncode,
        "stdout_tail": (proc.stdout or "")[-2000:],
        "stderr_tail": (proc.stderr or "")[-2000:],
        "started_at": started, "finished_at": datetime.now().isoformat(timespec="seconds"),
        "notes": notes,
    }
