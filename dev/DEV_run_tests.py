"""
DEV Run Tests - Pytest Batch Runner with Dated Reports
-----------------------------
Discovers and runs pytest test suites from tools/*/tests/ subfolders.
Each tool's tests are self-contained and run in isolation. Generates dated
reports in dev/dev_output/ following the same per-tool subfolder convention
as DEV_batch_runner.py.

Output structure:
    dev/dev_output/
    |-- VIDEO_cursor_removal/
    |   \-- 202603212200/
    |       |-- pytest_report.json      # detailed test results
    |       \-- test_summary.json       # summary alongside other dev reports
    \-- image_review_and_rank_multi_project/
        \-- 202603212200/
            \-- ...

Usage:
    python DEV_run_tests.py                              # test all tools
    python DEV_run_tests.py --tool VIDEO_cursor_removal  # test one tool
    python DEV_run_tests.py --verbose                    # show full pytest output live

VERSION::20260808
STATUS::working
"""

import os
import sys
import json
import time
import subprocess
from datetime import datetime
from typing import List, Optional
from dataclasses import dataclass, field

#//===========================================================================
DEV_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(DEV_DIR, '..'))
TOOLS_DIR = os.path.join(PROJECT_ROOT, 'tools')
DEV_OUTPUT_DIR = os.path.join(DEV_DIR, 'dev_output')


#//===========================================================================
@dataclass
class ToolTestResult:
    """Result of running pytest on one tool's test suite."""
    tool_name: str
    test_dir: str
    exit_code: int = -1
    tests_collected: int = 0
    tests_passed: int = 0
    tests_failed: int = 0
    tests_skipped: int = 0
    tests_errors: int = 0
    duration_seconds: float = 0.0
    output_json_path: str = ""
    stdout: str = ""
    error: str = ""

    @property
    def status_tag(self) -> str:
        if self.exit_code == 0:
            return "PASS"
        if self.tests_failed > 0 or self.tests_errors > 0:
            return "FAIL"
        if self.exit_code == 5:
            return "SKIP"  # no tests collected
        return "ERR "

    @property
    def summary_line(self) -> str:
        return (f"{self.tests_passed} passed, {self.tests_failed} failed, "
                f"{self.tests_skipped} skipped, {self.tests_errors} errors")


