"""
DEV Run Bandit - Security Linting
-----------------------------
Batch runs bandit (https://github.com/PyCQA/bandit) on all tool files to detect
common security issues in Python code via AST analysis.

Bandit assigns each finding a severity (LOW/MEDIUM/HIGH) and confidence (LOW/MEDIUM/HIGH).
Common test IDs relevant to this project:
  B101 - assert_used              B110 - try_except_pass
  B301 - pickle                   B302 - marshal
  B307 - eval                     B311 - random (not cryptographic)
  B320 - xml_bad_etree            B403 - import_pickle
  B404 - import_subprocess        B603 - subprocess_without_shell_equals_true
  B607 - start_process_with_partial_path

Output follows the same --format json/txt pattern as all other DEV tools.
Results are saved per-file and as a consolidated report to dev_output/.

Usage:
    python DEV_run_bandit.py                                   # scan all tools
    python DEV_run_bandit.py --tool video_combine.py           # scan one tool
    python DEV_run_bandit.py --severity MEDIUM                 # only >= MEDIUM
    python DEV_run_bandit.py --format json --quiet             # json to file only

VERSION::20250320
STATUS::working
"""

import os
import sys
import json
import subprocess
from datetime import datetime
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, field

#//===========================================================================
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
DEV_DIR = os.path.dirname(os.path.abspath(__file__))
DEV_OUTPUT_DIR = os.path.join(DEV_DIR, 'dev_output')
INDIVIDUAL_REPORT_DIR = os.path.join(DEV_OUTPUT_DIR, 'bandit_reports')
IGNORED_DIRECTORIES = {'archive', 'backup', '__pycache__', 'removed'}

# Severity ranking for filtering
SEVERITY_RANK = {'LOW': 0, 'MEDIUM': 1, 'HIGH': 2}

# Remediation guidance per common bandit test ID
BANDIT_GUIDANCE = {
    'B101': {
        'reason': 'Use of assert detected.',
        'explanation': (
            'Assert statements are removed when Python is run with optimization (-O flag). '
            'Code that relies on assert for security checks or input validation will silently '
            'skip those checks in optimized mode. Use proper if/raise for validation.'
        ),
        'suggested_fix': 'Replace assert with explicit if/raise for any security or input validation logic.',
    },
    'B110': {
        'reason': 'Try/Except/Pass detected - exceptions are silently swallowed.',
        'explanation': (
            'Catching an exception and doing nothing (pass) hides errors that may indicate '
            'security issues, data corruption, or unexpected states. At minimum, log the exception.'
        ),
        'suggested_fix': 'Add logging in the except block, or handle the specific exception type explicitly.',
    },
    'B301': {
        'reason': 'Pickle usage detected - deserialization of untrusted data is dangerous.',
        'explanation': (
            'pickle.loads() can execute arbitrary code during deserialization. If the pickled '
            'data comes from an untrusted source, an attacker can craft a payload that runs '
            'arbitrary commands. This is a critical security risk.'
        ),
        'suggested_fix': 'Use safer serialization formats (JSON, MessagePack) or validate the source of pickled data.',
    },
    'B302': {
        'reason': 'Use of marshal detected.',
        'explanation': (
            'The marshal module is not intended to be secure against erroneous or '
            'maliciously constructed data. Never unmarshal data from untrusted sources.'
        ),
        'suggested_fix': 'Use JSON or another safe serialization format for untrusted data.',
    },
    'B307': {
        'reason': 'Use of eval() detected.',
        'explanation': (
            'eval() executes arbitrary Python expressions. If user input reaches eval(), '
            'an attacker can execute any Python code. This is one of the most dangerous '
            'security issues in Python.'
        ),
        'suggested_fix': 'Use ast.literal_eval() for safe evaluation of literals, or redesign to avoid eval entirely.',
    },
    'B311': {
        'reason': 'Use of random module for non-cryptographic purposes.',
        'explanation': (
            'The standard random module uses a Mersenne Twister PRNG which is predictable. '
            'It should not be used for security-sensitive operations like generating tokens, '
            'passwords, or cryptographic keys. For this project\'s tools, this is typically '
            'informational - random is fine for non-security uses like shuffling test order.'
        ),
        'suggested_fix': 'Use secrets module for security-sensitive randomness. For non-security uses, this is safe to ignore.',
    },
    'B320': {
        'reason': 'Use of lxml or xml.etree without defused parsing.',
        'explanation': (
            'XML parsing is vulnerable to billion-laughs attacks, external entity injection (XXE), '
            'and other XML bombs. Use defusedxml for parsing untrusted XML.'
        ),
        'suggested_fix': 'Replace with defusedxml equivalents, or ensure XML input is trusted.',
    },
    'B403': {
        'reason': 'Import of pickle module detected.',
        'explanation': (
            'Simply importing pickle is flagged because it enables deserialization attacks '
            'if used carelessly elsewhere in the code. Review all pickle usage in the file.'
        ),
        'suggested_fix': 'Ensure pickle is only used with trusted data sources. Consider safer alternatives.',
    },
    'B404': {
        'reason': 'Import of subprocess module detected.',
        'explanation': (
            'The subprocess module can execute arbitrary system commands. While it is commonly '
            'needed (e.g., calling ffmpeg), it is flagged to ensure commands are constructed '
            'safely without shell injection vulnerabilities.'
        ),
        'suggested_fix': 'Use subprocess with shell=False (the default) and pass arguments as a list, not a string.',
    },
    'B603': {
        'reason': 'subprocess call without shell=True check.',
        'explanation': (
            'Subprocess calls are checked to ensure shell=True is not used with untrusted input. '
            'Using shell=True with user-controlled arguments enables shell injection attacks.'
        ),
        'suggested_fix': 'Ensure shell=False (default) and pass command arguments as a list.',
    },
    'B607': {
        'reason': 'Starting a process with a partial executable path.',
        'explanation': (
            'Using a partial path (e.g., "ffmpeg" instead of "/usr/bin/ffmpeg") means the '
            'system PATH is searched. An attacker who can modify PATH could substitute a '
            'malicious executable. For development tools this is usually acceptable.'
        ),
        'suggested_fix': 'Use full paths for executables in security-sensitive contexts, or accept the risk for dev tools.',
    },
}


