"""dispatch.base — 分发适配器基类。

提供：
- 幂等状态机：按 (folder, stem) 稳定键记录 node_id + last_hash；
  内容未变 → skip；内容变更 → overwrite；新键 → create。
- 失败隔离：单条失败不中断批次，失败项进 errors，成功项仍更新状态。
- dry_run：不调用任何 push、不落盘状态，仅产出计划。

子类实现 `_push(note, plan) -> {status, node_id, error}` 与 `preflight()`。
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path


class BaseAdapter(ABC):
    target_id = "base"

    def __init__(self, target_cfg: dict, workspace: Path, dry_run: bool = True, pusher=None):
        self.cfg = target_cfg or {}
        self.workspace = Path(workspace)
        self.dry_run = dry_run
        self.pusher = pusher  # 测试注入；为 None 时走 _push 真实实现
        self.state_path = self.workspace / ".state" / f"dispatch-{self.target_id}.json"

    # ---- 状态 ----
    def load_state(self) -> dict:
        if not self.state_path.exists():
            return {}
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 计划 ----
    @staticmethod
    def _state_key(note: dict) -> str:
        return f"{note.get('folder', '')}/{note.get('stem') or note.get('title', '')}"

    def plan(self, note: dict, state: dict) -> dict:
        key = self._state_key(note)
        rec = state.get(key)
        h = note.get("content_hash")
        if rec and rec.get("last_hash") == h:
            return {"action": "skip", "reason": "unchanged", "key": key}
        if rec and rec.get("last_hash") != h:
            return {"action": "overwrite", "reason": "content changed",
                    "key": key, "node_id": rec.get("node_id")}
        return {"action": "create", "reason": "new", "key": key}

    # ---- 调度（模板方法）----
    def dispatch(self, notes: list[dict]) -> dict:
        state = self.load_state()
        results = {"created": 0, "overwritten": 0, "skipped": 0, "failed": 0, "errors": []}
        actions: list[dict] = []

        for n in notes:
            p = self.plan(n, state)
            if self.dry_run:
                actions.append({"note": n.get("rel_path"), **p})
                continue
            if p["action"] == "skip":
                results["skipped"] += 1
                continue
            try:
                r = self._push(n, p)
            except Exception as e:  # 失败隔离：记录并继续
                r = {"status": "failed", "error": str(e)}
            status = r.get("status")
            if status in ("created", "overwritten") and r.get("node_id"):
                state[p["key"]] = {
                    "node_id": r["node_id"],
                    "last_hash": n.get("content_hash"),
                    "pushed_at": datetime.now().isoformat(timespec="seconds"),
                }
                results[status] += 1
            elif status == "skipped":
                results["skipped"] += 1
            else:
                results["failed"] += 1
                results["errors"].append({"note": n.get("rel_path"), "error": r.get("error")})

        if not self.dry_run:
            self.save_state(state)

        out = {"target": self.target_id, "dry_run": self.dry_run, "results": results}
        if self.dry_run:
            out["actions"] = actions
        return out

    @abstractmethod
    def _push(self, note: dict, plan: dict) -> dict:
        """实际推送单条笔记。返回 {status: created|overwritten|skipped|failed, node_id, error}。"""

    def preflight(self) -> list[str]:
        return []
