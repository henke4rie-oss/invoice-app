#!/usr/bin/env python3
"""Generate TUNABLES.md: each constant and setting, its readers and its copies.

Stdlib only and deterministic: the same repo always gives the same file.
Precision over recall: a row only lists a copy or reader it has evidence for.

Found:
  - Python: module-level UPPER_CASE = literal; fields of *Settings/*Config classes
    (pydantic BaseSettings fields get their env name, dataclass fields whose
    default reads the environment get it too); Field(min_length=..., le=...)
    limits; env reads like os.environ.get("X", default) or _int("X", 60);
    inline len(x) < N checks and "max-age=N" strings inside functions.
  - JS/TS/Astro: UPPER_CASE consts, process.env.X ?? default, numeric props and
    defaults whose name hints at a limit, and JSX props passed to a component.
  - JSON with settings/config/tax/rates/tables/plans in its path, or under a
    config/ folder: leaves, matched by their full key path.
  - Agent .md frontmatter numbers (maxTurns) under .claude/ or agents/.
  - Shell scripts and extensionless hooks: NAME=number, ${NAME:-number}, and
    grep -E patterns ({N,} quantifiers, (a|b|c) word lists).
  - Dockerfile EXPOSE and docker-compose port maps; render.yaml and compose env
    values are listed as overrides of the code default.
  - CSS custom properties (--accent: #a476ff) and arithmetic consts.

Per tunable:
  readers   code that reads it, as file::function (attribute reads for fields,
            the full key path for JSON)
  tests     test functions that read the name or call a reader
  tests pin value      test functions that write the value itself (break if changed)
  tests own copy       tests that pass their own constant with the same value
  docs      non-code files that name it, with lines
  overrides deploy files that set its env var (the value used in production)
  copies    the same value written elsewhere, one entry per line. A copy needs a
            word from the name next to the value, a distinctive value, or the
            owner's own file; bare numbers in unrelated code are left out
  via       code that calls a reader function (one call hop only)
  via tests test functions that call a reader, its web route or its tool name
  twins     the same distinctive value defined elsewhere
  related   a tunable with the same name or the same subject but another value
  UNREAD    no code reads the name: changing it may do nothing.
Optional scripts/tunables_config.json adds hand-kept notes about other repos:
  {"other_repos": [{"name": "regex", "path": "regex", "note": "text"}]}
A colour index at the end lists each hex colour used in 2+ files, with lines.
History logs, vendor and lock files are skipped.

Usage:
  python scripts/gen_tunables.py          write TUNABLES.md
  python scripts/gen_tunables.py --check  exit 1 if TUNABLES.md is missing or stale
"""

from __future__ import annotations

import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import Path
from typing import Any

# Formatted with ruff at line length 88. Repos that copy this file use other
# line lengths, so their formatters leave it as it is.
# fmt: off

