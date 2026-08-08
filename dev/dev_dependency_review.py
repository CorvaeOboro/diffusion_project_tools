"""
DEV Dependency Review & Audit
-----------------------------
Scans all tool files for imported libraries, classifies them (stdlib / third-party /
unknown), maps import names to installed pip packages with versions, and runs
pip-audit to detect known vulnerabilities (CVEs) in the dependency chain.

Produces two complementary analyses:
  1. Import map - which tools use which packages, how many times, installed version
  2. Vulnerability audit - CVEs from the OSV database via pip-audit, with severity
     and fix versions

Output follows the same --format json/txt pattern as all other DEV tools.

Usage:
    python dev_dependency_review.py                              # full scan, txt
    python dev_dependency_review.py --format json                # full scan, json
    python dev_dependency_review.py --tool video_combine.py      # scan one tool
    python dev_dependency_review.py --skip-audit                 # skip pip-audit
    python dev_dependency_review.py --format json --quiet        # json to file only

VERSION::20250320
STATUS::working
"""

import os
import sys
import ast
import json
import subprocess
import importlib.util
import importlib.metadata
from datetime import datetime
from collections import Counter
from typing import List, Dict, Optional, Any, Set, Tuple
from dataclasses import dataclass, field

#//===========================================================================
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
DEV_DIR = os.path.dirname(os.path.abspath(__file__))
DEV_OUTPUT_DIR = os.path.join(DEV_DIR, 'dev_output')
IGNORED_DIRECTORIES = {'archive', 'backup', '__pycache__', 'removed'}

# Known mapping from import name -> pip package name (where they differ)
IMPORT_TO_PACKAGE = {
    'PIL': 'Pillow',
    'cv2': 'opencv-python',
    'sklearn': 'scikit-learn',
    'yaml': 'PyYAML',
    'gi': 'PyGObject',
    'attr': 'attrs',
    'bs4': 'beautifulsoup4',
    'serial': 'pyserial',
    'usb': 'pyusb',
    'wx': 'wxPython',
    'Crypto': 'pycryptodome',
    'dotenv': 'python-dotenv',
    'psd_tools': 'psd-tools',
    'moviepy': 'moviepy',
    'imageio': 'imageio',
    'vosk': 'vosk',
    'pyperclip': 'pyperclip',
    'PyQt5': 'PyQt5',
    'PyQt6': 'PyQt6',
    'PySide2': 'PySide2',
    'PySide6': 'PySide6',
}

# Build stdlib set using sys.stdlib_module_names (Python 3.10+) or fallback
if hasattr(sys, 'stdlib_module_names'):
    STD_LIBS: Set[str] = set(sys.stdlib_module_names)
else:
    # Fallback for Python < 3.10
    STD_LIBS = set(sys.builtin_module_names) | {
        'os', 'sys', 'ast', 'json', 're', 'math', 'time', 'datetime', 'pathlib',
        'collections', 'itertools', 'functools', 'typing', 'logging', 'argparse',
        'subprocess', 'shutil', 'glob', 'io', 'copy', 'hashlib', 'random',
        'traceback', 'importlib', 'threading', 'multiprocessing', 'queue',
        'tempfile', 'textwrap', 'string', 'struct', 'socket', 'http', 'urllib',
        'email', 'html', 'xml', 'csv', 'sqlite3', 'unittest', 'dataclasses',
        'enum', 'abc', 'contextlib', 'operator', 'statistics', 'decimal',
        'fractions', 'pprint', 'inspect', 'dis', 'pickle', 'shelve', 'marshal',
        'configparser', 'tomllib', 'base64', 'binascii', 'codecs', 'locale',
        'gettext', 'unicodedata', 'difflib', 'platform', 'ctypes', 'webbrowser',
        'tkinter', 'colorsys', 'wave', 'zipfile', 'tarfile', 'gzip', 'bz2',
        'lzma', 'signal', 'mmap', 'fnmatch', 'fileinput', 'stat', 'posixpath',
        'ntpath', 'genericpath', 'linecache', 'tokenize', 'keyword', 'token',
        'warnings', 'weakref', 'types', 'array',
    }

