"""
DEV Run Vulture - Dead Code Detection
-----------------------------
Batch runs vulture (https://github.com/jendrikseipp/vulture) on all tool files
to detect unused functions, classes, imports, variables, and unreachable code.

Vulture uses static analysis to find dead code. Each finding has a confidence
value (60-100%) and an error code:
  V101 - Unused attribute      V105 - Unused property
  V102 - Unused class          V106 - Unused method
  V103 - Unused function       V107 / F841 - Unused variable
  V104 / F401 - Unused import  V201 - Unreachable code

Output follows the same --format json/txt pattern as all other DEV tools.
Results are saved per-file and as a consolidated report to dev_output/.

Usage:
    python DEV_run_vulture.py                                   # scan all tools
    python DEV_run_vulture.py --tool video_combine.py           # scan one tool
    python DEV_run_vulture.py --min-confidence 80               # only >=80% confidence
    python DEV_run_vulture.py --format json --quiet             # json to file only

VERSION::20250320
STATUS::working
"""

import os
import sys
import re
import json
import subprocess
from datetime import datetime
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, field

#//===========================================================================
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
DEV_DIR = os.path.dirname(os.path.abspath(__file__))
DEV_OUTPUT_DIR = os.path.join(DEV_DIR, 'dev_output')
INDIVIDUAL_REPORT_DIR = os.path.join(DEV_OUTPUT_DIR, 'vulture_reports')
IGNORED_DIRECTORIES = {'archive', 'backup', '__pycache__', 'removed'}

# Vulture output line pattern: path/file.py:42: unused function 'foo' (60% confidence)
VULTURE_LINE_RE = re.compile(
    r'^(?P<path>.+?):(?P<line>\d+):\s+(?P<message>.+?)\s+\((?P<confidence>\d+)%\s+confidence\)\s*$'
)

# Error code descriptions for actionable output
VULTURE_CODE_INFO = {
    'unused import': {
        'code': 'V104',
        'reason': 'An imported module or name is never used in this file.',
        'explanation': (
            'Unused imports add unnecessary load time, clutter the namespace, and may confuse '
            'readers into thinking the import is needed. They can also mask circular import issues. '
            'If the import is used indirectly (e.g., re-exported or used via globals), add it to a '
            'vulture whitelist file.'
        ),
        'suggested_fix': 'Remove the unused import statement, or add it to a whitelist if it is intentionally re-exported.',
    },
    'unused function': {
        'code': 'V103',
        'reason': 'A function is defined but never called within the analyzed files.',
        'explanation': (
            'Dead functions increase maintenance burden - they must be read, understood, and updated '
            'even though they contribute nothing to runtime behavior. They may also contain bugs that '
            'go unnoticed. If the function is called externally (e.g., by the launcher or another tool), '
            'add it to a vulture whitelist.'
        ),
        'suggested_fix': 'Remove the dead function, or add it to a whitelist if it is called externally.',
    },
    'unused class': {
        'code': 'V102',
        'reason': 'A class is defined but never instantiated or referenced within the analyzed files.',
        'explanation': (
            'Unused classes are significant dead code - they may contain many methods that also go unused. '
            'If the class is used externally (e.g., imported by another module), add it to a whitelist.'
        ),
        'suggested_fix': 'Remove the dead class, or add it to a whitelist if it is used externally.',
    },
    'unused method': {
        'code': 'V106',
        'reason': 'A method is defined inside a class but never called.',
        'explanation': (
            'Unused methods add complexity to the class. They may be leftover from refactoring or '
            'planned features that were never connected. If the method is part of a required interface '
            '(e.g., Qt signals/slots, overrides), add it to a whitelist.'
        ),
        'suggested_fix': 'Remove the dead method, or whitelist it if it is part of an interface contract.',
    },
    'unused variable': {
        'code': 'V107',
        'reason': 'A variable is assigned but never read.',
        'explanation': (
            'Unused variables waste memory (minimally) and more importantly confuse readers - they '
            'suggest the value is important when it is not. Common causes: forgotten debug assignments, '
            'copy-paste artifacts, or intentional placeholders (use _ for those).'
        ),
        'suggested_fix': 'Remove the assignment, or rename to _ if the value is intentionally discarded.',
    },
    'unused attribute': {
        'code': 'V101',
        'reason': 'A class or instance attribute is set but never accessed.',
        'explanation': (
            'Unused attributes increase the surface area of the class without benefit. They may '
            'indicate incomplete refactoring or dead initialization code.'
        ),
        'suggested_fix': 'Remove the attribute assignment, or whitelist it if accessed externally.',
    },
    'unused property': {
        'code': 'V105',
        'reason': 'A property is defined but never accessed.',
        'explanation': (
            'An @property-decorated method exists but is never read. This is dead code that adds '
            'complexity to the class.'
        ),
        'suggested_fix': 'Remove the dead property, or whitelist it if accessed externally.',
    },
    'unreachable code': {
        'code': 'V201',
        'reason': 'Code that can never be executed (e.g., after a return/raise/break).',
        'explanation': (
            'Unreachable code is guaranteed dead - it will never run regardless of inputs. This is '
            'usually a bug (misplaced return) or leftover from debugging. Vulture reports this with '
            '100% confidence.'
        ),
        'suggested_fix': 'Remove the unreachable code block or fix the control flow.',
    },
}

