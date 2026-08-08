"""
DEV Summary Report - Cross-Tool Priority Dashboard
---------------------------------------------------
Scans all tool folders in dev/dev_output/, reads the latest batch of JSON reports
for each tool, and produces a consolidated priority-ranked summary. Designed to
answer "which tool should I refactor next?" in one command.

Reads these report types (all optional per tool):
  - bandit_report.json      (security findings by severity)
  - validation_report.json  (metadata errors/warnings)
  - vulture_report.json     (dead code findings)
  - linter_report.json      (per-linter pass/fail)
  - test_report.json        (syntax/import test failures)
  - dependency_report.json  (CVE vulnerabilities, missing deps)
  - test_summary.json       (pytest pass/fail counts from DEV_run_tests.py)

Priority scoring (higher = more urgent):
  bandit severity_high   x10
  bandit severity_medium x5
  bandit severity_low    x1
  test failures (pytest) x8
  validation errors      x3
  validation warnings    x1
  vulture findings       x1
  linter failures        x2  (count of failing linters)
  CVE vulnerabilities    x2
  missing dependencies   x5

Output:
  - Console: compact priority table sorted by score
  - JSON: full per-tool breakdown saved to dev/dev_output/

Usage:
    python dev/DEV_summary_report.py                    # all tools, console + json
    python dev/DEV_summary_report.py --top 10           # show only top 10
    python dev/DEV_summary_report.py --format json      # json only (no table)
    python dev/DEV_summary_report.py --output FILE      # write to specific path
    python dev/DEV_summary_report.py --tool tensor_tools_all  # one tool only

VERSION::20260323
STATUS::working
"""

import os
import sys
import json
import re
import argparse
from datetime import datetime
from typing import Dict, List, Any, Optional

#//===========================================================================
DEV_DIR = os.path.dirname(os.path.abspath(__file__))
DEV_OUTPUT_DIR = os.path.join(DEV_DIR, 'dev_output')

# Priority weights - tune these to shift what matters most
WEIGHTS = {
    'bandit_high':          10,
    'bandit_medium':         5,
    'bandit_low':            1,
    'test_failures':         8,
    'validation_errors':     3,
    'validation_warnings':   1,
    'vulture_findings':      1,
    'linter_failures':       2,
    'dep_vulnerabilities':   2,
    'missing_deps':          5,
}

# Report filenames the batch runner produces
REPORT_FILES = {
    'bandit':      'bandit_report.json',
    'validation':  'validation_report.json',
    'vulture':     'vulture_report.json',
    'linter':      'linter_report.json',
    'test':        'test_report.json',
    'dependency':  'dependency_report.json',
}

# Timestamp pattern for batch run subfolders
TIMESTAMP_RE = re.compile(r'^\d{12}$')  # YYYYMMDDHHMM


#//===========================================================================
# DISCOVERY
#//===========================================================================

def find_tool_folders(output_dir: str, tool_filter: Optional[str] = None) -> List[str]:
    """Return sorted list of tool folder names in dev_output/."""
    if not os.path.isdir(output_dir):
        return []
    folders = []
    for name in sorted(os.listdir(output_dir)):
        full = os.path.join(output_dir, name)
        if not os.path.isdir(full):
            continue
        # Skip non-tool folders (treemaps, caches, legacy flat reports)
        if name.startswith('.') or name in ('treemaps', 'bandit_reports',
                                             'linter_reports', 'test_reports',
                                             'vulture_reports', '__pycache__'):
            continue
        if tool_filter and name != tool_filter:
            continue
        folders.append(name)
    return folders


def find_latest_batch(tool_dir: str) -> Optional[str]:
    """Find the latest YYYYMMDDHHMM subfolder inside a tool's output dir."""
    if not os.path.isdir(tool_dir):
        return None
    timestamps = [d for d in os.listdir(tool_dir)
                  if TIMESTAMP_RE.match(d) and os.path.isdir(os.path.join(tool_dir, d))]
    if not timestamps:
        return None
    return max(timestamps)


def find_latest_test_summary(tool_dir: str) -> Optional[str]:
    """Find the latest test_summary.json across all timestamp folders."""
    if not os.path.isdir(tool_dir):
        return None
    best_ts = None
    best_path = None
    for d in os.listdir(tool_dir):
        if not TIMESTAMP_RE.match(d):
            continue
        candidate = os.path.join(tool_dir, d, 'test_summary.json')
        if os.path.isfile(candidate):
            if best_ts is None or d > best_ts:
                best_ts = d
                best_path = candidate
    return best_path


#//===========================================================================
# REPORT READERS
#//===========================================================================

def safe_load_json(path: str) -> Optional[dict]:
    """Load JSON file, return None on any error."""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def extract_bandit(data: dict) -> Dict[str, int]:
    """Extract bandit severity counts."""
    s = data.get('summary', {})
    return {
        'bandit_high': s.get('severity_high', 0),
        'bandit_medium': s.get('severity_medium', 0),
        'bandit_low': s.get('severity_low', 0),
        'bandit_total': s.get('total_findings', 0),
    }


