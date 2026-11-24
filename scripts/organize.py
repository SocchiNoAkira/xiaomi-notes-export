#!/usr/bin/env python3
"""organize.py — 小米笔记整理层（M2 全量重写）。

设计依据：references/upstream-spec.md §5「整理层输入契约」。
核心修正（相对旧草案）：
- P0-2：上游不写 front-matter → 元数据从文件系统推导（folder←父目录、title←文件名、created←文件名时间戳）
- P0-3：索引自我吞噬 → 输入(raw/) 与输出(organized/) 彻底分离，整理层绝不写入 raw/
- P1-5：索引链接对特殊字符失效 → 链接用 <path> 包裹
- P1-6：title 回退空串 → 修正
- P1-7：去重语义明确 → 默认 isolate（隔离到 organized/duplicates/，绝不删除原文件）

用法：
  python3 organize.py [--config PATH] [--workspace DIR] [--input DIR] [--output DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.config import load_config, cfg_get  # noqa: E402

# 上游文件名时间戳前缀：YYYY-MM-DD_HH-mm-ss（轨 A 配模板后每条都有；轨 B 无标题笔记即此形态）
DATETIME_PREFIX_RE = re.compile(r'^(\d{4})-(\d{1,2})-(\d{1,2})_(\d{1,2})-(\d{1,2})-(\d{2})(?:_(.+))?$')
# 同名冲突后缀剥离后的「部分时间戳」片段，避免误剥
DATETIME_FRAGMENT_RE = re.compile(r'^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}$')
MD_LINK_RE = re.compile(r'(!?)\[([^\]]*)\]\(([^)]+)\)')
AUDIO_EXT = {'.mp3', '.m4a', '.aac', '.wav', '.ogg', '.opus'}
VIDEO_EXT = {'.mp4', '.mov', '.mkv', '.webm', '.avi'}
IMG_EXT = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.svg'}

# 遍历时跳过：上游状态文件、本层产物、附件目录、系统文件
SKIP_FILES = {
    ".sync-state.json", ".mi-note-cli.state.json",
    "INDEX.md", "report.json", ".DS_Store",
}
SKIP_DIRS = {"duplicates", ".state", "__pycache__"}

UNSUPPORTED_HINT = (
    "私密笔记 / 待办 / 思维导图上游不支持导出，且其数量不可得；"
    "请在手机端手动处理或选择其他方案。"
)


# ---------------------------------------------------------------- 解析

def parse_filename(stem: str) -> tuple[str | None, str, bool]:
    """返回 (created_iso, title, is_untitled)。

    - `2025-03-15_09-30-00`           → (iso, "", True)  无标题
    - `2025-03-15_09-30-00_读书笔记`   → (iso, "读书笔记", False)
    - `读书笔记`                        → (None, "读书笔记", False)  轨 B 有标题无时间戳
    """
    m = DATETIME_PREFIX_RE.match(stem)
    if m:
        y, mo, d, h, mi, s, rest = m.groups()
        try:
            dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
            created = dt.isoformat(timespec="seconds")
        except ValueError:
            return None, stem, False
        if rest:
            return created, rest, False
        return created, "", True
    return None, stem, False


def detect_id_suffixes(notes: list[dict]) -> None:
    """两趟检测同名冲突后缀 `_<id>`：仅当同文件夹存在未带后缀的同名兄弟时才剥离。

    避免把标题自身的 `_xxx` 误当 noteId（如「报告_2026」）。
    """
    stem_index = {(n["folder"], n["stem"]): n for n in notes}
    for n in notes:
        if n.get("is_untitled"):
            continue  # 无标题笔记（纯时间戳）不做后缀剥离
        stem = n["stem"]
        idx = stem.rfind("_")
        if idx <= 0:
            continue
        base = stem[:idx]
        token = stem[idx + 1:]
        if not token or " " in token or len(token) > 64:
            continue
        if DATETIME_FRAGMENT_RE.match(base):
            continue  # base 是时间戳片段，剥离会破坏无标题命名
        if (n["folder"], base) in stem_index:
            n["title"] = base
            n["note_id"] = token


def parse_attachments(body: str, note_dir: Path) -> list[dict]:
    """解析正文中的附件引用，逐条核对本地文件存在性。"""
    atts: list[dict] = []
    for m in MD_LINK_RE.finditer(body):
        is_img = m.group(1) == "!"
        alt = m.group(2)
        url = m.group(3).strip()
        if url.startswith("minote://"):
            atts.append({"ref": url, "kind": "cloud_image", "exists": None, "alt": alt})
            continue
        if url.startswith(("http://", "https://")):
            continue  # 外链，非本地附件
        target = (Path(note_dir) / url).resolve()
        suffix = target.suffix.lower()
        if is_img or suffix in IMG_EXT:
            kind = "image"
        elif alt.startswith("🔊") or suffix in AUDIO_EXT:
            kind = "audio"
        elif alt.startswith("🎬") or suffix in VIDEO_EXT:
            kind = "video"
        else:
            kind = "file"
        atts.append({
            "ref": url, "kind": kind, "alt": alt,
            "exists": target.exists(), "resolved": str(target),
        })
    return atts


def parse_note(path: Path, input_dir: Path) -> dict:
    rel = path.relative_to(input_dir)
    folder = str(rel.parent) if str(rel.parent) != "." else ""
    stem = path.stem
    created, title, is_untitled = parse_filename(stem)
    body = path.read_text(encoding="utf-8", errors="replace")
    content_hash = hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:16]
    return {
        "path": str(path), "rel_path": str(rel), "folder": folder, "stem": stem,
        "title": title, "is_untitled": is_untitled, "created": created,
        "created_source": "filename" if created else None,
        "content_hash": content_hash, "body_len": len(body.strip()),
        "note_id": None, "attachments": parse_attachments(body, path.parent),
    }


def collect_notes(input_dir: Path):
    """遍历 raw/ 收集 .md。

    注意：**不跳过 assets/ 目录**。上游把附件平铺在 raw/assets/，而云端若存在同名
    文件夹也落在这里；附件永远是图片/音视频（非 .md），靠扩展名过滤即可排除，
    跳过目录反而会漏掉同名云文件夹下的笔记。
    """
    input_dir = input_dir.resolve()
    for dirpath, dirnames, filenames in os.walk(input_dir):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if fn in SKIP_FILES or not fn.lower().endswith(".md"):
                continue
            yield Path(dirpath) / fn


def enrich_created(notes: list[dict], input_dir: Path) -> None:
    """对 created 为空的笔记补全时间来源。

    优先级（upstream-spec §5）：文件名时间戳 > 轨 B .sync-state.json.modifyDate
    （标注为修改时间，非创建时间）> 文件 mtime。
    """
    path_to_state: dict[str, dict] = {}
    state_file = input_dir / ".sync-state.json"
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            for ns in (data.get("notes") or {}).values():
                fp = ns.get("filePath")
                if fp:
                    path_to_state[str(Path(fp).resolve())] = ns
        except (json.JSONDecodeError, OSError):
            pass

    for n in notes:
        if n["created"]:
            continue
        abs_path = str(Path(n["path"]).resolve())
        ns = path_to_state.get(abs_path)
        if ns and ns.get("modifyDate"):
            try:
                n["created"] = datetime.fromtimestamp(int(ns["modifyDate"])).isoformat(timespec="seconds")
                n["created_source"] = "state_modifydate"
                continue
            except (ValueError, OSError):
                pass
        try:
            mtime = Path(n["path"]).stat().st_mtime
        except OSError:
            # 遍历与 stat 之间文件被并发删除/搬移：保持 None，不中断整体流程
            n["created_source"] = "unknown"
            continue
        n["created"] = datetime.fromtimestamp(mtime).isoformat(timespec="seconds")
        n["created_source"] = "mtime"


# ---------------------------------------------------------------- 去重

def dedup(notes: list[dict], mode: str) -> tuple[list[dict], list[dict]]:
    if mode == "off":
        return list(notes), []
    by_hash: dict[str, list[dict]] = {}
    for n in notes:
        by_hash.setdefault(n["content_hash"], []).append(n)
    keep: list[dict] = []
    duplicates: list[dict] = []
    for h, group in by_hash.items():
        group.sort(key=lambda x: (x["created"] or "9", x["rel_path"]))
        keep.append(group[0])
        for dup in group[1:]:
            duplicates.append({
                "path": dup["path"], "rel_path": dup["rel_path"],
                "folder": dup["folder"], "title": dup["title"],
                "dup_of": group[0]["rel_path"], "hash": h,
            })
    return keep, duplicates


def isolate_duplicates(duplicates: list[dict], output_dir: Path) -> None:
    """把重复项以符号链接形式隔离到 organized/duplicates/（不复制、不删原文件）。"""
    dup_dir = output_dir / "duplicates"
    if dup_dir.exists():
        shutil.rmtree(dup_dir)
    dup_dir.mkdir(parents=True, exist_ok=True)
    for d in duplicates:
        src = Path(d["path"])
        safe = d["rel_path"].replace("/", "__").replace(" ", "_")
        dst = dup_dir / safe
        try:
            dst.symlink_to(src)
        except (OSError, NotImplementedError):
            shutil.copy2(src, dst)


# ---------------------------------------------------------------- 产物

def build_index(notes: list[dict], duplicates: list[dict], output_dir: Path) -> str:
    lines = [
        "# 小米笔记索引",
        "",
        f"> 共 {len(notes)} 条（去重 {len(duplicates)} 条）",
        "",
    ]
    by_folder: dict[str, list[dict]] = {}
    for n in notes:
        by_folder.setdefault(n["folder"] or "未分类", []).append(n)
    for folder in sorted(by_folder):
        items = sorted(by_folder[folder], key=lambda x: (x["title"] or "~", x["rel_path"]))
        lines.append(f"## {folder}")
        for n in items:
            link = os.path.relpath(n["path"], output_dir)
            if n["title"]:
                title = n["title"]
            elif n["created"]:
                title = f"无标题 · {n['created'][:10]}"
            else:
                title = f"无标题 · {n['stem']}"
            lines.append(f"- [{title}](<{link}>)")
        lines.append("")

    if duplicates:
        lines.append("## 重复项（已隔离到 duplicates/）")
        for d in duplicates:
            link = os.path.relpath(d["path"], output_dir)
            lines.append(f"- [{d['rel_path']}](<{link}>) — 与 `{d['dup_of']}` 重复")
        lines.append("")
    return "\n".join(lines)


def build_report(keep, duplicates, all_notes, input_dir, output_dir, dedup_mode):
    by_folder: dict[str, int] = {}
    for n in keep:
        key = n["folder"] or "未分类"
        by_folder[key] = by_folder.get(key, 0) + 1
    missing_assets = sum(
        1 for n in keep for a in n["attachments"]
        if a.get("exists") is False
    )
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "dedup_mode": dedup_mode,
        "total": len(all_notes),
        "unique": len(keep),
        "duplicates_count": len(duplicates),
        "by_folder": dict(sorted(by_folder.items())),
        "missing_attachments": missing_assets,
        "unsupported_hint": UNSUPPORTED_HINT,
        "notes": keep,
        "duplicates": duplicates,
    }


# ---------------------------------------------------------------- 主流程

def resolve_path(base: Path, p: str) -> Path:
    p = Path(p)
    return p if p.is_absolute() else (base / p).resolve()


def main() -> int:
    ap = argparse.ArgumentParser(description="小米笔记整理层")
    default_cfg = Path(__file__).resolve().parent.parent / "assets" / "config.yaml"
    ap.add_argument("--config", default=str(default_cfg))
    ap.add_argument("--workspace", default=None, help="工作区根目录（默认当前目录）")
    ap.add_argument("--input", help="覆盖 config.organize.input_dir")
    ap.add_argument("--output", help="覆盖 config.organize.output_dir")
    args = ap.parse_args()

    try:
        cfg = load_config(args.config)
    except (FileNotFoundError, ValueError) as e:
        print(f"✗ 配置加载失败: {e}", file=sys.stderr)
        return 1

    workspace = Path(args.workspace).resolve() if args.workspace else Path.cwd()
    input_dir = (Path(args.input) if args.input else resolve_path(workspace, cfg_get(cfg, "organize.input_dir", "./raw"))).resolve()
    output_dir = (Path(args.output) if args.output else resolve_path(workspace, cfg_get(cfg, "organize.output_dir", "./organized"))).resolve()
    dedup_mode = cfg_get(cfg, "organize.dedup", "isolate")
    gen_index = cfg_get(cfg, "organize.generate_index", True)

    if not input_dir.exists():
        print(f"✗ 输入目录不存在: {input_dir}", file=sys.stderr)
        print("  请先运行导出：bash scripts/export.sh", file=sys.stderr)
        return 1

    all_notes = [parse_note(p, input_dir) for p in collect_notes(input_dir)]
    detect_id_suffixes(all_notes)
    enrich_created(all_notes, input_dir)
    keep, duplicates = dedup(all_notes, dedup_mode)

    output_dir.mkdir(parents=True, exist_ok=True)
    # 清理旧产物，保证幂等
    for stale in ("INDEX.md", "report.json"):
        (output_dir / stale).unlink(missing_ok=True)
    if (output_dir / "duplicates").exists():
        shutil.rmtree(output_dir / "duplicates")

    if dedup_mode == "isolate" and duplicates:
        isolate_duplicates(duplicates, output_dir)
    if gen_index:
        (output_dir / "INDEX.md").write_text(build_index(keep, duplicates, output_dir), encoding="utf-8")
    report = build_report(keep, duplicates, all_notes, input_dir, output_dir, dedup_mode)
    (output_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    missing = report["missing_attachments"]
    print(f"✓ 整理完成：{len(keep)} 条（去重 {len(duplicates)}）"
          f"{'，缺失附件 ' + str(missing) + ' 处' if missing else ''}")
    print(f"  索引 → {output_dir / 'INDEX.md'}")
    print(f"  报告 → {output_dir / 'report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
