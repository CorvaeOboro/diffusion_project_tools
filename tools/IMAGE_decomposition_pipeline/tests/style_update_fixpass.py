"""
One-shot lint fixpass for IMAGE_decomposition_pipeline.py (2027-01-01).

Kept as provenance: removes the f prefix from the 15 placeholder-less
f-strings flagged by pyflakes and neutralizes the unused output_images
assignment in the Moondream step without dropping the call (the call has
download side effects in the original, so it must stay). Every fixed print
produces byte-identical output.

Not part of the test suite - run once manually after style_update_transform.py.
"""

import re
from pathlib import Path


DECOMPOSITION_TOOL_DIRECTORY = Path(__file__).resolve().parents[1]
DECOMPOSITION_MODULE_PATH = DECOMPOSITION_TOOL_DIRECTORY / "IMAGE_decomposition_pipeline.py"


def main():
    source_lines = DECOMPOSITION_MODULE_PATH.read_text(encoding="utf-8").splitlines(keepends=True)

    # lines flagged by pyflakes as f-strings missing placeholders (1-based)
    flagged_line_numbers = [303, 324, 355, 387, 415, 436, 513, 516, 522, 539, 567, 570, 578, 624, 639]
    fixed_count = 0
    for line_number in flagged_line_numbers:
        line_index = line_number - 1
        original_line = source_lines[line_index]
        fixed_line, replacement_count = re.subn(r'f("(?:[^"{}]|\\.)*")', r"\1", original_line)
        if replacement_count:
            source_lines[line_index] = fixed_line
            fixed_count += 1
        else:
            raise RuntimeError(f"no placeholder-less f-string at line {line_number}: {original_line.strip()}")

    source_text = "".join(source_lines)

    # the moondream download side effect must stay, but the variable is unused.
    # only the THIRD occurrence (moondream step) is unused - the sam3/infill
    # steps do use output_images, so replace by line position, not globally.
    moondream_assignment_line_number = 443
    assignment_index = moondream_assignment_line_number - 1
    if "output_images = extract_decomposition_output_images" not in source_lines[assignment_index]:
        raise RuntimeError("moondream output_images assignment anchor not found at expected line")
    source_lines[assignment_index] = source_lines[assignment_index].replace(
        "output_images = extract_decomposition_output_images",
        "_ = extract_decomposition_output_images",
    )
    source_text = "".join(source_lines)

    DECOMPOSITION_MODULE_PATH.write_text(source_text, encoding="utf-8", newline="\n")
    print(f"fixed f-strings: {fixed_count}, unused assignment neutralized")


if __name__ == "__main__":
    main()
