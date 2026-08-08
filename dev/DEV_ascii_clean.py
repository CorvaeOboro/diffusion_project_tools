"""
ascii_clean.py — Scan the repository for disallowed non-ASCII symbols (em-dashes,
arrows, circled digits, warning signs, emojis, smart quotes, etc.) and emit a
Markdown report with optional auto-fix.

In addition to the curated DISALLOWED list of named characters, this tool
enforces a strict ASCII-only policy: ANY character with a code point above
U+007F is flagged as a violation. This catches all emojis (U+1F300-U+1FAFF),
CJK characters, Greek letters, mathematical symbols, and any other stray
unicode that the curated list might miss. Character names are resolved via
unicodedata.name() so the report identifies exactly what was found.

Usage:
    python dev/DEV_ascii_clean.py
    python dev/DEV_ascii_clean.py --iterations
    python dev/DEV_ascii_clean.py --fix --apply
    python dev/DEV_ascii_clean.py --fix --fix-unknown --apply
    python dev/DEV_ascii_clean.py --filter .md
    python dev/DEV_ascii_clean.py --targets tools dev tests docs

Output structure (default):
    dev/ascii_clean_<YYYYMMDD_HHMMSS>.txt

With --iterations:
    dev/iterations/<DATE>/ascii_clean_report.md
    dev/iterations/<DATE>/summary.json
"""

#region imports
# stdlib imports
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

#endregion

#region config
# Configuration: paths, file extensions, skip lists, DISALLOWED char table, fix replacements, escape regex
REPO_ROOT = Path(__file__).resolve().parent.parent

SCRIPT_DIR = Path(__file__).resolve().parent

DEFAULT_ITERATIONS_DIR = SCRIPT_DIR / "iterations"

DEFAULT_TARGETS = ["tools", "dev", "docs"]

def default_output_path() -> Path:
    """Return a datetime-prefixed output path in the script's directory."""
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return SCRIPT_DIR / f"ascii_clean_{timestamp}.txt"

# Extensions to audit as text files

TEXT_EXTENSIONS = {
    ".py", ".json", ".md", ".txt", ".yml", ".yaml", ".ini", ".xml",
    ".bat", ".cfg", ".conf", ".csv", ".html", ".toml", ".sh", ".ps1",
    ".editorconfig", ".gitignore", ".gitattributes",
}

# Directories to skip entirely (only non-source cache/build/venv dirs;
# all actual project content is audited)

SKIP_DIR_NAMES = {
    ".git", "node_modules", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache",
    "vosk-model-en-us-0.42-gigaspeech",
}

# Extra path globs to skip (matched against relative posix path)

SKIP_PATH_PATTERNS = {
    # Exclude self: this file contains the disallowed-char reference tables
    "dev/DEV_ascii_clean.py",
    # Iteration / output folders produced by the dev tools themselves
    "dev/iterations/*",
    # Exclude this tool's own output files (they contain \uXXXX escape
    # sequences in report content and would self-trigger violations)
    "dev/ascii_clean_*.txt",
    # Explicitly exempted: this tool generates icons and uses emoji as
    # intentional content (one of the very few files allowed non-ASCII).
    # The whole directory is exempted so its tests (which use emoji literals
    # and escape sequences to verify emoji functionality) are also covered.
    "tools/IMAGE_icon_generator/*",
}

# Characters that must never appear in source (with their unicode code points).