Tunable = dict[str, Any]
Spans = dict[int, list[tuple[int, int]]]
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "TUNABLES.md"
CONFIG = ROOT / "scripts" / "tunables_config.json"
CODE_EXT = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".astro",
    ".svelte",
    ".vue",
    ".gd",
    ".go",
    ".rs",
}
TEXT_EXT = CODE_EXT | {
    ".html",
    ".css",
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".sh",
    ".sql",
    ".example",
    ".env",
}
SKIP_FILES = {
    "gen_tunables.py",
    "check_feature_map.py",
    "tunables_config.json",
    "TUNABLES.md",
    "FEATURE_MAP.md",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "uv.lock",
}
UPPER = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")
JS_CONST = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Z][A-Z0-9_]{2,})\s*"
    r"(?::\s*[\w<>\[\]| ]+)?=\s*"
    r"(\d[\d_]*(?:\s*[*+]\s*\d[\d_]*)+|-?\d[\d_]*(?:\.\d+)?|'[^'\n]{0,80}'"
    r"|\"[^\"\n]{0,80}\"|`[^`\n$]{0,80}`|true|false)\s*;?\s*(?://.*)?$"
)
JS_ENV = re.compile(
    r"process\.env\.([A-Z][A-Z0-9_]{2,})\s*(?:\?\?|\|\|)\s*"
    r"(-?\d[\d_]*(?:\.\d+)?|'[^'\n]{0,80}'|\"[^\"\n]{0,80}\")"
)
KEY_HINT = re.compile(
    r"(max|min|limit|cap|timeout|delay|ttl|days|hours|minutes|seconds|ms$|speed|"
    r"rate|threshold|ceiling|retries|attempts|interval|window|budget|quota|"
    r"per[A-Z_]|size)",
    re.IGNORECASE,
)
JS_PROP = re.compile(
    r"^\s*([A-Za-z_]\w*)\s*(?::|=)\s*(-?\d[\d_]*(?:\.\d+)?)\s*,?\s*(?://.*)?$"
)
JSX_PROP = re.compile(r"\b([A-Za-z_]\w*)=\{(-?\d[\d_]*(?:\.\d+)?)\}")
JSX_TAG = re.compile(r"<([A-Z][\w.]*)\b")
JSON_HINT = re.compile(
    r"(settings|config|tax|rates|tables|limits|plans|pricing|thresholds)",
    re.IGNORECASE,
)
VENDOR = re.compile(
    r"(^|/)(vendor|third_party|node_modules|dist|build)/|\.min\.|bundle\.js$"
)
CONSTRAINTS = {
    "min_length",
    "max_length",
    "ge",
    "gt",
    "le",
    "lt",
    "max_digits",
    "decimal_places",
}
ENV_FUNC = re.compile(r"(env|^_?(int|float|bool|str|num)$)", re.IGNORECASE)
NUM_STR = re.compile(r"^-?\d+(\.\d+)?$")
FRONT_NUM = re.compile(r"^([A-Za-z_][\w-]*):\s*(\d+(?:\.\d+)?)\s*$")
MAX_LIST = 8
MAX_SPOTS = 16
CSS_VAR = re.compile(r"^\s*(--[A-Za-z][\w-]*)\s*:\s*([^;{}]{1,60});")
CSS_EXT = {".css", ".scss", ".html", ".astro", ".vue", ".svelte"}
HEX = re.compile(r"(?<![\w#])(?:#|0x)([0-9a-fA-F]{6})(?![0-9a-fA-F])")
DEF_RX = re.compile(
    r"^\s*(?:async\s+)?def\s+(\w+)|^\s*class\s+(\w+)|\bfunction\s+(\w+)"
    r"|^\s*(?:export\s+)?(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?\("
)
JS_FN = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)"
    r"|^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?"
    r"(?:function\b|\([^()]*\)\s*(?::\s*[\w<>\[\]|]+\s*)?=>|\w+\s*=>)"
    r"|^\s*(?:static\s+|async\s+|get\s+|set\s+)*"
    r"(?!(?:if|for|while|switch|catch|return|function|else)\b)(\w+)\s*\([^()]*\)"
    r"\s*(?::\s*[\w<>\[\]| ]+)?\{\s*$"
)
JS_STRINGS = re.compile(
    r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`|//.*$|/\*.*?\*/"
)
GENERIC_FN = {
    "main",
    "run",
    "serve",
    "make_server",
    "create_app",
    "setup",
    "handler",
    "render",
    "start",
    "get",
    "post",
    "update",
    "load",
    "save",
    "init",
    "build",
    "body",
    "wrapper",
    "inner",
    "__init__",
    "__call__",
    "__post_init__",
}
GENERIC_STEMS = {
    "timeout",
    "delay",
    "interval",
    "window",
    "budget",
    "threshold",
    "retry",
    "attempt",
    "second",
    "minute",
    "hour",
}
UNITS = {
    "hours": ("hours", "hour", "h"),
    "minutes": ("minutes", "minute", "min"),
    "seconds": ("seconds", "s"),
    "days": ("days", "day"),
    "weeks": ("weeks", "week"),
}
DOC_EXT = {
    ".md",
    ".txt",
    ".rst",
    ".yaml",
    ".yml",
    ".toml",
    ".json",
    ".example",
    ".env",
    ".ini",
    ".cfg",
}
STRUCT_EXT = {".yaml", ".yml", ".toml", ".json", ".ini", ".cfg", ".env", ".example"}
UI_EXT = {".html", ".astro", ".vue", ".svelte", ".tsx", ".jsx"}
STOP = {
    "max",
    "min",
    "default",
    "limit",
    "num",
    "count",
    "the",
    "size",
    "value",
    "per",
    "env",
    "app",
    "settings",
    "setting",
    "config",
    "total",
    "base",
    "len",
    "length",
    "number",
    "and",
    "for",
    "inline",
    "every",
    "each",
    "after",
    "day",
    "days",
    "hour",
    "hours",
    "minute",
    "minutes",
    "second",
    "seconds",
    "week",
    "weeks",
    "sec",
    "secs",
    "mins",
    "character",
    "characters",
    "char",
    "chars",
}
NUM_WORDS = {
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
    12: "twelve",
    15: "fifteen",
    20: "twenty",
    30: "thirty",
}
WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+(?:\.\d+)?")
ATTR = re.compile(
    r"\b(maxlength|minlength|max|min|size|step|maxLength|minLength)\s*[=:]\s*"
    r"[\"'{]?\s*(-?[\d.]+)"
)
HISTORY = re.compile(
    r"(^|/)([\w-]*LOG[\w-]*\.md|CHANGELOG[\w.-]*|HISTORY[\w.-]*)$"
    r"|(^|/)(done|archive|overnight)/",
    re.IGNORECASE,
)
DEPLOY = re.compile(
    r"(^|/)(render\.ya?ml|docker-compose[\w.-]*\.ya?ml|compose\.ya?ml|fly\.toml"
    r"|app\.ya?ml|Procfile)$"
)
EXC_CLASS = re.compile(r"(Error|Reached|Exceeded|Exception|Limit|Full)$")


# ---------------------------------------------------------------- files


def file_kind(path: str, text: str) -> str:
    p = Path(path)
    if p.name.startswith("Dockerfile"):
        return "docker"
    if p.suffix == ".sh" or (
        not p.suffix and text.startswith("#!") and "sh" in text[:40]
    ):
        return "shell"
    if p.suffix == ".py":
        return "py"
    if p.suffix in CODE_EXT:
        return "code"
    if p.suffix in (".html", ".css"):
        return "ui"
    return "doc"


def tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    files = []
    for f in out.splitlines():
        p = Path(f)
        if VENDOR.search(f) or p.name in SKIP_FILES:
            continue
        if not (ROOT / f).is_file():
            continue
        ok = p.suffix in TEXT_EXT or p.name.startswith((".env", "Dockerfile"))
        if not ok and not p.suffix:
            head = read(f)[:40]
            ok = head.startswith("#!") and "sh" in head
        if ok:
            files.append(f)
    return sorted(files)


def is_test(path: str) -> bool:
    p = path.lower()
    name = p.rsplit("/", 1)[-1]
    return (
        "/tests/" in "/" + p
        or "/test/" in "/" + p
        or "__tests__" in p
        or name.startswith("test_")
        or ".test." in name
        or ".spec." in name
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def read(path: str) -> str:
    try:
        return (ROOT / path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def ext_of(path: str) -> str:
    p = Path(path)
    return ".env" if p.name.startswith(".env") else p.suffix


# ---------------------------------------------------------------- values


def literal(node: ast.AST) -> object | None:
    try:
        value: object = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None
    return value


def decimal_arg(node: ast.AST) -> str | None:
    """The text inside Decimal("14.33"), else None."""
    if (
        isinstance(node, ast.Call)
        and ast.unparse(node.func).split(".")[-1] == "Decimal"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, (str, int))
    ):
        return str(node.args[0].value)
    return None


def arith(src: str) -> int | float | None:
    """Value of a pure number expression like 5 * 1024 * 1024, else None."""
    if not re.fullmatch(r"[\d_\s*+\-/().]+", src) or not re.search(r"\d", src):
        return None
    try:
        tree = ast.parse(src.replace("_", ""), mode="eval")
    except SyntaxError:
        return None

    def calc(node: ast.AST) -> int | float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -calc(node.operand)
        if isinstance(node, ast.BinOp):
            a, b = calc(node.left), calc(node.right)
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if isinstance(node.op, ast.Pow) and abs(b) <= 12:
                return a**b
            if isinstance(node.op, ast.Div) and b:
                return a / b
            if isinstance(node.op, ast.FloorDiv) and b:
                return a // b
        raise ValueError(src)

    try:
        return calc(tree.body)
    except (ValueError, ArithmeticError):
        return None


def show(value: object, src: str | None = None) -> tuple[str, str]:
    """Return (display text, type name)."""
    if src is not None:
        text = src
    elif isinstance(value, (set, frozenset)):
        text = "{" + ", ".join(sorted(repr(v) for v in value)) + "}"
    elif isinstance(value, str):
        text = json.dumps(value)
    else:
        text = repr(value)
    text = " ".join(text.split())
    if len(text) > 70:
        text = text[:67] + "..."
    kind = type(value).__name__ if value is not None else "expr"
    return text, kind


def num_of(value: object) -> float | None:
    """The number a value stands for: 14.33 for "14.33", None for text."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and NUM_STR.match(value.strip()):
        return float(value)
    return None


def needles(value: object) -> list[str]:
    """Distinctive spellings of a value worth searching for elsewhere."""
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, int):
        if abs(value) < 10:
            return []
        out = [str(value)]
        if abs(value) >= 1000:
            out += [f"{value:,}", f"{value:_}", f"{value:,}".replace(",", " ")]
        for unit, size in (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
            if value >= size and value % size == 0:
                out += [f"{value // size} {unit}", f"{value // size}{unit}"]
                break
        return out
    if isinstance(value, float):
        if value.is_integer():
            return needles(int(value)) + ([repr(value)] if abs(value) >= 10 else [])
        out = [repr(value)]
        if 0 < abs(value) < 1:
            out.append(f"{value * 100:g}%")
        return out
    if isinstance(value, str):
        v = value.strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            return [v, "0x" + v[1:]]
        if NUM_STR.match(v):
            f = float(v)
            extra = needles(int(f)) if f.is_integer() else needles(f)
            return sorted({v, *extra}) if extra else []
        if re.search(r"%[dmyYHMS]", v):
            human = v
            for code, text in (
                ("%d", "dd"),
                ("%m", "mm"),
                ("%Y", "yyyy"),
                ("%y", "yy"),
                ("%H", "HH"),
                ("%M", "MM"),
                ("%S", "ss"),
            ):
                human = human.replace(code, text)
            return sorted({v, human, human.upper()} - {""})
        if 4 <= len(v) <= 80 and not v.isspace():
            return [v]
    if (
        isinstance(value, (tuple, list))
        and 2 <= len(value) <= 6
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
    ):
        inner = ", ".join(repr(v) for v in value)
        return [f"({inner})", f"[{inner}]"]
    return []


def distinctive(value: object) -> bool:
    """A value rare enough to count as a copy with one name word nearby."""
    if isinstance(value, str):
        n = num_of(value)
        return True if n is None else distinctive(n)
    if isinstance(value, (tuple, list)):
        return True
    if isinstance(value, float) and not value.is_integer():
        return True
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    return abs(value) >= 1000 or (abs(value) >= 100 and value % 100 != 0)


def tunable_value(value: object) -> bool:
    """Keep numbers, bools, short strings and small flat collections; drop text."""
    if value is None or isinstance(value, (bool, int, float)):
        return True
    if isinstance(value, str):
        return len(value) <= 60 and len(value.split()) <= 4
    if isinstance(value, (tuple, list, set, frozenset)):
        return len(value) <= 12 and all(
            isinstance(v, (int, float, str)) and tunable_value(v) for v in value
        )
    if isinstance(value, dict):
        return len(value) <= 8 and all(
            isinstance(v, (int, float, bool)) for v in value.values()
        )
    return False


def norm(word: str) -> str:
    w = word.lower()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    return w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 4 else w


def tokens(name: str) -> list[str]:
    """Meaningful lowercase stems of a name: MAX_QUESTION_CHARS -> question, char."""
    out = []
    for part in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", name):
        w = part.lower()
        if len(w) < 3 or w in STOP or w.isdigit():
            continue
        if norm(w) not in out:
            out.append(norm(w))
    return out


def unit_of(name: str) -> str | None:
    """Time unit a name carries in its last parts: TIMEOUT_S -> s, WINDOW_DAYS -> d."""
    parts = [p.lower() for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", name)]
    table = {
        "s": "s",
        "sec": "s",
        "secs": "s",
        "second": "s",
        "seconds": "s",
        "min": "min",
        "mins": "min",
        "minute": "min",
        "minutes": "min",
        "h": "h",
        "hr": "h",
        "hrs": "h",
        "hour": "h",
        "hours": "h",
        "day": "d",
        "days": "d",
    }
    for i in range(len(parts) - 1, -1, -1):
        unit = table.get(parts[i])
        if unit and not (i > 0 and parts[i - 1] == "per"):
            return unit
    return None


def phrase(n: int, unit: str) -> str:
    words = [str(n)] + ([NUM_WORDS[n]] if n in NUM_WORDS else [])
    if n == 1:
        words += ["a", "an", "one"]
    alt = "|".join(words)
    return rf"\b(?:{alt})[- ]{unit}s?\b"


def unit_phrases(t: Tunable) -> list[str]:
    """Regexes for the value spelled in a bigger unit: 900 s -> '15 minutes'."""
    if t.get("phrases"):
        return list(t["phrases"])
    n = num_of(t["value"])
    if n is None or not n.is_integer() or n <= 0:
        return []
    v = int(n)
    out = []
    if t.get("length_field"):
        out.append(rf"\b{v}\s+(?:characters|chars)\b")
    unit = unit_of(t.get("attr") or t["name"].rsplit(".", 1)[-1])
    if unit == "s" and v >= 60 and v % 60 == 0:
        unit, v = "min", v // 60
        out.append(phrase(v, "minute"))
    if unit == "min" and v >= 60 and v % 60 == 0:
        unit, v = "h", v // 60
        out.append(phrase(v, "hour"))
    if unit == "h" and v >= 24 and v % 24 == 0:
        unit, v = "d", v // 24
        out.append(phrase(v, "day"))
    if unit == "d":
        if v in (365, 366):
            out.append(
                r"(?<!days )(?<!day )(?<!times )(?<!hours )(?<!weeks )"
                r"\b(?:a|one|1|last|the past)\s+year\b(?!s?\s+(?:old|of age))"
            )
        elif v % 7 == 0 and v <= 28:
            out.append(phrase(v // 7, "week"))
    return out


def find_json_line(lines: list[str], path: list[str]) -> int:
    pos = 0
    for key in path:
        rx = re.compile(r'"' + re.escape(key) + r'"\s*:')
        for i in range(pos, len(lines)):
            if rx.search(lines[i]):
                pos = i
                break
        else:
            return 0
    return pos + 1


# ---------------------------------------------------------------- collect


def new(path: str, line: int, name: str, value: object, **extra: Any) -> Tunable:
    disp, kind = show(value, extra.pop("src", None))
    t: Tunable = {
        "name": name,
        "path": path,
        "line": line,
        "value": value,
        "show": disp,
        "type": extra.pop("type", None) or kind,
        "env": None,
    }
    t.update(extra)
    return t


def simple_type(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Name) and node.id in {
        "int",
        "float",
        "str",
        "bool",
        "Decimal",
        "Path",
    }:
        return node.id
    return None


def py_tunables(path: str, text: str) -> list[Tunable]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found: list[Tunable] = []

    def add(name: str, node: ast.AST, line: int, **extra: Any) -> Tunable | None:
        dec = decimal_arg(node)
        value = dec if dec is not None else literal(node)
        src = None if value is not None else ast.get_source_segment(text, node)
        if dec is not None:
            src = ast.get_source_segment(text, node)
            extra.setdefault("type", "Decimal")
        if value is None and (src is None or len(src) > 120 or "\n" in src):
            return None
        if value is None and not re.search(r"\d", src or ""):
            return None
        if not tunable_value(value):
            return None
        t = new(path, line, name, value, src=src, **extra)
        t["num"] = arith(src) if src and dec is None else None
        if t["type"] == "expr" and t["num"] is not None:
            t["type"] = type(t["num"]).__name__
        found.append(t)
        return t

    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    def holder(node: ast.AST) -> tuple[str | None, ast.AST | None]:
        """Name the env read is stored under, and its class field if any."""
        cur: ast.AST | None = node
        while cur is not None:
            up = parents.get(cur)
            if isinstance(up, ast.keyword) and up.arg and "default" not in up.arg:
                return up.arg, None
            if isinstance(up, ast.AnnAssign) and isinstance(up.target, ast.Name):
                cls = parents.get(up)
                return up.target.id, cls if isinstance(cls, ast.ClassDef) else None
            if isinstance(up, ast.Assign) and len(up.targets) == 1:
                tgt = up.targets[0]
                if isinstance(tgt, ast.Name):
                    return tgt.id, None
                if isinstance(tgt, ast.Attribute):
                    return tgt.attr, None
            cur = up
        return None, None

    for node in tree.body:
        targets: list[str] = []
        val: ast.AST
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            val = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            targets = [node.target.id]
            val = node.value
        for name in targets:
            if UPPER.match(name):
                add(name, val, node.lineno)
        if isinstance(node, ast.ClassDef) and re.search(
            r"(Settings|Config)$", node.name
        ):
            settings = any(ast.unparse(b).endswith("BaseSettings") for b in node.bases)
            prefix = ""
            for item in node.body:
                if (
                    isinstance(item, ast.Assign)
                    and any(
                        isinstance(x, ast.Name) and x.id == "model_config"
                        for x in item.targets
                    )
                    and isinstance(item.value, ast.Call)
                ):
                    for kw in item.value.keywords:
                        got = literal(kw.value)
                        if kw.arg == "env_prefix" and isinstance(got, str):
                            prefix = got
            for item in node.body:
                if not (
                    isinstance(item, ast.AnnAssign)
                    and isinstance(item.target, ast.Name)
                    and item.value is not None
                ):
                    continue
                name = item.target.id
                if name.startswith("_") or name == "model_config":
                    continue
                val = item.value
                alias = None
                if isinstance(val, ast.Call) and ast.unparse(val.func).endswith(
                    "Field"
                ):
                    kws = {k.arg: k.value for k in val.keywords}
                    for key in ("validation_alias", "alias"):
                        got = literal(kws[key]) if key in kws else None
                        if isinstance(got, str):
                            alias = got
                            break
                    val = val.args[0] if val.args else kws.get("default", val)
                if literal(val) is None and decimal_arg(val) is None:
                    continue
                env = (alias or prefix + name).upper() if settings else None
                add(
                    f"{node.name}.{name}",
                    val,
                    item.lineno,
                    env=env,
                    attr=name,
                    owner_cls=node.name,
                    type=simple_type(item.annotation),
                )
    for cls in ast.walk(tree):
        if not isinstance(cls, ast.ClassDef):
            continue
        for item in cls.body:
            if not (
                isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
            ):
                continue
            if not (
                isinstance(item.value, ast.Call)
                and ast.unparse(item.value.func).endswith("Field")
            ):
                continue
            for kwarg in item.value.keywords:
                if kwarg.arg in CONSTRAINTS and isinstance(
                    literal(kwarg.value), (int, float)
                ):
                    field = item.target.id
                    length = kwarg.arg in ("min_length", "max_length")
                    add(
                        f"{cls.name}.{field}.{kwarg.arg}",
                        kwarg.value,
                        item.lineno,
                        leaf=cls.name,
                        small_ok=True,
                        stems=tokens(field),
                        length_field=field if length else None,
                    )
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or len(call.args) < 2:
            continue
        func = ast.unparse(call.func)
        if not (
            func.endswith(("environ.get", "getenv"))
            or ENV_FUNC.search(func.rsplit(".", 1)[-1])
        ):
            continue
        env_key = literal(call.args[0])
        if not (isinstance(env_key, str) and UPPER.match(env_key)):
            continue
        key = env_key
        alias, cls_node = holder(call)
        if isinstance(cls_node, ast.ClassDef) and alias:
            ann = parents.get(call)
            while ann is not None and not isinstance(ann, ast.AnnAssign):
                ann = parents.get(ann)
            add(
                f"{cls_node.name}.{alias}",
                call.args[1],
                call.lineno,
                env=key,
                attr=alias,
                owner_cls=cls_node.name,
                type=simple_type(ann.annotation)
                if isinstance(ann, ast.AnnAssign)
                else None,
            )
            continue
        t = add(key, call.args[1], call.lineno, env=key)
        if t is not None and alias and alias != key:
            t["alias"] = alias
    found += py_inline(path, text, tree)
    return found


def py_inline(path: str, text: str, tree: ast.Module) -> list[Tunable]:
    """len(x) < N checks and "max-age=N" strings written inside functions."""
    if is_test(path):
        return []
    scopes = py_scopes(text)
    found = []
    ops = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "=="}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found += param_defaults(path, node, scopes)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left, right = node.left, node.comparators[0]
            op = ops.get(type(node.ops[0]))
            if op is None:
                continue
            for a, b in ((left, right), (right, left)):
                if not (
                    isinstance(a, ast.Call)
                    and isinstance(a.func, ast.Name)
                    and a.func.id == "len"
                    and len(a.args) == 1
                    and isinstance(b, ast.Constant)
                    and isinstance(b.value, int)
                    and not isinstance(b.value, bool)
                    and b.value >= 2
                ):
                    continue
                fn = scopes.get(node.lineno, "")
                if not fn:
                    continue
                arg = ast.unparse(a.args[0])
                if len(arg) > 30:
                    continue
                shown = (
                    f"len({arg}) {op} {b.value}"
                    if a is left
                    else (f"{b.value} {op} len({arg})")
                )
                found.append(
                    new(
                        path,
                        node.lineno,
                        f"inline {shown}",
                        b.value,
                        inline=fn,
                        small_ok=True,
                        stems=tokens(arg.split(".")[-1]),
                        length_field=arg.split(".")[-1],
                    )
                )
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            m = re.search(r"\bmax-age=(\d+)", node.value)
            fn = scopes.get(node.lineno, "")
            if m and fn:
                line = text.splitlines()[node.lineno - 1]
                found.append(
                    new(
                        path,
                        node.lineno,
                        f'inline "max-age={m.group(1)}"',
                        int(m.group(1)),
                        inline=fn,
                        unit="s",
                        stems=[*tokens(line.split("=", 1)[0]), "age"],
                    )
                )
    return found


PARAM_FUNCS = {"Query", "Path", "Header", "Body", "Form", "Cookie"}


def param_defaults(
    path: str, node: ast.FunctionDef | ast.AsyncFunctionDef, scopes: dict[int, str]
) -> list[Tunable]:
    """FastAPI-style `limit: int = Query(50, ge=1, le=500)`: default and bounds."""
    args = node.args
    pos = [*args.posonlyargs, *args.args]
    pairs = list(zip(pos[len(pos) - len(args.defaults) :], args.defaults, strict=True))
    pairs += [
        (a, d)
        for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)
        if d is not None
    ]
    fn = scopes.get(node.body[0].lineno, node.name) if node.body else node.name
    out = []
    for arg, default in pairs:
        if not (
            isinstance(default, ast.Call)
            and ast.unparse(default.func).split(".")[-1] in PARAM_FUNCS
        ):
            continue
        func = ast.unparse(default.func).split(".")[-1]
        given = [("default", default.args[0])] if default.args else []
        given += [(k.arg, k.value) for k in default.keywords if k.arg]
        for key, val in given:
            got = literal(val)
            if key != "default" and key not in CONSTRAINTS:
                continue
            if isinstance(got, bool) or not isinstance(got, (int, float)):
                continue
            label = (
                f"{arg.arg}={func}({got})"
                if key == "default"
                else f"{arg.arg} {key}={got}"
            )
            out.append(
                new(
                    path,
                    default.lineno,
                    f"param {label}",
                    got,
                    inline=fn,
                    small_ok=True,
                    stems=tokens(arg.arg),
                )
            )
    return out


def js_tunables(path: str, text: str) -> list[Tunable]:
    found = []
    for i, line in enumerate(text.splitlines(), 1):
        for rx, env in ((JS_CONST, False), (JS_ENV, True)):
            m = rx.search(line) if env else rx.match(line)
            if not m:
                continue
            raw = m.group(2)
            num_expr = None
            if re.search(r"\d\s*[*+]", raw):
                num_expr = arith(raw)
                value: object = None
            elif raw[0] in "'\"`":
                value = raw[1:-1]
            elif raw in ("true", "false"):
                value = raw == "true"
            else:
                num = raw.replace("_", "")
                value = float(num) if "." in num else int(num)
            if not tunable_value(value):
                continue
            t = new(
                path,
                i,
                m.group(1),
                value,
                src=raw if num_expr is not None else None,
                num=num_expr,
            )
            t["env"] = m.group(1) if env else None
            found.append(t)
    return found


def jsx_component(text: str, pos: int) -> str | None:
    """Name of the JSX tag whose props hold the text at pos, if any."""
    before = text[max(0, pos - 2000) : pos]
    tags = list(JSX_TAG.finditer(before))
    if not tags:
        return None
    tail = before[tags[-1].end() :]
    if "/>" in tail or re.search(r"(?<![=\s])>", re.sub(r"\{[^{}]*\}", "", tail)):
        return None
    return tags[-1].group(1)


def js_context(lines: list[str], i: int) -> tuple[str | None, str | None]:
    """For a prop on line i: the key of the object holding it, and its id/name."""
    indent = len(lines[i - 1]) - len(lines[i - 1].lstrip())
    parent = None
    labels: dict[str, str] = {}
    for k in range(i - 2, max(-1, i - 40), -1):
        line = lines[k]
        ind = len(line) - len(line.lstrip())
        if ind == indent:
            m = re.match(r"^\s*(id|key|slug|name)\s*:\s*['\"]([^'\"]{1,30})['\"]", line)
            if m:
                labels.setdefault(m.group(1), m.group(2))
        if ind < indent and line.strip():
            m = re.match(r"^\s*([A-Za-z_]\w*)\s*:\s*\{\s*$", line)
            parent = m.group(1) if m else None
            break
    label = next(
        (labels[k] for k in ("id", "key", "slug", "name") if k in labels), None
    )
    return parent, label


def js_props(path: str, text: str) -> list[Tunable]:
    """Limit-named numeric props, defaults and JSX props (maxEmployees: 15)."""
    found = []
    offset = 0
    all_lines = text.splitlines()
    for i, line in enumerate(text.splitlines(keepends=True), 1):
        hits: list[tuple[str, str, str | None]] = []
        for m in JSX_PROP.finditer(line):
            comp = jsx_component(text, offset + m.start())
            hits.append((m.group(1), m.group(2), comp))
        m2 = JS_PROP.match(line.rstrip("\n"))
        if m2:
            hits.append((m2.group(1), m2.group(2), None))
        offset += len(line)
        for key, raw, comp in hits:
            if UPPER.match(key) or not KEY_HINT.search(key):
                continue
            num = raw.replace("_", "")
            value: object = float(num) if "." in num else int(num)
            parent, label = (None, None) if comp else js_context(all_lines, i)
            name = f"{parent}.{key}" if parent else key
            found.append(
                new(
                    path,
                    i,
                    name,
                    value,
                    leaf=key,
                    component=comp,
                    jparent=parent,
                    group=label,
                )
            )
    return found


def json_tunables(path: str, text: str) -> list[Tunable]:
    try:
        data = json.loads(text)
    except ValueError:
        return []
    lines = text.splitlines()
    found = []
    derived: dict[str, tuple[str, str]] = {}

    def leaf(keys: list[str], obj: object) -> None:
        line = find_json_line(lines, keys)
        name = ".".join(keys)
        extra: dict[str, Any] = {"jpath": keys, "leaf": keys[-1], "jline": line}
        if isinstance(obj, str) and NUM_STR.match(obj):
            found.append(new(path, 0, name, obj, type="numeric str", **extra))
        elif isinstance(obj, str):
            if not keys[-1].startswith("_") and 1 <= len(obj) <= 40 and "\n" not in obj:
                found.append(new(path, 0, name, obj, **extra))
        elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
            found.append(new(path, 0, name, obj, **extra))

    def walk(obj: object, keys: list[str]) -> None:
        if isinstance(obj, dict):
            nums = {
                k: Decimal(str(v))
                for k, v in obj.items()
                if not isinstance(v, (bool, dict, list))
                and num_of(v) is not None
                and isinstance(k, str)
            }
            if 3 <= len(nums) <= 12:
                for c, cv in sorted(nums.items()):
                    for a, av in sorted(nums.items()):
                        for b, bv in sorted(nums.items()):
                            if len({a, b, c}) < 3 or a >= b or cv == 0:
                                continue
                            try:
                                same = (av * bv).quantize(cv) == cv
                            except InvalidOperation:
                                same = False
                            if same and abs(cv) >= 1:
                                prefix = ".".join(keys) + "." if keys else ""
                                derived.setdefault(prefix + c, (prefix + a, prefix + b))
            for k, v in obj.items():
                walk(v, [*keys, str(k)])
        elif isinstance(obj, list):
            return  # rows of a table: not single tunables
        elif keys:
            leaf(keys, obj)

    walk(data, [])
    for t in found:
        if t["name"] in derived:
            t["derived"] = derived[t["name"]]
    return found


def front_tunables(path: str, text: str) -> list[Tunable]:
    if not text.startswith("---"):
        return []
    found = []
    for i, line in enumerate(text.splitlines()[1:40], 2):
        if line.strip() == "---":
            break
        m = FRONT_NUM.match(line)
        if m:
            raw = m.group(2)
            value: object = float(raw) if "." in raw else int(raw)
            found.append(new(path, i, m.group(1), value, leaf=m.group(1), front=True))
    return found


def shell_tunables(path: str, text: str) -> list[Tunable]:
    """NAME=5, ${NAME:-5} and grep -E policy patterns in shell scripts."""
    found = []
    assign = re.compile(
        r"^\s*(?:export\s+|readonly\s+|local\s+)?([A-Z][A-Z0-9_]{2,})=(\d+)\s*(?:#.*)?$"
    )
    default = re.compile(r"\$\{([A-Z][A-Z0-9_]{2,}):?-(\d+)\}")
    quoted = re.compile(r"'([^'\n]+)'|\"([^\"\n]+)\"")
    grep_block = False
    for i, line in enumerate(text.splitlines(), 1):
        m = assign.match(line)
        if m:
            found.append(new(path, i, m.group(1), int(m.group(2))))
        for d in default.finditer(line):
            found.append(new(path, i, d.group(1), int(d.group(2)), env=d.group(1)))
        if re.search(r"\bgrep\b[^|]*\s-\w*E", line):
            grep_block = True
        elif not re.match(r"\s*(-e\s|\|\||&&)", line) and not line.rstrip().endswith(
            "\\"
        ):
            grep_block = grep_block and line.rstrip().endswith("\\")
        if not (grep_block or re.search(r"\bgrep\b[^|]*\s-\w*E", line)):
            continue
        for q in quoted.finditer(line):
            pat = q.group(1) or q.group(2)
            if not re.search(r"[\[\](){}|]", pat):
                continue
            words = [w for w in re.findall(r"[a-z]{4,}", pat) if w not in STOP]
            for n in re.finditer(r"\{(\d+),(\d*)\}", pat):
                found.append(
                    new(
                        path,
                        i,
                        "grep -E {" + n.group(1) + "," + n.group(2) + "}",
                        int(n.group(1)),
                        stems=words[:4],
                        small_ok=True,
                        regex=True,
                    )
                )
            for alt in re.finditer(r"\(([a-z][\w-]+(?:\|[a-z][\w-]+)+)\)", pat):
                found.append(
                    new(
                        path,
                        i,
                        f"grep -E ({alt.group(1)})",
                        alt.group(1),
                        type="word list",
                        words=alt.group(1).split("|"),
                        regex=True,
                    )
                )
    return found


def docker_tunables(path: str, text: str) -> list[Tunable]:
    """EXPOSE in a Dockerfile and host:container port maps in compose files."""
    found = []
    lines = text.splitlines()
    for i, line in enumerate(lines, 1):
        m = re.match(r"^\s*EXPOSE\s+(\d+)\s*$", line)
        if m and path.split("/")[-1].startswith("Dockerfile"):
            found.append(
                new(
                    path,
                    i,
                    "EXPOSE",
                    int(m.group(1)),
                    stems=["port", "localhost"],
                    deploy=True,
                    type="port",
                )
            )
        p = re.match(r"^\s*-\s*[\"']?(\d{2,5}):(\d{2,5})[\"']?\s*$", line)
        if p and DEPLOY.search(path) and i > 1 and "ports" in "".join(lines[i - 3 : i]):
            found.append(
                new(
                    path,
                    i,
                    "ports",
                    int(p.group(2)),
                    stems=["port", "localhost"],
                    show_text=f'"{p.group(1)}:{p.group(2)}"',
                    deploy=True,
                    type="host:container port",
                )
            )
    return found


def cron_tunables(path: str, text: str) -> list[Tunable]:
    """GitHub Actions `- cron: "*/14 * * * *"` schedules (UTC)."""
    out = []
    stems = [*tokens(Path(path).stem), "cron", "schedule"]
    for i, line in enumerate(text.splitlines(), 1):
        m = re.match(r"^\s*-?\s*cron:\s*[\"']([^\"'\n]+)[\"']", line)
        if not m:
            continue
        expr = m.group(1).strip()
        t = new(path, i, "cron", expr, schedule=True, stems=stems)
        gap = cron_gap(expr)
        if gap:
            t["phrases"] = [phrase(gap, "minute")]
            t["show"] += f" (every {gap} min)"
        out.append(t)
    return out


def cron_gap(expr: str) -> int | None:
    """Minutes between runs when the hour field is * and the gaps are even."""
    fields = expr.split()
    if len(fields) != 5 or fields[1:] != ["*", "*", "*", "*"]:
        return None
    minute = fields[0]
    step = re.fullmatch(r"(?:\*|0)/(\d+)", minute)
    if step:
        n = int(step.group(1))
        return n if n and 60 % n == 0 else None
    if not re.fullmatch(r"\d+(?:,\d+)+", minute):
        return None
    mins = sorted(int(x) for x in minute.split(","))
    gaps = {b - a for a, b in pairwise(mins)}
    gaps.add(mins[0] + 60 - mins[-1])
    return gaps.pop() if len(gaps) == 1 else None


def css_tunables(path: str, text: str) -> list[Tunable]:
    """CSS custom properties: --accent: #a476ff;"""
    found = []
    for i, line in enumerate(text.splitlines(), 1):
        m = CSS_VAR.match(line)
        if not m:
            continue
        value = m.group(2).strip()
        if not re.search(r"[\d#]", value) or "var(" in value:
            continue
        t = new(path, i, m.group(1), value, leaf=m.group(1), css=True)
        t["show"], t["type"] = value, "css"
        found.append(t)
    return found


def collect(
    files: list[str], texts: dict[str, str], kinds: dict[str, str]
) -> list[Tunable]:
    out = []
    for f in files:
        if is_test(f) or re.search(
            r"(^|/)(seed|seeds|fixtures?|migrations|versions|locales?|i18n)(/|\.|_)", f
        ):
            continue
        p = Path(f)
        text = texts[f]
        kind = kinds[f]
        if p.suffix in CSS_EXT:
            out += css_tunables(f, text)
        if "/.github/workflows/" in "/" + f and p.suffix in (".yml", ".yaml"):
            out += cron_tunables(f, text)
        if kind == "py":
            out += py_tunables(f, text)
        elif kind == "code":
            out += js_tunables(f, text) + js_props(f, text)
        elif kind == "shell":
            out += shell_tunables(f, text)
        elif kind == "docker" or DEPLOY.search(f):
            out += docker_tunables(f, text)
        elif (
            p.suffix == ".json"
            and (JSON_HINT.search(f) or "/config/" in "/" + f)
            and not p.name.startswith(("package", "tsconfig"))
        ):
            leaves = json_tunables(f, text)
            if len(leaves) <= 120:
                out += leaves
        elif p.suffix == ".md" and ("/.claude/" in "/" + f or "/agents/" in "/" + f):
            out += front_tunables(f, text)
    seen = set()
    unique = []
    for t in sorted(out, key=lambda t: (t["path"], t["line"], t["name"])):
        key = (t["path"], t["line"], t["name"])
        if key not in seen:
            seen.add(key)
            unique.append(t)
    counts: dict[tuple[str, str], int] = {}
    for t in unique:
        if t.get("show_text"):
            t["show"] = t["show_text"]
        counts[(t["path"], t["name"])] = counts.get((t["path"], t["name"]), 0) + 1
    for t in unique:
        t["repeat"] = counts[(t["path"], t["name"])] > 1
    return unique


# ---------------------------------------------------------------- context


def word(term: str) -> re.Pattern[str]:
    if term.startswith("--"):
        return re.compile(r"(?<![\w-])" + re.escape(term) + r"(?![\w-])")
    numeric = bool(re.match(r"^-?[\d.,_ ]+%?$", term))
    left = (
        (r"(?<![\d.a-z])(?<![A-Za-z]-)" if numeric else r"(?<!\w)")
        if term[0].isalnum() or term[0] == "-"
        else ""
    )
    # "foreman-" is not a copy inside "foreman-preview-"
    plain_right = r"(?![\w]|\.\d)" if numeric else r"(?!\w)"
    right = plain_right if term[-1].isalnum() else r"(?![\w])"
    if not numeric and not re.search(r"[A-Za-z]", term) and len(term) > 1:
        # a pattern like "#,##0" or "0.00" is a copy only as a whole token,
        # not inside "+#,##0;-#,##0;0"
        left = r"(?<![^\s\"'`(=:,\[])"
        right = r"(?![^\s\"'`)\],;])"
    return re.compile(left + re.escape(term) + right)


def plain_word(name: str) -> bool:
    """A name that is also an ordinary word or acronym in prose: "SAST", "personal"."""
    return "_" not in name and (
        (name.isupper() and len(name) <= 5) or (name.islower() and name.isalpha())
    )


def quoted_word(term: str) -> re.Pattern[str]:
    """term only where it is marked as code: `term`, "term" or 'term'."""
    e = re.escape(term)
    return re.compile(rf"(?<=[`\"'.]){e}(?=[`\"'])|(?<=[`\"']){e}(?=[`\"'.])")


def py_scopes(text: str) -> dict[int, str]:
    """Line number -> enclosing Class.method or outer.inner name, for Python."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    scope: dict[int, str] = {}

    def visit(node: ast.AST, chain: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = [*chain, child.name]
                end = getattr(child, "end_lineno", child.lineno)
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                for ln in range(start, end + 1):
                    scope[ln] = ".".join(inner[-2:])
                visit(child, inner)
            else:
                visit(child, chain)

    visit(tree, [])
    return scope


def py_classes(text: str) -> set[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    return {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}


ClassInfo = tuple[list[str], dict[str, str], tuple[int, int]]


def py_class_info(text: str) -> dict[str, ClassInfo]:
    """Class -> (constructor params in order, param -> self attribute, line span)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    out: dict[str, ClassInfo] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        params: list[str] = []
        attrs: dict[str, str] = {}
        init = next(
            (
                b
                for b in node.body
                if isinstance(b, ast.FunctionDef) and b.name == "__init__"
            ),
            None,
        )
        if init is not None:
            params = [a.arg for a in init.args.args[1:]]
            for sub in ast.walk(init):
                if (
                    isinstance(sub, ast.Assign)
                    and isinstance(sub.value, ast.Name)
                    and sub.value.id in params
                ):
                    for tgt in sub.targets:
                        if isinstance(tgt, ast.Attribute):
                            attrs[sub.value.id] = tgt.attr
        else:
            params = [
                b.target.id
                for b in node.body
                if isinstance(b, ast.AnnAssign)
                and isinstance(b.target, ast.Name)
                and "ClassVar" not in ast.unparse(b.annotation)
            ]
        for p in params:
            attrs.setdefault(p, p)
        end = getattr(node, "end_lineno", node.lineno)
        out[node.name] = (params, attrs, (node.lineno, end))
    return out


def call_slot(prefix: str) -> tuple[str, int | str] | None:
    """For text ending inside a call, the callee and the argument index or keyword."""
    depth = 0
    commas = 0
    for k in range(len(prefix) - 1, -1, -1):
        ch = prefix[k]
        if ch in ")]}":
            depth += 1
        elif ch in "[{":
            if depth == 0:
                return None
            depth -= 1
        elif ch == "(":
            if depth == 0:
                fn = re.search(r"([A-Za-z_][\w.]*)\s*$", prefix[:k])
                if not fn:
                    return None
                inside = prefix[k + 1 :]
                kw = re.search(r"(?:^|,)\s*(\w+)\s*=\s*$", inside)
                return fn.group(1).split(".")[-1], kw.group(1) if kw else commas
            depth -= 1
        elif ch == "," and depth == 0:
            commas += 1
    return None


def js_scopes(text: str) -> dict[int, str]:
    """Line number -> enclosing function name, for JS-like files (brace count)."""
    scope: dict[int, str] = {}
    stack: list[list[Any]] = []
    depth = 0
    for i, line in enumerate(text.splitlines(), 1):
        m = JS_FN.match(line)
        code = JS_STRINGS.sub("", line)
        if m:
            stack.append([next(g for g in m.groups() if g), depth, False])
        if stack:
            scope[i] = ".".join(s[0] for s in stack[-2:])
        depth += code.count("{") - code.count("}")
        if stack and depth > stack[-1][1]:
            stack[-1][2] = True
        while stack and (
            (stack[-1][2] and depth <= stack[-1][1])
            or (not stack[-1][2] and code.rstrip().endswith(";"))
        ):
            stack.pop()
    return scope


def prose_spans(path: str, kind: str, text: str) -> Spans:
    """Per line, the column spans that are strings or comments (code files)."""
    spans: Spans = {}
    if kind == "py":
        middle = getattr(tokenize, "FSTRING_MIDDLE", -1)
        try:
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type not in (tokenize.STRING, tokenize.COMMENT, middle):
                    continue
                (r1, c1), (r2, c2) = tok.start, tok.end
                for r in range(r1, r2 + 1):
                    a = c1 if r == r1 else 0
                    b = c2 if r == r2 else 10**6
                    spans.setdefault(r, []).append((a, b))
        except (tokenize.TokenError, SyntaxError, IndentationError):
            return spans
        return spans
    if kind not in ("code", "shell", "docker"):
        return spans
    hash_comment = kind in ("shell", "docker")
    rx = (
        re.compile(r"'[^'\n]*'|\"(?:\\.|[^\"\\\n])*\"|(?:^|\s)#.*$")
        if hash_comment
        else JS_STRINGS
    )
    for i, line in enumerate(text.splitlines(), 1):
        s = line.lstrip()
        if not hash_comment and s.startswith(("*", "/*", "//")):
            spans[i] = [(0, 10**6)]
            continue
        out = []
        for m in rx.finditer(line):
            a = m.start()
            for e in re.finditer(r"\$\{[^{}]*\}", m.group()):
                out.append((a, m.start() + e.start()))
                a = m.start() + e.end()
            out.append((a, m.end()))
        spans[i] = out
    return spans


def in_spans(spans: list[tuple[int, int]], pos: int) -> bool:
    return any(a <= pos < b for a, b in spans)


def words_near(line: str, pos: int, dist: int = 4) -> list[str]:
    """Normalised words within dist words of the column pos (pos excluded)."""
    toks = list(WORD.finditer(line))
    idx = next((k for k, m in enumerate(toks) if m.end() > pos), len(toks))
    out = []
    for k in range(max(0, idx - dist), min(len(toks), idx + dist + 1)):
        m = toks[k]
        if m.start() <= pos < m.end() or m.group().replace(".", "").isdigit():
            continue
        out.append(norm(m.group()))
    return out


def line_words(text: str) -> set[str]:
    return {norm(m.group()) for m in WORD.finditer(text) if not m.group()[0].isdigit()}


def attached(prefix: str, suffix: str) -> list[str] | None:
    """Words a bare number in code is bound to; None when it is plainly another number.

    `if len(question) > 500` -> [question]; `deque(maxlen=60)` -> [maxlen];
    `recent_calls(60)` -> [recent, call]; `x[-60:]`, `H - 60`, `60px` -> None.
    """
    p = prefix.rstrip()
    s = suffix.lstrip()
    if re.match(r"(px|em|rem|vh|vw|ms|deg|fr|pt)\b", suffix) or suffix.startswith("%"):
        return None
    if re.search(r"[\w)\]]\s*[-+*/%]$", p) or re.match(r"[-+*/%]\s*[\w(]", s):
        return None  # arithmetic: an offset or a factor, not the setting
    if p.count("[") > p.count("]") and (
        p.endswith(("[", ":", "[-")) or s.startswith(":")
    ):
        return None  # a slice or an index
    seg = re.split(r"[,;{(]|\bif\b|\band\b|\bor\b|\breturn\b", p)[-1]
    if re.search(r"(==|!=|<=|>=|<|>|=|:|\+=|-=)$", p):
        return [norm(w.group()) for w in WORD.finditer(seg)]
    if p.endswith(("(", ",")):
        depth = 0
        for k in range(len(p) - 1, -1, -1):
            ch = p[k]
            if ch == ")":
                depth += 1
            elif ch == "(":
                if depth == 0:
                    fn = re.search(r"([\w.]+)\s*$", p[:k])
                    return tokens(fn.group(1).split(".")[-1]) if fn else []
                depth -= 1
        return []
    return []


def enough(matched: set[str], strict: bool) -> bool:
    """Is a set of name words strong evidence? Distinctive values need one word."""
    if not matched:
        return False
    if not strict:
        return True
    return len(matched) >= 2 or any(len(w) >= 5 for w in matched)


class Repo:
    """Everything about the repo that each row needs, read once."""

    def __init__(self, files: list[str]) -> None:
        self.files = files
        self.texts = {f: read(f) for f in files}
        self.lines = {f: self.texts[f].splitlines() for f in files}
        self.kinds = {f: file_kind(f, self.texts[f]) for f in files}
        self.scopes: dict[str, dict[int, str]] = {}
        self.classes: dict[str, set[str]] = {}
        self.class_info: dict[str, list[tuple[str, ClassInfo]]] = {}
        for f in files:
            if self.kinds[f] == "py":
                self.scopes[f] = py_scopes(self.texts[f])
                self.classes[f] = py_classes(self.texts[f])
                if not is_test(f):
                    for cname, info in py_class_info(self.texts[f]).items():
                        self.class_info.setdefault(cname, []).append((f, info))
            elif self.kinds[f] == "code":
                self.scopes[f] = js_scopes(self.texts[f])
        self.spans = {f: prose_spans(f, self.kinds[f], self.texts[f]) for f in files}
        self.defs: dict[str, dict[str, int]] = {"py": {}, "code": {}}
        for f in files:
            if self.kinds[f] in ("py", "code"):
                fam = self.defs[self.kinds[f]]
                for line in self.lines[f]:
                    m = DEF_RX.search(line)
                    if m:
                        name = next(g for g in m.groups() if g)
                        fam[name] = fam.get(name, 0) + 1
        self.found = collect(files, self.texts, self.kinds)
        self.def_lines = {
            (t["path"], t["line"] or t.get("jline", 0)) for t in self.found
        }
        self.owners: dict[str, set[str]] = {}
        for t in self.found:
            self.owners.setdefault(short_of(t), set()).add(t["path"])
        self.json_leaves: dict[str, int] = {}
        for t in self.found:
            if t.get("jpath"):
                self.json_leaves[t["leaf"]] = self.json_leaves.get(t["leaf"], 0) + 1
        self.test_fns: dict[str, dict[str, str]] = {}
        for f in files:
            if is_test(f) and f in self.scopes:
                bodies: dict[str, list[str]] = {}
                for i, line in enumerate(self.lines[f], 1):
                    fn = self.scopes[f].get(i)
                    if fn:
                        bodies.setdefault(fn, []).append(line)
                self.test_fns[f] = {k: "\n".join(v) for k, v in bodies.items()}
        self._fields: dict[str, int] | None = None
        self._own: dict[str, bool] = {}
        self._imports: dict[tuple[str, str], set[str]] = {}
        self.routes = self.read_routes()
        self._route_cache: dict[str, set[tuple[str, int]]] = {}
        self.overrides = self.read_overrides()
        self.config = self.read_config()

    def read_routes(self) -> dict[str, list[re.Pattern[str]]]:
        """Web handler function -> patterns for its URL as tests write it."""
        out: dict[str, list[re.Pattern[str]]] = {}
        deco = re.compile(
            r"^\s*@\w+\.(?:get|post|put|patch|delete|api_route|route)\(\s*[\"']([^\"']*)[\"']"
        )
        for f in self.files:
            if self.kinds[f] != "py" or is_test(f):
                continue
            pre = re.search(
                r"APIRouter\([^)]*prefix\s*=\s*[\"']([^\"']+)", self.texts[f]
            )
            prefix = pre.group(1) if pre else ""
            lines = self.lines[f]
            for i, line in enumerate(lines):
                m = deco.match(line)
                if not m:
                    continue
                for j in range(i + 1, min(i + 6, len(lines))):
                    d = re.match(r"^\s*(?:async\s+)?def\s+(\w+)", lines[j])
                    if d:
                        url = prefix + m.group(1)
                        if len(url) < 2:
                            break
                        parts = re.split(r"\{[^}]*\}", url)
                        body = r"[^/\"'?]+".join(re.escape(x) for x in parts)
                        out.setdefault(d.group(1), []).append(
                            re.compile(r"[\"']" + body + r"(?=[\"'?#])")
                        )
                        break
        return out

    def route_hits(self, fn: str) -> set[tuple[str, int]]:
        """Test lines that call the web route served by fn."""
        if fn not in self._route_cache:
            pats = self.routes.get(fn, [])
            self._route_cache[fn] = {
                (f, i)
                for f in self.files
                if pats and is_test(f) and self.kinds[f] == "py"
                for i, line in enumerate(self.lines[f], 1)
                if any(p.search(line) for p in pats)
            }
        return self._route_cache[fn]

    def quoted_hits(self, name: str) -> set[tuple[str, int]]:
        """Test lines that name a tool or handler as a string: "propose_salary"."""
        key = "\0" + name
        if key not in self._route_cache:
            rx = re.compile(rf"[\"']{re.escape(name)}[\"']")
            self._route_cache[key] = {
                (f, i)
                for f in self.files
                if is_test(f) and self.kinds[f] == "py" and name in self.texts[f]
                for i, line in enumerate(self.lines[f], 1)
                if rx.search(line)
            }
        return self._route_cache[key]

    def read_config(self) -> list[dict[str, str]]:
        try:
            data = json.loads(CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        rows = data.get("other_repos", []) if isinstance(data, dict) else []
        return [r for r in rows if isinstance(r, dict) and "note" in r]

    def read_overrides(self) -> dict[str, list[str]]:
        """Env var -> where a deploy file sets it, as `file:Ln` = value."""
        out: dict[str, list[str]] = {}
        for f in self.files:
            if not DEPLOY.search(f):
                continue
            lines = self.lines[f]
            for i, line in enumerate(lines):
                m = re.match(r"^\s*-?\s*key:\s*([A-Z][A-Z0-9_]{2,})\s*$", line)
                if m:
                    for j in range(i + 1, min(i + 4, len(lines))):
                        v = re.match(r"^\s*value:\s*(.+?)\s*$", lines[j])
                        if v:
                            spot = f"`{f}`:L{i + 1}-{j + 1} = {v.group(1)}"
                            out.setdefault(m.group(1), []).append(spot)
                            break
                        if re.match(r"^\s*-", lines[j]):
                            break
                    continue
                m = re.match(r"^\s*-?\s*([A-Z][A-Z0-9_]{2,})\s*[:=]\s*(.+?)\s*$", line)
                if m and not m.group(2).startswith("${"):
                    out.setdefault(m.group(1), []).append(
                        f"`{f}`:L{i + 1} = {m.group(2)}"
                    )
        return out

    def field_count(self, attr: str) -> int:
        """How many class bodies declare a field with this name."""
        if self._fields is None:
            self._fields = {}
            rx = re.compile(r"^\s+(\w+)\s*:\s*[\w\[\]|. ]+(?:=|$)", re.MULTILINE)
            for f in self.files:
                if self.kinds[f] == "py":
                    for name in set(rx.findall(self.texts[f])):
                        self._fields[name] = self._fields.get(name, 0) + 1
        return self._fields.get(attr, 0)

    def scope(self, f: str, i: int) -> str | None:
        return self.scopes.get(f, {}).get(i)

    def own_setting(self, low: str) -> bool:
        """Is this lower-case name declared as a setting of its own somewhere?

        A field (`max_attempts: int`), a data key or keyword with a literal
        (`"max_attempts": 2`, `max_attempts=3`) or a tracked tunable makes
        `max_attempts` its own setting, not a copy of `MAX_ATTEMPTS`.
        """
        if low not in self._own:
            rx = re.compile(
                rf"[\"']{re.escape(low)}[\"']\s*:\s*"
                r"(?:-?\d|[\"']|(?:true|false|null|True|False|None)\b)"
                rf"|(?<![\w.]){re.escape(low)}\s*=\s*-?\d"
            )
            self._own[low] = (
                self.field_count(low) > 0
                or any(low in (o.get("attr"), o.get("leaf")) for o in self.found)
                or any(
                    low in self.texts[f] and rx.search(self.texts[f])
                    for f in self.files
                )
            )
        return self._own[low]

    def exporters(self, stem: str, name: str) -> set[str]:
        """The owner module and modules that re-export NAME from it."""
        key = ("\0x", stem + "." + name)
        if key not in self._imports:
            out = {stem}
            rx = re.compile(
                rf"\bfrom\s+[\w.]*\b{re.escape(stem)}\s+import\s+"
                rf"(?:\((?:[^()#]|#[^\n]*)*?\b{re.escape(name)}\b"
                rf"|[^\n]*\b{re.escape(name)}\b)"
            )
            for f in self.files:
                text = self.texts[f]
                if (
                    self.kinds[f] == "py"
                    and not is_test(f)
                    and name in text
                    and rx.search(text)
                ):
                    out.add(module_of_path(f))
            self._imports[key] = out
        return self._imports[key]

    def imported_from(self, f: str, name: str) -> set[str]:
        """Last part of each module a Python file imports NAME from."""
        key = ("\0f" + f, name)
        if key not in self._imports:
            rx = re.compile(
                r"\bfrom\s+([\w.]+)\s+import\s+"
                rf"(?:\((?:[^()#]|#[^\n]*)*?\b{re.escape(name)}\b"
                rf"|[^\n]*\b{re.escape(name)}\b)"
            )
            self._imports[key] = {
                m.group(1).rsplit(".", 1)[-1] for m in rx.finditer(self.texts[f])
            }
        return self._imports[key]

    def import_names(self, f: str, module: str) -> set[str]:
        """Names a file uses for `module`: itself, `import a.module as m`, etc."""
        key = (f, module)
        if key not in self._imports:
            out = {module}
            e = re.escape(module)
            text = self.texts[f]
            for m in re.finditer(
                rf"\bimport\s+(?:[\w.]+\.)?{e}\s+as\s+(\w+)"
                rf"|\bfrom\s+[\w.]+\s+import\s+[^\n]*?\b{e}\s+as\s+(\w+)",
                text,
            ):
                out.add(m.group(1) or m.group(2))
            self._imports[key] = out
        return self._imports[key]


def module_of_path(path: str) -> str:
    """Import name of a Python file: `pkg/readers/__init__.py` -> `readers`."""
    p = Path(path)
    return p.parent.name if p.stem == "__init__" and p.parent.name else p.stem


def short_of(t: Tunable) -> str:
    return str(t.get("attr") or t.get("leaf") or t["name"].rsplit(".", 1)[-1])


# ---------------------------------------------------------------- one row


class Row:
    """Finds the readers, tests and copies of one tunable."""

    def __init__(self, t: Tunable, repo: Repo) -> None:
        self.t = t
        self.repo = repo
        self.short = short_of(t)
        self.readers: dict[str, int] = {}
        self.tests_use: dict[str, int] = {}
        self.tests_pin: dict[str, int] = {}
        self.tests_own: dict[str, int] = {}
        self.via_tests: dict[str, int] = {}
        self.via_code: dict[str, int] = {}
        self.docs: dict[str, list[int]] = {}
        self.copies: dict[str, list[int]] = {}
        self.mentions: dict[str, list[int]] = {}
        self.copy_readers: dict[str, int] = {}
        self.text_mentions: dict[str, list[int]] = {}
        self.history: dict[str, list[int]] = {}
        self.methods: set[str] = set()
        self.module_of: dict[str, str] = {}
        self.fixtures: dict[str, list[int]] = {}
        self.fixture_min: int | None = None
        self.called: set[str] = set()
        jpath = t.get("jpath")
        if t.get("stems") is not None:
            self.stems = list(t["stems"])
        elif t.get("front"):
            self.stems = tokens(Path(t["path"]).stem)
        elif jpath:
            self.stems = tokens(jpath[-1])
        else:
            self.stems = tokens(self.short)
        self.anchors = (
            [w for k in jpath[:-1] for w in tokens(k)]
            if jpath and len(jpath) > 1
            else []
        )
        self.strict = not distinctive(
            t["value"] if t["value"] is not None else t.get("num")
        )
        self.name_rx = self.name_patterns()
        low = t["name"].lower()
        self.low_rx = (
            re.compile(rf"[\"']{low}[\"']\s*:|\.{low}\b|\[[\"']{low}[\"']\]")
            if UPPER.match(t["name"])
            and "_" in low
            and len(low) >= 6
            and not t.get("inline")
            and not t.get("env")
            and not repo.own_setting(low)
            else None
        )  # a lower-case name that is its own setting elsewhere is another tunable
        value = t["value"] if t["value"] is not None else t.get("num")
        spellings = needles(value) if value is not None else expr_needles(t["show"])
        if t.get("small_ok") and not spellings and isinstance(value, (int, float)):
            spellings = [str(value)]
        if t.get("words"):
            spellings = []
        self.value_rx = [word(s) for s in spellings]
        self.edge_rx: list[re.Pattern[str]] = []
        self.edge_values: list[int] = []
        if (
            isinstance(value, int)
            and not isinstance(value, bool)
            and value >= 10
            and (
                t.get("length_field")
                or re.search(r"max|min|limit|cap", t["name"], re.IGNORECASE)
            )
        ):
            self.edge_values = [value - 1, value + 1]
            self.edge_rx = [
                re.compile(rf"[\"']\s*\*\s*{v}(?!\d)") for v in self.edge_values
            ]
        self.unit_rx = [re.compile(p, re.IGNORECASE) for p in unit_phrases(t)]
        self.quick = sorted(set(spellings) | self.quick_names())
        self.unit_quick = [
            w for w in ("year", "week", "day", "hour", "minute", "char") if self.unit_rx
        ]

    # --- name patterns

    def quick_names(self) -> set[str]:
        t = self.t
        out = {self.short}
        for k in ("env", "alias"):
            if t.get(k):
                out.add(t[k])
        if t.get("words"):
            out.add(t["words"][0])
        if t.get("jpath") and len(t["jpath"]) > 1:
            out.add(t["jpath"][-2])
        if UPPER.match(t["name"]) and not t.get("inline"):
            out.add(t["name"].lower())
        return out

    def name_patterns(self) -> list[re.Pattern[str]]:
        t = self.t
        if (
            t.get("front")
            or t.get("inline")
            or t.get("regex")
            or t.get("deploy")
            or t.get("schedule")
        ):
            return []
        if t.get("attr"):
            return [
                re.compile(
                    rf"(?<![\w$])(?:\w+|\))\s*\.\s*{re.escape(t['attr'])}\b(?!\s*\()"
                )
            ]
        if t.get("jpath"):
            leaf = t["jpath"][-1]
            specific = ("_" in leaf or len(leaf) >= 10) and self.repo.json_leaves.get(
                leaf, 0
            ) == 1
            q = rf"[\"']{re.escape(leaf)}[\"']"
            if specific:
                return [
                    re.compile(q),
                    re.compile(rf"\.{re.escape(leaf)}\b(?!\s*\()"),
                    re.compile(rf"\b{re.escape(leaf)}\s*=(?!=)"),
                ]
            if len(t["jpath"]) < 2:
                return [re.compile(rf"\[\s*{q}\s*\]")]
            parent = re.escape(t["jpath"][-2])
            return [
                re.compile(
                    rf"[\"']{parent}[\"']\s*\]\s*(?:\[\s*{q}\s*\]|\.get\(\s*{q})"
                ),
                re.compile(
                    rf"[\"']{parent}[\"']\s*\]\s*(?:\[\s*[A-Za-z_]|\.get\(\s*[A-Za-z_])"
                ),
            ]
        if (
            t.get("leaf")
            and not t.get("css")
            and not t.get("front")
            and (self.repo.kinds.get(t["path"]) == "code")
        ):
            leaf = re.escape(t["leaf"])
            if t.get("jparent"):
                return [re.compile(rf"\b{re.escape(t['jparent'])}\??\.{leaf}\b")]
            return [re.compile(rf"\.{leaf}\b"), re.compile(rf"(?<![\w.]){leaf}\b")]
        names = {self.short}
        if t.get("env"):
            names.add(t["env"])
        if t.get("alias"):
            names.add(t["alias"])
        return [word(n) for n in sorted(names)]

    def json_alias_rx(self, f: str) -> list[re.Pattern[str]]:
        """var["leaf"] where var = something["parent"] in the same file."""
        jpath = self.t.get("jpath")
        if not jpath or len(jpath) < 2:
            return []
        parent = re.escape(jpath[-2])
        leaf = re.escape(jpath[-1])
        names = set(
            re.findall(
                rf"^\s*(\w+)\s*=\s*[^\n]*\[\s*[\"']{parent}[\"']\s*\]\s*$",
                self.repo.texts[f],
                re.MULTILINE,
            )
        )
        return [
            re.compile(
                rf"\b{re.escape(n)}\s*(?:\[\s*(?:[\"']{leaf}[\"']|[A-Za-z_])"
                rf"|\.get\(\s*(?:[\"']{leaf}[\"']|[A-Za-z_]))"
            )
            for n in sorted(names)
        ]

    def env_docs_rx(self) -> list[re.Pattern[str]]:
        out = []
        for k in ("env", "alias"):
            v = self.t.get(k)
            if v and self.t.get("attr"):
                out.append(word(v))
        return out

    # --- scanning

    def scan(self) -> None:
        t, repo = self.t, self.repo
        for f in repo.files:
            text = repo.texts[f]
            if not any(
                q in text for q in [*self.quick, *map(str, self.edge_values)]
            ) and not (
                self.unit_rx and any(w in text.lower() for w in self.unit_quick)
            ):
                continue
            self.scan_file(f)
        if t.get("length_field"):
            self.scan_fixtures()
        self.scan_via()
        self.scan_own_copies()

    def js_leaf_skip(self, f: str, line: str) -> bool:
        """A JS prop is read by JS only; outside its own file, only as obj.prop."""
        t = self.t
        if not (t.get("leaf") and self.repo.kinds.get(t["path"]) == "code"):
            return False
        if t.get("css") or t.get("front"):
            return False
        if self.repo.kinds[f] != "code":
            return True
        if f != t["path"] and not t.get("jparent"):
            return not re.search(rf"\.{re.escape(t['leaf'])}\b", line)
        return False

    def rival_skip(self, f: str, line: str) -> bool:
        rivals = self.repo.owners.get(self.short, set()) - {self.t["path"]}
        stem = Path(self.t["path"]).stem
        if self.t.get("attr") or self.t.get("jpath"):
            return False
        if f in rivals and not re.search(
            rf"\b{re.escape(stem)}\.{re.escape(self.short)}\b", line
        ):
            return True  # that file defines its own name
        rival_stems = {Path(r).stem for r in rivals} - {stem}
        qual = re.findall(rf"\b(\w+)\.{re.escape(self.short)}\b", line)
        return bool(qual) and all(q in rival_stems for q in qual)

    def foreign_symbol(self, f: str, line: str) -> bool:
        """`office_store.MAX_ATTEMPTS` is ours; `escalation.MAX_ATTEMPTS` is not.

        For an UPPER name owned by a Python file, a mention in Python or prose
        is another symbol when it is qualified by another module, imported from
        another module, or given another literal value (`MAX_ATTEMPTS = 6`).
        """
        t = self.t
        if (
            t.get("attr")
            or t.get("jpath")
            or t.get("inline")
            or not UPPER.match(self.short)
            or self.repo.kinds.get(t["path"]) != "py"
            or self.repo.kinds[f] not in ("py", "doc")
            or f == t["path"]
        ):
            return False
        name = re.escape(self.short)
        stems = self.repo.exporters(module_of_path(t["path"]), self.short)
        ours = {"self", "cls"}
        for stem in stems:
            ours |= self.repo.import_names(f, stem)
        quals = re.findall(rf"\b(\w+)\.{name}\b", line)
        if quals and not set(quals) & ours:
            return True
        src = re.search(rf"\bfrom\s+([\w.]+)\s+import\b[^\n]*\b{name}\b", line)
        if src and src.group(1).rsplit(".", 1)[-1] not in stems:
            return True
        if not quals and self.repo.kinds[f] == "py":
            froms = self.repo.imported_from(f, self.short)
            if froms and not froms & stems:
                return True  # this file uses another module's NAME
        mine = num_of(t["value"])
        for m in re.finditer(
            rf"(?<![\w.]){name}\s*(?::\s*[\w\[\]., |]+?)?\s*==?\s*"
            r"(-?\d[\d_]*(?:\.\d+)?|\"[^\"\n]*\"|'[^'\n]*')",
            line,
        ):
            lit = m.group(1)
            if lit[0] in "\"'":
                if not isinstance(t["value"], str) or lit[1:-1] != t["value"]:
                    return True
            elif mine is None or float(lit.replace("_", "")) != mine:
                return True
        return False

    def is_def_line(self, f: str, i: int, line: str) -> bool:
        t = self.t
        if f == t["path"] and i == (t["line"] or t.get("jline")):
            return True
        if t.get("jpath") and f == t["path"]:
            return True
        if t.get("leaf") and not t.get("jpath"):
            short = re.escape(self.short)
            if re.search(
                rf"^\s*['\"]?{short}['\"]?\??\s*[:=]\s*(-?\d|['\"]-?\d|number|string|boolean)",
                line,
            ):
                return True  # a sibling definition or type declaration
        return bool(
            t.get("css") and re.search(rf"^\s*{re.escape(self.short)}\s*:", line)
        )

    def owner_lines(self, f: str, i: int) -> bool:
        """Is line i inside the owner class of a field (its own definitions)?"""
        cls = self.t.get("owner_cls")
        return (
            bool(cls) and f == self.t["path"] and (self.repo.scope(f, i) or "") == cls
        )

    def scan_file(self, f: str) -> None:
        t, repo = self.t, self.repo
        if HISTORY.search(f):
            self.scan_history(f)
            return
        kind = repo.kinds[f]
        ext = ext_of(f)
        doc = kind == "doc" or ext in DOC_EXT
        test = is_test(f)
        names = self.name_rx + self.json_alias_rx(f) if kind in ("py", "code") else []
        if not names and (doc or kind in ("shell", "docker", "ui")):
            names = self.doc_name_rx()
        lines = repo.lines[f]
        quick = self.quick + [str(v) for v in self.edge_values]
        for i, line in enumerate(lines, 1):
            if not any(q in line for q in quick) and not (
                self.unit_quick and any(w in line.lower() for w in self.unit_quick)
            ):
                continue
            if self.is_def_line(f, i, line):
                continue
            if t.get("front"):
                self.front_mention(f, i, line)
            if t.get("words"):
                self.word_list(f, i, line)
                continue
            if (
                self.low_rx
                and self.low_rx.search(line)
                and f != t["path"]
                and (
                    isinstance(t["value"], (tuple, list))
                    or not doc
                    or any(r.search(line) for r in self.value_rx)
                    or (
                        num_of(t["value"]) is not None
                        and re.search(
                            rf"(?<![\d.]){re.escape(t['show'])}(?![\d.])", line
                        )
                    )
                )
            ):
                if doc:
                    self.copies.setdefault(f, []).append(i)
                elif test:
                    fn = repo.scope(f, i)
                    key = f"{f}::{fn}" if fn else f
                    self.tests_use[key] = self.tests_use.get(key, 0) + 1
                else:
                    fn = repo.scope(f, i)
                    key = f"{f}::{fn}" if fn else f
                    self.copy_readers[key] = self.copy_readers.get(key, 0) + 1
                continue
            if names and any(r.search(line) for r in names):
                if (
                    self.owner_lines(f, i)
                    or self.rival_skip(f, line)
                    or self.foreign_symbol(f, line)
                ):
                    continue
                if self.js_leaf_skip(f, line):
                    continue
                if t.get("attr") and not self.attr_ok(f, i, line):
                    continue
                spans = repo.spans.get(f, {}).get(i, [])
                if (
                    not t.get("jpath")
                    and kind in ("py", "code")
                    and spans
                    and all(
                        in_spans(spans, m.start())
                        for r in names
                        for m in r.finditer(line)
                    )
                ):
                    self.text_mentions.setdefault(f, []).append(i)
                    continue
                self.add_name_hit(f, i, line, test, doc)
                continue
            if (f, i) in repo.def_lines:
                continue  # another tunable's own definition: a twin, not a copy
            self.value_hit(f, i, line, test, doc, kind)

    def scan_history(self, f: str) -> None:
        """Logs and done plans: listed apart, since they record what was true then."""
        names = self.doc_name_rx()
        for i, line in enumerate(self.repo.lines[f], 1):
            if names and any(r.search(line) for r in names):
                self.history.setdefault(f, []).append(i)
                continue
            for r in [*self.value_rx, *self.unit_rx]:
                m = r.search(line)
                if m and self.copy_ok(
                    f, i, line, m.start(), r in self.unit_rx, False, True, "doc"
                ):
                    self.history.setdefault(f, []).append(i)
                    break

    def doc_name_rx(self) -> list[re.Pattern[str]]:
        t = self.t
        if (
            t.get("front")
            or t.get("inline")
            or t.get("regex")
            or t.get("deploy")
            or t.get("schedule")
        ):
            return []
        if t.get("attr"):
            return self.env_docs_rx() or self.name_rx
        if t.get("jpath"):
            leaf = t["jpath"][-1]
            if ("_" in leaf or len(leaf) >= 10) and self.repo.json_leaves.get(
                leaf, 0
            ) == 1:
                return [word(leaf)]
            if len(t["jpath"]) < 2:
                return [quoted_word(leaf)]  # a bare "personal" is just a word
            return [word(".".join(t["jpath"][-2:]))]
        return (
            [
                quoted_word(n) if plain_word(n) else r
                for n, r in zip(self.doc_names(), self.name_rx, strict=False)
            ]
            if len(self.doc_names()) == len(self.name_rx)
            else self.name_rx
        )

    def doc_names(self) -> list[str]:
        t = self.t
        names = {self.short}
        if t.get("env"):
            names.add(t["env"])
        if t.get("alias"):
            names.add(t["alias"])
        return sorted(names)

    def attr_ok(self, f: str, i: int, line: str) -> bool:
        """For a field shared by several classes, the receiver must look like ours."""
        attr = self.t["attr"]
        others = [
            o
            for o in self.repo.found
            if o.get("attr") == attr and o.get("owner_cls") != self.t.get("owner_cls")
        ]
        if not others and self.repo.field_count(attr) <= 1:
            return True
        cls = str(self.t.get("owner_cls") or "")
        hints = {"settings", "config", "cfg", "conf", *tokens(cls), cls.lower()}
        for m in re.finditer(rf"(\w+|\))\s*\.\s*{re.escape(attr)}\b", line):
            recv = m.group(1).lower()
            if recv == ")" or any(h and h in recv for h in hints):
                return True
            if recv == "self" and f == self.t["path"]:
                return True
        return False

    def add_name_hit(self, f: str, i: int, line: str, test: bool, doc: bool) -> None:
        kind = self.repo.kinds[f]
        if not test and not doc and kind in ("py", "code"):
            self.called.update(re.findall(r"\b([A-Z][a-z]\w{4,})\s*\(", line))
        fn = self.repo.scope(f, i)
        if test:
            key = f"{f}::{fn}" if fn else f
            self.tests_use[key] = self.tests_use.get(key, 0) + 1
        elif doc or (kind in ("shell", "docker", "ui") and not fn):
            if DEPLOY.search(f) and self.t.get("env"):
                return  # listed under overrides
            self.docs.setdefault(f, []).append(i)
        else:
            key = f"{f}::{fn}" if fn else f
            self.readers[key] = self.readers.get(key, 0) + 1
            if kind == "py":
                self.follow_constructor(line)

    def follow_constructor(self, line: str) -> None:
        """One hop: settings.x passed to Budget(...) -> the methods reading self.x."""
        for r in self.name_rx:
            for m in r.finditer(line):
                slot = call_slot(line[: m.start()])
                if slot is None:
                    continue
                fn, arg = slot
                found = self.repo.class_info.get(fn, [])
                if len(found) != 1:
                    continue
                f, (params, attrs, (a, b)) = found[0]
                param = (
                    params[arg] if isinstance(arg, int) and arg < len(params) else arg
                )
                if not isinstance(param, str) or param not in attrs:
                    continue
                rx = re.compile(rf"\bself\.{re.escape(attrs[param])}\b")
                for i in range(a, b + 1):
                    text = self.repo.lines[f][i - 1]
                    if rx.search(text) and not re.search(
                        rf"\bself\.{re.escape(attrs[param])}\s*=[^=]", text
                    ):
                        scope = self.repo.scope(f, i)
                        if scope and scope != fn:
                            key = f"{f}::{scope}"
                            self.readers[key] = self.readers.get(key, 0) + 1

    def front_mention(self, f: str, i: int, line: str) -> None:
        if not f.endswith(".md") or f == self.t["path"]:
            return
        if FRONT_NUM.match(line):
            return
        if re.search(rf"(?<![\w-]){re.escape(self.short)}(?![\w-])", line):
            self.mentions.setdefault(f, []).append(i)

    def word_list(self, f: str, i: int, line: str) -> None:
        words = self.t["words"]
        if f == self.t["path"] and i == self.t["line"]:
            return
        if "|".join(words) in line:
            return
        if all(re.search(rf"\b{re.escape(w)}\b", line) for w in words):
            if is_test(f):
                fn = self.repo.scope(f, i)
                key = f"{f}::{fn}" if fn else f
                self.tests_pin[key] = self.tests_pin.get(key, 0) + 1
            else:
                self.copies.setdefault(f, []).append(i)

    def value_hit(
        self, f: str, i: int, line: str, test: bool, doc: bool, kind: str
    ) -> None:
        t = self.t
        hits = [(m.start(), False) for r in self.value_rx for m in r.finditer(line)]
        if test:
            hits += [
                (m.end() - 1, True) for r in self.edge_rx for m in r.finditer(line)
            ]
        hits += [(m.start(), True) for r in self.unit_rx for m in r.finditer(line)]
        if not hits:
            return
        same_file = f == t["path"]
        if (
            t.get("inline")
            and not (same_file and self.repo.scope(f, i) == t["inline"])
            and not test
        ):
            return  # an inline literal's copies live in its own function
        if DEPLOY.search(f) and t.get("env"):
            near = "\n".join(self.repo.lines[f][max(0, i - 4) : i])
            if re.search(rf"\b{re.escape(t['env'])}\b", near):
                return  # the override itself, listed under overrides
        hits = [
            (pos, unit)
            for pos, unit in hits
            if unit
            or not (
                re.search(r"\d[-/]$", line[max(0, pos - 2) : pos])
                or re.match(r"\d+[-/]\d", line[pos:])
            )
        ]  # a piece of a date like 2026-02-15 is not the value
        own_kind = repo_kind = self.repo.kinds.get(t["path"])
        if (
            test
            and repo_kind in ("py", "code")
            and kind in ("py", "code")
            and kind != own_kind
        ):
            return  # a test in another language checks its own copy
        for pos, unit in sorted(hits):
            if test:
                if self.test_value_ok(f, i, line, pos, unit) and self.test_context(
                    f, i
                ):
                    fn = self.repo.scope(f, i)
                    key = f"{f}::{fn}" if fn else f
                    self.tests_pin[key] = self.tests_pin.get(key, 0) + 1
                return
            if self.copy_ok(f, i, line, pos, unit, same_file, doc, kind):
                self.copies.setdefault(f, []).append(i)
                return

    def context_words(self, f: str, i: int, span: int) -> set[str]:
        lines = self.repo.lines[f]
        out: set[str] = set()
        for k in range(max(0, i - 1 - span), min(len(lines), i + span)):
            out |= line_words(lines[k])
        return out

    def copy_ok(
        self,
        f: str,
        i: int,
        line: str,
        pos: int,
        unit: bool,
        same_file: bool,
        doc: bool,
        kind: str,
    ) -> bool:
        anchors = set(self.anchors)
        stems = set(self.stems) | anchors
        spans = self.repo.spans.get(f, {}).get(i, [])
        prose = doc or kind == "ui" or in_spans(spans, pos)
        ext = ext_of(f)
        if self.t.get("css"):
            return False  # colours have their own index; values elsewhere are not reads
        key = re.match(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]{2,})\s*[=:]", line)
        if (
            key
            and ext in STRUCT_EXT
            and key.group(1)
            not in {
                self.t.get("env"),
                self.t["name"],
            }
        ):
            return False  # another env setting that happens to share the value
        if ext == ".css" or (kind == "ui" and self.in_style(f, i)):
            return False  # style sheets: sizes and offsets, not settings
        after = line[pos:]
        if (
            not unit
            and re.match(
                r"-?[\d.,_]+\s?(px|em|rem|vh|vw|ms|deg|fr|pt)\b|-?[\d.,_]+%", after
            )
            and "%" not in "".join(self.quick)
        ):
            return False
        if same_file and not self.near_owner(f, i):
            same_file = False
        small = num_of(self.t["value"])
        if small is not None and abs(small) < 10 and not unit:
            in_ui = ext in UI_EXT and any(
                m.start(2) <= pos < m.end(2) + 1 for m in ATTR.finditer(line)
            )
            close = set(words_near(line, pos, 3))
            sized = bool(self.t.get("length_field")) and bool(
                close & {"length", "len", "character", "char"}
            )
            if not in_ui and not (sized and close & (stems | {"length"})):
                return False  # a digit below 10 in text is almost never this setting
        if anchors and not (anchors & self.context_words(f, i, 1)):
            return False  # a JSON leaf needs its parent key's word nearby
        if not prose:
            words = attached(line[:pos], line[pos:])
            if words is None:
                return False
            if same_file and set(words) & stems:
                return True
            got = set(words) & stems
            if not got and not self.strict:
                return False
            if not got and words:
                return False  # bound to another name: String(20), sleep(60)
            if not got:
                got = set(words_near(line, pos)) & stems
            return enough(got, True)
        if same_file and (unit or prose):
            return True
        if prose and not unit and self.is_length() and not self.length_words(line, pos):
            return False  # a length limit's copy says "500 characters" or "max 500"
        if ext in UI_EXT:
            attr_hit = any(
                m.start(2) <= pos < m.end(2) + 1 for m in ATTR.finditer(line)
            )
            if attr_hit:
                ctx = line_words(line) | self.context_words(f, i, 2)
                fn_words = {w for k in self.readers for w in tokens(k.split("::")[-1])}
                return enough((ctx & stems) | (line_words(line) & fn_words), True)
        if unit:
            ctx = line_words(line)
            if kind == "ui":
                ctx |= self.context_words(f, i, 4)
            return enough(ctx & stems, False)
        near = set(words_near(line, pos)) & stems
        if not near and kind == "ui":
            near = self.context_words(f, i, 4) & stems
        elif not near and (ext in STRUCT_EXT or kind in ("shell", "docker")):
            near = self.context_words(f, i, 1) & stems
        elif not near and kind in ("py", "code"):
            nxt = self.repo.lines[f][i] if i < len(self.repo.lines[f]) else ""
            if DEF_RX.search(nxt) and line.lstrip().startswith(("#", "//")):
                near = line_words(nxt) & stems  # a comment above the function
        return enough(near, self.strict)

    def in_style(self, f: str, i: int) -> bool:
        """Is line i of an HTML-like file inside a <style> block or style="..."?"""
        lines = self.repo.lines[f]
        if "style=" in lines[i - 1]:
            return True
        for k in range(i - 1, max(-1, i - 400), -1):
            if "</style>" in lines[k] and k != i - 1:
                return False
            if "<style" in lines[k]:
                return True
        return False

    def near_owner(self, f: str, i: int) -> bool:
        """Same file and close by: within 25 lines of the definition or same scope."""
        t = self.t
        line = t["line"] or t.get("jline") or 0
        if abs(i - line) <= 25:
            return True
        own = self.repo.scope(f, line) if line else None
        return bool(own) and self.repo.scope(f, i) == own

    def is_length(self) -> bool:
        return bool(self.t.get("length_field")) or measure(self.short) == "length"

    def length_words(self, line: str, pos: int) -> bool:
        toks = [m for m in WORD.finditer(line)]
        idx = next((k for k, m in enumerate(toks) if m.end() > pos), len(toks))
        after = {norm(m.group()) for m in toks[idx + 1 : idx + 3]}
        before = {norm(m.group()) for m in toks[max(0, idx - 3) : idx]}
        units = {
            "character",
            "char",
            "letter",
            "byte",
            "kb",
            "mb",
            "gb",
            "long",
            "digit",
        }
        limits = {"length", "len", "maxlength", "minlength", "max", "limit", "most"}
        return bool(after & units or before & limits)

    def test_value_ok(self, f: str, i: int, line: str, pos: int, unit: bool) -> bool:
        """A literal in a test that plausibly stands for this value."""
        stems = set(self.stems) | set(self.anchors)
        if unit:
            return True
        if in_spans(self.repo.spans.get(f, {}).get(i, []), pos) or self.repo.kinds[
            f
        ] not in ("py", "code"):
            near = set(words_near(line, pos)) & stems
            return enough(near, self.strict) or (
                not self.strict
                and bool(re.search(r"[\"']", line[max(0, pos - 2) : pos]))
            )
        prefix, suffix = line[:pos], line[pos:]
        if re.search(r"[\"']\s*\*\s*$", prefix) or re.match(
            r"\d+\s*\*\s*[\"']", suffix
        ):
            return True  # "x" * 500: a string of exactly that length
        words = attached(prefix, suffix)
        if words is None:
            return False
        if set(words) & (set(self.stems) | set(self.anchors)):
            return True
        return not self.strict and bool(words) and words[0] not in {"range", "sleep"}

    def test_context(self, f: str, i: int) -> bool:
        fn = self.repo.scope(f, i)
        body = self.repo.test_fns.get(f, {}).get(fn or "", "") if fn else ""
        ctx = (
            line_words(fn or "")
            | line_words(body)
            | line_words(self.repo.lines[f][i - 1])
        )
        stems = set(self.stems) | set(self.anchors)
        if enough(ctx & stems, self.strict):
            return True
        reader_fns = {k.split("::")[-1].split(".")[-1] for k in self.readers}
        return any(re.search(rf"\b{re.escape(r)}\b", body) for r in reader_fns if r)

    def scan_fixtures(self) -> None:
        """Test data that sends a length-limited field: breaks if the limit moves."""
        field = re.escape(self.t["length_field"])
        if self.t.get("inline"):
            return
        rx = re.compile(
            rf"[\"']{field}[\"']\s*:\s*[\"']([^\"'\n]*)[\"']|\b{field}\s*=\s*[\"']([^\"'\n]*)[\"']"
        )
        for f in self.repo.files:
            if not is_test(f) or self.t["length_field"] not in self.repo.texts[f]:
                continue
            for i, line in enumerate(self.repo.lines[f], 1):
                for m in rx.finditer(line):
                    val = m.group(1) if m.group(1) is not None else m.group(2)
                    self.fixtures.setdefault(f, []).append(i)
                    n = len(val)
                    self.fixture_min = (
                        n if self.fixture_min is None else min(n, self.fixture_min)
                    )
                    break

    def via_names(self, fam: str) -> list[str]:
        """Reader functions, in one language family, worth following to callers."""
        defs = self.repo.defs[fam]
        out = set()
        for k in self.readers:
            if "::" not in k:
                continue
            f, fn = k.split("::", 1)
            if self.repo.kinds.get(f) != fam:
                continue
            parts = fn.split(" ")[0].split(".")
            classes = self.repo.classes.get(f, set())
            for k2 in range(len(parts) - 1, -1, -1):
                p = parts[k2]
                if p in classes and p != parts[-1]:
                    continue
                if len(p) >= 4 and p not in GENERIC_FN and defs.get(p, 0) == 1:
                    out.add(p)
                    if (k2 > 0 and parts[k2 - 1] in classes) or fam == "code":
                        self.methods.add(p)
                    else:
                        self.module_of[p] = Path(f).stem
                    break
        if fam == "py":
            out |= {
                c for c in self.called if defs.get(c, 0) == 1 and c not in GENERIC_FN
            }
        if self.t.get("inline") and fam == "py":
            chain = str(self.t["inline"]).split(".")
            last = chain[-1]
            classes = self.repo.classes.get(self.t["path"], set())
            if last not in GENERIC_FN and len(chain) > 1 and chain[0] in classes:
                out.add(last)
                self.methods.add(last)
            elif last not in GENERIC_FN and defs.get(last, 0) == 1:
                out.add(last)
        return sorted(out)

    def qualified_generic(self) -> list[re.Pattern[str]]:
        """Calls like office_claude.run( for readers with generic names."""
        out = []
        for k in sorted(self.readers):
            if "::" not in k:
                continue
            f, fn = k.split("::", 1)
            last = fn.split(".")[-1]
            fam = self.repo.defs.get(self.repo.kinds.get(f, ""), {})
            if "." in fn or (last not in GENERIC_FN and fam.get(last, 0) == 1):
                continue
            mod = Path(f).stem
            out.append(re.compile(rf"\b{re.escape(mod)}\.{re.escape(last)}\s*\("))
        return out

    def scan_via(self) -> None:
        for fam in ("py", "code"):
            self.scan_via_family(fam)
        # test helpers (non-test functions in test files) pass their hits on
        for bucket in (self.tests_use, self.tests_pin, self.via_tests):
            helpers = [
                k
                for k in bucket
                if "::" in k and not k.split("::")[1].split(".")[-1].startswith("test")
            ]
            for k in helpers:
                f, helper = k.split("::", 1)
                head = helper.split(".")[0]
                name = (
                    head
                    if head[:1].isupper() or head.startswith("_")
                    else helper.split(".")[-1]
                )
                for fn, body in self.repo.test_fns.get(f, {}).items():
                    if (
                        fn != helper
                        and fn.split(".")[-1].startswith("test")
                        and re.search(rf"\b{re.escape(name)}\b", body)
                    ):
                        bucket.setdefault(f"{f}::{fn}", 1)
        self.scan_routes()
        known = set(self.tests_use) | set(self.tests_pin) | set(self.tests_own)
        self.via_tests = {k: n for k, n in self.via_tests.items() if k not in known}

    def scan_routes(self) -> None:
        """Tests that call a reader's web route by URL are direct callers too."""
        fns = {
            k.split("::")[1].split(" ")[0].split(".")[-1]
            for k in [*self.readers, *self.via_code]
            if "::" in k
        }
        hits: set[tuple[str, int]] = set()
        for fn in sorted(fns):
            hits |= self.repo.route_hits(fn)
        tools = {
            part
            for k in self.readers
            if "::" in k and self.repo.kinds.get(k.split("::")[0]) == "py"
            for part in k.split("::")[1].split(" ")[0].split(".")
            if "_" in part.strip("_") and len(part) >= 6 and part not in GENERIC_FN
        }
        for name in sorted(tools):
            hits |= self.repo.quoted_hits(name)
        for f, i in sorted(hits):
            scope = self.repo.scope(f, i)
            spot = f"{f}::{scope}" if scope else f
            self.via_tests[spot] = self.via_tests.get(spot, 0) + 1

    def scan_via_family(self, fam: str) -> None:
        fns = self.via_names(fam)
        quals = self.qualified_generic() if fam == "py" else []
        excs = (
            sorted(
                {
                    k.split("::")[1]
                    for k in self.readers
                    if "::" in k
                    and EXC_CLASS.search(k.split("::")[1])
                    and k.split("::")[1]
                    in self.repo.classes.get(k.split("::")[0], set())
                }
                | {c for c in self.called if EXC_CLASS.search(c)}
            )
            if fam == "py"
            else []
        )
        if not fns and not quals and not excs:
            return
        alts = []
        for name in fns:
            e = re.escape(name)
            if name in self.methods:
                alts.append(
                    rf"\.{e}\b(?!\s*=)" if self.t.get("inline") else rf"(?<!\w){e}\s*\("
                )
            else:
                mod = re.escape(self.module_of.get(name, ""))
                qual = (
                    rf"(?:\b(?:self|cls|{mod})\.)" if mod else r"(?:\b(?:self|cls)\.)"
                )
                alts.append(rf"(?:(?<![\w.]){e}|{qual}{e})\s*\(")
        call_rx = re.compile("|".join(alts)) if alts else None
        exc_rx = (
            re.compile(r"\bexcept\b[^:]*\b(" + "|".join(map(re.escape, excs)) + r")\b")
            if excs
            else None
        )
        for f in self.repo.files:
            if HISTORY.search(f) or self.repo.kinds[f] != fam:
                continue
            text = self.repo.texts[f]
            if not any(n in text for n in [*fns, *excs]) and not any(
                q.search(text) for q in quals
            ):
                continue
            for i, line in enumerate(self.repo.lines[f], 1):
                if DEF_RX.search(line):
                    continue
                fn = self.repo.scope(f, i)
                key = f"{f}::{fn}" if fn else f
                if exc_rx and exc_rx.search(line):
                    bucket = self.tests_use if is_test(f) else self.readers
                    bucket[key] = bucket.get(key, 0) + 1
                    continue
                m = call_rx.search(line) if call_rx else None
                hit = m is not None or any(q.search(line) for q in quals)
                if not hit:
                    continue
                if is_test(f):
                    self.via_tests[key] = self.via_tests.get(key, 0) + 1
                    continue
                if m and fn and key in self.readers:
                    continue  # already a reader (or a call to itself)
                if key not in self.readers:
                    self.via_code[key] = self.via_code.get(key, 0) + 1

    def unlisted(self) -> tuple[str, bool, int, int] | None:
        """Lines that hold the value as spelled but sit in no list of this row.

        Returns (spelling, near, lines, files); a number under 10 counts only
        beside a word of the name (near). None when there is no way to count.
        """
        spell = [s for s in self.quick_values() if s]
        rxs = self.value_rx
        near: set[str] = set()
        if not spell:
            n = num_of(self.t["value"])
            near = {w for w in self.stems if len(w) >= 4}
            if n is None or not near or self.t.get("words") or self.t.get("css"):
                return None
            spell = [str(int(n)) if n.is_integer() else repr(n)]
            rxs = [re.compile(rf"(?<![\w.]){re.escape(spell[0])}(?![\w.%])")]
        listed_fns = {
            k.split(" ")[0]
            for d in (
                self.readers,
                self.tests_use,
                self.tests_pin,
                self.tests_own,
                self.via_tests,
                self.via_code,
                self.copy_readers,
            )
            for k in d
        }
        spots = (
            self.docs,
            self.copies,
            self.text_mentions,
            self.mentions,
            self.history,
            self.fixtures,
        )
        lines = 0
        files = set()
        for f in self.repo.files:
            if HISTORY.search(f) or not any(q in self.repo.texts[f] for q in spell):
                continue
            for i, line in enumerate(self.repo.lines[f], 1):
                if not any(q in line for q in spell) or (f, i) in self.repo.def_lines:
                    continue
                hits = [m.start() for r in rxs for m in r.finditer(line)]
                if not hits or (
                    near and not any(set(words_near(line, p, 3)) & near for p in hits)
                ):
                    continue
                if f in listed_fns or any(i in d.get(f, ()) for d in spots):
                    continue
                fn = self.repo.scope(f, i)
                if fn and f"{f}::{fn}" in listed_fns:
                    continue
                lines += 1
                files.add(f)
        return spell[0], bool(near), lines, len(files)

    def quick_values(self) -> list[str]:
        t = self.t
        value = t["value"] if t["value"] is not None else t.get("num")
        if t.get("words") or t.get("css"):
            return []
        return needles(value) if value is not None else expr_needles(t["show"])

    def scan_own_copies(self) -> None:
        """Tests that define their own constant with the same value (won't break)."""
        if not self.tests_pin or self.t["value"] is None:
            return
        target = num_of(self.t["value"])
        for f in sorted({k.split("::")[0] for k in self.tests_pin}):
            try:
                tree = ast.parse(self.repo.texts[f])
            except SyntaxError:
                continue
            own = []
            for node in tree.body:
                if isinstance(node, ast.Assign) and len(node.targets) == 1:
                    tgt = node.targets[0]
                    dec = decimal_arg(node.value)
                    val = dec if dec is not None else literal(node.value)
                    if (
                        isinstance(tgt, ast.Name)
                        and UPPER.match(tgt.id)
                        and val is not None
                        and (
                            val == self.t["value"]
                            or (target is not None and num_of(val) == target)
                        )
                    ):
                        own.append(tgt.id)
            if not own:
                continue
            rx = re.compile(r"\b(" + "|".join(own) + r")\b")
            for fn, body in self.repo.test_fns.get(f, {}).items():
                if rx.search(body):
                    key = f"{f}::{fn}"
                    self.tests_own[key] = 1
                    self.tests_pin.pop(key, None)
            for name in own:
                self.tests_pin.pop(f, None)
                self.tests_own[f"{f}::{name} (own constant)"] = 1


def expr_needles(src: str) -> list[str]:
    """Spellings for simple expressions like timedelta(hours=8) or time(7, 30)."""
    out = []
    for unit, n in re.findall(r"(hours|minutes|seconds|days|weeks)\s*=\s*(\d+)", src):
        out += [f"{n} {w}" for w in UNITS[unit][:2]] + [f"{n}{UNITS[unit][-1]}"]
    m = re.search(r"\(\s*(\d{1,2})\s*,\s*(\d{1,2})\s*[,)]", src)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        h, mi = int(m.group(1)), int(m.group(2))
        out += [f"{h:02d}:{mi:02d}", f"{h}:{mi:02d}"]
    return out


# ---------------------------------------------------------------- render


def fmt(d: dict[str, int], stems: list[str] | None = None) -> str:
    """Entries sorted by name; with stems, entries named for the tunable first."""
    scoped = {k.split("::")[0] for k in d if "::" in k}
    d = {k: n for k, n in d.items() if "::" in k or k not in scoped}
    want = set(stems or [])

    def rank(k: str) -> tuple[int, str]:
        fn = k.split("::")[-1] if "::" in k else ""
        return (0 if want and line_words(fn) & want else 1, k)

    items = [f"`{f}`" + (f"x{d[f]}" if d[f] > 1 else "") for f in sorted(d, key=rank)]
    if len(items) > MAX_LIST:
        items = [*items[:MAX_LIST], f"+{len(items) - MAX_LIST} more"]
    return ", ".join(items)


def fmt_spots(d: dict[str, list[int]], cap: int = MAX_SPOTS) -> str:
    items = []
    total = 0
    shown = 0
    for f in sorted(d):
        nums = sorted(set(d[f]))
        total += len(nums)
        room = cap - shown
        if room <= 0:
            continue
        take = nums[:room]
        shown += len(take)
        items.append(f"`{f}`:" + ",".join(f"L{n}" for n in take))
    if total > shown:
        items.append(f"+{total - shown} more")
    return ", ".join(items)


def twin_key(t: Tunable) -> str | None:
    """Key for linking the same distinctive value defined in two places."""
    value = t["value"] if t["value"] is not None else t.get("num")
    if isinstance(value, bool) or value is None or t.get("css"):
        return None
    n = num_of(value)
    if n is not None and distinctive(n):
        return f"n:{n!r}"
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value.strip()):
        return f"c:{value.strip().lower()}"
    return None


