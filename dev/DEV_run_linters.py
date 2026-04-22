"""
DEV Run Linters - Multi-Linter Runner
-----------------------------
Runs multiple linters (Ruff, Flake8, Black, Mypy, Pylint) on all tool Python files
and generates consolidated reports per file and an overall summary.

Features:
- Checks which linters are installed before running
- Runs all available linters on each tool file
- Generates individual per-file reports
- Generates a consolidated summary report
- Color-coded console output

Usage:
    python DEV_run_linters.py                           # lint all tools
    python DEV_run_linters.py --tool video_combine.py   # lint one tool
    python DEV_run_linters.py --linter ruff             # run only ruff

VERSION::20250320
"""

import os
import sys
import subprocess
import json
from datetime import datetime
from typing import List, Dict, Optional, Tuple, Set, Any
from dataclasses import dataclass

#//===========================================================================
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
DEV_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(DEV_DIR, 'dev_output', 'linter_reports')
IGNORED_DIRECTORIES = {'archive', 'backup', '__pycache__', 'removed'}

#//===========================================================================
@dataclass
class LinterResult:
    linter_name: str
    output: str
    return_code: int
    error: Optional[str] = None


class MultiLinterRunner:
    """Runs multiple linters on tool Python files."""

    def __init__(self, target_path: str, output_dir: str = None):
        self.target_path = os.path.abspath(target_path)
        self.output_dir = os.path.abspath(output_dir) if output_dir else OUTPUT_DIR
        self.results: Dict[str, List[LinterResult]] = {}
        self.available_linters: Set[str] = set()
        self.missing_linters: Set[str] = set()

        os.makedirs(self.output_dir, exist_ok=True)
        self._check_linter_availability()

    def _check_linter_availability(self):
        """Check which linters are installed and available."""
        linters = ['black', 'ruff', 'flake8', 'mypy', 'pylint']

        print("=" * 80)
        print("Checking linter availability...")
        print("=" * 80)

        for linter in linters:
            try:
                result = subprocess.run(
                    [sys.executable, "-m", linter, "--version"],
                    capture_output=True, text=True, timeout=10
                )
                if result.returncode == 0:
                    self.available_linters.add(linter)
                    version = result.stdout.strip().split('\n')[0]
                    print(f"  [OK] {linter:10} - {version}")
                else:
                    self.missing_linters.add(linter)
                    print(f"  [--] {linter:10} - Not available")
            except Exception:
                self.missing_linters.add(linter)
                print(f"  [--] {linter:10} - Not available")

        print("=" * 80)

        if self.missing_linters:
            print(f"\n  Missing linters: {', '.join(sorted(self.missing_linters))}")
            print(f"  Install with: pip install {' '.join(sorted(self.missing_linters))}")

        if not self.available_linters:
            print("\n  ERROR: No linters are available!")
            print("  Install at least one: pip install ruff black flake8")
            sys.exit(1)

        print(f"\n  Running with: {', '.join(sorted(self.available_linters))}\n")

    def _run_command(self, command: List[str], timeout: int = 60) -> Tuple[int, str, Optional[str]]:
        """Run a command and return its output."""
        try:
            process = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
            return process.returncode, process.stdout, process.stderr
        except subprocess.TimeoutExpired:
            return 1, "", f"Command timed out after {timeout} seconds"
        except Exception as e:
            return 1, "", str(e)

    def run_black(self, file_path: str) -> LinterResult:
        """Run Black formatter check."""
        cmd = [sys.executable, "-m", "black", "--check", "--diff", "--line-length", "120", file_path]
        rc, out, err = self._run_command(cmd)
        return LinterResult("black", out or err or "", rc)

    def run_ruff(self, file_path: str) -> LinterResult:
        """Run Ruff linter."""
        cmd = [sys.executable, "-m", "ruff", "check", "--line-length", "120", file_path]
        rc, out, err = self._run_command(cmd)
        return LinterResult("ruff", out or err or "", rc)

    def run_flake8(self, file_path: str) -> LinterResult:
        """Run Flake8 linter."""
        cmd = [sys.executable, "-m", "flake8", "--max-line-length", "120", file_path]
        rc, out, err = self._run_command(cmd)
        return LinterResult("flake8", out or err or "", rc)

    def run_mypy(self, file_path: str) -> LinterResult:
        """Run Mypy type checker."""
        cmd = [sys.executable, "-m", "mypy", "--ignore-missing-imports", file_path]
        rc, out, err = self._run_command(cmd)
        return LinterResult("mypy", out or err or "", rc)

    def run_pylint(self, file_path: str) -> LinterResult:
        """Run Pylint."""
        cmd = [sys.executable, "-m", "pylint", "--disable=C,R", "--max-line-length=120", file_path]
        rc, out, err = self._run_command(cmd)
        return LinterResult("pylint", out or err or "", rc)

    def discover_tool_files(self) -> List[str]:
        """Find all .py tool files."""
        tool_files = []
        if os.path.isfile(self.target_path):
            return [self.target_path]
        for root, dirs, files in os.walk(self.target_path):
            dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRECTORIES]
            for f in files:
                if f.endswith('.py') and not f.startswith('__'):
                    tool_files.append(os.path.join(root, f))
        return sorted(tool_files)

    def process_file(self, file_path: str):
        """Run all available linters on a single file."""
        self.results[file_path] = []
        file_name = os.path.basename(file_path)
        print(f"\n  Processing: {file_name}")

        linter_map = {
            'black': self.run_black,
            'ruff': self.run_ruff,
            'flake8': self.run_flake8,
            'mypy': self.run_mypy,
            'pylint': self.run_pylint,
        }

        for name, func in linter_map.items():
            if name in self.available_linters:
                print(f"    Running {name}...", end='', flush=True)
                result = func(file_path)
                status = "OK" if result.return_code == 0 else "ISSUES"
                print(f" {status}")
                self.results[file_path].append(result)

        # Save individual report
        self._save_individual_report(file_path, self.results[file_path])

    def _save_individual_report(self, file_path: str, results: List[LinterResult]):
        """Save a detailed report for a single file."""
        file_name = os.path.basename(file_path)
        base_name = os.path.splitext(file_name)[0]
        report_path = os.path.join(self.output_dir, f"{base_name}_linter_report.txt")

        with open(report_path, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write(f"Linter Report: {file_name}\n")
            f.write("=" * 80 + "\n")
            f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"File: {file_path}\n")
            f.write("=" * 80 + "\n\n")

            for result in results:
                f.write(f"\n{'='*60}\n")
                f.write(f"{result.linter_name.upper()}\n")
                f.write(f"{'='*60}\n\n")

                if result.error:
                    f.write(f"ERROR: {result.error}\n\n")
                elif result.return_code == 0:
                    f.write(f"No issues found.\n\n")
                else:
                    f.write(f"Issues:\n\n{result.output}\n")

    def process_all(self):
        """Run linters on all discovered files."""
        files = self.discover_tool_files()
        print(f"Linting {len(files)} files...")

        for fp in files:
            self.process_file(fp)

        self._save_summary()

    def _save_summary(self):
        """Save consolidated summary report."""
        summary_path = os.path.join(self.output_dir, f"linter_summary_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")

        total_files = len(self.results)
        clean_files = 0
        issue_files = 0
        linter_stats: Dict[str, Dict[str, int]] = {}

        for file_path, results in self.results.items():
            file_clean = True
            for result in results:
                if result.linter_name not in linter_stats:
                    linter_stats[result.linter_name] = {'ok': 0, 'issues': 0}
                if result.return_code == 0:
                    linter_stats[result.linter_name]['ok'] += 1
                else:
                    linter_stats[result.linter_name]['issues'] += 1
                    file_clean = False
            if file_clean:
                clean_files += 1
            else:
                issue_files += 1

        with open(summary_path, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write("SD Project Tools - Linter Summary\n")
            f.write("=" * 80 + "\n")
            f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Target: {self.target_path}\n")
            f.write(f"Files processed: {total_files}\n")
            f.write(f"Clean files: {clean_files}\n")
            f.write(f"Files with issues: {issue_files}\n")
            f.write("=" * 80 + "\n\n")

            # Per-linter stats
            f.write("LINTER STATISTICS:\n")
            f.write("-" * 40 + "\n")
            for linter, stats in sorted(linter_stats.items()):
                f.write(f"  {linter:10} OK: {stats['ok']:3}  Issues: {stats['issues']:3}\n")
            f.write("\n")

            # Per-file results
            f.write("PER-FILE RESULTS:\n")
            f.write("-" * 40 + "\n")
            for file_path in sorted(self.results.keys()):
                file_name = os.path.basename(file_path)
                results = self.results[file_path]
                statuses = []
                for r in results:
                    s = "OK" if r.return_code == 0 else "!!"
                    statuses.append(f"{r.linter_name}:{s}")
                f.write(f"  {file_name:40} {' '.join(statuses)}\n")

        print(f"\n{'='*60}")
        print(f"Linter summary saved to: {summary_path}")
        print(f"Files: {total_files} | Clean: {clean_files} | Issues: {issue_files}")
        print(f"{'='*60}")

    def _get_stats(self) -> Dict[str, Any]:
        """Compute summary statistics from results."""
        total_files = len(self.results)
        clean_files = 0
        issue_files = 0
        linter_stats: Dict[str, Dict[str, int]] = {}

        for file_path, results in self.results.items():
            file_clean = True
            for result in results:
                if result.linter_name not in linter_stats:
                    linter_stats[result.linter_name] = {'ok': 0, 'issues': 0}
                if result.return_code == 0:
                    linter_stats[result.linter_name]['ok'] += 1
                else:
                    linter_stats[result.linter_name]['issues'] += 1
                    file_clean = False
            if file_clean:
                clean_files += 1
            else:
                issue_files += 1

        return {
            'total_files': total_files,
            'clean_files': clean_files,
            'issue_files': issue_files,
            'linter_stats': linter_stats,
        }

    def generate_json(self) -> str:
        """Generate a JSON report with per-file linter results."""
        stats = self._get_stats()
        tools_list = []
        for file_path in sorted(self.results.keys()):
            file_name = os.path.basename(file_path)
            file_results = self.results[file_path]
            file_clean = all(r.return_code == 0 for r in file_results)
            linters = []
            for r in file_results:
                entry: Dict[str, Any] = {
                    'linter': r.linter_name,
                    'passed': r.return_code == 0,
                }
                if r.return_code != 0 and r.output:
                    entry['output'] = r.output.strip()
                if r.error:
                    entry['error'] = r.error
                linters.append(entry)
            tools_list.append({
                'file_name': file_name,
                'file_path': file_path,
                'all_passed': file_clean,
                'linters': linters,
            })

        output = {
            'report_type': 'linter_results',
            'generated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'target': self.target_path,
            'available_linters': sorted(self.available_linters),
            'missing_linters': sorted(self.missing_linters),
            'summary': {
                'total_files': stats['total_files'],
                'clean_files': stats['clean_files'],
                'files_with_issues': stats['issue_files'],
                'linter_stats': stats['linter_stats'],
            },
            'tools': tools_list,
        }
        return json.dumps(output, indent=2, ensure_ascii=False)

    def generate_txt_summary(self) -> str:
        """Generate a text summary for console/file output."""
        stats = self._get_stats()
        lines = []
        lines.append("=" * 80)
        lines.append("SD Project Tools - Linter Summary")
        lines.append("=" * 80)
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"Target: {self.target_path}")
        lines.append(f"Files processed: {stats['total_files']}")
        lines.append(f"Clean files: {stats['clean_files']}")
        lines.append(f"Files with issues: {stats['issue_files']}")
        lines.append("=" * 80)
        lines.append("")
        lines.append("LINTER STATISTICS:")
        lines.append("-" * 40)
        for linter, s in sorted(stats['linter_stats'].items()):
            lines.append(f"  {linter:10} OK: {s['ok']:3}  Issues: {s['issues']:3}")
        lines.append("")
        lines.append("PER-FILE RESULTS:")
        lines.append("-" * 40)
        for file_path in sorted(self.results.keys()):
            file_name = os.path.basename(file_path)
            results = self.results[file_path]
            statuses = []
            for r in results:
                st = "OK" if r.return_code == 0 else "!!"
                statuses.append(f"{r.linter_name}:{st}")
            lines.append(f"  {file_name:40} {' '.join(statuses)}")
        return '\n'.join(lines)


