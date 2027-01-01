"""
Second pass of the 2027-01-01 style transformation (provenance).

- Renames SD_PARSERS_AVAILABLE in test_lora_generator.py (missed in pass one).
- Drops the f prefix from placeholder-less f-strings reported by pyflakes,
  but only when the resulting line contains no '{' character at all.
"""

import re
import subprocess
import sys
from pathlib import Path


LORA_STRUCTURE_TOOL_DIRECTORY = Path(__file__).resolve().parents[1]
LORA_STRUCTURE_MODULE_PATH = LORA_STRUCTURE_TOOL_DIRECTORY / "lora_project_structure_generator.py"


def main():
    test_file_path = LORA_STRUCTURE_TOOL_DIRECTORY / "tests" / "test_lora_generator.py"
    test_source_text = test_file_path.read_text(encoding="utf-8")
    test_source_text = re.sub(
        r"\bSD_PARSERS_AVAILABLE\b",
        "LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE",
        test_source_text,
    )
    test_file_path.write_text(test_source_text, encoding="utf-8", newline="\n")
    print("test file SD_PARSERS_AVAILABLE rename done")

    pyflakes_result = subprocess.run(
        [sys.executable, "-m", "pyflakes", str(LORA_STRUCTURE_MODULE_PATH)],
        capture_output=True,
        text=True,
    )
    fstring_line_numbers = sorted(
        int(line_number_match.group(1))
        for line_number_match in re.finditer(
            r":(\d+):\d+: f-string is missing placeholders",
            pyflakes_result.stdout,
        )
    )
    print(f"placeholder-less f-string lines: {len(fstring_line_numbers)}")

    source_lines = LORA_STRUCTURE_MODULE_PATH.read_text(encoding="utf-8").splitlines(keepends=True)
    fixed_fstring_count = 0
    for line_number in fstring_line_numbers:
        line_index = line_number - 1
        original_line = source_lines[line_index]
        fixed_line, replacement_count = re.subn(r'f([\"\'])', r"\1", original_line, count=1)
        if replacement_count and "{" not in fixed_line:
            source_lines[line_index] = fixed_line
            fixed_fstring_count += 1
        else:
            print(f"  skipped line {line_number}: {original_line.strip()[:80]}")
    LORA_STRUCTURE_MODULE_PATH.write_text("".join(source_lines), encoding="utf-8", newline="\n")
    print(f"fixed f-strings: {fixed_fstring_count}")


if __name__ == "__main__":
    main()