#//===========================================================================
@dataclass
class BanditFinding:
    """A single security finding from bandit."""
    file_path: str
    file_name: str
    line_number: int
    test_id: str
    test_name: str
    issue_text: str
    issue_severity: str
    issue_confidence: str
    more_info: str
    cwe_id: Optional[int] = None
    cwe_link: Optional[str] = None
    code_snippet: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dict for JSON output with full remediation."""
        d = {
            'file_name': self.file_name,
            'file_path': self.file_path,
            'line_number': self.line_number,
            'test_id': self.test_id,
            'test_name': self.test_name,
            'issue_text': self.issue_text,
            'severity': self.issue_severity,
            'confidence': self.issue_confidence,
            'more_info': self.more_info,
        }
        if self.cwe_id:
            d['cwe'] = {'id': self.cwe_id, 'link': self.cwe_link}
        guidance = BANDIT_GUIDANCE.get(self.test_id, {})
        if guidance:
            d['reason'] = guidance['reason']
            d['explanation'] = guidance['explanation']
            d['suggested_fix'] = guidance['suggested_fix']
        return d


@dataclass
class ToolBanditReport:
    """Bandit results for a single tool file."""
    file_path: str
    file_name: str
    findings: List[BanditFinding] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)
    error: str = ""

    @property
    def finding_count(self) -> int:
        return len(self.findings)

    @property
    def has_findings(self) -> bool:
        return len(self.findings) > 0

    @property
    def high_count(self) -> int:
        return sum(1 for f in self.findings if f.issue_severity == 'HIGH')

    @property
    def medium_count(self) -> int:
        return sum(1 for f in self.findings if f.issue_severity == 'MEDIUM')

    @property
    def low_count(self) -> int:
        return sum(1 for f in self.findings if f.issue_severity == 'LOW')


#//===========================================================================
class BanditRunner:
    """Runs bandit on tool Python files and produces structured reports."""

    def __init__(self, tools_dir: str = None, min_severity: str = 'LOW'):
        self.tools_dir = os.path.abspath(tools_dir) if tools_dir else TOOLS_DIR
        self.min_severity = min_severity.upper()
        self.reports: List[ToolBanditReport] = []
        self.bandit_available = False
        self.bandit_version = ""
        self._check_bandit()

    def _check_bandit(self):
        """Check if bandit is installed."""
        try:
            result = subprocess.run(
                [sys.executable, "-m", "bandit", "--version"],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                self.bandit_available = True
                self.bandit_version = result.stdout.strip().split('\n')[0]
                print(f"  [OK] bandit - {self.bandit_version}")
            else:
                print("  [--] bandit - Not available")
                print("  Install with: pip install bandit")
        except Exception:
            print("  [--] bandit - Not available")
            print("  Install with: pip install bandit")

    def discover_tool_files(self) -> List[str]:
        """Find all .py tool files."""
        tool_files = []
        for root, dirs, files in os.walk(self.tools_dir):
            dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRECTORIES]
            for f in files:
                if f.endswith('.py') and not f.startswith('__'):
                    tool_files.append(os.path.join(root, f))
        return sorted(tool_files)

    def _parse_bandit_json(self, json_str: str, target_file: str) -> ToolBanditReport:
        """Parse bandit's native JSON output into structured report."""
        file_name = os.path.basename(target_file)
        report = ToolBanditReport(file_path=target_file, file_name=file_name)

        try:
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            report.error = f"Failed to parse bandit JSON: {e}"
            return report

        # Extract metrics
        report.metrics = data.get('metrics', {}).get('_totals', {})

        # Extract results with severity filtering
        min_rank = SEVERITY_RANK.get(self.min_severity, 0)
        for result in data.get('results', []):
            severity = result.get('issue_severity', 'LOW')
            if SEVERITY_RANK.get(severity, 0) < min_rank:
                continue

            cwe = result.get('issue_cwe', {})
            finding = BanditFinding(
                file_path=os.path.abspath(result.get('filename', target_file)),
                file_name=os.path.basename(result.get('filename', target_file)),
                line_number=result.get('line_number', 0),
                test_id=result.get('test_id', ''),
                test_name=result.get('test_name', ''),
                issue_text=result.get('issue_text', ''),
                issue_severity=severity,
                issue_confidence=result.get('issue_confidence', 'LOW'),
                more_info=result.get('more_info', ''),
                cwe_id=cwe.get('id') if cwe else None,
                cwe_link=cwe.get('link') if cwe else None,
                code_snippet=result.get('code', '').strip(),
            )
            report.findings.append(finding)

        return report

    def scan_file(self, file_path: str) -> ToolBanditReport:
        """Run bandit on a single file."""
        file_name = os.path.basename(file_path)

        if not self.bandit_available:
            report = ToolBanditReport(file_path=file_path, file_name=file_name)
            report.error = "bandit is not installed"
            return report

        try:
            cmd = [
                sys.executable, "-m", "bandit",
                file_path,
                "-f", "json",
                "--quiet",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)

            # bandit exit codes: 0=no issues, 1=issues found, 2=error
            if result.stdout:
                return self._parse_bandit_json(result.stdout, file_path)
            elif result.returncode == 2:
                report = ToolBanditReport(file_path=file_path, file_name=file_name)
                report.error = result.stderr.strip() if result.stderr else "Bandit error"
                return report
            else:
                return ToolBanditReport(file_path=file_path, file_name=file_name)
        except subprocess.TimeoutExpired:
            report = ToolBanditReport(file_path=file_path, file_name=file_name)
            report.error = "Bandit timed out after 120 seconds"
            return report
        except Exception as e:
            report = ToolBanditReport(file_path=file_path, file_name=file_name)
            report.error = f"Error running bandit: {e}"
            return report

    def scan_all(self) -> List[ToolBanditReport]:
        """Run bandit on all discovered tool files."""
        self.reports = []
        files = self.discover_tool_files()
        print(f"Scanning {len(files)} files with bandit (min-severity={self.min_severity})...")

        for fp in files:
            file_name = os.path.basename(fp)
            report = self.scan_file(fp)
            self.reports.append(report)
            if report.error:
                status = f"ERROR: {report.error}"
            elif report.has_findings:
                parts = []
                if report.high_count:
                    parts.append(f"{report.high_count}H")
                if report.medium_count:
                    parts.append(f"{report.medium_count}M")
                if report.low_count:
                    parts.append(f"{report.low_count}L")
                status = f"{report.finding_count} finding(s) ({'/'.join(parts)})"
            else:
                status = "clean"
            print(f"  {file_name:45} {status}")

        self._save_individual_reports()
        return self.reports

    def _save_individual_reports(self):
        """Save per-file bandit reports."""
        os.makedirs(INDIVIDUAL_REPORT_DIR, exist_ok=True)
        for report in self.reports:
            if not report.has_findings:
                continue
            base_name = report.file_name.replace('.py', '')
            path = os.path.join(INDIVIDUAL_REPORT_DIR, f"{base_name}_bandit.txt")
            with open(path, 'w', encoding='utf-8') as f:
                f.write(f"{'='*80}\n")
                f.write(f"Bandit Report: {report.file_name}\n")
                f.write(f"{'='*80}\n")
                f.write(f"File: {report.file_path}\n")
                f.write(f"Findings: {report.finding_count} (H:{report.high_count} M:{report.medium_count} L:{report.low_count})\n")
                f.write(f"{'='*80}\n\n")
                for finding in report.findings:
                    f.write(f"  Line {finding.line_number}: [{finding.test_id}] {finding.issue_text}\n")
                    f.write(f"    Severity: {finding.issue_severity}  Confidence: {finding.issue_confidence}\n")
                    if finding.cwe_id:
                        f.write(f"    CWE: {finding.cwe_id} ({finding.cwe_link})\n")
                    f.write(f"    More info: {finding.more_info}\n")
                    guidance = BANDIT_GUIDANCE.get(finding.test_id, {})
                    if guidance:
                        f.write(f"    Reason: {guidance['reason']}\n")
                        f.write(f"    Fix: {guidance['suggested_fix']}\n")
                    f.write("\n")

    #//===========================================================================
    # Output generation
    def _get_summary(self) -> Dict[str, Any]:
        """Compute summary statistics."""
        total_files = len(self.reports)
        files_with_findings = sum(1 for r in self.reports if r.has_findings)
        clean_files = total_files - files_with_findings
        total_findings = sum(r.finding_count for r in self.reports)
        total_high = sum(r.high_count for r in self.reports)
        total_medium = sum(r.medium_count for r in self.reports)
        total_low = sum(r.low_count for r in self.reports)

        # Count by test_id
        test_counts: Dict[str, int] = {}
        for report in self.reports:
            for finding in report.findings:
                test_counts[finding.test_id] = test_counts.get(finding.test_id, 0) + 1

        return {
            'total_files': total_files,
            'files_with_findings': files_with_findings,
            'clean_files': clean_files,
            'total_findings': total_findings,
            'severity_high': total_high,
            'severity_medium': total_medium,
            'severity_low': total_low,
            'min_severity': self.min_severity,
            'findings_by_test_id': test_counts,
        }

    def generate_json(self) -> str:
        """Generate a JSON report with per-file bandit results and remediation."""
        summary = self._get_summary()
        tools_list = []
        for report in sorted(self.reports, key=lambda r: r.file_name):
            tool_entry: Dict[str, Any] = {
                'file_name': report.file_name,
                'file_path': report.file_path,
                'finding_count': report.finding_count,
                'has_findings': report.has_findings,
                'severity_counts': {
                    'high': report.high_count,
                    'medium': report.medium_count,
                    'low': report.low_count,
                },
            }
            if report.error:
                tool_entry['error'] = report.error
            if report.has_findings:
                tool_entry['findings'] = [f.to_dict() for f in report.findings]
            else:
                tool_entry['findings'] = []
            tools_list.append(tool_entry)

        output = {
            'report_type': 'bandit_security',
            'generated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'tools_directory': self.tools_dir,
            'bandit_version': self.bandit_version,
            'summary': summary,
            'tools': tools_list,
        }
        return json.dumps(output, indent=2, ensure_ascii=False)

    def generate_txt(self) -> str:
        """Generate a human-readable text report."""
        summary = self._get_summary()
        lines = []
        lines.append("=" * 80)
        lines.append("SD Project Tools - Bandit Security Report")
        lines.append("=" * 80)
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"Bandit version: {self.bandit_version}")
        lines.append(f"Tools directory: {self.tools_dir}")
        lines.append(f"Min severity: {self.min_severity}")
        lines.append("=" * 80)
        lines.append("")
        lines.append(f"Total files scanned: {summary['total_files']}")
        lines.append(f"  Clean: {summary['clean_files']}")
        lines.append(f"  With findings: {summary['files_with_findings']}")
        lines.append(f"  Total findings: {summary['total_findings']}")
        lines.append(f"    HIGH:   {summary['severity_high']}")
        lines.append(f"    MEDIUM: {summary['severity_medium']}")
        lines.append(f"    LOW:    {summary['severity_low']}")

        if summary['findings_by_test_id']:
            lines.append("")
            lines.append("Findings by test ID:")
            for test_id, count in sorted(summary['findings_by_test_id'].items(), key=lambda x: -x[1]):
                guidance = BANDIT_GUIDANCE.get(test_id, {})
                reason = guidance.get('reason', '')
                short = f" - {reason}" if reason else ""
                lines.append(f"  {test_id:8} {count:3} occurrence(s){short}")

        lines.append("")
        lines.append("=" * 80)
        lines.append("PER-FILE DETAILS")
        lines.append("=" * 80)

        for report in sorted(self.reports, key=lambda r: r.file_name):
            if report.error:
                lines.append(f"\n[ER] {report.file_name}  ERROR: {report.error}")
                continue
            if not report.has_findings:
                lines.append(f"\n[OK] {report.file_name}")
                continue

            sev_parts = []
            if report.high_count:
                sev_parts.append(f"{report.high_count}H")
            if report.medium_count:
                sev_parts.append(f"{report.medium_count}M")
            if report.low_count:
                sev_parts.append(f"{report.low_count}L")
            sev_str = "/".join(sev_parts)
            lines.append(f"\n[!!] {report.file_name}  ({report.finding_count} finding(s): {sev_str})")
            lines.append(f"     Path: {report.file_path}")

            for finding in report.findings:
                sev_tag = finding.issue_severity[0]  # H/M/L
                conf_tag = finding.issue_confidence[0]
                lines.append(f"     Line {finding.line_number:>4}: [{finding.test_id}] {finding.issue_text} (sev:{sev_tag} conf:{conf_tag})")
                if finding.cwe_id:
                    lines.append(f"              CWE-{finding.cwe_id}: {finding.cwe_link}")
                guidance = BANDIT_GUIDANCE.get(finding.test_id, {})
                if guidance:
                    lines.append(f"              Reason: {guidance['reason']}")
                    lines.append(f"              Fix: {guidance['suggested_fix']}")

        return '\n'.join(lines)