def extract_validation(data: dict) -> Dict[str, int]:
    """Extract validation error/warning counts."""
    s = data.get('summary', {})
    # When run per-tool, summary has tools_with_errors; also count actual issues
    tools = data.get('tools', [])
    errors = 0
    warnings = 0
    for tool in tools:
        for issue in tool.get('issues', []):
            sev = issue.get('severity', '').lower()
            if sev == 'error':
                errors += 1
            elif sev == 'warning':
                warnings += 1
    return {
        'validation_errors': errors,
        'validation_warnings': warnings,
    }


def extract_vulture(data: dict) -> Dict[str, Any]:
    """Extract vulture finding counts."""
    s = data.get('summary', {})
    return {
        'vulture_findings': s.get('total_findings', 0),
        'vulture_by_type': s.get('findings_by_type', {}),
    }


def extract_linter(data: dict) -> Dict[str, Any]:
    """Extract linter pass/fail counts."""
    tools = data.get('tools', [])
    failing_linters = 0
    total_linters = 0
    linter_detail = {}
    for tool in tools:
        for lint in tool.get('linters', []):
            name = lint.get('linter', 'unknown')
            passed = lint.get('passed', True)
            total_linters += 1
            linter_detail[name] = 'ok' if passed else 'FAIL'
            if not passed:
                failing_linters += 1
    return {
        'linter_failures': failing_linters,
        'linter_total': total_linters,
        'linter_detail': linter_detail,
    }


def extract_test_report(data: dict) -> Dict[str, int]:
    """Extract tester (syntax/import) failures."""
    tools = data.get('tools', [])
    failures = 0
    for tool in tools:
        failures += tool.get('failed_count', 0)
    return {
        'tester_failures': failures,
    }


def extract_dependency(data: dict) -> Dict[str, int]:
    """Extract dependency vulnerability and missing counts."""
    s = data.get('summary', {})
    return {
        'dep_vulnerabilities': s.get('vulnerability_count', 0),
        'missing_deps': s.get('missing_count', 0),
    }


def extract_test_summary(data: dict) -> Dict[str, Any]:
    """Extract pytest test_summary.json data."""
    return {
        'tests_collected': data.get('tests_collected', 0),
        'tests_passed': data.get('tests_passed', 0),
        'tests_failed': data.get('tests_failed', 0),
        'test_status': data.get('status', 'N/A'),
    }


#//===========================================================================
# SCORING
#//===========================================================================

def compute_priority_score(metrics: dict) -> int:
    """Compute weighted priority score from extracted metrics."""
    score = 0
    for key, weight in WEIGHTS.items():
        value = metrics.get(key, 0)
        if isinstance(value, (int, float)):
            score += int(value) * weight
    # pytest failures use the same weight as tester failures
    score += metrics.get('tests_failed', 0) * WEIGHTS['test_failures']
    return score


#//===========================================================================
# MAIN COLLECTION
#//===========================================================================

def collect_tool_summary(tool_name: str, output_dir: str) -> dict:
    """Collect all report data for a single tool and compute priority score."""
    tool_dir = os.path.join(output_dir, tool_name)
    latest_batch = find_latest_batch(tool_dir)

    result = {
        'tool_name': tool_name,
        'latest_batch': latest_batch,
        'reports_found': [],
        'reports_missing': [],
        'metrics': {},
    }

    if not latest_batch:
        result['reports_missing'] = list(REPORT_FILES.keys())
        result['priority_score'] = 0
        return result

    batch_dir = os.path.join(tool_dir, latest_batch)
    all_metrics = {}

    # Read each report type
    for report_key, filename in REPORT_FILES.items():
        path = os.path.join(batch_dir, filename)
        if not os.path.isfile(path):
            result['reports_missing'].append(report_key)
            continue
        result['reports_found'].append(report_key)
        data = safe_load_json(path)
        if data is None:
            continue

        if report_key == 'bandit':
            all_metrics.update(extract_bandit(data))
        elif report_key == 'validation':
            all_metrics.update(extract_validation(data))
        elif report_key == 'vulture':
            all_metrics.update(extract_vulture(data))
        elif report_key == 'linter':
            all_metrics.update(extract_linter(data))
        elif report_key == 'test':
            all_metrics.update(extract_test_report(data))
        elif report_key == 'dependency':
            all_metrics.update(extract_dependency(data))

    # Also check for pytest test_summary.json (may be in a different timestamp folder)
    test_summary_path = find_latest_test_summary(tool_dir)
    if test_summary_path:
        ts_data = safe_load_json(test_summary_path)
        if ts_data:
            all_metrics.update(extract_test_summary(ts_data))

    result['metrics'] = all_metrics
    result['priority_score'] = compute_priority_score(all_metrics)
    return result