# Remediation guidance
DEPENDENCY_GUIDANCE = {
    'missing_package': {
        'reason': 'An imported module is not installed in the current environment.',
        'explanation': (
            'The tool imports a module that cannot be found. This means the tool will '
            'fail at runtime with an ImportError. The package may need to be installed '
            'via pip, or the import name may differ from the pip package name.'
        ),
        'suggested_fix': 'Install the package with: pip install {package}',
    },
    'vulnerability_found': {
        'reason': 'A known security vulnerability (CVE) exists in an installed package version.',
        'explanation': (
            'The installed version of this package has a publicly disclosed security '
            'vulnerability. Attackers may exploit this if the vulnerable code path is '
            'reachable. Even if your usage is not directly affected, upgrading is '
            'recommended to reduce risk.'
        ),
        'suggested_fix': 'Upgrade to the fixed version: pip install {package}>={fix_version}',
    },
    'unknown_package': {
        'reason': 'An imported module could not be classified as stdlib or third-party.',
        'explanation': (
            'The import name was not found in the Python standard library list or as '
            'an installed package. This may be a local module, a conditional import, '
            'or a package that needs to be installed under a different name.'
        ),
        'suggested_fix': 'Verify the import is correct and install the package if needed.',
    },
}


#//===========================================================================
@dataclass
class ImportInfo:
    """Information about a single import across the project."""
    import_name: str
    package_name: str
    category: str  # 'stdlib', 'third_party', 'unknown'
    installed_version: Optional[str] = None
    is_installed: bool = False
    used_by: List[str] = field(default_factory=list)
    use_count: int = 0


@dataclass
class VulnerabilityInfo:
    """A single CVE from pip-audit."""
    package_name: str
    installed_version: str
    vuln_id: str
    fix_versions: List[str] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = {
            'package': self.package_name,
            'installed_version': self.installed_version,
            'vuln_id': self.vuln_id,
            'fix_versions': self.fix_versions,
            'aliases': self.aliases,
        }
        if self.description:
            # Truncate long descriptions for readability
            short = self.description[:300]
            if len(self.description) > 300:
                short += "..."
            d['description'] = short
        guidance = DEPENDENCY_GUIDANCE['vulnerability_found']
        fix_ver = self.fix_versions[0] if self.fix_versions else 'latest'
        d['reason'] = guidance['reason']
        d['explanation'] = guidance['explanation']
        d['suggested_fix'] = guidance['suggested_fix'].format(
            package=self.package_name, fix_version=fix_ver
        )
        return d


@dataclass
class ToolDependencyReport:
    """Import analysis for a single tool file."""
    file_path: str
    file_name: str
    imports: List[str] = field(default_factory=list)
    stdlib_imports: List[str] = field(default_factory=list)
    third_party_imports: List[str] = field(default_factory=list)
    unknown_imports: List[str] = field(default_factory=list)
    missing_imports: List[str] = field(default_factory=list)
    error: str = ""


