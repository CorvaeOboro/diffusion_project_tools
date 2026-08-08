# DEV Tools - Development, Maintenance & Testing

Tools specific to the **development, maintenance, and testing** of the sd_project_tools project.
These are NOT end-user tools - they monitor, validate, visualize, and document the toolset during development.

All DEV tools support CLI execution with `--format json` or `--format txt` output, enabling batch runs
whose results can be reviewed later in `dev/dev_output/` or consumed by other automated systems.

---

## Table of Contents

- [Quick Start - Batch Runners](#quick-start--batch-runners)
- [Batch CLI Workflow](#batch-cli-workflow)
  - [DEV_batch_runner.py](#dev_batch_runnerpy)
  - [DEV_run_tests.py](#dev_run_testspy)
  - [DEV_summary_report.py](#dev_summary_reportpy)
  - [Manual per-tool workflow](#manual-per-tool-workflow)
- [Tool Metadata Schema](#tool-metadata-schema)
- [DEV Tools](#dev-tools)
  - [DEV_tools_metadata_validator.py](#dev_tools_metadata_validatorpy)
  - [DEV_tools_dashboard.py](#dev_tools_dashboardpy)
  - [DEV_tools_tester.py](#dev_tools_testerpy)
  - [DEV_tools_image_generator.py](#dev_tools_image_generatorpy)
  - [DEV_generate_docs.py](#dev_generate_docspy)
  - [DEV_run_linters.py](#dev_run_linterspy)
  - [DEV_run_vulture.py](#dev_run_vulturepy)
  - [DEV_summary_report.py](#dev_summary_reportpy-1)
- [Output Directory](#output-directory)

---

## Quick Start - Batch Runners

The fastest way to run **all analyses** and **all tests** across every tool:

### DEV_batch_runner.py - All Analyses

Single-command orchestrator that runs every DEV analysis (validation, testing, linting, vulture,
bandit, dependency review) against each tool file, organizing outputs into per-tool dated subfolders.

**Examples:**
```bash
python dev/DEV_batch_runner.py                            # all tools x all analyses
python dev/DEV_batch_runner.py --tool video_combine.py    # one tool, all analyses
python dev/DEV_batch_runner.py --format txt               # text output
python dev/DEV_batch_runner.py --skip dep_review          # skip slow CVE audit
python dev/DEV_batch_runner.py --only validator vulture    # specific analyses only
```

### DEV_run_tests.py - All Pytest Suites

Discovers and runs every pytest test suite from `tools/*/tests/`, producing per-tool dated reports.

**Examples:**
```bash
python dev/DEV_run_tests.py                              # test all tools
python dev/DEV_run_tests.py --tool VIDEO_cursor_removal  # test one tool
python dev/DEV_run_tests.py --verbose                    # show full pytest output live
```

### DEV_summary_report.py - Priority Dashboard

Reads the latest batch reports for every tool and produces a **priority-ranked summary table**
showing which tools need the most refactoring attention. Replaces ad-hoc one-liner queries.

**Examples:**
```bash
python dev/DEV_summary_report.py                    # full table + JSON
python dev/DEV_summary_report.py --top 5             # show only top 5
python dev/DEV_summary_report.py --tool tensor_tools_all  # one tool
python dev/DEV_summary_report.py --format txt        # table only, no JSON
```

All output goes to `dev/dev_output/{tool_name}/{YYYYMMDDHHMM}/`.

---

## Batch CLI Workflow

### DEV_batch_runner.py

**Single-command orchestrator** that runs all DEV analysis tools against each tool file,
organizing outputs into **per-tool subfolders** inside `dev/dev_output/`. Each analyzed
tool gets its own folder containing all analysis reports.

> **This is the recommended way to run all analyses.** See [Quick Start](#quick-start--batch-runners) for examples.

**How it works:**
1. Discovers all `.py` tool files (or targets one via `--tool`)
2. For each tool file, creates a subfolder in `dev/dev_output/` named after the tool
3. Runs every registered DEV analysis against that file, writing output into its folder
4. Prints a per-tool summary table with OK/WARN/ERR counts, timing, and folder paths

**Analysis registry (run order per tool):**

| Short name | Script | What it runs |
|------------|--------|-------------|
| `validator` | `DEV_tools_metadata_validator.py` | Metadata validation |
| `tester` | `DEV_tools_tester.py` | Syntax & import testing |
| `linter` | `DEV_run_linters.py` | Code quality linting |
| `vulture` | `DEV_run_vulture.py` | Dead code detection |
| `bandit` | `DEV_run_bandit.py` | Security linting |
| `dep_review` | `dev_dependency_review.py` | Dependency review & CVE audit |

**Exit codes:** `OK` = no issues (exit 0), `WARN` = issues found (exit > 0), `ERROR` = tool crashed (exit < 0).

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--format json` | Output format passed to each analysis (default: json) |
| `--format txt` | Use text output for all analyses |
| `--tool FILE` | Analyze a single tool file (creates one subfolder) |
| `--only NAME [NAME ...]` | Run only listed analyses (by short name) |
| `--skip NAME [NAME ...]` | Skip listed analyses (by short name) |
| `--tools-dir DIR` | Override the tools directory path |

**Examples:**
```bash
python dev/DEV_batch_runner.py                            # all tools x all analyses
python dev/DEV_batch_runner.py --tool video_combine.py    # one tool, all analyses
python dev/DEV_batch_runner.py --format txt               # text output
python dev/DEV_batch_runner.py --skip dep_review          # skip slow CVE audit
python dev/DEV_batch_runner.py --only validator vulture    # specific analyses only
```

**Example console output:**
```
Analyzing 24 tool(s) x 6 analyses = 144 runs
Active analyses: validator, tester, linter, vulture, bandit, dep_review

[1/24] video_combine.py
         validator       [WARN]   0.5s
         tester          [WARN]   0.8s
         linter          [WARN]   1.2s
         vulture         [WARN]   0.6s
         bandit          [ OK ]   0.4s
         dep_review      [WARN]   3.1s
[2/24] video_webp_pingpong.py
         ...

BATCH RUN SUMMARY
  Tool File                                  OK  WARN  ERR     Time  Folder
  ---------------------------------------- ---- ----- ---- --------  -------
  video_combine.py                            1     5    0     6.6s  video_combine/202603202256/
  video_webp_pingpong.py                      0     6    0     5.8s  video_webp_pingpong/202603202256/
  ...

Output folders:
  C:\...\dev_output\video_combine\202603202256/ (6/6 files)
  C:\...\dev_output\video_webp_pingpong\202603202256/ (6/6 files)
```

---

### DEV_run_tests.py

**Pytest batch runner** that discovers and runs all test suites from `tools/*/tests/`, producing per-tool
dated reports in `dev/dev_output/{tool_name}/{YYYYMMDDHHMM}/`.

> **This is the recommended way to run all tests.** See [Quick Start](#quick-start--batch-runners) for examples.

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--tool NAME` | Run tests for a single tool (tool folder name in `tools/`) |
| `--verbose` | Show full pytest output for each suite |

**Examples:**
```bash
python dev/DEV_run_tests.py                              # test all tools
python dev/DEV_run_tests.py --tool VIDEO_cursor_removal  # test one tool
python dev/DEV_run_tests.py --verbose                    # show full pytest output live
```

---

### DEV_summary_report.py

**Cross-tool priority dashboard** that scans all `dev/dev_output/` tool folders, reads the
latest batch of JSON reports for each tool, and produces a weighted priority score ranking
which tools need the most attention.

**How it works:**
1. Discovers all tool folders in `dev/dev_output/`
2. Finds the latest `YYYYMMDDHHMM` subfolder for each tool
3. Reads all available report JSONs (bandit, validation, vulture, linter, test, dependency)
4. Also reads the latest `test_summary.json` for pytest results
5. Computes a weighted priority score per tool
6. Outputs a sorted table to console and/or a JSON summary file

**Priority weights:**

| Metric | Weight | Source report |
|--------|--------|---------------|
| Bandit severity HIGH | x10 | `bandit_report.json` |
| Bandit severity MEDIUM | x5 | `bandit_report.json` |
| Bandit severity LOW | x1 | `bandit_report.json` |
| Pytest failures | x8 | `test_summary.json` |
| Validation errors | x3 | `validation_report.json` |
| Validation warnings | x1 | `validation_report.json` |
| Vulture findings | x1 | `vulture_report.json` |
| Linter failures | x2 | `linter_report.json` (count of failing linters) |
| CVE vulnerabilities | x2 | `dependency_report.json` |
| Missing dependencies | x5 | `dependency_report.json` |

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--format txt` | Console table only (no JSON file) |
| `--format json` | JSON file only (no console table) |
| `--format both` | Both console table and JSON file (default) |
| `--top N` | Show only top N tools by priority score |
| `--tool NAME` | Summarize a single tool folder |
| `--output PATH` | Write JSON report to a specific path |
| `--output-dir DIR` | Override the `dev_output/` directory |
| `--quiet` | Suppress console output |

**Examples:**
```bash
python dev/DEV_summary_report.py                             # full table + json
python dev/DEV_summary_report.py --top 5                     # top 5 only
python dev/DEV_summary_report.py --tool tensor_tools_all      # single tool
python dev/DEV_summary_report.py --format txt                 # table only
python dev/DEV_summary_report.py --format json --quiet        # json to file only
```

**Example console output:**
```
DEV PRIORITY SUMMARY  (2026-03-23 13:02:23)
========================================================================================================================
  #  Tool                                       Score  B-Hi B-Med B-Lo  V-Err V-Wrn  Vult  Lint  Deps         Tests
------------------------------------------------------------------------------------------------------------------------
  1  video_psd_to_timelapse_anim                  119     0     0   19      0     1    24   4/5    16         28/28
  2  VIDEO_music_sync                              92     0     0    3      0     0    17   5/5    16         15/15
  3  image_editor_layered                          90     0     0    0      0     1    42   5/5    16         10/10
  ...
```

**JSON output:** Saved to `dev/dev_output/summary_report_{YYYYMMDDHHMM}.json`.

---

### Manual per-tool workflow

All six analysis tools also support being run individually with the same `--tool` / `--format` /
`--quiet` / `--output` CLI pattern:

```bash
python dev/DEV_tools_metadata_validator.py --tool video_combine.py --format json --quiet
python dev/DEV_tools_tester.py --tool video_combine.py --format json --quiet
python dev/DEV_run_linters.py --tool video_combine.py --format json --quiet
python dev/DEV_run_vulture.py --tool video_combine.py --format json --quiet
python dev/DEV_run_bandit.py --tool video_combine.py --format json --quiet
python dev/dev_dependency_review.py --tool video_combine.py --format json --quiet
```

---

## Tool Metadata Schema

Each tool in `/tools/` uses a **module-level docstring** as its metadata source.
The docstring is the single source of truth - the DEV tools parse it to extract metadata
for dashboards, validation, documentation, website generation, and reporting.

### Overview Table

| Field | Format | Required | Example |
|-------|--------|----------|---------|
| **Title** | First non-empty line of docstring | Required | `VIDEO WEBP PINGPONG CONVERTER` |
| **Description** | Body text after the title line | Required | Free-form text describing the tool |
| `VERSION::` | `YYYYMMDD` | Required | `VERSION::20251001` |
| `STATUS::` | `wip \| working \| stable \| deprecated` | Recommended | `STATUS::working` |
| `TODO:` | Section header followed by planned work items | Optional | `TODO:\nadd batch mode` |
| `Features:` | Section header followed by capability list | Optional | `Features:\n- drag and drop` |

### Meta-Variable Details

#### TITLE (Required)

The **first non-empty line** of the module docstring. By convention this should be UPPERCASE.

**Why it matters:** The title is the primary display name of the tool across every surface -
the dashboard table, website catalog, documentation pages, and all validation reports. Without
a title the tool appears as `(none)` and cannot be identified by name in any output.

**Format:** Free-form text, uppercase by convention, on the very first non-empty line of the docstring.

```python
"""
VIDEO WEBP PINGPONG CONVERTER
...
"""
```

#### DESCRIPTION (Required)

The **body text** that follows the title line. Should be at least one sentence explaining what
the tool does, its primary use case, and any key behaviors.

**Why it matters:** The description is shown in the website catalog, Markdown documentation,
and the dashboard detail panel. It helps developers quickly understand a tool's purpose without
reading the source code. A missing or very short description triggers a validation warning.

**Format:** Free-form text, starting on the line after the title. Continues until a meta-variable
line (`KEY::VALUE`) or a section header (`TODO:`, `Features:`) is encountered.

```python
"""
VIDEO WEBP PINGPONG CONVERTER
Converts animated WebP files to ping-pong loops by reversing and appending frames.
Supports batch processing via drag-and-drop or folder selection.
...
"""
```

#### VERSION::YYYYMMDD (Required)

Tracks **when the tool was last meaningfully modified**, formatted as an 8-digit date.

**Why it matters:** VERSION is critical for:
1. Knowing if a tool is current or stale
2. Sorting tools by recency in the dashboard
3. Detecting which tools changed between development cycles
4. Generating changelogs and release notes

Use the date of the last meaningful code change, or the last pushed datetime.
The format must be exactly 8 digits (`YYYYMMDD`) with no separators - this strict format
enables automated sorting, comparison, and staleness detection.

**Format:** `VERSION::YYYYMMDD` on its own line inside the docstring.

```python
"""
...
VERSION::20251001
"""
```

#### STATUS:: (Recommended)

Communicates the **development readiness** of the tool. Helps developers and automated systems
quickly filter which tools are production-ready vs. experimental.

**Why it matters:** Without a STATUS, the tool's reliability is ambiguous. The dashboard, website
badges, and CI reports all depend on matching these exact values for filtering and display.
Free-form status descriptions are not supported - use the description text or a TODO section
for additional context.

**Valid values:**

| Value | Meaning |
|-------|---------|
| `wip` | Work in progress - not yet functional or reliable |
| `working` | Functional and usable, may have minor issues |
| `stable` | Tested, reliable, considered production-ready |
| `deprecated` | No longer maintained, may be removed in the future |

**Format:** `STATUS::value` on its own line inside the docstring.

```python
"""
...
STATUS::working
"""
```

#### TODO: (Optional)

A **section header** followed by lines describing planned work, known issues, or future features.

**Why it matters:** The dashboard and reports surface TODO sections so developers can quickly
see what work remains on each tool. Useful for tracking technical debt and planning sprints.

**Format:** `TODO:` on its own line, followed by indented or plain-text items.

```python
"""
...
TODO:
add batch mode
fix memory leak on large files
"""
```

#### Features: (Optional)

A **section header** followed by a list of the tool's capabilities.

**Why it matters:** The features list is surfaced in the dashboard detail panel and can be
used by documentation generators to produce feature lists for the website or README.

**Format:** `Features:` on its own line, followed by list items.

```python
"""
...
Features:
- drag and drop file loading
- batch processing
- progress bar with ETA
"""
```

### Complete Docstring Example

```python
"""
VIDEO WEBP PINGPONG CONVERTER
Converts animated WebP files to ping-pong loops by reversing and appending frames.
Supports batch processing via drag-and-drop or folder selection.

Features:
- drag and drop single or multiple WebP files
- optional save-to-subfolder mode
- threaded conversion with progress reporting

TODO:
add CLI argument support for headless batch runs
add option to control output quality

VERSION::20251001
STATUS::working
"""
```

---

## DEV Tools

### DEV_tools_metadata_validator.py

Validates tool Python files for proper **docstring metadata**. This is the foundation library
that other DEV tools import from - it provides the `ToolMetadataValidator` class, `ToolMetadata`
dataclass, and `ValidationIssue` model used across the entire dev toolchain.

**What it checks:**
- Module-level docstring exists
- Title is present (first non-empty line)
- Description is present and meaningful (>10 characters)
- `VERSION::YYYYMMDD` is present and correctly formatted as a valid date
- `STATUS::` is present and uses one of the recognized values (`wip`, `working`, `stable`, `deprecated`)
- `TODO:` and `Features:` sections are detected and extracted
- AST syntax validity (can the file be parsed at all?)
- Duplicate import detection

**Actionable output:** Every issue includes a detailed `reason` (what's wrong), `explanation`
(why it matters and what the field is for), and `suggested_fix` (exact code to add or change).

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--format txt` | Human-readable text report (default) |
| `--format json` | Structured JSON with full remediation per issue |
| `--detailed` | In `txt` mode, include full remediation guidance inline per issue |
| `--tool FILE` | Validate a single tool file instead of all tools |
| `--output PATH` | Write report to a specific file path |
| `--quiet` | Suppress console output, only write to file |
| `--tools-dir DIR` | Override the tools directory path |

**Examples:**
```bash
python dev/DEV_tools_metadata_validator.py                                # validate all, txt
python dev/DEV_tools_metadata_validator.py --format json                  # validate all, json
python dev/DEV_tools_metadata_validator.py --format txt --detailed        # full remediation in txt
python dev/DEV_tools_metadata_validator.py --tool video_combine.py        # validate one tool
python dev/DEV_tools_metadata_validator.py --format json --quiet          # json to file only
```

**JSON output structure:**
```json
{
  "report_type": "metadata_validation",
  "generated": "2026-03-20 21:13:44",
  "tools_directory": "C:\\PROJECTS\\SD_PROJECT_TOOLS\\tools",
  "summary": { "total_tools": 24, "tools_with_errors": 6, "tools_clean": 10, ... },
  "tools": [
    {
      "file_name": "video_webp_pingpong.py",
      "file_path": "C:\\...\\tools\\video_webp_pingpong.py",
      "metadata": { "title": null, "version": null, "status": null, ... },
      "code_stats": { "line_count": 435, "class_count": 3, "function_count": 15, ... },
      "validation": { "has_errors": true, "error_count": 1, ... },
      "issues": [
        {
          "severity": "error",
          "field": "docstring",
          "message": "No module-level docstring found",
          "reason": "Module-level docstring is required.",
          "explanation": "Every tool file must begin with a triple-quoted docstring...",
          "suggested_fix": "Add a docstring at the top of the file:\n  \"\"\"..."
        }
      ]
    }
  ]
}
```

---

### DEV_tools_dashboard.py

Visual **tkinter dark-themed dashboard** for reviewing all tool metadata at a glance during development.

**Features:**
- Sortable and filterable table with columns: status icon, file name, title, version, status, lines, classes, functions, errors, warnings
- Color-coded row backgrounds: green for clean, yellow for warnings, red for errors
- Filter dropdown: All, Has Errors, Has Warnings, Clean, Missing VERSION, Missing STATUS, Has TODO, WIP, Working, Stable
- Live search by filename, title, or description
- Detail panel with four tabs:
  - **Overview** - file path, title, version, status, code stats, TODO text, features text, meta fields
  - **Docstring** - full raw docstring text
  - **Issues** - all validation issues with severity and field
  - **Imports** - unique imports list with duplicate markers
- Summary statistics bar: total tools, total lines, classes, functions, error count, warning count
- Action buttons: Refresh, Run Validator (saves report), Run Linters, Run Tests, Open in Editor
- Opens selected tool in VS Code or the system default editor

**Usage:**
```bash
python dev/DEV_tools_dashboard.py
```

---

### DEV_tools_tester.py

Runs **syntax checks, import validation, and load tests** on all tool files and produces
per-tool reports and a consolidated summary.

**Tests performed per tool:**

| Test | What it checks |
|------|---------------|
| `syntax` | Can the file be parsed by Python's AST without syntax errors? |
| `docstring` | Does the file have a module-level docstring of meaningful length? |
| `imports` | Are all imported modules available in the current Python environment? Reports missing packages by name. |
| `duplicates` | Are there duplicate import statements? Reports which modules and which lines. |
| `load` | Can a module spec be created from the file? (dry-run, does not execute the tool) |

**Actionable output:** Each test result includes `passed` (bool), `message` (short summary),
and `details` (full context including missing module names, duplicate line numbers, tracebacks).

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--format txt` | Human-readable text summary (default) |
| `--format json` | Structured JSON with per-tool test results |
| `--tool FILE` | Test a single tool file instead of all tools |
| `--skip-import` | Skip the module import availability test (faster) |
| `--output PATH` | Write consolidated report to a specific file path |
| `--quiet` | Suppress console output, only write to file |
| `--tools-dir DIR` | Override the tools directory path |
| `--output-dir DIR` | Override the individual per-tool report output directory |

**Examples:**
```bash
python dev/DEV_tools_tester.py                                    # test all, txt
python dev/DEV_tools_tester.py --format json                      # test all, json
python dev/DEV_tools_tester.py --tool video_combine.py            # test one tool
python dev/DEV_tools_tester.py --skip-import --format json        # skip imports, json output
python dev/DEV_tools_tester.py --format json --quiet              # json to file only
```

**JSON output structure:**
```json
{
  "report_type": "tool_tests",
  "generated": "2026-03-20 21:14:09",
  "summary": { "tools_tested": 24, "all_passed": 18, "with_failures": 6 },
  "tools": [
    {
      "file_name": "video_webp_pingpong.py",
      "file_path": "C:\\...\\tools\\video_webp_pingpong.py",
      "all_passed": false,
      "passed_count": 2,
      "failed_count": 3,
      "tests": [
        { "test_name": "syntax", "passed": true, "message": "File parses successfully" },
        { "test_name": "imports", "passed": false, "message": "2 missing module(s): PyQt5, imageio",
          "details": "Missing modules: PyQt5, imageio" }
      ]
    }
  ]
}
```

---

### DEV_tools_image_generator.py

Generates **treemap PNG visualizations** of each tool's code structure, giving an at-a-glance
view of complexity and organization.

**How it works:**
1. Parses each tool file using AST to extract classes, functions, and methods
2. Computes line counts per element to determine relative size
3. Lays out elements as a squarified treemap with size-proportional rectangles
4. Renders to a 1600x900 PNG image with a dark background

**Color scheme:**
- **Blue** - Classes
- **Green** - Module-level functions
- **Purple** - Methods (inside classes)
- **Yellow** - Large/important methods (>50 lines)
- **Gray** - Small utility functions (<10 lines)

**Title bar** on each image shows the tool name, VERSION, STATUS, class count, function count,
and approximate total lines.

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--tool FILE` | Generate treemap for a single tool file |
| `--tools-dir DIR` | Override the tools directory path |
| `--output-dir DIR` | Override the output directory for images |

**Examples:**
```bash
python dev/DEV_tools_image_generator.py                           # generate all treemaps
python dev/DEV_tools_image_generator.py --tool video_combine.py   # generate one
```

**Output:** PNG images saved to `dev/dev_output/treemaps/`, named `{tool_name}_treemap.png`.

---

### DEV_generate_docs.py

Generates **documentation and a website catalog page** from tool metadata, grouping tools
by their filename prefix category.

**What it produces:**
- `dev/dev_output/tools_catalog.html` - A dark-themed HTML page listing all tools with titles,
  descriptions, version badges, status badges, and links to the GitHub source files.
  Tools are grouped by category with summary statistics.
- `dev/dev_output/tools_catalog.md` - A Markdown catalog with tables per category, suitable
  for inclusion in a README or wiki.

**Category mapping by filename prefix:**

| Prefix | Category |
|--------|----------|
| `image_`, `IMAGE_` | Image Tools |
| `video_`, `VIDEO_` | Video Tools |
| `gen_` | Generation Tools |
| `tensor_` | Tensor / Model Tools |
| `voice_`, `audio_` | Voice / Audio Tools |
| `project_` | Project Tools |
| `lora_` | LoRA Tools |
| `sd_` | SD WebUI Tools |
| *(other)* | Other |

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--tools-dir DIR` | Override the tools directory path |
| `--output-dir DIR` | Override the output directory |

**Examples:**
```bash
python dev/DEV_generate_docs.py                                   # generate all docs
python dev/DEV_generate_docs.py --output-dir ../docs              # custom output location
```

---

### DEV_run_linters.py

**Multi-linter runner** that checks code quality across all tool files using every available
linter and produces per-file and consolidated reports.

**Linters supported:**

| Linter | What it checks |
|--------|---------------|
| **Ruff** | Fast Python linter covering flake8, isort, pyupgrade rules |
| **Flake8** | PEP 8 style, logical errors, complexity |
| **Black** | Code formatting check (diff mode, does not modify files) |
| **Mypy** | Static type checking (with `--ignore-missing-imports`) |
| **Pylint** | Errors and warnings (convention/refactor checks disabled for speed) |

The runner auto-detects which linters are installed and only runs those that are available.
Missing linters are reported with install instructions.

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--format txt` | Human-readable text summary (default) |
| `--format json` | Structured JSON with per-file linter results |
| `--tool FILE` | Lint a single tool file instead of all tools |
| `--linter NAME` | Run only a specific linter (e.g., `ruff`) |
| `--output PATH` | Write consolidated report to a specific file path |
| `--quiet` | Suppress console output, only write to file |
| `--tools-dir DIR` | Override the tools directory path |
| `--output-dir DIR` | Override the individual per-file report output directory |

**Examples:**
```bash
python dev/DEV_run_linters.py                                     # lint all, txt
python dev/DEV_run_linters.py --format json                       # lint all, json
python dev/DEV_run_linters.py --tool video_combine.py             # lint one tool
python dev/DEV_run_linters.py --linter ruff --format json         # ruff only, json
python dev/DEV_run_linters.py --format json --quiet               # json to file only
```

**JSON output structure:**
```json
{
  "report_type": "linter_results",
  "generated": "2026-03-20 21:15:00",
  "available_linters": ["black", "ruff"],
  "missing_linters": ["flake8", "mypy", "pylint"],
  "summary": { "total_files": 24, "clean_files": 10, "files_with_issues": 14 },
  "tools": [
    {
      "file_name": "video_combine.py",
      "file_path": "C:\\...\\tools\\video_combine.py",
      "all_passed": false,
      "linters": [
        { "linter": "ruff", "passed": false, "output": "video_combine.py:45:1 F401..." },
        { "linter": "black", "passed": true }
      ]
    }
  ]
}
```

---

### DEV_run_vulture.py

**Dead code detection** using [vulture](https://github.com/jendrikseipp/vulture). Finds unused
functions, classes, imports, variables, methods, attributes, properties, and unreachable code
via static analysis.

Vulture assigns a **confidence value** (60-100%) to each finding:

| Confidence | Code types |
|------------|------------|
| 100% | Function/method/class arguments, unreachable code |
| 90% | Unused imports |
| 60% | Unused attributes, classes, functions, methods, properties, variables |

**Vulture error codes:**

| Code | Description |
|------|-------------|
| V101 | Unused attribute |
| V102 | Unused class |
| V103 | Unused function |
| V104 / F401 | Unused import |
| V105 | Unused property |
| V106 | Unused method |
| V107 / F841 | Unused variable |
| V201 | Unreachable code |

**Actionable output:** Every finding includes the line number, confidence %, and a detailed
`reason` (what's wrong), `explanation` (why dead code matters for this specific type), and
`suggested_fix` (how to resolve it or when to whitelist).

**CLI flags:**

| Flag | Description |
|------|-------------|
| `--format txt` | Human-readable text report (default) |
| `--format json` | Structured JSON with per-file findings and remediation |
| `--tool FILE` | Scan a single tool file instead of all tools |
| `--min-confidence N` | Only report findings with confidence >= N% (default: 60) |
| `--output PATH` | Write consolidated report to a specific file path |
| `--quiet` | Suppress console output, only write to file |
| `--tools-dir DIR` | Override the tools directory path |

**Examples:**
```bash
python dev/DEV_run_vulture.py                                     # scan all, txt
python dev/DEV_run_vulture.py --format json                        # scan all, json
python dev/DEV_run_vulture.py --tool video_combine.py              # scan one tool
python dev/DEV_run_vulture.py --min-confidence 80 --format json    # only >=80% confidence
python dev/DEV_run_vulture.py --format json --quiet                # json to file only
```

**JSON output structure:**
```json
{
  "report_type": "vulture_dead_code",
  "generated": "2026-03-20 21:24:06",
  "vulture_version": "vulture 2.15",
  "summary": {
    "total_files": 24, "files_with_findings": 18, "clean_files": 6,
    "total_findings": 95,
    "findings_by_type": { "unused import": 12, "unused method": 40, ... }
  },
  "tools": [
    {
      "file_name": "video_webp_pingpong.py",
      "file_path": "C:\\...\\tools\\video_webp_pingpong.py",
      "finding_count": 5,
      "findings": [
        {
          "line_number": 9,
          "message": "unused import 'QEvent'",
          "confidence": 90,
          "code": "V104",
          "reason": "An imported module or name is never used in this file.",
          "explanation": "Unused imports add unnecessary load time...",
          "suggested_fix": "Remove the unused import statement..."
    }
  ]
}
```

---

## Output Directory

All DEV tool outputs go into `dev/dev_output/`. When using the batch runner, each analyzed
tool gets its own subfolder containing all analysis reports:

```
dev/dev_output/
|-- video_combine/                            # one folder per tool (from DEV_batch_runner.py)
|   |-- 202603202256/                         # YYYYMMDDHHMM batch timestamp subfolder
|   |   |-- validation_report.json
|   |   |-- test_report.json
|   |   |-- linter_report.json
|   |   |-- vulture_report.json
|   |   |-- bandit_report.json
|   |   \-- dependency_report.json
|   \-- 202603211430/                         # next batch run keeps history
|       \-- ...
|-- video_webp_pingpong/
|   \-- 202603202256/
|       \-- ...
|-- image_review_and_rank/
|   \-- ...
|-- tools_catalog.html                        # from DEV_generate_docs.py
|-- tools_catalog.md                          # from DEV_generate_docs.py
\-- treemaps/                                 # from DEV_tools_image_generator.py
    |-- video_combine_treemap.png
    \-- ...