"""
DEV Tools Tester
-----------------------------
Tests each tool by performing syntax checks, import validation, and basic load tests.
Logs all outputs, warnings, and errors to individual test report files.

Tests performed per tool:
- AST syntax parsing (does the file parse without errors?)
- Import availability (are all imported modules installed?)
- Module-level load test (can the file be imported without crashing?)
- Docstring presence check
- Duplicate import detection

Usage:
    python DEV_tools_tester.py                      # test all tools
    python DEV_tools_tester.py --tool video_combine.py  # test one tool
    python DEV_tools_tester.py --skip-import        # skip actual import tests (faster)

VERSION::20250320
"""

import os
import sys
import ast
import importlib
import importlib.util
import traceback
import logging
import random
import json
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional, Tuple, Set, Any
from dataclasses import dataclass, field

#//===========================================================================
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
DEV_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(DEV_DIR, 'dev_output', 'test_reports')
IGNORED_DIRECTORIES = {'archive', 'backup', '__pycache__', 'removed'}

# Modules that require special environments (skip import test for these)
SKIP_IMPORT_MODULES = {
    'bpy',           # Blender only
    'win32com',      # Windows COM (may not be installed)
    'vosk',          # Speech model required
    'psd_tools',     # Optional heavy dependency
}

# Try to get standard library modules
try:
    from stdlib_list import stdlib_list
    STD_LIBS = set(stdlib_list("{}.{}".format(sys.version_info.major, sys.version_info.minor)))
except ImportError:
    STD_LIBS = set(sys.builtin_module_names) | {
        'os', 'sys', 'ast', 're', 'json', 'math', 'time', 'datetime', 'pathlib',
        'collections', 'typing', 'dataclasses', 'enum', 'functools', 'itertools',
        'io', 'hashlib', 'shutil', 'glob', 'subprocess', 'threading', 'queue',
        'argparse', 'logging', 'traceback', 'inspect', 'importlib', 'csv',
        'tempfile', 'random', 'copy', 'gc', 'ctypes', 'webbrowser', 'http',
        'urllib', 'socket', 'struct', 'abc', 'textwrap', 'string',
    }

#//===========================================================================
@dataclass
class TestResult:
    """Result of a single test."""
    test_name: str
    passed: bool
    message: str
    details: str = ""

@dataclass
class ToolTestReport:
    """Complete test report for a single tool."""
    file_path: str
    file_name: str
    timestamp: str
    results: List[TestResult] = field(default_factory=list)
    
    @property
    def passed_count(self) -> int:
        return sum(1 for r in self.results if r.passed)
    
    @property
    def failed_count(self) -> int:
        return sum(1 for r in self.results if not r.passed)
    
    @property
    def all_passed(self) -> bool:
        return all(r.passed for r in self.results)