#//===========================================================================
class DependencyReviewer:
    """Scans tool files for imports, classifies them, and runs pip-audit."""

    def __init__(self, tools_dir: str = None, skip_audit: bool = False):
        self.tools_dir = os.path.abspath(tools_dir) if tools_dir else TOOLS_DIR
        self.skip_audit = skip_audit
        self.tool_reports: List[ToolDependencyReport] = []
        self.import_map: Dict[str, ImportInfo] = {}
        self.vulnerabilities: List[VulnerabilityInfo] = []
        self.pip_audit_available = False
        self.pip_audit_version = ""

        if not skip_audit:
            self._check_pip_audit()

    def _check_pip_audit(self):
        """Check if pip-audit is installed."""
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip_audit", "--version"],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                self.pip_audit_available = True
                self.pip_audit_version = result.stdout.strip().split('\n')[0]
                print(f"  [OK] pip-audit - {self.pip_audit_version}")
            else:
                print("  [--] pip-audit - Not available")
                print("  Install with: pip install pip-audit")
        except Exception:
            print("  [--] pip-audit - Not available")
            print("  Install with: pip install pip-audit")

    def discover_tool_files(self) -> List[str]:
        """Find all .py tool files."""
        tool_files = []
        for root, dirs, files in os.walk(self.tools_dir):
            dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRECTORIES]
            for f in files:
                if f.endswith('.py') and not f.startswith('__'):
                    tool_files.append(os.path.join(root, f))
        return sorted(tool_files)

    def _extract_imports(self, file_path: str) -> Tuple[List[str], str]:
        """Extract top-level import names from a Python file via AST."""
        imports: Set[str] = set()
        try:
            with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                source = f.read()
            tree = ast.parse(source, filename=file_path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.add(alias.name.split('.')[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports.add(node.module.split('.')[0])
            return sorted(imports), ""
        except SyntaxError as e:
            return [], f"Syntax error: {e}"
        except Exception as e:
            return [], f"Parse error: {e}"

    def _classify_import(self, import_name: str) -> ImportInfo:
        """Classify an import as stdlib, third-party, or unknown."""
        if import_name in self.import_map:
            return self.import_map[import_name]

        package_name = IMPORT_TO_PACKAGE.get(import_name, import_name)

        # Check stdlib
        if import_name in STD_LIBS:
            info = ImportInfo(
                import_name=import_name,
                package_name=package_name,
                category='stdlib',
                is_installed=True,
            )
            self.import_map[import_name] = info
            return info

        # Check if installed
        installed_version = None
        is_installed = False
        try:
            spec = importlib.util.find_spec(import_name)
            if spec is not None:
                is_installed = True
                # Try to get version
                try:
                    installed_version = importlib.metadata.version(package_name)
                except Exception:
                    try:
                        installed_version = importlib.metadata.version(import_name)
                    except Exception:
                        installed_version = "(installed, version unknown)"
        except (ModuleNotFoundError, ValueError):
            pass

        category = 'third_party' if is_installed else 'unknown'
        info = ImportInfo(
            import_name=import_name,
            package_name=package_name,
            category=category,
            installed_version=installed_version,
            is_installed=is_installed,
        )
        self.import_map[import_name] = info
        return info

    def scan_file(self, file_path: str) -> ToolDependencyReport:
        """Analyze imports for a single tool file."""
        file_name = os.path.basename(file_path)
        report = ToolDependencyReport(file_path=file_path, file_name=file_name)

        imports, error = self._extract_imports(file_path)
        if error:
            report.error = error
            return report

        report.imports = imports
        for imp in imports:
            info = self._classify_import(imp)
            info.use_count += 1
            info.used_by.append(file_name)

            if info.category == 'stdlib':
                report.stdlib_imports.append(imp)
            elif info.category == 'third_party':
                report.third_party_imports.append(imp)
                if not info.is_installed:
                    report.missing_imports.append(imp)
            else:
                report.unknown_imports.append(imp)
                if not info.is_installed:
                    report.missing_imports.append(imp)

        return report

    def scan_all(self) -> List[ToolDependencyReport]:
        """Scan all tool files for imports."""
        self.tool_reports = []
        self.import_map = {}
        files = self.discover_tool_files()
        print(f"Scanning {len(files)} files for dependencies...")

        for fp in files:
            file_name = os.path.basename(fp)
            report = self.scan_file(fp)
            self.tool_reports.append(report)
            tp = len(report.third_party_imports)
            unk = len(report.unknown_imports)
            miss = len(report.missing_imports)
            parts = [f"{len(report.imports)} imports"]
            if tp:
                parts.append(f"{tp} third-party")
            if unk:
                parts.append(f"{unk} unknown")
            if miss:
                parts.append(f"{miss} missing")
            print(f"  {file_name:45} {', '.join(parts)}")

        # Run pip-audit
        if not self.skip_audit and self.pip_audit_available:
            self._run_pip_audit()

        return self.tool_reports

    def _run_pip_audit(self):
        """Run pip-audit and parse vulnerability results."""
        print("\nRunning pip-audit for vulnerability scan...")
        try:
            cmd = [sys.executable, "-m", "pip_audit", "--format=json"]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

            if result.stdout:
                data = json.loads(result.stdout)
                deps = data.get('dependencies', data) if isinstance(data, dict) else data
                if isinstance(deps, list):
                    for dep in deps:
                        for vuln in dep.get('vulns', []):
                            self.vulnerabilities.append(VulnerabilityInfo(
                                package_name=dep.get('name', ''),
                                installed_version=dep.get('version', ''),
                                vuln_id=vuln.get('id', ''),
                                fix_versions=vuln.get('fix_versions', []),
                                aliases=vuln.get('aliases', []),
                                description=vuln.get('description', ''),
                            ))

            vuln_count = len(self.vulnerabilities)
            if vuln_count:
                print(f"  Found {vuln_count} vulnerability/ies")
            else:
                print("  No known vulnerabilities found")

        except subprocess.TimeoutExpired:
            print("  pip-audit timed out after 300 seconds")
        except json.JSONDecodeError as e:
            print(f"  Failed to parse pip-audit output: {e}")
        except Exception as e:
            print(f"  Error running pip-audit: {e}")

    #//===========================================================================
    # Output generation
    def _get_summary(self) -> Dict[str, Any]:
        """Compute summary statistics."""
        total_files = len(self.tool_reports)
        all_imports = set()
        stdlib_set = set()
        third_party_set = set()
        unknown_set = set()
        missing_set = set()

        for report in self.tool_reports:
            all_imports.update(report.imports)
            stdlib_set.update(report.stdlib_imports)
            third_party_set.update(report.third_party_imports)
            unknown_set.update(report.unknown_imports)
            missing_set.update(report.missing_imports)

        return {
            'total_files': total_files,
            'unique_imports': len(all_imports),
            'stdlib_count': len(stdlib_set),
            'third_party_count': len(third_party_set),
            'unknown_count': len(unknown_set),
            'missing_count': len(missing_set),
            'vulnerability_count': len(self.vulnerabilities),
        }

    def _import_info_to_dict(self, info: ImportInfo) -> Dict[str, Any]:
        """Serialize an ImportInfo for JSON."""
        d: Dict[str, Any] = {
            'import_name': info.import_name,
            'package_name': info.package_name,
            'category': info.category,
            'is_installed': info.is_installed,
            'use_count': info.use_count,
            'used_by': info.used_by,
        }
        if info.installed_version:
            d['installed_version'] = info.installed_version
        if not info.is_installed and info.category != 'stdlib':
            guidance = DEPENDENCY_GUIDANCE['missing_package']
            d['reason'] = guidance['reason']
            d['explanation'] = guidance['explanation']
            d['suggested_fix'] = guidance['suggested_fix'].format(package=info.package_name)
        return d

    def generate_json(self) -> str:
        """Generate a JSON report with import analysis and vulnerability audit."""
        summary = self._get_summary()

        # Per-tool import breakdown
        tools_list = []
        for report in sorted(self.tool_reports, key=lambda r: r.file_name):
            tool_entry: Dict[str, Any] = {
                'file_name': report.file_name,
                'file_path': report.file_path,
                'import_count': len(report.imports),
                'stdlib': report.stdlib_imports,
                'third_party': report.third_party_imports,
                'unknown': report.unknown_imports,
                'missing': report.missing_imports,
            }
            if report.error:
                tool_entry['error'] = report.error
            tools_list.append(tool_entry)

        # Global import map (third-party + unknown only, sorted by use count)
        import_list = []
        for info in sorted(self.import_map.values(), key=lambda i: -i.use_count):
            if info.category != 'stdlib':
                import_list.append(self._import_info_to_dict(info))

        # Vulnerabilities
        vuln_list = [v.to_dict() for v in self.vulnerabilities]

        output = {
            'report_type': 'dependency_review',
            'generated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'tools_directory': self.tools_dir,
            'pip_audit_available': self.pip_audit_available,
            'pip_audit_version': self.pip_audit_version,
            'summary': summary,
            'tools': tools_list,
            'third_party_packages': import_list,
            'vulnerabilities': vuln_list,
        }
        return json.dumps(output, indent=2, ensure_ascii=False)

    def generate_txt(self) -> str:
        """Generate a human-readable text report."""
        summary = self._get_summary()
        lines = []
        lines.append("=" * 80)
        lines.append("SD Project Tools - Dependency Review & Audit")
        lines.append("=" * 80)
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"Tools directory: {self.tools_dir}")
        lines.append(f"pip-audit: {self.pip_audit_version if self.pip_audit_available else 'not available'}")
        lines.append("=" * 80)
        lines.append("")
        lines.append(f"Files scanned:         {summary['total_files']}")
        lines.append(f"Unique imports:        {summary['unique_imports']}")
        lines.append(f"  Standard library:    {summary['stdlib_count']}")
        lines.append(f"  Third-party:         {summary['third_party_count']}")
        lines.append(f"  Unknown/unresolved:  {summary['unknown_count']}")
        lines.append(f"  Missing (not installed): {summary['missing_count']}")
        lines.append(f"Vulnerabilities (CVEs): {summary['vulnerability_count']}")

        # Third-party packages overview
        lines.append("")
        lines.append("=" * 80)
        lines.append("THIRD-PARTY PACKAGES")
        lines.append("=" * 80)
        third_party = [i for i in self.import_map.values() if i.category == 'third_party']
        third_party.sort(key=lambda i: -i.use_count)
        for info in third_party:
            ver = info.installed_version or "NOT INSTALLED"
            pkg = f" (pip: {info.package_name})" if info.package_name != info.import_name else ""
            lines.append(f"  {info.import_name:25}{pkg}")
            lines.append(f"    Version: {ver}  |  Used by: {info.use_count} tool(s)")

        # Unknown packages
        unknown = [i for i in self.import_map.values() if i.category == 'unknown']
        if unknown:
            lines.append("")
            lines.append("=" * 80)
            lines.append("UNKNOWN / UNRESOLVED IMPORTS")
            lines.append("=" * 80)
            for info in sorted(unknown, key=lambda i: i.import_name):
                lines.append(f"  {info.import_name:25} Used by: {info.use_count} tool(s)")
                lines.append(f"    Status: Not found as stdlib or installed package")
                guidance = DEPENDENCY_GUIDANCE['unknown_package']
                lines.append(f"    Fix: {guidance['suggested_fix']}")

        # Missing (not installed)
        missing = [i for i in self.import_map.values()
                    if not i.is_installed and i.category != 'stdlib']
        if missing:
            lines.append("")
            lines.append("=" * 80)
            lines.append("MISSING PACKAGES (not installed)")
            lines.append("=" * 80)
            for info in sorted(missing, key=lambda i: -i.use_count):
                lines.append(f"  {info.import_name:25} pip install {info.package_name}")
                lines.append(f"    Used by: {', '.join(info.used_by)}")

        # Vulnerabilities
        if self.vulnerabilities:
            lines.append("")
            lines.append("=" * 80)
            lines.append("VULNERABILITIES (from pip-audit)")
            lines.append("=" * 80)
            for vuln in self.vulnerabilities:
                fix_str = ", ".join(vuln.fix_versions) if vuln.fix_versions else "no fix available"
                aliases_str = f" ({', '.join(vuln.aliases)})" if vuln.aliases else ""
                lines.append(f"")
                lines.append(f"  [{vuln.vuln_id}]{aliases_str}")
                lines.append(f"    Package: {vuln.package_name}=={vuln.installed_version}")
                lines.append(f"    Fix versions: {fix_str}")
                lines.append(f"    Action: pip install {vuln.package_name}>={vuln.fix_versions[0]}" if vuln.fix_versions else "    Action: Monitor for fix release")
                if vuln.description:
                    short = vuln.description[:200].replace('\n', ' ')
                    if len(vuln.description) > 200:
                        short += "..."
                    lines.append(f"    Details: {short}")
        elif self.pip_audit_available and not self.skip_audit:
            lines.append("")
            lines.append("No known vulnerabilities found in installed packages.")

        # Per-file details
        lines.append("")
        lines.append("=" * 80)
        lines.append("PER-FILE IMPORT DETAILS")
        lines.append("=" * 80)
        for report in sorted(self.tool_reports, key=lambda r: r.file_name):
            tp = len(report.third_party_imports)
            miss = len(report.missing_imports)
            tag = "[!!]" if miss else "[OK]"
            lines.append(f"\n{tag} {report.file_name}  ({len(report.imports)} imports, {tp} third-party)")
            if report.error:
                lines.append(f"     ERROR: {report.error}")
                continue
            if report.third_party_imports:
                lines.append(f"     Third-party: {', '.join(sorted(report.third_party_imports))}")
            if report.unknown_imports:
                lines.append(f"     Unknown: {', '.join(sorted(report.unknown_imports))}")
            if report.missing_imports:
                lines.append(f"     MISSING: {', '.join(sorted(report.missing_imports))}")

        return '\n'.join(lines)


#//===========================================================================
def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Scan tool dependencies and audit for vulnerabilities.",
        epilog="Examples:\n"
               "  python dev_dependency_review.py --format json\n"
               "  python dev_dependency_review.py --tool video_combine.py\n"
               "  python dev_dependency_review.py --skip-audit --format txt\n",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--tools-dir', default=TOOLS_DIR, help="Path to tools directory")
    parser.add_argument('--tool', default=None, help="Scan a specific tool file")
    parser.add_argument('--skip-audit', action='store_true',
                        help="Skip pip-audit vulnerability scan (faster)")
    parser.add_argument('--format', choices=['txt', 'json'], default='txt',
                        help="Output format: 'txt' for human-readable, 'json' for structured (default: txt)")
    parser.add_argument('--output', default=None,
                        help="Write report to this file. If not specified, auto-saves to dev_output/")
    parser.add_argument('--quiet', action='store_true',
                        help="Suppress console output (only write to file)")
    args = parser.parse_args()

    if not args.quiet:
        print("=" * 80)
        print("Checking pip-audit availability...")
        print("=" * 80)

    reviewer = DependencyReviewer(args.tools_dir, args.skip_audit)

    if args.tool:
        tool_path = os.path.join(args.tools_dir, args.tool)
        if not os.path.exists(tool_path):
            tool_path = args.tool
        if not os.path.exists(tool_path):
            print(f"Tool file not found: {args.tool}")
            sys.exit(1)
        report = reviewer.scan_file(tool_path)
        reviewer.tool_reports = [report]
        if not args.skip_audit and reviewer.pip_audit_available:
            reviewer._run_pip_audit()
    else:
        reviewer.scan_all()

    # Generate output in requested format
    if args.format == 'json':
        report_text = reviewer.generate_json()
        ext = '.json'
    else:
        report_text = reviewer.generate_txt()
        ext = '.txt'

    if not args.quiet:
        print(report_text)

    # Determine output path
    output_path = args.output
    if not output_path:
        os.makedirs(DEV_OUTPUT_DIR, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_path = os.path.join(DEV_OUTPUT_DIR, f"dependency_report_{timestamp}{ext}")

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(report_text)
    if not args.quiet:
        print(f"\nReport saved to: {output_path}")

    # Exit code: 1 if missing deps or vulnerabilities
    has_missing = any(r.missing_imports for r in reviewer.tool_reports)
    has_vulns = len(reviewer.vulnerabilities) > 0
    if has_missing or has_vulns:
        sys.exit(1)


if __name__ == "__main__":
    main()
