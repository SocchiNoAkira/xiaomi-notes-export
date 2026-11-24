"""config.py — 单一配置来源的加载与校验。

设计要点（对应设计文档 P0-4「配置完全未接线」的修复）：
- 零外部依赖：内置「受限 YAML 子集」解析器，不依赖 PyYAML。
- 子集约束（config.yaml 必须遵守，lib 会拒绝其余形态）：
  * 仅两空格缩进（禁止 Tab）
  * 仅块式嵌套（不支持 `{...}` / `[...]` 内联结构）
  * 值为标量：字符串（可加引号）/ 布尔 / 整数
  * 注释：整行 `#` 开头，或值后 ` #` 行尾注释（值中含 `#` 不被支持）
- CLI 形式供 bash 层（doctor.sh 等）消费：
    python3 lib/config.py get export.backend --config <file> [默认值]
    python3 lib/config.py show --config <file>        # 输出归一化 JSON
    python3 lib/config.py validate --config <file>    # 校验，问题打印并退出非零
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

VALID_BACKENDS = {"cli", "export"}
VALID_DEDUP = {"report", "isolate", "off"}


# ---------------------------------------------------------------- 解析

def parse_scalar(s: str):
    """把 YAML 标量字符串转为 Python 值。"""
    s = s.strip()
    if s == "":
        return ""
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1]
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none", "~"):
        return None
    try:
        return int(s)
    except ValueError:
        return s


def _strip_trailing_comment(s: str) -> str:
    """剥离行尾注释：仅当 '#' 前有空白时生效（保护不含 # 的值）。"""
    i = s.find(" #")
    return s[:i] if i >= 0 else s


def mini_yaml_load(text: str) -> dict:
    """解析受限 YAML 子集 → dict。违反子集约束时抛 ValueError。"""
    root: dict = {}
    stack: list[tuple[int, dict]] = [(0, root)]

    for raw in text.splitlines():
        if "\t" in raw:
            raise ValueError(f"配置不允许 Tab 缩进: {raw!r}")
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        stripped = _strip_trailing_comment(stripped).strip()
        if not stripped:
            continue
        if ":" not in stripped:
            raise ValueError(f"无法解析的配置行（缺少冒号）: {raw!r}")
        if stripped.lstrip().startswith(("- ", "* ", "& ", "! ")):
            raise ValueError(f"不支持列表/锚点/标签语法: {raw!r}")

        key, _, rest = stripped.partition(":")
        key = key.strip()
        rest = rest.strip()
        if rest.startswith("{") or rest.startswith("["):
            raise ValueError(f"不支持内联结构，请用块式缩进: {raw!r}")

        indent = len(line) - len(line.lstrip(" "))
        if indent % 2 != 0:
            raise ValueError(f"缩进必须为两空格的倍数: {raw!r}")

        # 回退到正确的父容器
        while len(stack) > 1 and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1]

        if rest == "":
            child: dict = {}
            if key in parent and not isinstance(parent[key], dict):
                raise ValueError(f"键冲突（标量与映射混用）: {key!r}")
            parent[key] = child
            stack.append((indent, child))
        else:
            if key in parent and isinstance(parent[key], dict) and parent[key]:
                raise ValueError(f"键冲突（已有同名映射）: {key!r}")
            parent[key] = parse_scalar(rest)

    return root


def load_config(path: str | Path) -> dict:
    """读取并解析配置文件。文件不存在时抛 FileNotFoundError。"""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    return mini_yaml_load(text)


def cfg_get(cfg: dict, dotted_path: str, default=None):
    """按点路径取值，缺省返回 default。"""
    node = cfg
    for part in dotted_path.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


# ---------------------------------------------------------------- 校验

def validate_config(cfg: dict) -> list[str]:
    """返回问题清单（空列表 = 通过）。仅校验已实现层（export）+ 结构通识。"""
    problems: list[str] = []

    backend = cfg_get(cfg, "export.backend")
    if backend not in VALID_BACKENDS:
        problems.append(f"export.backend 必须为 {'/'.join(sorted(VALID_BACKENDS))}，当前: {backend!r}")

    if cfg_get(cfg, "export.fallback_enabled", True) not in (True, False):
        problems.append("export.fallback_enabled 必须为布尔值")
    if cfg_get(cfg, "export.incremental", True) not in (True, False):
        problems.append("export.incremental 必须为布尔值")
    if cfg_get(cfg, "export.pre_snapshot", True) not in (True, False):
        problems.append("export.pre_snapshot 必须为布尔值")

    for key in ("export.output_dir", "export.result_file"):
        v = cfg_get(cfg, key)
        if not isinstance(v, str) or not v:
            problems.append(f"{key} 必须为非空字符串")

    for track in ("track_a", "track_b"):
        for key in (f"export.{track}.package", f"export.{track}.version"):
            v = cfg_get(cfg, key)
            if not isinstance(v, str) or not v:
                problems.append(f"{key} 必须为非空字符串")

    tmpl = cfg_get(cfg, "export.track_a.file_name_template")
    if not isinstance(tmpl, str) or not tmpl:
        problems.append("export.track_a.file_name_template 必须为非空字符串")

    dedup = cfg_get(cfg, "organize.dedup")
    if dedup is not None and dedup not in VALID_DEDUP:
        problems.append(f"organize.dedup 必须为 {'/'.join(sorted(VALID_DEDUP))}，当前: {dedup!r}")

    return problems


# ---------------------------------------------------------------- CLI

def _cli(argv: list[str]) -> int:
    config_path = "assets/config.yaml"
    args = list(argv)

    if "--config" in args:
        i = args.index("--config")
        if i + 1 >= len(args):
            print("错误: --config 缺少参数", file=sys.stderr)
            return 2
        config_path = args[i + 1]
        del args[i:i + 2]

    if not args:
        print("用法: config.py [--config <file>] get <dotted.key> [默认值] | show | validate", file=sys.stderr)
        return 2

    cmd = args.pop(0)
    try:
        cfg = load_config(config_path)
    except FileNotFoundError:
        print(f"错误: 配置文件不存在: {config_path}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"错误: 配置解析失败: {e}", file=sys.stderr)
        return 2

    if cmd == "get":
        if not args:
            print("错误: get 需要一个点路径参数", file=sys.stderr)
            return 2
        key = args.pop(0)
        default = args[0] if args else None
        val = cfg_get(cfg, key, default)
        # 以 YAML 标量风格输出，便于 bash 侧直接比较（true/false/空）
        if isinstance(val, bool):
            print("true" if val else "false")
        elif val is None:
            print("")
        else:
            print(val)
        return 0

    if cmd == "show":
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0

    if cmd == "validate":
        problems = validate_config(cfg)
        if problems:
            for p in problems:
                print(f"✗ {p}", file=sys.stderr)
            return 1
        print("✓ 配置校验通过")
        return 0

    print(f"错误: 未知子命令: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