DISALLOWED: dict[str, str] = {
    "\u00a7": "SECTION SIGN",
    "\u00a9": "COPYRIGHT SIGN",
    "\u00b0": "DEGREE SIGN",
    "\u00b1": "PLUS-MINUS SIGN",
    "\u00b2": "SUPERSCRIPT TWO",
    "\u00b4": "ACUTE ACCENT (potential smart-quote variant)",
    "\u00b7": "MIDDLE DOT",
    "\u00d7": "MULTIPLICATION SIGN",
    "\u2010": "HYPHEN",
    "\u2013": "EN DASH",
    "\u2014": "EM DASH",
    "\u2018": "LEFT SINGLE QUOTATION MARK",
    "\u2019": "RIGHT SINGLE QUOTATION MARK",
    "\u201c": "LEFT DOUBLE QUOTATION MARK",
    "\u201d": "RIGHT DOUBLE QUOTATION MARK",
    "\u2022": "BULLET",
    "\u2026": "HORIZONTAL ELLIPSIS",
    "\u2190": "LEFT ARROW",
    "\u2192": "RIGHT ARROW",
    "\u2193": "DOWNWARDS ARROW",
    "\u21a9": "LEFT ARROW WITH HOOK",
    "\u21bb": "CLOCKWISE OPEN CIRCLE ARROW",
    "\u2208": "ELEMENT OF",
    "\u2248": "ALMOST EQUAL TO",
    "\u2460": "CIRCLED DIGIT ONE",
    "\u2461": "CIRCLED DIGIT TWO",
    "\u2462": "CIRCLED DIGIT THREE",
    "\u2463": "CIRCLED DIGIT FOUR",
    "\u2464": "CIRCLED DIGIT FIVE",
    "\u2465": "CIRCLED DIGIT SIX",
    "\u2500": "BOX DRAWINGS LIGHT HORIZONTAL",
    "\u2502": "BOX DRAWINGS LIGHT VERTICAL",
    "\u2514": "BOX DRAWINGS LIGHT UP AND RIGHT",
    "\u251c": "BOX DRAWINGS LIGHT VERTICAL AND RIGHT",
    "\u2588": "FULL BLOCK",
    "\u25a0": "BLACK SQUARE",
    "\u25b2": "BLACK UP-POINTING TRIANGLE",
    "\u25b6": "BLACK RIGHT-POINTING TRIANGLE",
    "\u25ba": "BLACK RIGHT-POINTING POINTER",
    "\u25bc": "BLACK DOWN-POINTING TRIANGLE",
    "\u25c4": "BLACK LEFT-POINTING POINTER",
    "\u25c6": "BLACK DIAMOND",
    "\u25cf": "BLACK CIRCLE",
    "\u2605": "BLACK STAR",
    "\u2610": "BALLOT BOX",
    "\u2611": "BALLOT BOX WITH CHECK",
    "\u26a0": "WARNING SIGN",
    "\u2705": "WHITE HEAVY CHECK MARK",
    "\u2713": "CHECK MARK",
    "\u2714": "HEAVY CHECK MARK",
    "\u2716": "HEAVY MULTIPLICATION X",
    "\u2717": "BALLOT X",
    "\u274c": "CROSS MARK",
    "\u279c": "HEAVY ROUND-TIPPED RIGHT ARROW",
    "\u27f6": "LONG RIGHT ARROW",
    "\u00a0": "NO-BREAK SPACE",
    "\u03c0": "GREEK SMALL LETTER PI",
    "\u2328": "KEYBOARD",
    "\u23ed": "BLACK RIGHT-POINTING DOUBLE TRIANGLE WITH VERTICAL BAR",
    "\u23ee": "BLACK LEFT-POINTING DOUBLE TRIANGLE WITH VERTICAL BAR",
    "\u23f8": "DOUBLE VERTICAL BAR",
    "\ufe0f": "VARIATION SELECTOR-16",
    "\U0001f504": "CLOCKWISE RIGHTWARDS AND LEFTWARDS OPEN CIRCLE ARROWS",
    "\U0001f507": "SPEAKER WITH CANCELLATION STROKE",
    "\U0001f50a": "SPEAKER WITH THREE SOUND WAVES",
    "\U0001f4c1": "FILE FOLDER",
    "\U0001f4cb": "CLIPBOARD",
    "\U0001f3af": "DIRECT HIT",
    "\U0001f4cd": "ROUND PUSHPIN",
}

# Safe ASCII replacements used by --fix.

