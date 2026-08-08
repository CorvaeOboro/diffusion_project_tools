"""
DEV Batch Runner - Orchestrate All DEV Tools Per-Tool
-----------------------------
Runs all DEV analysis tools against each tool file, organizing outputs into
per-tool subfolders inside dev_output/. Each analyzed tool gets its own folder
containing all analysis reports - validation, testing, linting, dead code,
security, and dependency review.

Output structure:
    dev/dev_output/
    |-- video_combine/
    |   \-- 202603202256/              # YYYYMMDDHHMM batch timestamp
    |       |-- validation_report.json
    |       |-- test_report.json
    |       |-- linter_report.json
    |       |-- vulture_report.json
    |       |-- bandit_report.json
    |       \-- dependency_report.json
    |-- video_webp_pingpong/
    |   \-- 202603202256/
    |       \-- ...
    \-- ...

Usage:
    python DEV_batch_runner.py                          # analyze all tools
    python DEV_batch_runner.py --tool video_combine.py  # analyze one tool
    python DEV_batch_runner.py --format txt             # text output instead of json
    python DEV_batch_runner.py --skip dep_review        # skip slow CVE audit
    python DEV_batch_runner.py --only validator linter   # run specific analyses

VERSION::20250320
STATUS::working
"""

import os
import sys
import time
import subprocess
from datetime import datetime
from typing import List, Dict, Optional, Any, Set
from dataclasses import dataclass, field

#//===========================================================================
DEV_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.abspath(os.path.join(DEV_DIR, '..', 'tools'))
DEV_OUTPUT_DIR = os.path.join(DEV_DIR, 'dev_output')
IGNORED_DIRECTORIES = {'archive', 'backup', '__pycache__', 'removed'}

# Registry of DEV analysis tools
# Each tool supports: --tool FILE --format FMT --quiet --output PATH
TOOL_REGISTRY = [
    {
        'name': 'validator',
        'script': 'DEV_tools_metadata_validator.py',
        'description': 'Metadata validation',
        'output_prefix': 'validation_report',
    },
    {
        'name': 'tester',
        'script': 'DEV_tools_tester.py',
        'description': 'Syntax & import testing',
        'output_prefix': 'test_report',
    },
    {
        'name': 'linter',
        'script': 'DEV_run_linters.py',
        'description': 'Code quality linting',
        'output_prefix': 'linter_report',
    },
    {
        'name': 'vulture',
        'script': 'DEV_run_vulture.py',
        'description': 'Dead code detection',
        'output_prefix': 'vulture_report',
    },
    {
        'name': 'bandit',
        'script': 'DEV_run_bandit.py',
        'description': 'Security linting',
        'output_prefix': 'bandit_report',
    },
    {
        'name': 'dep_review',
        'script': 'dev_dependency_review.py',
        'description': 'Dependency review & CVE audit',
        'output_prefix': 'dependency_report',
    },
]


#//===========================================================================
@dataclass
class AnalysisResult:
    """Result of running one DEV analysis tool on one target tool file."""
    analysis_name: str
    target_tool: str
    exit_code: int = -1
    output_path: str = ""
    duration_seconds: float = 0.0
    error: str = ""
    skipped: bool = False

    @property
    def status_tag(self) -> str:
        if self.skipped:
            return "SKIP"
        if self.exit_code == 0:
            return " OK "
        if self.exit_code > 0:
            return "WARN"
        return "ERR "


@dataclass
class ToolSummary:
    """Aggregated results for a single target tool file."""
    tool_name: str
    tool_path: str
    output_dir: str
    results: List[AnalysisResult] = field(default_factory=list)
    total_duration: float = 0.0

    @property
    def ran_count(self) -> int:
        return sum(1 for r in self.results if not r.skipped)

    @property
    def ok_count(self) -> int:
        return sum(1 for r in self.results if not r.skipped and r.exit_code == 0)

    @property
    def warn_count(self) -> int:
        return sum(1 for r in self.results if not r.skipped and r.exit_code > 0)

    @property
    def err_count(self) -> int:
        return sum(1 for r in self.results if not r.skipped and r.exit_code < 0)