#//===========================================================================
def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Run bandit security linting on SD Project Tools.",
        epilog="Examples:\n"
               "  python DEV_run_bandit.py --format json\n"
               "  python DEV_run_bandit.py --tool video_combine.py --format json\n"
               "  python DEV_run_bandit.py --severity MEDIUM --format txt\n",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--tools-dir', default=TOOLS_DIR, help="Path to tools directory")
    parser.add_argument('--tool', default=None, help="Scan a specific tool file")
    parser.add_argument('--severity', choices=['LOW', 'MEDIUM', 'HIGH'], default='LOW',
                        help="Minimum severity to report (default: LOW = all findings)")
    parser.add_argument('--format', choices=['txt', 'json'], default='txt',
                        help="Output format: 'txt' for human-readable, 'json' for structured (default: txt)")
    parser.add_argument('--output', default=None,
                        help="Write consolidated report to this file. If not specified, auto-saves to dev_output/")
    parser.add_argument('--quiet', action='store_true',
                        help="Suppress console output (only write to file)")
    args = parser.parse_args()

    if not args.quiet:
        print("=" * 80)
        print("Checking bandit availability...")
        print("=" * 80)

    runner = BanditRunner(args.tools_dir, args.severity)

    if not runner.bandit_available:
        print("\nERROR: bandit is not installed.")
        print("Install with: pip install bandit")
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
        output_path = os.path.join(DEV_OUTPUT_DIR, f"bandit_report_{timestamp}{ext}")

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(report_text)
    if not args.quiet:
        print(f"\nReport saved to: {output_path}")

    # Exit code: 1 if any findings
    if any(r.has_findings for r in runner.reports):
        sys.exit(1)


if __name__ == "__main__":
    main()