FIX_REPLACEMENTS: dict[str, str] = {
    "\u00a7": "(section)",
    "\u00a9": "(c)",
    "\u00b0": " deg",
    "\u00b1": "+/-",
    "\u00b2": "^2",
    "\u00b4": "'",
    "\u00b7": ".",
    "\u00d7": "x",
    "\u2010": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2022": "*",
    "\u2026": "...",
    "\u2190": "<-",
    "\u2192": "->",
    "\u2193": "v",
    "\u21a9": "<-",
    "\u21bb": "~>",
    "\u2208": "in",
    "\u2248": "~=",
    "\u2460": "(1)",
    "\u2461": "(2)",
    "\u2462": "(3)",
    "\u2463": "(4)",
    "\u2464": "(5)",
    "\u2465": "(6)",
    "\u2500": "-",
    "\u2502": "|",
    "\u2514": "\\",
    "\u251c": "|",
    "\u2588": "#",
    "\u25a0": "[#]",
    "\u25b2": "^",
    "\u25b6": ">",
    "\u25ba": ">",
    "\u25bc": "v",
    "\u25c4": "<",
    "\u25c6": "*",
    "\u25cf": "o",
    "\u2605": "*",
    "\u2610": "[ ]",
    "\u2611": "[x]",
    "\u26a0": "(!)",
    "\u2705": "[OK]",
    "\u2713": "[OK]",
    "\u2714": "[OK]",
    "\u2716": "[X]",
    "\u2717": "[X]",
    "\u274c": "[X]",
    "\u279c": "->",
    "\u27f6": "->",
    "\u00a0": " ",
    "\u03c0": "pi",
    "\u2328": "[kbd]",
    "\u23ed": ">>|",
    "\u23ee": "|<<",
    "\u23f8": "||",
    "\ufe0f": "",
    "\U0001f504": "",
    "\U0001f507": "[mute]",
    "\U0001f50a": "[sound]",
    "\U0001f4c1": "[folder]",
    "\U0001f4cb": "[list]",
    "\U0001f3af": "[target]",
    "\U0001f4cd": "[pin]",
}

# Also catch unicode escape sequences written as \uXXXX or \UXXXXXXXX in source.

ESCAPE_PATTERN = re.compile(r"\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}")

#endregion

#region model
# Data model: Violation and FileResult dataclasses
class Violation:
    rule_id: str
    line_num: int
    col: int
    char: str
    name: str
    snippet: str
    is_escape: bool = False


@dataclass

class FileResult:
    relpath: Path
    lines: int
    violations: list[Violation] = field(default_factory=list)

    @property
    def has_violations(self) -> bool:
        return len(self.violations) > 0

#endregion

#region scan
# File enumeration: skip rules, target traversal, file reading
def should_skip(relpath: Path) -> bool:
    """Return True if the file should be skipped."""
    posix = relpath.as_posix()
    parts = relpath.parts

    if any(part in SKIP_DIR_NAMES for part in parts):
        return True

    for pattern in SKIP_PATH_PATTERNS:
        if _glob_match(posix, pattern):
            return True

    return False

def _glob_match(path: str, pattern: str) -> bool:
    """Very simple glob matcher for * and ?."""
    regex = "^" + re.escape(pattern).replace(r"\*", ".*?").replace(r"\?", ".") + "$"
    return bool(re.match(regex, path))

def iter_target_files(root: Path, targets: list[str]) -> Iterable[Path]:
    """Yield all audit-target files under the given target subdirectories,
    relative to root."""
    for target in targets:
        target_dir = root / target
        if not target_dir.is_dir():
            continue
        for p in target_dir.rglob("*"):
            if not p.is_file():
                continue
            relpath = p.relative_to(root)
            if should_skip(relpath):
                continue
            if relpath.suffix.lower() not in TEXT_EXTENSIONS:
                continue
            yield relpath

def read_file_data(path: Path) -> tuple[str, list[str]] | None:
    """Return (text, lines_with_endings). None on failure."""
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        return text, text.splitlines(keepends=True)
    except OSError:
        return None

#endregion

