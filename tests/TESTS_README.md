# Tests - Structure, Conventions & Running

Automated **pytest** test suites for the tools in `tools/`. Tests live outside the tool
source files to keep tool line counts minimal while maintaining capability verification
through refactors.

---

## Directory Layout

```
tests/
├── TESTS_README.md          # this file
├── conftest.py               # shared fixtures available to all test suites
├── VIDEO_cursor_removal/     # tests for tools/VIDEO_cursor_removal.py
│   ├── __init__.py
│   ├── TESTS_VIDEO_cursor_removal_README.md  # tool-specific test documentation
│   ├── test_dataclasses.py
│   ├── test_utilities.py
│   ├── test_template_matcher.py
│   └── test_video_reader.py
└── <tool_name>/              # future test suites follow the same pattern
    ├── __init__.py
    └── test_*.py
```

### Naming conventions

| Item | Convention | Example |
|------|-----------|---------|
| **Test subfolder** | Matches tool filename stem exactly | `VIDEO_cursor_removal` |
| **Test files** | `test_{component}.py` - named after the component tested | `test_template_matcher.py` |
| **Test classes** | `Test{ClassName}` - matches the class or function group | `TestMultiScaleTemplateMatcher` |
| **Test methods** | `test_{behavior}` - describes the expected behavior | `test_detect_finds_pattern` |

Subfolder names mirror the `dev/dev_output/` convention so that test reports land in the
same per-tool folder as linter, bandit, and vulture reports.

---

## Running Tests

### Direct pytest

```bash
# Run all test suites
python -m pytest tests/ -v

# Run one tool's tests
python -m pytest tests/VIDEO_cursor_removal/ -v

# Run a single test file
python -m pytest tests/VIDEO_cursor_removal/test_utilities.py -v

# Run a single test class
python -m pytest tests/VIDEO_cursor_removal/test_template_matcher.py::TestMultiScaleTemplateMatcher -v
```

### Batch runner with reports

```bash
# Run all suites, generate JSON reports in dev/dev_output/{tool_name}/{timestamp}/
python dev/DEV_run_tests.py

# Run one tool's suite
python dev/DEV_run_tests.py --tool VIDEO_cursor_removal

# Show full pytest output in console
python dev/DEV_run_tests.py --verbose
```

The batch runner (`dev/DEV_run_tests.py`) produces two JSON files per tool per run:

| File | Contents |
|------|----------|
| `pytest_report.json` | Detailed per-test results (pass/fail, duration, error messages) |
| `test_summary.json` | Aggregated counts (collected, passed, failed, skipped, errors) |

These are written to `dev/dev_output/{tool_name}/{YYYYMMDDHHMM}/` alongside other dev
analysis reports (bandit, linter, vulture).

---

## Shared Fixtures - `conftest.py`

Fixtures defined in `tests/conftest.py` are available to all test suites automatically.

| Fixture | Type | Description |
|---------|------|-------------|
| `tmp_dir` | `pathlib.Path` | Clean temporary directory, auto-cleaned by pytest |
| `sample_bgr_frame` | `np.ndarray` | 100×200 BGR frame with a white rectangle at (50,25)-(100,75) |
| `sample_gray_frame` | `np.ndarray` | Grayscale version of `sample_bgr_frame` |
| `sample_template` | `np.ndarray` | 50×50 white grayscale template matching the rectangle |
| `sample_png` | `str` | Path to a 10×10 PNG file on disk (auto-cleaned) |
| `sample_video` | `str` | Path to a 5-frame 32×32 mp4 video on disk (auto-cleaned) |

To use a fixture, add it as a parameter to any test method:
```python
def test_something(self, sample_gray_frame):
    result = my_function(sample_gray_frame)
    assert result is not None
```

### Adding new fixtures

Tool-specific fixtures that are only useful to one suite should go in that suite's own
`conftest.py` (e.g., `tests/VIDEO_cursor_removal/conftest.py`), not in the shared one.
The shared `conftest.py` is for truly reusable data: generic frames, temp dirs, sample files.

---

## What We Test

### In scope

- **Dataclasses** - construction, field access, equality, edge cases
- **Pure utility functions** - functions that take inputs and return outputs with no side effects
- **Algorithm classes** - detection, matching, scoring logic
- **I/O wrappers** - file/video readers with real (tiny) test fixtures on disk
- **Edge cases** - out-of-bounds inputs, missing files, empty collections, zero-value parameters

### Out of scope

- **Tkinter GUI** - requires a display server, platform-dependent, brittle
- **Methods bound to `self.canvas`, `self.reader`**, or other UI state
- **Full pipeline integration** - detection->tracking->mask->inpaint end-to-end with real videos
- **Visual correctness** - we assert shapes, types, and value ranges, not pixel-perfect output

See `notes/project_structure_decisions.md` (section)5 for the full rationale and rejected alternatives.

---

## Writing Tests for a New Tool

1. **Create the subfolder**: `tests/{tool_filename_stem}/`
2. **Add `__init__.py`**: empty file for pytest discovery
3. **Identify testable components**: look for pure functions, dataclasses, algorithm classes,
   and I/O wrappers that don't require GUI initialization
4. **Create test files**: one `test_{component}.py` per logical group
5. **Write a `README.md`**: document what's tested, what's not, and how tests map to tool code
6. **Run**: `python -m pytest tests/{tool_name}/ -v`
7. **Batch run**: `python dev/DEV_run_tests.py --tool {tool_name}` to generate reports

### Test design guidelines

- **Use structured (non-uniform) test data** for correlation-based algorithms - uniform
  patches are degenerate inputs for `TM_CCOEFF_NORMED` and similar methods
- **Keep fixtures small** - tiny frames (100×200), short videos (5 frames), small templates.
  Tests should complete in under 1 second total per suite
- **Assert behavior, not implementation** - test that detection returns a bbox near the
  expected location, not that it calls `cv2.matchTemplate` with specific parameters
- **Test edge cases explicitly** - negative indices, zero-size inputs, missing files,
  out-of-bounds coordinates. These are where bugs hide

---

## Dependencies

| Package | Purpose |
|---------|---------|
| `pytest` | Test framework and runner |
| `numpy` | Array creation for test fixtures |
| `opencv-python-headless` | Image/video operations without GUI dependencies |

These are dev-only dependencies - not required for running the tools themselves.