#//===========================================================================
@dataclass
class VultureFinding:
    """A single dead code finding from vulture."""
    file_path: str
    file_name: str
    line_number: int
    message: str
    confidence: int
    code_type: str  # e.g., 'unused function', 'unused import'
    code: str  # e.g., 'V103'

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dict for JSON output with full remediation."""
        d = {
            'file_name': self.file_name,
            'file_path': self.file_path,
            'line_number': self.line_number,
            'message': self.message,
            'confidence': self.confidence,
            'code_type': self.code_type,
            'code': self.code,
        }
        info = VULTURE_CODE_INFO.get(self.code_type, {})
        if info:
            d['reason'] = info['reason']
            d['explanation'] = info['explanation']
            d['suggested_fix'] = info['suggested_fix']
        return d


@dataclass
class ToolVultureReport:
    """Vulture results for a single tool file."""
    file_path: str
    file_name: str
    findings: List[VultureFinding] = field(default_factory=list)

    @property
    def finding_count(self) -> int:
        return len(self.findings)

    @property
    def has_findings(self) -> bool:
        return len(self.findings) > 0


#//===========================================================================
class VultureRunner:
    """Runs vulture on tool Python files and produces structured reports."""

    def __init__(self, tools_dir: str = None, min_confidence: int = 60):
        self.tools_dir = os.path.abspath(tools_dir) if tools_dir else TOOLS_DIR
        self.min_confidence = min_confidence
        self.reports: List[ToolVultureReport] = []
        self.vulture_available = False
        self.vulture_version = ""

        self._check_vulture()

    def _check_vulture(self):
        """Check if vulture is installed."""
        try:
            result = subprocess.run(
                [sys.executable, "-m", "vulture", "--version"],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                self.vulture_available = True
                self.vulture_version = result.stdout.strip()
                print(f"  [OK] vulture - {self.vulture_version}")
            else:
                print("  [--] vulture - Not available")
                print("  Install with: pip install vulture")
        except Exception:
            print("  [--] vulture - Not available")
            print("  Install with: pip install vulture")

    def discover_tool_files(self) -> List[str]:
        """Find all .py tool files."""
        tool_files = []
        for root, dirs, files in os.walk(self.tools_dir):
            dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRECTORIES]
            for f in files:
                if f.endswith('.py') and not f.startswith('__'):
                    tool_files.append(os.path.join(root, f))
        return sorted(tool_files)

    def _parse_vulture_output(self, output: str, target_file: str) -> List[VultureFinding]:
        """Parse vulture's text output into structured findings."""
        findings = []
        file_name = os.path.basename(target_file)

        for line in output.strip().split('\n'):
            line = line.strip()
            if not line:
                continue
            match = VULTURE_LINE_RE.match(line)
            if match:
                msg = match.group('message').strip()
                confidence = int(match.group('confidence'))

                # Determine code type from the message
                code_type = 'unknown'
                code = 'V000'
                for known_type, info in VULTURE_CODE_INFO.items():
                    if known_type in msg.lower():
                        code_type = known_type
                        code = info['code']
                        break

                findings.append(VultureFinding(
                    file_path=os.path.abspath(match.group('path')),
                    file_name=os.path.basename(match.group('path')),
                    line_number=int(match.group('line')),
                    message=msg,
                    confidence=confidence,
                    code_type=code_type,
                    code=code,
                ))

        return findings

    def scan_file(self, file_path: str) -> ToolVultureReport:
        """Run vulture on a single file."""
        file_name = os.path.basename(file_path)
        report = ToolVultureReport(file_path=file_path, file_name=file_name)

        if not self.vulture_available:
            return report

        try:
            cmd = [
                sys.executable, "-m", "vulture",
                file_path,
                "--min-confidence", str(self.min_confidence),
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)

            # Exit code 3 = dead code found, 0 = clean, 1 = input error, 2 = arg error
            if result.returncode == 3 and result.stdout:
                report.findings = self._parse_vulture_output(result.stdout, file_path)
            elif result.returncode == 1:
                # Input error (syntax error etc.) - report as a finding
                report.findings.append(VultureFinding(
                    file_path=file_path,
                    file_name=file_name,
                    line_number=0,
                    message=f"Vulture input error: {result.stderr.strip() or result.stdout.strip()}",
                    confidence=100,
                    code_type='unreachable code',
                    code='V201',
                ))
        except subprocess.TimeoutExpired:
            report.findings.append(VultureFinding(
                file_path=file_path,
                file_name=file_name,
                line_number=0,
                message="Vulture timed out after 60 seconds",
                confidence=100,
                code_type='unknown',
                code='V000',
            ))
        except Exception as e:
            report.findings.append(VultureFinding(
                file_path=file_path,
                file_name=file_name,
                line_number=0,
                message=f"Error running vulture: {e}",
                confidence=100,
                code_type='unknown',
                code='V000',
            ))

        return report

    def scan_all(self) -> List[ToolVultureReport]:
        """Run vulture on all discovered tool files."""
        self.reports = []
        files = self.discover_tool_files()
        print(f"Scanning {len(files)} files with vulture (min-confidence={self.min_confidence}%)...")

        for fp in files:
            file_name = os.path.basename(fp)
            report = self.scan_file(fp)
            self.reports.append(report)
            count = report.finding_count
            status = f"{count} finding(s)" if count > 0 else "clean"
            print(f"  {file_name:45} {status}")

        # Save individual reports
        self._save_individual_reports()
        return self.reports

    def _save_individual_reports(self):
        """Save per-file vulture reports."""
        os.makedirs(INDIVIDUAL_REPORT_DIR, exist_ok=True)
        for report in self.reports:
            if not report.has_findings:
                continue
            base_name = report.file_name.replace('.py', '')
            path = os.path.join(INDIVIDUAL_REPORT_DIR, f"{base_name}_vulture.txt")
            with open(path, 'w', encoding='utf-8') as f:
                f.write(f"{'='*80}\n")
                f.write(f"Vulture Report: {report.file_name}\n")
                f.write(f"{'='*80}\n")
                f.write(f"File: {report.file_path}\n")
                f.write(f"Findings: {report.finding_count}\n")
                f.write(f"{'='*80}\n\n")
                for finding in report.findings:
                    f.write(f"  Line {finding.line_number}: [{finding.code}] {finding.message} ({finding.confidence}% confidence)\n")
                    info = VULTURE_CODE_INFO.get(finding.code_type, {})
                    if info:
                        f.write(f"    Reason: {info['reason']}\n")
                        f.write(f"    Fix: {info['suggested_fix']}\n")
                    f.write("\n")

    #//===========================================================================
    # Output generation
    def _get_summary(self) -> Dict[str, Any]:
        """Compute summary statistics."""
        total_files = len(self.reports)
        files_with_findings = sum(1 for r in self.reports if r.has_findings)
        clean_files = total_files - files_with_findings
        total_findings = sum(r.finding_count for r in self.reports)

        # Count by code type
        type_counts: Dict[str, int] = {}
        for report in self.reports:
            for finding in report.findings:
                type_counts[finding.code_type] = type_counts.get(finding.code_type, 0) + 1

        return {
            'total_files': total_files,
            'files_with_findings': files_with_findings,
            'clean_files': clean_files,
            'total_findings': total_findings,
            'min_confidence': self.min_confidence,
            'findings_by_type': type_counts,
        }

    def generate_json(self) -> str:
        """Generate a JSON report with per-file vulture results and remediation."""
        summary = self._get_summary()
        tools_list = []
        for report in sorted(self.reports, key=lambda r: r.file_name):
            tool_entry: Dict[str, Any] = {
                'file_name': report.file_name,
                'file_path': report.file_path,
                'finding_count': report.finding_count,
                'has_findings': report.has_findings,
            }
            if report.has_findings:
                tool_entry['findings'] = [f.to_dict() for f in report.findings]
            else:
                tool_entry['findings'] = []
            tools_list.append(tool_entry)

        output = {
            'report_type': 'vulture_dead_code',
            'generated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'tools_directory': self.tools_dir,
            'vulture_version': self.vulture_version,
            'summary': summary,
            'tools': tools_list,
        }
        return json.dumps(output, indent=2, ensure_ascii=False)

    def generate_txt(self) -> str:
        """Generate a human-readable text report."""
        summary = self._get_summary()
        lines = []
        lines.append("=" * 80)
        lines.append("SD Project Tools - Vulture Dead Code Report")
        lines.append("=" * 80)
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"Vulture version: {self.vulture_version}")
        lines.append(f"Tools directory: {self.tools_dir}")
        lines.append(f"Min confidence: {self.min_confidence}%")
        lines.append("=" * 80)
        lines.append("")
        lines.append(f"Total files scanned: {summary['total_files']}")
        lines.append(f"  Clean: {summary['clean_files']}")
        lines.append(f"  With findings: {summary['files_with_findings']}")
        lines.append(f"  Total findings: {summary['total_findings']}")

        if summary['findings_by_type']:
            lines.append("")
            lines.append("Findings by type:")
            for code_type, count in sorted(summary['findings_by_type'].items(), key=lambda x: -x[1]):
                info = VULTURE_CODE_INFO.get(code_type, {})
                code = info.get('code', '?')
                lines.append(f"  [{code}] {code_type:25} {count}")

        lines.append("")
        lines.append("=" * 80)
        lines.append("PER-FILE DETAILS")
        lines.append("=" * 80)

        for report in sorted(self.reports, key=lambda r: r.file_name):
            if not report.has_findings:
                lines.append(f"\n[OK] {report.file_name}")
                continue

            lines.append(f"\n[!!] {report.file_name}  ({report.finding_count} finding(s))")
            lines.append(f"     Path: {report.file_path}")
            for finding in report.findings:
                lines.append(f"     Line {finding.line_number:>4}: [{finding.code}] {finding.message} ({finding.confidence}%)")
                info = VULTURE_CODE_INFO.get(finding.code_type, {})
                if info:
                    lines.append(f"              Reason: {info['reason']}")
                    lines.append(f"              Fix: {info['suggested_fix']}")

        return '\n'.join(lines)