def where_of(t: Tunable) -> str:
    if t.get("jpath"):
        where = f"`{t['path']}` key `{t['name']}`"
        if t.get("jline"):
            where += f" (L{t['jline']})"
        return where
    if t.get("inline"):
        return f"`{t['path']}::{t['inline']}` {t['name']} (L{t['line']})"
    if (
        t.get("regex")
        or t.get("schedule")
        or t["path"].split("/")[-1].startswith("Dockerfile")
        or (DEPLOY.search(t["path"]))
    ):
        return f"`{t['path']}`:L{t['line']} {t['name']}"
    if t.get("component"):
        return f"`{t['path']}`:L{t['line']} `<{t['component']} {t['name']}>`"
    where = f"`{t['path']}::{t['name']}`"
    if t.get("repeat"):
        group = f'"{t["group"]}" entry, ' if t.get("group") else ""
        where += f" ({group}line {t['line']})"
    return where


def measure(name: str) -> str | None:
    """What a name counts: length, time or money; None when it doesn't say."""
    parts = {p.lower() for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", name)}
    if parts & {"length", "len", "chars", "char", "characters", "bytes", "size"}:
        return "length"
    if unit_of(name) or parts & {"timeout", "ttl", "delay", "interval", "window"}:
        return "time"
    if parts & {"rate", "pct", "percent", "ratio"}:
        return "rate"
    return None


def related_of(t: Tunable, repo: Repo, twins: list[Tunable]) -> list[str]:
    """Same name elsewhere with another value, or a tunable on the same subject."""
    seen = {(o["path"], o["line"], o["name"]) for o in twins}
    me = set(tokens(short_of(t)))
    out = []
    for o in repo.found:
        if o is t or (o["path"], o["line"], o["name"]) in seen or o.get("css"):
            continue
        if o.get("inline") or t.get("inline") or o.get("front") or t.get("front"):
            continue
        if o["show"] == t["show"]:
            continue
        same_name = (
            o["name"] == t["name"] and o["path"] != t["path"] and UPPER.match(t["name"])
        )
        theirs = set(tokens(short_of(o)))
        small, big = sorted((me, theirs), key=len)
        kind = measure(short_of(t))
        subject = (
            bool(small)
            and kind is not None
            and kind == measure(short_of(o))
            and small <= big
            and len(big) <= 3
            and any(len(w) >= 5 and w not in GENERIC_STEMS for w in small)
            and small != big
            and num_of(o["value"]) is not None
            and num_of(t["value"]) is not None
            and not t.get("jpath")
            and not o.get("jpath")
        )
        if same_name or subject:
            out.append(f"`{o['path']}::{o['name']}` = {o['show']}")
    return out[:3]


def render() -> str:
    repo = Repo(tracked())
    twins: dict[str, list[Tunable]] = {}
    for t in repo.found:
        key = twin_key(t)
        if key:
            twins.setdefault(key, []).append(t)
    twins = {k: v for k, v in twins.items() if len({o["path"] for o in v}) > 1}
    rows: dict[int, Row] = {}
    for t in repo.found:
        row = Row(t, repo)
        row.scan()
        rows[id(t)] = row
    by_name = {(t["path"], t["name"]): t for t in repo.found}
    derived_into: dict[int, list[Tunable]] = {}
    for t in repo.found:
        for base in t.get("derived", ()):
            b = by_name.get((t["path"], base))
            if b is not None:
                derived_into.setdefault(id(b), []).append(t)
    jsx_live: dict[tuple[str, str], Tunable] = {}
    for t in repo.found:
        if t.get("component"):
            jsx_live[(t["component"], t["name"])] = t
    out = [
        describe(t, rows[id(t)], repo, twins, derived_into, jsx_live)
        for t in repo.found
    ]
    head = (
        "# Tunables (generated)\n\n"
        "Generated by `scripts/gen_tunables.py`; do not edit by hand. "
        "After changing a constant or setting, run it, then update every listed "
        "reader, copy and test.\n"
        'Can\'t see: values spelled out in words ("fifteen"), other repos (only '
        "the hand-kept `other repos:` notes), and values passed on more than one "
        "call deep. A missing entry is not proof there is none: grep the old value "
        "before you edit it.\n"
        "Lists are name and value matches only, never complete. Each row ends "
        "with `unlisted`: lines in this repo (logs left out) that hold the value "
        "as spelled but sit in no list, such as prose, hard-coded test values or "
        "unrelated uses; a number under 10 counts only beside a word of the name. "
        "`none` covers that spelling only; `not counted`: no way to count it.\n"
        "Row: `owner::NAME` = value (type) | env | overrides (deploy value wins) | "
        "readers (`file::function`; attribute reads for fields, full key path for "
        "JSON) | tests (read the name) | tests pin value (write the value; break "
        "if it changes) | tests own copy (pass their own constant; won't break) | "
        "docs | copies (one entry per line; each has a name word next to the "
        "value, a distinctive value or the owner's own file) | via / via tests "
        "(call a reader or its web route) | twins (same value defined elsewhere) | "
        "related (same name or subject, other value) | UNREAD.\n\n"
    )
    body = "\n".join(out) if out else "_No tunables found._"
    return head + body + "\n" + colour_index(repo.files, repo.lines)


def describe(
    t: Tunable,
    row: Row,
    repo: Repo,
    twins: dict[str, list[Tunable]],
    derived_into: dict[int, list[Tunable]],
    jsx_live: dict[tuple[str, str], Tunable],
) -> str:
    parts = [f"- {where_of(t)} = {t['show']} ({t['type']})"]
    if t.get("env"):
        parts.append(
            f"env `{t['env']}`" + (f" -> `{t['alias']}`" if t.get("alias") else "")
        )
        spots = repo.overrides.get(t["env"])
        if spots:
            parts.append("overrides (deploy value wins): " + ", ".join(spots))
    if t.get("derived"):
        a, b = t["derived"]
        parts.append(f"derived = `{a}` x `{b}` (hand-kept; update with them)")
    if t.get("component"):
        target = [
            f
            for f in repo.files
            if Path(f).stem == t["component"] and repo.kinds[f] == "code"
        ]
        if target:
            row.readers[f"{target[0]} (prop of <{t['component']}>)"] = 1
        parts.append(f"live value: passed to `<{t['component']}>`")
    fallback = next(
        (
            live
            for (comp, name), live in jsx_live.items()
            if name == t["name"]
            and Path(t["path"]).stem == comp
            and not t.get("component")
        ),
        None,
    )
    if fallback is not None:
        parts.append(
            f"fallback only: `{fallback['path']}`:L{fallback['line']} passes "
            f"{fallback['name']}={{{fallback['show']}}}, which wins"
        )
    if t.get("inline"):
        row.readers.setdefault(f"{t['path']}::{t['inline']} (inline)", 1)
    if row.readers:
        parts.append("readers: " + fmt(row.readers))
    if row.tests_use:
        parts.append("tests: " + fmt(row.tests_use, row.stems))
    if row.tests_pin:
        parts.append("tests pin value: " + fmt(row.tests_pin, row.stems))
    if row.tests_own:
        parts.append("tests own copy: " + fmt(row.tests_own))
    if row.fixtures:
        low = (
            f", shortest {row.fixture_min} chars" if row.fixture_min is not None else ""
        )
        parts.append(
            f"test data sending `{t['length_field']}`{low}: "
            + fmt_spots(row.fixtures, 12)
        )
    if row.docs:
        parts.append("docs: " + fmt_spots(row.docs, 10))
    if row.text_mentions:
        parts.append("named in code text: " + fmt_spots(row.text_mentions, 8))
    if row.mentions:
        parts.append("named in agent prose: " + fmt_spots(row.mentions, 10))
    if row.via_code or row.via_tests:  # one call hop only
        if row.via_code:
            parts.append("via: " + fmt(row.via_code))
        if row.via_tests:
            parts.append("via tests: " + fmt(row.via_tests, row.stems))
    if row.copies:
        parts.append("copies: " + fmt_spots(row.copies))
    if row.history:
        parts.append("in logs/done plans (old record): " + fmt_spots(row.history, 4))
    if row.copy_readers:
        parts.append("code reading a data copy: " + fmt(row.copy_readers))
    for d in derived_into.get(id(t), []):
        drow = Row(d, repo)
        drow.scan()
        if drow.copies:
            parts.append(
                f"copies of derived `{d['name']}` = {d['show']}: "
                + fmt_spots(drow.copies)
            )
    same = [
        o
        for o in twins.get(twin_key(t) or "", [])
        if (o["path"], o["line"], o["name"]) != (t["path"], t["line"], t["name"])
    ]
    if same:
        mine = {w for w in row.stems if len(w) >= 5}
        close = [
            o for o in same if mine & {w for w in Row(o, repo).stems if len(w) >= 5}
        ]
        other = [o for o in same if o not in close]
        if close:
            parts.append(
                "twins: "
                + ", ".join(f"`{o['path']}::{o['name']}`" for o in close[:MAX_LIST])
            )
        if other:
            parts.append(
                "same value, other name (likely unrelated): "
                + ", ".join(f"`{o['path']}::{o['name']}`" for o in other[:MAX_LIST])
            )
    rel = related_of(t, repo, same)
    if rel:
        parts.append("related: " + ", ".join(rel))
    for note in repo.config:
        name_ok = re.search(note.get("name", ""), t["name"])
        path_ok = re.search(note.get("path", ""), t["path"])
        if name_ok and path_ok:
            parts.append(
                "other repos: " + note["note"].replace("{file}", Path(t["path"]).name)
            )
    if t.get("front"):
        parts.append("read by the agent runtime from this file")
    elif t.get("css") and not row.readers:
        parts.append("UNUSED (no var() reads this property)")
    elif t.get("regex"):
        parts.append("read by the shell when this script runs")
    elif t.get("schedule"):
        parts.append("read by GitHub Actions (UTC; runs often start late)")
    elif t["path"].split("/")[-1].startswith("Dockerfile") or DEPLOY.search(t["path"]):
        parts.append("read by docker/the host at deploy")
    elif not row.readers:
        parts.append("UNREAD (no code reads this name; changing it may do nothing)")
    if not t.get("css"):
        left = row.unlisted()
        if left is None:
            parts.append("unlisted: not counted")
        else:
            what, near, n, files = left
            label = f"unlisted `{what}`" + (" by a name word" if near else "")
            lines = f"{n} line{'s' if n > 1 else ''}"
            where = f"{lines} in {files} file{'s' if files > 1 else ''}"
            count = where if n else "none"
            parts.append(f"{label}: {count}")
    return " | ".join(parts)


def colour_index(files: list[str], lines: dict[str, list[str]]) -> str:
    """Each hex colour used in 2+ files, with where it is written."""
    spots: dict[str, dict[str, list[int]]] = {}
    for f in files:
        ext = Path(f).suffix
        if HISTORY.search(f) or (ext not in CODE_EXT and ext not in CSS_EXT):
            continue
        for i, line in enumerate(lines[f], 1):
            for m in HEX.finditer(line):
                spots.setdefault(m.group(1).lower(), {}).setdefault(f, []).append(i)
    shared = [(c, d) for c, d in spots.items() if len(d) >= 2]
    shared.sort(key=lambda cd: (-len(cd[1]), cd[0]))
    if not shared:
        return ""
    out = [
        "\n## Colours in 2+ files\n",
        (
            "Hex colour (as #rrggbb or 0xrrggbb) and where it is written. "
            "A near shade is a different colour: search for both.\n"
        ),
    ]
    for colour, where in shared[:40]:
        items = [
            f"`{f}`:" + ",".join(f"L{n}" for n in ns[:4]) + ("+" if len(ns) > 4 else "")
            for f, ns in sorted(where.items())
        ]
        if len(items) > MAX_LIST:
            items = [*items[:MAX_LIST], f"+{len(items) - MAX_LIST} more"]
        out.append(f"- `#{colour}`: " + ", ".join(items))
    if len(shared) > 40:
        out.append(f"- +{len(shared) - 40} more colours")
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    count = text.split("\n## Colours")[0].count("\n- ")
    if "--check" in argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print(
                "TUNABLES.md is stale or missing: "
                "run python scripts/gen_tunables.py and commit it."
            )
            return 1
        print(f"TUNABLES.md up to date ({count} tunables)")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote TUNABLES.md ({count} tunables, {len(text.encode())} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
