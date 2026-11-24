"""轨 A 适配器：ceynri/mi-note-cli `export` 子命令。

事实依据（upstream-spec.md §2，审计版本 mi-note-cli@0.4.0）：
- 命令形态：`mi-note-cli --json export -o <dir> [-f]`（--json 为全局参数，置于子命令前）
- stdout 为纯 JSON：{"ok": true, "data": ExportResult} / {"ok": false, "error": "..."}
- 退出码：0 全部成功；2 部分条目失败（data.errors 非空）；1 整体失败
- export 永不修改云端、不删除本地文件、导出目录内不写状态文件
- 用户配置读取自 $MI_NOTE_CLI_CONFIG_DIR/.mi-note-cli/config.json（env 覆盖，见上游 config.ts）
  → 适配器用该 env 注入统一文件名模板，保证两轨输出在整理层视角下同构
- 非交互 + 未登录 → 直接报错（不弹浏览器）；首次登录需用户手动 `mi-note-cli login`
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from lib.config import cfg_get

NAME = "cli"


def command_for(cfg: dict) -> list[str]:
    """全局安装优先；否则经 npx 锁定版本调用（首次会拉取包，无重型 postinstall）。"""
    if shutil.which("mi-note-cli"):
        return ["mi-note-cli"]
    pkg = cfg_get(cfg, "export.track_a.package", "mi-note-cli")
    ver = cfg_get(cfg, "export.track_a.version", "0.4.0")
    return ["npx", "-y", f"{pkg}@{ver}"]


def ensure_run_config(workspace: Path, cfg: dict) -> Path:
    """写入轨 A 用户配置（统一文件名模板），返回 MI_NOTE_CLI_CONFIG_DIR 取值。

    模板使每条笔记文件名都带创建时间（upstream-spec §5 契约的前提）。
    幂等：内容一致则不重写。
    """
    template = cfg_get(cfg, "export.track_a.file_name_template",
                       "${YYYY}-${MM}-${DD}_${HH}-${mm}-${ss}[_${title}]")
    run_root = workspace / ".state" / "cli-config"
    cfg_dir = run_root / ".mi-note-cli"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    target = cfg_dir / "config.json"
    desired = {"fileNameTemplate": template}
    if not target.exists() or target.read_text(encoding="utf-8") != json.dumps(desired, ensure_ascii=False, indent=2):
        target.write_text(json.dumps(desired, ensure_ascii=False, indent=2), encoding="utf-8")
    return run_root


def parse_cli_json(stdout_text: str, exit_code: int) -> dict:
    """把轨 A 的 {ok, data|error} JSON 映射为统一结果（纯函数，可单测）。"""
    base = {
        "total": None, "written": None, "skipped": None, "empty": None,
        "failed_count": 0, "errors": [], "output_dir": None,
    }
    try:
        payload = json.loads(stdout_text)
    except (json.JSONDecodeError, TypeError):
        return {
            "status": "failed",
            "error": "stdout 不是合法 JSON（上游输出可能已变化）",
            **base,
        }
    if not isinstance(payload, dict) or "ok" not in payload:
        return {"status": "failed", "error": "stdout JSON 结构异常（缺 ok 字段）", **base}
    if payload.get("ok") is not True:
        return {"status": "failed", "error": str(payload.get("error", "未知错误")), **base}

    data = payload.get("data") or {}
    errors = [
        {"id": str(e.get("id", "")), "error": str(e.get("error", ""))}
        for e in (data.get("errors") or [])
        if isinstance(e, dict)
    ]
    status = "partial" if errors else "success"
    if status == "success" and exit_code not in (0,):
        # ok:true 但退出码非 0/2 —— 上游契约外的状态，按可疑处理
        if exit_code != 2:
            status = "partial"
            errors = errors or [{"id": "", "error": f"ok:true 但退出码异常: {exit_code}"}]
    return {
        "status": status,
        "total": data.get("total"),
        "written": data.get("written"),
        "skipped": data.get("skipped"),
        "empty": data.get("empty"),
        "failed_count": data.get("failed", len(errors)) or len(errors),
        "errors": errors,
        "output_dir": data.get("outputDir"),
        "error": None,
    }


def run(ctx: dict) -> dict:
    """执行轨 A 导出。ctx: {cfg, raw_dir(绝对), workspace(绝对), force}"""
    cfg = ctx["cfg"]
    raw_dir = Path(ctx["raw_dir"])
    workspace = Path(ctx["workspace"])
    force = bool(ctx.get("force"))

    started = datetime.now().isoformat(timespec="seconds")
    cmd = command_for(cfg)
    argv = [*cmd, "--json", "export", "-o", str(raw_dir)]
    if force:
        argv.append("-f")

    env = dict(os.environ)
    env["MI_NOTE_CLI_CONFIG_DIR"] = str(ensure_run_config(workspace, cfg))

    try:
        proc = subprocess.run(argv, capture_output=True, text=True, env=env)
    except FileNotFoundError as e:
        return _failed_result(argv, f"无法启动命令: {e}")

    parsed = parse_cli_json(proc.stdout, proc.returncode)
    result = {
        "backend": NAME,
        "command": argv,
        "exit_code": proc.returncode,
        "stdout_tail": (proc.stdout or "")[-2000:],
        "stderr_tail": (proc.stderr or "")[-2000:],
        "started_at": started,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "notes": [],
    }
    result.update(parsed)
    result["output_dir"] = result.get("output_dir") or str(raw_dir)
    return result


def _failed_result(argv: list[str], message: str) -> dict:
    return {
        "backend": NAME, "status": "failed", "error": message,
        "total": None, "written": None, "skipped": None, "empty": None,
        "failed_count": 0, "errors": [], "output_dir": None,
        "command": argv, "exit_code": -1,
        "stdout_tail": "", "stderr_tail": message,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "notes": [],
    }
