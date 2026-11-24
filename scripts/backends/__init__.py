"""backends — 双轨导出后端（统一结果契约）。

统一契约字段（所有 backend 的 run() 返回同构 dict）：
    backend        "cli" | "export"
    status         "success" | "partial" | "failed"
    total/written/skipped/empty   int | None（上游未提供则为 None）
    failed_count   int
    errors         [{"id": str, "error": str}]
    output_dir     str（绝对路径）
    command        [str]（实际执行的命令）
    exit_code      int
    stdout_tail / stderr_tail   str（排障用，截断）
    notes          [str]（附加说明，如快照位置）
    started_at / finished_at     ISO 时间戳
"""
from . import cli_backend, export_backend

BACKENDS = {"cli": cli_backend, "export": export_backend}


def get_backend(name: str):
    try:
        return BACKENDS[name]
    except KeyError:
        raise ValueError(f"未知后端: {name!r}（可选: {sorted(BACKENDS)}）")