#//===========================================================================
def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Run vulture dead code detection on SD Project Tools.",
        epilog="Examples:\n"
               "  python DEV_run_vulture.py --format json\n"
               "  python DEV_run_vulture.py --tool video_combine.py --format json\n"
               "  python DEV_run_vulture.py --min-confidence 80 --format txt\n",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--tools-dir', default=TOOLS_DIR, help="Path to tools directory")
    parser.add_argument('--tool', default=None, help="Scan a specific tool file")
    parser.add_argument('--min-confidence', type=int, default=60,
                        help="Minimum confidence %% for reporting (default: 60)")
    parser.add_argument('--format', choices=['txt', 'json'], default='txt',
                        help="Output format: 'txt' for human-readable, 'json' for structured (default: txt)")
    parser.add_argument('--output', default=None,
                        help="Write consolidated report to this file. If not specified, auto-saves to dev_output/")
    parser.add_argument('--quiet', action='store_true',
                        help="Suppress console output (only write to file)")
    args = parser.parse_args()

    if not args.quiet:
        print("=" * 80)
        print("Checking vulture availability...")
        print("=" * 80)

    runner = VultureRunner(args.tools_dir, args.min_confidence)

    if not runner.vulture_available:
        print("\nERROR: vulture is not installed.")
        print("Install with: pip install vulture")
        sys.exit(1)

    if args.tool:
        tool_path = os.path.join(args.tools_dir, args.tool)
        if not os.path.exists(tool_path):
            tool_path = args.tool
        if not os.path.exists(tool_path):
            print(f"Tool file not found: {args.tool}")
            sys.exit(1)
        report = runner.scan_file(tool_path)
        runner.reports = [report]
        runner._save_individual_reports()
    else:
        runner.scan_all()

    # Generate output in requested format
    if args.format == 'json':
        report_text = runner.generate_json()
        ext = '.json'
    else:
        report_text = runner.generate_txt()
        ext = '.txt'

    if not args.quiet:
        print(report_text)

    # Determine output path
    output_path = args.output
    if not output_path:
        os.makedirs(DEV_OUTPUT_DIR, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_path = os.path.join(DEV_OUTPUT_DIR, f"vulture_report_{timestamp}{ext}")

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(report_text)
    if not args.quiet:
        print(f"\nReport saved to: {output_path}")

    # Exit code: 1 if any findings
    if any(r.has_findings for r in runner.reports):
        sys.exit(1)


if __name__ == "__main__":
    main()