#//===========================================================================
class TestRunner:
    """Discovers test suites per tool and runs pytest with report generation."""

    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.timestamp = datetime.now().strftime('%Y%m%d%H%M')
        self.results: List[ToolTestResult] = []

    def discover_test_suites(self) -> List[str]:
        """Find all tools/*/tests/ subfolders that contain test files."""
        suites = []
        if not os.path.isdir(TOOLS_DIR):
            return suites
        for entry in sorted(os.listdir(TOOLS_DIR)):
            tool_dir = os.path.join(TOOLS_DIR, entry)
            if not os.path.isdir(tool_dir):
                continue
            if entry.startswith('__') or entry.startswith('.'):
                continue
            tests_dir = os.path.join(tool_dir, 'tests')
            if not os.path.isdir(tests_dir):
                continue
            # Check that it contains at least one test_*.py file
            has_tests = any(
                f.startswith('test_') and f.endswith('.py')
                for f in os.listdir(tests_dir)
            )
            if has_tests:
                suites.append(entry)
        return suites

    def _ensure_output_dir(self, tool_name: str) -> str:
        """Create and return the timestamped output directory for a tool."""
        out_dir = os.path.join(DEV_OUTPUT_DIR, tool_name, self.timestamp)
        os.makedirs(out_dir, exist_ok=True)
        return out_dir

    def _parse_json_report(self, json_path: str, result: ToolTestResult):
        """Parse pytest-json report to extract counts."""
        if not os.path.isfile(json_path):
            return
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            summary = data.get('summary', {})
            result.tests_collected = summary.get('total', 0) or summary.get('collected', 0)
            result.tests_passed = summary.get('passed', 0)
            result.tests_failed = summary.get('failed', 0)
            result.tests_skipped = summary.get('skipped', 0) + summary.get('deselected', 0)
            result.tests_errors = summary.get('error', 0)
            result.duration_seconds = summary.get('duration', result.duration_seconds)
        except Exception as e:
            result.error = f"JSON parse error: {e}"

    def _parse_stdout_counts(self, stdout: str, result: ToolTestResult):
        """Fallback: parse pytest stdout summary line for counts."""
        # Look for lines like "5 passed, 1 failed in 0.42s"
        for line in reversed(stdout.splitlines()):
            line_stripped = line.strip()
            if 'passed' in line_stripped or 'failed' in line_stripped or 'error' in line_stripped:
                import re
                for pattern, attr in [
                    (r'(\d+)\s+passed', 'tests_passed'),
                    (r'(\d+)\s+failed', 'tests_failed'),
                    (r'(\d+)\s+skipped', 'tests_skipped'),
                    (r'(\d+)\s+error', 'tests_errors'),
                    (r'(\d+)\s+warning', None),
                ]:
                    m = re.search(pattern, line_stripped)
                    if m and attr:
                        setattr(result, attr, int(m.group(1)))
                result.tests_collected = (result.tests_passed + result.tests_failed
                                          + result.tests_skipped + result.tests_errors)
                # Parse duration "in X.XXs"
                dm = re.search(r'in\s+([\d.]+)s', line_stripped)
                if dm:
                    result.duration_seconds = float(dm.group(1))
                break

    def run_suite(self, tool_name: str) -> ToolTestResult:
        """Run pytest on a single tool's test suite."""
        suite_dir = os.path.join(TOOLS_DIR, tool_name, 'tests')
        result = ToolTestResult(tool_name=tool_name, test_dir=suite_dir)
        out_dir = self._ensure_output_dir(tool_name)

        # Build pytest command
        # --import-mode=importlib avoids module-name collisions between tools
        # that share test file basenames (e.g. test_expanded.py, test_utilities.py)
        cmd = [
            sys.executable, '-m', 'pytest',
            suite_dir,
            '-v',
            '--tb=short',
            '--import-mode=importlib',
        ]

        # JSON report via pytest-json-report if available, otherwise fall back to stdout parsing
        json_path = os.path.join(out_dir, 'pytest_report.json')
        result.output_json_path = json_path

        # Try to use --json-report (requires pytest-json-report plugin)
        # If not available, we still get stdout parsing
        cmd_with_json = cmd + [
            f'--json-report',
            f'--json-report-file={json_path}',
        ]

        start = time.time()
        try:
            # Try with json reporting first
            proc = subprocess.run(
                cmd_with_json,
                capture_output=True,
                text=True,
                timeout=300,
                cwd=PROJECT_ROOT,
            )
            result.exit_code = proc.returncode
            result.stdout = proc.stdout
            result.duration_seconds = time.time() - start

            # Check if json plugin was available
            if 'unrecognized arguments' in proc.stderr or '--json-report' in proc.stderr:
                # Fallback: run without json plugin
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=300,
                    cwd=PROJECT_ROOT,
                )
                result.exit_code = proc.returncode
                result.stdout = proc.stdout
                result.duration_seconds = time.time() - start

        except subprocess.TimeoutExpired:
            result.duration_seconds = time.time() - start
            result.error = "Timed out after 300s"
        except Exception as e:
            result.duration_seconds = time.time() - start
            result.error = str(e)[:200]

        # Parse counts from json report or stdout
        if os.path.isfile(json_path):
            self._parse_json_report(json_path, result)
        else:
            self._parse_stdout_counts(result.stdout, result)
            # Write a generated json report from parsed data
            try:
                report_data = {
                    'tool_name': tool_name,
                    'timestamp': self.timestamp,
                    'exit_code': result.exit_code,
                    'duration_seconds': result.duration_seconds,
                    'summary': {
                        'total': result.tests_collected,
                        'passed': result.tests_passed,
                        'failed': result.tests_failed,
                        'skipped': result.tests_skipped,
                        'errors': result.tests_errors,
                    },
                }
                with open(json_path, 'w', encoding='utf-8') as f:
                    json.dump(report_data, f, indent=2)
            except Exception:
                pass

        return result

    def run_all(self, suites: List[str]) -> List[ToolTestResult]:
        """Run pytest on all discovered tool suites."""
        self.results = []
        total = len(suites)

        print(f"Running {total} test suite(s)")
        print(f"Timestamp: {self.timestamp}")
        print("")

        for i, tool_name in enumerate(suites, 1):
            print(f"  [{i}/{total}] {tool_name} ", end="", flush=True)
            result = self.run_suite(tool_name)
            self.results.append(result)

            tag = result.status_tag
            dur = f"{result.duration_seconds:.1f}s"
            print(f"[{tag}] {result.summary_line} ({dur})")

            if self.verbose and result.stdout:
                for line in result.stdout.splitlines():
                    print(f"         {line}")

        return self.results

    def write_summary(self):
        """Write test_summary into each tool's dated subfolder in dev_output/."""
        summary_paths = []

        for r in self.results:
            out_dir = os.path.join(DEV_OUTPUT_DIR, r.tool_name, self.timestamp)
            os.makedirs(out_dir, exist_ok=True)

            summary_json_path = os.path.join(out_dir, 'test_summary.json')

            try:
                json_data = {
                    'tool_name': r.tool_name,
                    'timestamp': self.timestamp,
                    'date': datetime.now().isoformat(),
                    'status': r.status_tag.strip(),
                    'tests_collected': r.tests_collected,
                    'tests_passed': r.tests_passed,
                    'tests_failed': r.tests_failed,
                    'tests_skipped': r.tests_skipped,
                    'tests_errors': r.tests_errors,
                    'duration_seconds': r.duration_seconds,
                    'exit_code': r.exit_code,
                }
                with open(summary_json_path, 'w', encoding='utf-8') as f:
                    json.dump(json_data, f, indent=2)
            except Exception:
                pass

            summary_paths.append(summary_json_path)

        return summary_paths


    def print_summary(self):
        """Print console summary and write per-tool report files."""
        summary_paths = self.write_summary()

        # Print console summary table
        total_passed = sum(r.tests_passed for r in self.results)
        total_failed = sum(r.tests_failed for r in self.results)
        total_skipped = sum(r.tests_skipped for r in self.results)
        total_errors = sum(r.tests_errors for r in self.results)
        total_collected = sum(r.tests_collected for r in self.results)
        total_duration = sum(r.duration_seconds for r in self.results)
        suites_passed = sum(1 for r in self.results if r.exit_code == 0)

        print("")
        print("=" * 80)
        print("TEST BATCH SUMMARY")
        print("=" * 80)
        print(f"  Suites: {suites_passed}/{len(self.results)} passed")
        print(f"  Tests:  {total_collected} collected, {total_passed} passed, "
              f"{total_failed} failed, {total_skipped} skipped, {total_errors} errors")
        print(f"  Time:   {total_duration:.1f}s")
        print("")
        print("Reports saved to:")
        for p in summary_paths:
            print(f"  {os.path.dirname(p)}/")
        print("=" * 80)


