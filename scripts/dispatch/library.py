"""dispatch.library — WorkBuddy 资料库适配器（首发目标）。

推送方式：调用资料库 skill 的 doc/create_doc.py（create 或 overwrite 模式）。
- 新建：`create_doc.py --title <t> --content-file <tmp> [--parent-id] [--space-id]`
- 覆盖：`create_doc.py --node-block-id <id> --content-file <tmp> --confirm-overwrite [--space-id]`
  （保留 nodeId、链接、标题，仅替换正文 → 幂等）
成功 stdout 形如 `KS_DOC_CREATE\t<nodeBlockId>\t<nodeKind>\t<url>\t...`，从中取 nodeBlockId 入状态。

未启用 / dry_run 时不调用任何云端接口。
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

from .base import BaseAdapter

LIBRARY_SKILL_CANDIDATES = [
    "/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/resources/plugins/workbuddy-builtin/skills/library",
    os.path.expanduser("~/.workbuddy/skills/library"),
]
KS_CREATE_RE = re.compile(r"KS_DOC_CREATE\t([^\t]+)")


class LibraryAdapter(BaseAdapter):
    target_id = "library"

    def _library_skill_dir(self) -> Path | None:
        for c in LIBRARY_SKILL_CANDIDATES:
            p = Path(c)
            if (p / "doc" / "create_doc.py").exists():
                return p
        return None

    def preflight(self) -> list[str]:
        problems: list[str] = []
        if not self._library_skill_dir():
            problems.append("未找到 library skill 目录（create_doc.py 不可达）")
        # space_id 用于覆盖；未配则覆盖路径不可用（仅新建可用）
        if not self.cfg.get("space_id") and not self.cfg.get("parent_node_id"):
            problems.append("建议配置 space_id 或 parent_node_id 以定位资料库目标")
        return problems

    def _push(self, note: dict, plan: dict) -> dict:
        # 测试注入
        if self.pusher is not None:
            return self.pusher(note, plan)

        skill = self._library_skill_dir()
        if not skill:
            return {"status": "failed", "error": "library skill 不可用"}

        try:
            body = Path(note["path"]).read_text(encoding="utf-8")
        except (OSError, KeyError) as e:
            return {"status": "failed", "error": f"读取笔记失败: {e}"}

        title = note.get("title") or note.get("stem") or "未命名"
        space_id = self.cfg.get("space_id", "")
        parent_id = self.cfg.get("parent_node_id", "")
        create_doc = skill / "doc" / "create_doc.py"

        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
            f.write(body)
            tmp = f.name

        try:
            if plan["action"] == "overwrite" and plan.get("node_id"):
                argv = ["python3", str(create_doc), "--node-block-id", plan["node_id"],
                        "--content-file", tmp, "--confirm-overwrite"]
                if space_id:
                    argv += ["--space-id", space_id]
            else:
                argv = ["python3", str(create_doc), "--title", title, "--content-file", tmp]
                if parent_id:
                    argv += ["--parent-id", parent_id]
                if space_id:
                    argv += ["--space-id", space_id]
            proc = subprocess.run(argv, capture_output=True, text=True)
        finally:
            Path(tmp).unlink(missing_ok=True)

        out = proc.stdout or ""
        m = KS_CREATE_RE.search(out)
        if m:
            return {"status": "created" if plan["action"] == "create" else "overwritten",
                    "node_id": m.group(1)}
        err = (out.strip() or proc.stderr.strip())[:300]
        return {"status": "failed", "error": err or f"退出码 {proc.returncode}"}