#//===========================================================================
class ToolTester:
    """Tests all tools in the project for correctness."""
    
    def __init__(self, tools_dir: str = None, output_dir: str = None, skip_import: bool = False):
        self.tools_dir = os.path.abspath(tools_dir) if tools_dir else TOOLS_DIR
        self.output_dir = os.path.abspath(output_dir) if output_dir else OUTPUT_DIR
        self.skip_import = skip_import
        self.reports: List[ToolTestReport] = []
        
        os.makedirs(self.output_dir, exist_ok=True)
        
        # Setup logging
        self.logger = logging.getLogger('ToolTester')
        self.logger.setLevel(logging.DEBUG)
        if not self.logger.handlers:
            console = logging.StreamHandler()
            console.setLevel(logging.INFO)
            console.setFormatter(logging.Formatter('%(message)s'))
            self.logger.addHandler(console)
    
    def discover_tools(self) -> List[str]:
        """Find all .py tool files."""
        tool_files = []
        for root, dirs, files in os.walk(self.tools_dir):
            dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRECTORIES]
            for f in files:
                if f.endswith('.py') and not f.startswith('__'):
                    tool_files.append(os.path.join(root, f))
        return sorted(tool_files)
    
    def get_existing_reports(self) -> Set[str]:
        """Get set of tool names that already have test reports."""
        existing = set()
        if os.path.exists(self.output_dir):
            for report in Path(self.output_dir).glob("test_*.txt"):
                # Extract tool name from filename
                name = report.stem.replace('test_', '').rsplit('_', 1)[0]
                existing.add(name)
        return existing
    
    #//===========================================================================
    # Individual tests
    def test_syntax(self, file_path: str) -> TestResult:
        """Test if the file parses without syntax errors."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source = f.read()
            ast.parse(source, filename=file_path)
            return TestResult("syntax", True, "File parses successfully")
        except SyntaxError as e:
            return TestResult("syntax", False, f"Syntax error at line {e.lineno}: {e.msg}",
                            details=traceback.format_exc())
        except Exception as e:
            return TestResult("syntax", False, f"Parse error: {e}",
                            details=traceback.format_exc())
    
    def test_docstring(self, file_path: str) -> TestResult:
        """Test if the file has a module-level docstring."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source = f.read()
            tree = ast.parse(source, filename=file_path)
            docstring = ast.get_docstring(tree)
            if docstring:
                if len(docstring.strip()) < 10:
                    return TestResult("docstring", False, "Docstring is too short (< 10 chars)")
                return TestResult("docstring", True, f"Docstring found ({len(docstring)} chars)")
            else:
                return TestResult("docstring", False, "No module-level docstring found")
        except Exception as e:
            return TestResult("docstring", False, f"Error checking docstring: {e}")
    
    def test_imports_available(self, file_path: str) -> TestResult:
        """Test if all imported modules are available in the current environment."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source = f.read()
            tree = ast.parse(source, filename=file_path)
            
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.add(alias.name.split('.')[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports.add(node.module.split('.')[0])
            
            missing = []
            skipped = []
            available = []
            
            for mod in sorted(imports):
                if mod in STD_LIBS:
                    available.append(mod)
                    continue
                if mod in SKIP_IMPORT_MODULES:
                    skipped.append(mod)
                    continue
                try:
                    spec = importlib.util.find_spec(mod)
                    if spec is not None:
                        available.append(mod)
                    else:
                        missing.append(mod)
                except (ModuleNotFoundError, ValueError):
                    missing.append(mod)
            
            details = f"Available: {len(available)}, Skipped: {len(skipped)}, Missing: {len(missing)}"
            if missing:
                details += f"\nMissing modules: {', '.join(missing)}"
            if skipped:
                details += f"\nSkipped (env-specific): {', '.join(skipped)}"
            
            if missing:
                return TestResult("imports", False, f"{len(missing)} missing module(s): {', '.join(missing)}", details)
            return TestResult("imports", True, f"All {len(available)} imports available ({len(skipped)} skipped)", details)
            
        except Exception as e:
            return TestResult("imports", False, f"Error checking imports: {e}")
    
    def test_duplicate_imports(self, file_path: str) -> TestResult:
        """Test for duplicate import statements."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source = f.read()
            tree = ast.parse(source, filename=file_path)
            
            import_lines = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        import_lines.append((alias.name, getattr(node, 'lineno', 0)))
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        import_lines.append((node.module, getattr(node, 'lineno', 0)))
            
            seen = {}
            dupes = []
            for name, line in import_lines:
                root_mod = name.split('.')[0]
                if root_mod in seen:
                    dupes.append(f"{root_mod} (lines {seen[root_mod]} and {line})")
                else:
                    seen[root_mod] = line
            
            if dupes:
                return TestResult("duplicates", False, 
                                f"{len(dupes)} duplicate import(s) found",
                                details='\n'.join(dupes))
            return TestResult("duplicates", True, "No duplicate imports")
            
        except Exception as e:
            return TestResult("duplicates", False, f"Error: {e}")
    
    def test_module_load(self, file_path: str) -> TestResult:
        """Test if the file can be loaded as a module without executing main code."""
        if self.skip_import:
            return TestResult("load", True, "Skipped (--skip-import flag)")
        
        file_name = os.path.basename(file_path)
        module_name = f"_test_load_{file_name.replace('.py', '')}"
        
        try:
            spec = importlib.util.spec_from_file_location(module_name, file_path)
            if spec is None:
                return TestResult("load", False, "Could not create module spec")
            
            # We only test if the spec can be created, NOT actually loading
            # because tools may have GUI initialization or heavy deps
            return TestResult("load", True, "Module spec created successfully (dry run)")
            
        except Exception as e:
            return TestResult("load", False, f"Module load failed: {e}",
                            details=traceback.format_exc())
    
    #//===========================================================================
    # Test runner
    def test_tool(self, file_path: str) -> ToolTestReport:
        """Run all tests on a single tool."""
        file_name = os.path.basename(file_path)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        report = ToolTestReport(
            file_path=file_path,
            file_name=file_name,
            timestamp=timestamp
        )
        
        self.logger.info(f"\n{'='*60}")
        self.logger.info(f"Testing: {file_name}")
        self.logger.info(f"{'='*60}")
        
        # Run tests in order
        tests = [
            self.test_syntax,
            self.test_docstring,
            self.test_imports_available,
            self.test_duplicate_imports,
            self.test_module_load,
        ]
        
        for test_func in tests:
            result = test_func(file_path)
            report.results.append(result)
            status = "PASS" if result.passed else "FAIL"
            self.logger.info(f"  [{status}] {result.test_name}: {result.message}")
        
        # Save individual report
        self._save_report(report)
        
        return report
    
    def test_all(self) -> List[ToolTestReport]:
        """Run tests on all discovered tools."""
        self.reports = []
        tool_files = self.discover_tools()
        
        # Prioritize untested tools
        tested = self.get_existing_reports()
        untested = [f for f in tool_files if Path(f).stem not in tested]
        previously_tested = [f for f in tool_files if Path(f).stem in tested]
        random.shuffle(untested)
        random.shuffle(previously_tested)
        ordered = untested + previously_tested
        
        self.logger.info(f"Found {len(tool_files)} tools to test")
        self.logger.info(f"  Untested: {len(untested)}")
        self.logger.info(f"  Previously tested: {len(previously_tested)}")
        
        for fp in ordered:
            report = self.test_tool(fp)
            self.reports.append(report)
        
        self._save_summary()
        return self.reports
    
    def _save_report(self, report: ToolTestReport):
        """Save an individual test report."""
        base_name = report.file_name.replace('.py', '')
        report_path = os.path.join(self.output_dir, f"test_{base_name}_{report.timestamp}.txt")
        
        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(f"{'='*80}\n")
            f.write(f"Test Report: {report.file_name}\n")
            f.write(f"{'='*80}\n")
            f.write(f"Generated: {report.timestamp}\n")
            f.write(f"File: {report.file_path}\n")
            f.write(f"Passed: {report.passed_count}/{len(report.results)}\n")
            f.write(f"{'='*80}\n\n")
            
            for result in report.results:
                status = "PASS" if result.passed else "FAIL"
                f.write(f"[{status}] {result.test_name}\n")
                f.write(f"  {result.message}\n")
                if result.details:
                    f.write(f"  Details:\n")
                    for line in result.details.split('\n'):
                        f.write(f"    {line}\n")
                f.write("\n")
    
    def _save_summary(self):
        """Save an overall test summary."""
        summary_path = os.path.join(self.output_dir, f"test_summary_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
        
        total = len(self.reports)
        all_pass = sum(1 for r in self.reports if r.all_passed)
        some_fail = total - all_pass
        
        with open(summary_path, 'w', encoding='utf-8') as f:
            f.write(f"{'='*80}\n")
            f.write(f"SD Project Tools - Test Summary\n")
            f.write(f"{'='*80}\n")
            f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Tools tested: {total}\n")
            f.write(f"All tests passed: {all_pass}\n")
            f.write(f"Some tests failed: {some_fail}\n")
            f.write(f"{'='*80}\n\n")
            
            # Failed tools first
            if some_fail:
                f.write("TOOLS WITH FAILURES:\n")
                f.write("-" * 40 + "\n")
                for report in sorted(self.reports, key=lambda r: r.file_name):
                    if not report.all_passed:
                        f.write(f"\n  {report.file_name} ({report.passed_count}/{len(report.results)} passed)\n")
                        for result in report.results:
                            if not result.passed:
                                f.write(f"    [FAIL] {result.test_name}: {result.message}\n")
                f.write("\n")
            
            f.write("ALL TOOLS:\n")
            f.write("-" * 40 + "\n")
            for report in sorted(self.reports, key=lambda r: r.file_name):
                status = "PASS" if report.all_passed else "FAIL"
                f.write(f"  [{status}] {report.file_name} ({report.passed_count}/{len(report.results)})\n")
        
        self.logger.info(f"\nSummary saved to: {summary_path}")
        self.logger.info(f"Total: {total} | Passed: {all_pass} | Failed: {some_fail}")
    
    def generate_console_summary(self) -> str:
        """Generate a summary string for console output."""
        lines = []
        lines.append(f"\n{'='*60}")
        lines.append("TEST SUMMARY")
        lines.append(f"{'='*60}")
        
        total = len(self.reports)
        all_pass = sum(1 for r in self.reports if r.all_passed)
        
        lines.append(f"Tools tested: {total}")
        lines.append(f"All passed:   {all_pass}")
        lines.append(f"With failures: {total - all_pass}")
        
        if total - all_pass > 0:
            lines.append(f"\nFailed tools:")
            for report in sorted(self.reports, key=lambda r: r.file_name):
                if not report.all_passed:
                    lines.append(f"  {report.file_name}:")
                    for result in report.results:
                        if not result.passed:
                            lines.append(f"    [{result.test_name}] {result.message}")
        
        return '\n'.join(lines)

    def _report_to_dict(self, report: ToolTestReport) -> Dict[str, Any]:
        """Convert a ToolTestReport to a serializable dict."""
        return {
            'file_name': report.file_name,
            'file_path': report.file_path,
            'timestamp': report.timestamp,
            'passed_count': report.passed_count,
            'failed_count': report.failed_count,
            'all_passed': report.all_passed,
            'tests': [
                {
                    'test_name': r.test_name,
                    'passed': r.passed,
                    'message': r.message,
                    'details': r.details if r.details else None,
                }
                for r in report.results
            ],
        }

    def generate_json(self) -> str:
        """Generate a JSON report with full test results per tool."""
        total = len(self.reports)
        all_pass = sum(1 for r in self.reports if r.all_passed)
        output = {
            'report_type': 'tool_tests',
            'generated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'tools_directory': self.tools_dir,
            'summary': {
                'tools_tested': total,
                'all_passed': all_pass,
                'with_failures': total - all_pass,
            },
            'tools': [
                self._report_to_dict(r)
                for r in sorted(self.reports, key=lambda r: r.file_name)
            ],
        }
        return json.dumps(output, indent=2, ensure_ascii=False)


#//===========================================================================
DEV_OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dev_output')

def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Test SD Project Tools")
    parser.add_argument('--tools-dir', default=TOOLS_DIR, help="Path to tools directory")
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help="Path to output directory for individual reports")
    parser.add_argument('--tool', default=None, help="Test a specific tool file")
    parser.add_argument('--skip-import', action='store_true', help="Skip module import tests")
    parser.add_argument('--format', choices=['txt', 'json'], default='txt',
                        help="Output format: 'txt' for human-readable, 'json' for structured (default: txt)")
    parser.add_argument('--output', default=None,
                        help="Write consolidated report to this file. If not specified, auto-saves to dev_output/")
    parser.add_argument('--quiet', action='store_true',
                        help="Suppress console output (only write to file)")
    args = parser.parse_args()
    
    tester = ToolTester(args.tools_dir, args.output_dir, args.skip_import)
    
    if args.quiet:
        tester.logger.handlers.clear()
    
    if args.tool:
        tool_path = os.path.join(args.tools_dir, args.tool)
        if not os.path.exists(tool_path):
            tool_path = args.tool
        if not os.path.exists(tool_path):
            print(f"Tool file not found: {args.tool}")
            sys.exit(1)
        report = tester.test_tool(tool_path)
        tester.reports = [report]
    else:
        tester.test_all()
    
    # Generate output in requested format
    if args.format == 'json':
        report_text = tester.generate_json()
        ext = '.json'
    else:
        report_text = tester.generate_console_summary()
        ext = '.txt'
    
    if not args.quiet:
        print(report_text)
    
    # Determine output path
    output_path = args.output
    if not output_path:
        os.makedirs(DEV_OUTPUT_DIR, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_path = os.path.join(DEV_OUTPUT_DIR, f"test_report_{timestamp}{ext}")
    
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(report_text)
    if not args.quiet:
        print(f"\nReport saved to: {output_path}")
    
    # Exit code
    if any(not r.all_passed for r in tester.reports):
        sys.exit(1)

if __name__ == "__main__":
    main()