#//===========================================================================
def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Run pytest test suites per tool with dated report output.",
        epilog="Examples:\n"
               "  python DEV_run_tests.py                              # all suites\n"
               "  python DEV_run_tests.py --tool VIDEO_cursor_removal  # one suite\n"
               "  python DEV_run_tests.py --verbose                    # show full output\n",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--tool', default=None,
                        help="Run tests for a single tool (tool folder name in tools/)")
    parser.add_argument('--verbose', action='store_true',
                        help="Show full pytest output for each suite")
    args = parser.parse_args()

    print("=" * 80)
    print("DEV Test Runner")
    print("=" * 80)
    print(f"  Date:     {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    if args.tool:
        print(f"  Target:   {args.tool}")
    print("")

    runner = TestRunner(verbose=args.verbose)

    # Determine suites to run
    if args.tool:
        suite_dir = os.path.join(TOOLS_DIR, args.tool, 'tests')
        if not os.path.isdir(suite_dir):
            print(f"Test suite not found: {suite_dir}")
            print(f"Available suites: {', '.join(runner.discover_test_suites()) or '(none)'}")
            sys.exit(1)
        suites = [args.tool]
    else:
        suites = runner.discover_test_suites()
        if not suites:
            print(f"No test suites found in {TOOLS_DIR}/*/tests/")
            print("Create a tests/ subfolder in a tool directory with test_*.py files to get started.")
            sys.exit(1)

    runner.run_all(suites)
    runner.print_summary()

    # Exit code: number of failed suites
    failed_suites = sum(1 for r in runner.results if r.exit_code != 0 and r.exit_code != 5)
    sys.exit(min(failed_suites, 127))


if __name__ == "__main__":
    main()