#region rules
# Detection rules: three-pass check (curated, escapes, catch-all) + snippet sanitizer
def check_file(relpath: Path, text: str, lines: list[str]) -> list[Violation]:
    """Check a single file for disallowed unicode symbols.

    Runs three passes per line:
      1. Curated DISALLOWED dict (named characters with known fix replacements)
      2. Unicode escape sequences \\uXXXX / \\UXXXXXXXX that map to non-ASCII
      3. Catch-all: any literal character with code point > U+007F not already
         caught by pass 1 (catches all emojis, CJK, Greek, etc.)
    """
    violations: list[Violation] = []

    for i, line in enumerate(lines, start=1):
        # Track columns already flagged by the curated list so the catch-all
        # does not double-report the same character.
        flagged_cols: set[int] = set()

        # 1) curated literal unicode characters
        for ch, name in DISALLOWED.items():
            idx = -1
            while True:
                idx = line.find(ch, idx + 1)
                if idx == -1:
                    break
                flagged_cols.add(idx)
                violations.append(Violation(
                    "disallowed_unicode_symbol",
                    i,
                    idx + 1,
                    ch,
                    name,
                    _snippet(line),
                    is_escape=False,
                ))

        # 2) unicode escape sequences \uXXXX or \UXXXXXXXX
        for m in ESCAPE_PATTERN.finditer(line):
            esc = m.group(0)
            try:
                cp = int(esc[2:], 16)
            except Exception:
                continue
            # Only flag escapes that map to non-ASCII code points
            if cp <= 0x7F:
                continue
            ch = chr(cp)
            name = DISALLOWED.get(ch) or unicodedata.name(ch, f"U+{cp:04X}")
            violations.append(Violation(
                "disallowed_unicode_escape",
                i,
                m.start() + 1,
                esc,
                name,
                _snippet(line),
                is_escape=True,
            ))

        # 3) catch-all: any literal non-ASCII character not already flagged
        for idx, ch in enumerate(line):
            if ord(ch) <= 0x7F:
                continue
            if idx in flagged_cols:
                continue
            name = unicodedata.name(ch, f"U+{ord(ch):04X}")
            violations.append(Violation(
                "non_ascii_character",
                i,
                idx + 1,
                ch,
                name,
                _snippet(line),
                is_escape=False,
            ))

    return violations

def _snippet(line: str, trim_to: int = 80) -> str:
    """Return a safe, ASCII-only, truncated snippet of a line.

    Non-ASCII characters are replaced with [U+XXXX] so the report itself
    stays ASCII-clean and can be displayed on any terminal encoding.
    """
    s = line.rstrip("\n").rstrip("\r")
    # Replace non-ASCII chars with [U+XXXX] for safe display
    s = "".join(
        ch if ord(ch) <= 0x7F else f"[U+{ord(ch):04X}]"
        for ch in s
    )
    if len(s) > trim_to:
        s = s[:trim_to] + "..."
    return s.replace("`", "'")

#endregion