#//===========================================================================
class BatchRunner:
    """Runs all DEV analysis tools per target tool, organizing outputs into subfolders."""

    def __init__(self, tools_dir: str = None, fmt: str = 'json',
                 only: Optional[List[str]] = None, skip: Optional[List[str]] = None):
        self.tools_dir = os.path.abspath(tools_dir) if tools_dir else TOOLS_DIR
        self.fmt = fmt
        self.only = set(only) if only else None
        self.skip = set(skip) if skip else set()
        self.tool_summaries: List[ToolSummary] = []
        self.timestamp = datetime.now().strftime('%Y%m%d%H%M')

    def discover_tool_files(self) -> List[str]:
        """Find all .py tool files in the tools directory."""
        tool_files = []
        for root, dirs, files in os.walk(self.tools_dir):
            dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRECTORIES]
            for f in sorted(files):
                if f.endswith('.py') and not f.startswith('__'):
                    tool_files.append(os.path.join(root, f))
        return sorted(tool_files)

    def _should_run_analysis(self, analysis_name: str) -> bool:
        """Check if a DEV analysis tool should run based on --only / --skip."""
        if self.only is not None:
            return analysis_name in self.only
        return analysis_name not in self.skip

    def _tool_folder_name(self, tool_filename: str) -> str:
        """Derive folder name from tool filename (strip .py extension)."""
        return os.path.splitext(tool_filename)[0]

    def _run_single_analysis(self, tool_entry: Dict[str, Any], target_file: str,
                              output_dir: str) -> AnalysisResult:
        """Run one DEV analysis tool against one target tool file."""
        analysis_name = tool_entry['name']
        target_name = os.path.basename(target_file)
        result = AnalysisResult(analysis_name=analysis_name, target_tool=target_name)

        if not self._should_run_analysis(analysis_name):
            result.skipped = True
            return result

        script_path = os.path.join(DEV_DIR, tool_entry['script'])
        if not os.path.exists(script_path):
            result.error = f"Script not found: {tool_entry['script']}"
            return result

        ext = '.json' if self.fmt == 'json' else '.txt'
        output_path = os.path.join(
            output_dir,
            f"{tool_entry['output_prefix']}{ext}"
        )
        result.output_path = output_path

        cmd = [
            sys.executable, script_path,
            '--tool', target_name,
            '--format', self.fmt,
            '--quiet',
            '--output', output_path,
        ]

        start = time.time()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
                cwd=DEV_DIR,
            )
            result.exit_code = proc.returncode
            result.duration_seconds = time.time() - start

            if not os.path.exists(output_path) and proc.stderr:
                result.error = proc.stderr.strip()[:200]

        except subprocess.TimeoutExpired:
            result.duration_seconds = time.time() - start
            result.error = "Timed out after 300s"

        except Exception as e:
            result.duration_seconds = time.time() - start
            result.error = str(e)[:200]

        return result

    def run_tool(self, tool_path: str) -> ToolSummary:
        """Run all DEV analyses on a single target tool file."""
        tool_name = os.path.basename(tool_path)
        folder_name = self._tool_folder_name(tool_name)
        output_dir = os.path.join(DEV_OUTPUT_DIR, folder_name, self.timestamp)
        os.makedirs(output_dir, exist_ok=True)

        summary = ToolSummary(
            tool_name=tool_name,
            tool_path=tool_path,
            output_dir=output_dir,
        )

        analysis_count = len(TOOL_REGISTRY)
        for j, tool_entry in enumerate(TOOL_REGISTRY, 1):
            aname = tool_entry['name']
            if not self._should_run_analysis(aname):
                result = AnalysisResult(
                    analysis_name=aname, target_tool=tool_name, skipped=True
                )
                summary.results.append(result)
                continue

            result = self._run_single_analysis(tool_entry, tool_path, output_dir)
            summary.results.append(result)
            summary.total_duration += result.duration_seconds

        return summary

    def run_all(self, target_files: List[str]) -> List[ToolSummary]:
        """Run all analyses on all target files."""
        self.tool_summaries = []
        os.makedirs(DEV_OUTPUT_DIR, exist_ok=True)

        total_tools = len(target_files)
        active_analyses = [t['name'] for t in TOOL_REGISTRY
                           if self._should_run_analysis(t['name'])]
        analyses_per_tool = len(active_analyses)

        print(f"Analyzing {total_tools} tool(s) x {analyses_per_tool} analyses "
              f"= {total_tools * analyses_per_tool} runs")
        print(f"Active analyses: {', '.join(active_analyses)}")
        print("")

        for i, tool_path in enumerate(target_files, 1):
            tool_name = os.path.basename(tool_path)
            folder_name = self._tool_folder_name(tool_name)

            print(f"[{i}/{total_tools}] {tool_name}")
            summary = self.run_tool(tool_path)

            # Print per-analysis results inline
            for r in summary.results:
                if r.skipped:
                    continue
                tag = r.status_tag
                dur = f"{r.duration_seconds:.1f}s"
                print(f"         {r.analysis_name:15} [{tag}] {dur:>6}", end='')
                if r.error:
                    print(f"  {r.error[:40]}", end='')
                print("")

            self.tool_summaries.append(summary)

        return self.tool_summaries

    def print_summary(self):
        """Print a final summary."""
        print("")
        print("=" * 80)
        print("BATCH RUN SUMMARY")
        print("=" * 80)
        print(f"  Timestamp:    {self.timestamp}")
        print(f"  Format:       {self.fmt}")
        print(f"  Tools dir:    {self.tools_dir}")
        print(f"  Output dir:   {DEV_OUTPUT_DIR}")
        print("")

        # Per-tool summary table
        print(f"  {'Tool File':<40} {'OK':>4} {'WARN':>5} {'ERR':>4} {'Time':>8}  Folder")
        print(f"  {'-'*40} {'-'*4} {'-'*5} {'-'*4} {'-'*8}  {'-'*25}")

        grand_total_time = 0.0
        grand_ran = 0
        grand_ok = 0
        grand_warn = 0
        grand_err = 0

        for s in self.tool_summaries:
            dur = f"{s.total_duration:.1f}s"
            folder = self._tool_folder_name(s.tool_name)
            folder_display = f"{folder}/{self.timestamp}/"
            print(f"  {s.tool_name:<40} {s.ok_count:>4} {s.warn_count:>5} "
                  f"{s.err_count:>4} {dur:>8}  {folder_display}")

            grand_total_time += s.total_duration
            grand_ran += s.ran_count
            grand_ok += s.ok_count
            grand_warn += s.warn_count
            grand_err += s.err_count

        print(f"  {'-'*40} {'-'*4} {'-'*5} {'-'*4} {'-'*8}")
        print(f"  {'TOTAL (' + str(len(self.tool_summaries)) + ' tools)':<40} "
              f"{grand_ok:>4} {grand_warn:>5} {grand_err:>4} {grand_total_time:>7.1f}s")
        print(f"  {grand_ran} analysis runs: {grand_ok} ok / {grand_warn} warn / {grand_err} err")
        print("=" * 80)

        # List output folders
        print("\nOutput folders:")
        for s in self.tool_summaries:
            full_path = s.output_dir
            file_count = len([r for r in s.results
                              if not r.skipped and r.output_path
                              and os.path.exists(r.output_path)])
            total_expected = len([r for r in s.results if not r.skipped])
            print(f"  {full_path}/ ({file_count}/{total_expected} files)")

        print("")