def collect_all(output_dir: str, tool_filter: Optional[str] = None) -> dict:
    """Collect summaries for all tools, sorted by priority score descending."""
    tool_names = find_tool_folders(output_dir, tool_filter)
    tools = []
    for name in tool_names:
        tools.append(collect_tool_summary(name, output_dir))

    tools.sort(key=lambda t: t['priority_score'], reverse=True)

    total_score = sum(t['priority_score'] for t in tools)
    return {
        'report_type': 'priority_summary',
        'generated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'output_dir': output_dir,
        'total_tools': len(tools),
        'total_priority_score': total_score,
        'weights': WEIGHTS,
        'tools': tools,
    }


#//===========================================================================
# FORMATTERS
#//===========================================================================

def format_table(report: dict, top_n: Optional[int] = None) -> str:
    """Format a compact console table sorted by priority score."""
    tools = report['tools']
    if top_n:
        tools = tools[:top_n]

    lines = []
    lines.append("")
    lines.append(f"DEV PRIORITY SUMMARY  ({report['generated']})")
    lines.append(f"{'=' * 120}")

    # Header
    header = (
        f"{'#':>3}  "
        f"{'Tool':<42} "
        f"{'Score':>5}  "
        f"{'B-Hi':>4} "
        f"{'B-Med':>5} "
        f"{'B-Lo':>4}  "
        f"{'V-Err':>5} "
        f"{'V-Wrn':>5}  "
        f"{'Vult':>4}  "
        f"{'Lint':>4}  "
        f"{'Deps':>4}  "
        f"{'Tests':>12}"
    )
    lines.append(header)
    lines.append(f"{'-' * 120}")

    for idx, tool in enumerate(tools, 1):
        m = tool['metrics']
        # Format test column
        tp = m.get('tests_passed', 0)
        tf = m.get('tests_failed', 0)
        tc = m.get('tests_collected', 0)
        if tc > 0:
            test_str = f"{tp}/{tc}"
            if tf > 0:
                test_str += f" ({tf}F)"
        else:
            test_str = "-"

        # Linter failures
        lint_fail = m.get('linter_failures', 0)
        lint_total = m.get('linter_total', 0)
        lint_str = f"{lint_fail}/{lint_total}" if lint_total > 0 else "-"

        row = (
            f"{idx:>3}  "
            f"{tool['tool_name']:<42} "
            f"{tool['priority_score']:>5}  "
            f"{m.get('bandit_high', 0):>4} "
            f"{m.get('bandit_medium', 0):>5} "
            f"{m.get('bandit_low', 0):>4}  "
            f"{m.get('validation_errors', 0):>5} "
            f"{m.get('validation_warnings', 0):>5}  "
            f"{m.get('vulture_findings', 0):>4}  "
            f"{lint_str:>4}  "
            f"{m.get('dep_vulnerabilities', 0):>4}  "
            f"{test_str:>12}"
        )
        lines.append(row)

    lines.append(f"{'-' * 120}")
    lines.append(
        f"  TOTALS: {report['total_tools']} tools, "
        f"combined priority score: {report['total_priority_score']}"
    )

    # Legend
    lines.append("")
    lines.append("  Columns: B-Hi/Med/Lo = Bandit severity, V-Err/Wrn = Validation, "
                 "Vult = Vulture, Lint = failing/total linters, Deps = CVEs, Tests = pass/total")
    lines.append(f"  Weights: {', '.join(f'{k}={v}' for k, v in WEIGHTS.items())}")
    lines.append("")
    return '\n'.join(lines)


#//===========================================================================
# CLI
#//===========================================================================

def main():
    parser = argparse.ArgumentParser(
        description='DEV Summary Report - Cross-tool priority dashboard')
    parser.add_argument('--format', choices=['json', 'txt', 'both'], default='both',
                        help='Output format (default: both)')
    parser.add_argument('--top', type=int, default=None,
                        help='Show only top N tools by priority score')
    parser.add_argument('--tool', type=str, default=None,
                        help='Summarize a single tool folder name')
    parser.add_argument('--output', type=str, default=None,
                        help='Write JSON report to this path')
    parser.add_argument('--output-dir', type=str, default=DEV_OUTPUT_DIR,
                        help='Override the dev_output directory path')
    parser.add_argument('--quiet', action='store_true',
                        help='Suppress console output, only write to file')
    args = parser.parse_args()

    output_dir = args.output_dir
    if not os.path.isdir(output_dir):
        print(f"Error: output directory not found: {output_dir}", file=sys.stderr)
        sys.exit(1)

    # Collect
    report = collect_all(output_dir, tool_filter=args.tool)

    # Determine output path
    if args.output:
        json_path = args.output
    else:
        timestamp = datetime.now().strftime('%Y%m%d%H%M')
        json_path = os.path.join(output_dir, f'summary_report_{timestamp}.json')

    # Write JSON
    if args.format in ('json', 'both'):
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2, default=str)
        if not args.quiet:
            print(f"JSON report saved: {json_path}")

    # Console table
    if args.format in ('txt', 'both') and not args.quiet:
        print(format_table(report, top_n=args.top))

    # Exit code: non-zero if any tool has a score > 0
    has_issues = any(t['priority_score'] > 0 for t in report['tools'])
    sys.exit(1 if has_issues else 0)


if __name__ == '__main__':
    main()