#region fix
# Auto-fix: replace known chars and optionally unknown non-ASCII with '?'
def fix_file(path: Path, fix_unknown: bool = False) -> bool:
    """Replace disallowed unicode symbols and escape sequences with safe ASCII.
    Returns True if the file was modified.

    By default only characters in FIX_REPLACEMENTS are replaced. When
    fix_unknown is True, any remaining non-ASCII character is replaced
    with '?' as a visible placeholder.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False

    new_text = text
    # 1) literal characters with known replacements
    for ch, repl in FIX_REPLACEMENTS.items():
        new_text = new_text.replace(ch, repl)
    # 2) escape sequences: try \uNNNN and \UNNNNNNNN forms.
    #    (Python's backslashreplace uses \xNN for cp < 0x100 which won't
    #    match the \uNNNN form that appears in source code, so we generate
    #    the explicit escape forms ourselves.)
    for ch, repl in sorted(FIX_REPLACEMENTS.items(), key=lambda kv: -ord(kv[0])):
        cp = ord(ch)
        if cp <= 0xFFFF:
            esc = f"\\u{cp:04x}"
        else:
            esc = f"\\U{cp:08x}"
        new_text = new_text.replace(esc, repl)
        # Also try the uppercase hex variant some editors produce
        if cp <= 0xFFFF:
            esc_upper = f"\\u{cp:04X}"
        else:
            esc_upper = f"\\U{cp:08X}"
        new_text = new_text.replace(esc_upper, repl)
    # 3) catch-all: replace any remaining non-ASCII literal with '?'
    if fix_unknown:
        new_text = "".join(
            ch if ord(ch) <= 0x7F else "?"
            for ch in new_text
        )

    if new_text != text:
        path.write_text(new_text, encoding="utf-8")
        return True
    return False

#endregion

#region report
# Output generation: Markdown report rendering and JSON summary
def _safe_display(ch: str) -> str:
    """Return an ASCII-safe representation of a character for report display."""
    if ch.startswith("\\"):
        return ch  # already an escape sequence string like \uXXXX
    if ord(ch) <= 0x7F:
        return ch
    return f"U+{ord(ch):04X}"

def render_markdown(results: list[FileResult]) -> str:
    out: list[str] = []

    total_files = len(results)
    files_with_violations = sum(1 for r in results if r.has_violations)
    total_violations = sum(len(r.violations) for r in results)
    fixable_violations = sum(
        1 for r in results for v in r.violations
        if v.char in FIX_REPLACEMENTS
    )
    unfixable_violations = total_violations - fixable_violations

    # Aggregate by character + name so escape sequences get correct names
    char_counts: dict[str, int] = {}
    char_names: dict[str, str] = {}
    for r in results:
        for v in r.violations:
            char_counts[v.char] = char_counts.get(v.char, 0) + 1
            if v.char not in char_names:
                char_names[v.char] = v.name

    out.append("# ASCII-Clean Audit Report")
    out.append("")
    out.append(f"- **Repo root:** `{REPO_ROOT}`")
    out.append(f"- **Generated:** {datetime.datetime.now().isoformat()}")
    out.append("")

    out.append("## Summary")
    out.append("")
    out.append("| Metric | Count |")
    out.append("|---|---|")
    out.append(f"| Files scanned | {total_files} |")
    out.append(f"| Files with violations | {files_with_violations} |")
    out.append(f"| Total violations | {total_violations} |")
    out.append(f"| Fixable (known replacement) | {fixable_violations} |")
    out.append(f"| Unfixable (use --fix-unknown for '?') | {unfixable_violations} |")
    out.append("")

    out.append("## Violations by Symbol")
    out.append("")
    out.append("| Symbol | Name | Count | Fixable |")
    out.append("|---|---|---:|---|")
    for ch, count in sorted(char_counts.items(), key=lambda kv: -kv[1]):
        name = char_names.get(ch, "UNKNOWN")
        display = _safe_display(ch)
        fixable = "yes" if ch in FIX_REPLACEMENTS else "no"
        out.append(f"| `{display}` | {name} | {count} | {fixable} |")
    out.append("")

    out.append("## Details")
    out.append("")

    for r in sorted(results, key=lambda x: x.relpath.as_posix().lower()):
        if not r.has_violations:
            continue

        out.append(f"### `{r.relpath.as_posix()}` ({r.lines} lines)")
        out.append("")
        out.append("| Line | Col | Rule | Symbol | Name | Snippet |")
        out.append("|---:|---:|---|---|---|---|")
        for v in r.violations:
            kind = "escape" if v.is_escape else "literal"
            display = _safe_display(v.char)
            snippet = v.snippet.replace("|", "\\|")
            out.append(
                f"| {v.line_num} | {v.col} | {v.rule_id} | `{display}` ({kind}) | {v.name} | `{snippet}` |"
            )
        out.append("")

    if not any(r.has_violations for r in results):
        out.append("*No disallowed unicode symbols found.*")
        out.append("")

    return "\n".join(out) + "\n"

def build_summary(results: list[FileResult]) -> dict:
    total_files = len(results)
    files_with_violations = sum(1 for r in results if r.has_violations)
    total_violations = sum(len(r.violations) for r in results)

    char_counts: dict[str, int] = {}
    for r in results:
        for v in r.violations:
            char_counts[v.char] = char_counts.get(v.char, 0) + 1

    file_map: dict[str, list[dict]] = {}
    for r in results:
        if r.violations:
            file_map[r.relpath.as_posix()] = [
                {
                    "rule": v.rule_id,
                    "line": v.line_num,
                    "col": v.col,
                    "char": v.char,
                    "name": v.name,
                    "snippet": v.snippet,
                    "is_escape": v.is_escape,
                }
                for v in r.violations
            ]

    return {
        "generated": datetime.datetime.now().isoformat(),
        "total_files": total_files,
        "files_with_violations": files_with_violations,
        "total_violations": total_violations,
        "symbol_counts": char_counts,
        "violations_by_file": file_map,
    }

#endregion

#region iter
# Iteration folder helper: dated output directory resolution
def resolve_iteration_dir(base: Path, name: str | None) -> Path:
    today = datetime.datetime.now().strftime("%Y-%m-%d")
    if name:
        candidate = base / name
    else:
        candidate = base / today
        if candidate.exists():
            i = 1
            while (base / f"{today}_{i}").exists():
                i += 1
            candidate = base / f"{today}_{i}"
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate

#endregion

#region cli
# CLI: argument parser definition
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=None,
                   help="Output path (default: dev/ascii_clean_<YYYYMMDD_HHMMSS>.txt)")
    p.add_argument("--targets", nargs="+", default=DEFAULT_TARGETS,
                   help=f"Subdirectories to scan relative to repo root (default: {DEFAULT_TARGETS})")
    p.add_argument("--iterations", action="store_true",
                   help="Write output to a dated iteration folder instead of --out")
    p.add_argument("--iterations-dir", type=Path, default=DEFAULT_ITERATIONS_DIR,
                   help=f"Base directory for dated iterations (default: {DEFAULT_ITERATIONS_DIR})")
    p.add_argument("--name", default=None,
                   help="Iteration folder name (default: today's date)")
    p.add_argument("--filter", default=None,
                   help="Only audit paths containing this substring (case-insensitive)")
    p.add_argument("--fix", action="store_true",
                   help="Replace disallowed symbols with safe ASCII equivalents")
    p.add_argument("--fix-unknown", action="store_true",
                   help="Also replace unknown non-ASCII chars (not in the fix table) with '?'. "
                        "Requires --fix --apply to take effect.")
    p.add_argument("--apply", action="store_true",
                   help="Actually perform --fix replacements. Without this, only prints planned actions.")
    return p.parse_args()

#endregion

#region main
# Entry point: scan/fix/write workflow and exit code
def main() -> int:
    args = parse_args()

    out_path = args.out if args.out else default_output_path()

    results: list[FileResult] = []
    targets_str = ", ".join(args.targets)
    print(f"[info] Scanning {REPO_ROOT} (targets: {targets_str}) ...")

    for relpath in iter_target_files(REPO_ROOT, args.targets):
        posix = relpath.as_posix()
        if args.filter and args.filter.lower() not in posix.lower():
            continue

        data = read_file_data(REPO_ROOT / relpath)
        if data is None:
            continue

        text, lines = data
        violations = check_file(relpath, text, lines)
        results.append(FileResult(relpath, len(lines), violations))

    print(f"[info] Scanned {len(results)} file(s).")

    # Fix mode
    if args.fix:
        fixable = [r for r in results if r.has_violations]
        print(f"[info] {len(fixable)} file(s) contain disallowed symbols.")
        if args.fix_unknown:
            print("[info] --fix-unknown: unknown non-ASCII chars will be replaced with '?'.")
        if not args.apply:
            print("[dry-run] Would fix the following files:")
            for r in fixable:
                print(f"  - {r.relpath.as_posix()} ({len(r.violations)} violation(s))")
            print("[dry-run] Re-run with --apply to perform the replacements.")
        else:
            fixed_count = 0
            print("[apply] Fixing files...")
            for r in fixable:
                full_path = REPO_ROOT / r.relpath
                if fix_file(full_path, fix_unknown=args.fix_unknown):
                    print(f"  [fixed] {r.relpath.as_posix()}")
                    fixed_count += 1
            print(f"[apply] {fixed_count} file(s) modified.")
            # Re-scan after fix
            print("[info] Re-scanning after fix...")
            results = []
            for relpath in iter_target_files(REPO_ROOT, args.targets):
                posix = relpath.as_posix()
                if args.filter and args.filter.lower() not in posix.lower():
                    continue
                data = read_file_data(REPO_ROOT / relpath)
                if data is None:
                    continue
                text, lines = data
                violations = check_file(relpath, text, lines)
                results.append(FileResult(relpath, len(lines), violations))
            print(f"[info] Re-scanned {len(results)} file(s).")

    md = render_markdown(results)
    summary = build_summary(results)

    if args.iterations:
        iter_dir = resolve_iteration_dir(args.iterations_dir, args.name)
        md_path = iter_dir / "ascii_clean_report.md"
        json_path = iter_dir / "summary.json"
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md, encoding="utf-8")
        json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"[info] Wrote {md_path}")
        print(f"[info] Wrote {json_path}")
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
        print(f"[info] Wrote {out_path}")

    total_violations = sum(len(r.violations) for r in results)
    if total_violations:
        print(f"[warn] {total_violations} disallowed symbol violation(s) found.")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

#endregion