#//===========================================================================
def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Batch-run all DEV analyses per tool, with per-tool output folders.",
        epilog="Examples:\n"
               "  python DEV_batch_runner.py                            # all tools, json\n"
               "  python DEV_batch_runner.py --format txt               # all tools, txt\n"
               "  python DEV_batch_runner.py --tool video_combine.py    # one tool only\n"
               "  python DEV_batch_runner.py --skip dep_review          # skip slow audit\n"
               "  python DEV_batch_runner.py --only validator linter    # specific analyses\n",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--tools-dir', default=TOOLS_DIR,
                        help="Path to tools directory")
    parser.add_argument('--format', choices=['txt', 'json'], default='json',
                        help="Output format passed to each analysis tool (default: json)")
    parser.add_argument('--tool', default=None,
                        help="Analyze a single tool file (instead of all tools)")
    parser.add_argument('--only', nargs='+', default=None,
                        metavar='NAME',
                        help="Run only these analyses (validator, tester, linter, vulture, bandit, dep_review)")
    parser.add_argument('--skip', nargs='+', default=None,
                        metavar='NAME',
                        help="Skip these analyses (by short name)")
    args = parser.parse_args()

    print("=" * 80)
    print("DEV Batch Runner")
    print("=" * 80)
    print(f"  Format: {args.format}")
    print(f"  Running at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    if args.tool:
        print(f"  Target tool: {args.tool}")
    if args.only:
        print(f"  Only analyses: {', '.join(args.only)}")
    if args.skip:
        print(f"  Skip analyses: {', '.join(args.skip)}")

    # Validate analysis names
    available_names = [t['name'] for t in TOOL_REGISTRY]
    for arglist, label in [(args.only, '--only'), (args.skip, '--skip')]:
        if arglist:
            bad = [n for n in arglist if n not in available_names]
            if bad:
                print(f"\nUnknown analysis name(s) in {label}: {', '.join(bad)}")
                print(f"Available: {', '.join(available_names)}")
                sys.exit(2)

    print("")

    runner = BatchRunner(
        tools_dir=args.tools_dir,
        fmt=args.format,
        only=args.only,
        skip=args.skip,
    )

    # Determine target files
    if args.tool:
        tool_path = os.path.join(args.tools_dir, args.tool)
        if not os.path.exists(tool_path):
            tool_path = args.tool
        if not os.path.exists(tool_path):
            print(f"Tool file not found: {args.tool}")
            sys.exit(1)
        target_files = [os.path.abspath(tool_path)]
    else:
        target_files = runner.discover_tool_files()
        if not target_files:
            print(f"No .py files found in {args.tools_dir}")
            sys.exit(1)

    runner.run_all(target_files)
    runner.print_summary()

    # Exit code: number of errored analyses (not warnings)
    total_err = sum(s.err_count for s in runner.tool_summaries)
    sys.exit(min(total_err, 127))


if __name__ == "__main__":
    main()