#//===========================================================================
DEV_OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dev_output')

def main():
    import argparse

    parser = argparse.ArgumentParser(description="Run linters on SD Project Tools")
    parser.add_argument('--tools-dir', default=TOOLS_DIR, help="Path to tools directory")
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help="Output directory for individual per-file reports")
    parser.add_argument('--tool', default=None, help="Lint a specific tool file")
    parser.add_argument('--linter', default=None, help="Run only a specific linter")
    parser.add_argument('--format', choices=['txt', 'json'], default='txt',
                        help="Output format: 'txt' for human-readable, 'json' for structured (default: txt)")
    parser.add_argument('--output', default=None,
                        help="Write consolidated report to this file. If not specified, auto-saves to dev_output/")
    parser.add_argument('--quiet', action='store_true',
                        help="Suppress console output (only write to file)")
    args = parser.parse_args()

    target = args.tools_dir
    if args.tool:
        tool_path = os.path.join(args.tools_dir, args.tool)
        if os.path.exists(tool_path):
            target = tool_path
        elif os.path.exists(args.tool):
            target = args.tool
        else:
            print(f"Tool file not found: {args.tool}")
            sys.exit(1)

    runner = MultiLinterRunner(target, args.output_dir)

    # If specific linter requested, filter
    if args.linter:
        if args.linter in runner.available_linters:
            runner.available_linters = {args.linter}
        else:
            print(f"Linter '{args.linter}' is not available.")
            sys.exit(1)

    runner.process_all()

    # Generate output in requested format
    if args.format == 'json':
        report_text = runner.generate_json()
        ext = '.json'
    else:
        report_text = runner.generate_txt_summary()
        ext = '.txt'

    if not args.quiet:
        print(report_text)

    # Determine output path
    output_path = args.output
    if not output_path:
        os.makedirs(DEV_OUTPUT_DIR, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_path = os.path.join(DEV_OUTPUT_DIR, f"linter_report_{timestamp}{ext}")

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(report_text)
    if not args.quiet:
        print(f"\nReport saved to: {output_path}")


if __name__ == "__main__":
    main()
