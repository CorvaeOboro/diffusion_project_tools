"""
DEV Tools Metadata Validator
-----------------------------
Validates tool Python files for proper docstring metadata.

This project's tools use docstring front matter (not bl_info dicts like Blender addons).
The validator extracts and checks the following metadata from each tool's module docstring:

Required Metadata (in docstring):
- TITLE: First non-empty line of the docstring (uppercase convention)
- DESCRIPTION: Body text after the title
- VERSION::YYYYMMDD  (e.g., VERSION::20251001)

Recommended Metadata (in docstring):
- STATUS:: wip | working | stable | deprecated
- TODO: section listing planned work
- Features: section listing capabilities

Code Quality Checks:
- Docstring must exist
- VERSION format must be YYYYMMDD
- No duplicate imports
- File should be parseable by AST

Usage:
    python DEV_tools_metadata_validator.py                  # validate all tools
    python DEV_tools_metadata_validator.py --tool video_combine.py  # validate one tool

VERSION::20250320
"""

import os
import sys
import ast
import re
import json
from datetime import datetime
from typing import Dict, List, Optional, Any, Set, Tuple
from dataclasses import dataclass, field
from pathlib import Path

#//===========================================================================
# Constants
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
ARCHIVE_DIR = os.path.join(TOOLS_DIR, 'archive')
IGNORED_DIRECTORIES = {'archive', 'backup', '__pycache__', 'removed'}
TOOL_EXTENSIONS = ['.py']
NON_TOOL_FILES = {'__init__.py'}

# Valid status values
VALID_STATUS_VALUES = {"wip", "working", "stable", "deprecated"}

# Metadata field patterns in docstrings (double-colon syntax)
META_PATTERN = re.compile(r'^(\w+)\s*::\s*(.+)$', re.MULTILINE)

# Remediation guidance: detailed per-field explanations for actionable output
# Each entry: (short_reason, detailed_explanation, example_fix)
REMEDIATION_GUIDANCE = {
    'docstring_missing': (
        "Module-level docstring is required.",
        "Every tool file must begin with a triple-quoted docstring (\"\"\"...\"\"\") as the very first "
        "statement. This docstring serves as the primary source of metadata for the tool catalog, "
        "dashboard, documentation generation, and automated testing. Without it, no metadata can "
        "be extracted and the tool will appear as unidentified in all dev reports.",
        'Add a docstring at the top of the file:\n'
        '  \"\"\"\n'
        '  TOOL TITLE IN UPPERCASE\n'
        '  Brief description of what this tool does.\n'
        '  \n'
        '  VERSION::YYYYMMDD\n'
        '  STATUS::working\n'
        '  \"\"\"'
    ),
    'title_missing': (
        "Docstring title line is required.",
        "The first non-empty line of the module docstring is used as the tool's display title. "
        "By convention it should be UPPERCASE. This title appears in the dashboard, website catalog, "
        "and all reports. A missing title means the tool cannot be identified by name in any output.",
        'Make the first line of your docstring a clear uppercase title:\n'
        '  \"\"\"\n'
        '  VIDEO WEBP PINGPONG CONVERTER\n'
        '  ...\n'
        '  \"\"\"'
    ),
    'description_short': (
        "Docstring description is missing or too short.",
        "After the title line, the docstring should contain a meaningful description (at least a "
        "sentence) explaining what the tool does, its primary use case, and any key behaviors. "
        "This description is shown in the website catalog, documentation, and helps developers "
        "quickly understand the tool's purpose without reading the source code.",
        'Add descriptive text after the title:\n'
        '  \"\"\"\n'
        '  VIDEO WEBP PINGPONG CONVERTER\n'
        '  Converts animated WebP files to ping-pong loops by reversing and appending frames.\n'
        '  Supports batch processing via drag-and-drop or folder selection.\n'
        '  \"\"\"'
    ),
    'version_missing': (
        "Required meta-variable VERSION is missing.",
        "VERSION tracks when the tool was last meaningfully modified, formatted as YYYYMMDD. "
        "This is critical for: (1) knowing if a tool is current or stale, (2) sorting tools by "
        "recency, (3) detecting which tools changed between development cycles, and (4) generating "
        "changelogs. Use the date of the last modification or the last pushed datetime.\n"
        "Format: VERSION::YYYYMMDD  (e.g., VERSION::20251001 for October 1, 2025)",
        'Add inside the module docstring, on its own line:\n'
        '  VERSION::20250320'
    ),
    'version_bad_format': (
        "VERSION value is not in the required YYYYMMDD format.",
        "The VERSION field must be exactly 8 digits representing a valid calendar date in YYYYMMDD "
        "format. This strict format enables automated sorting, comparison, and staleness detection. "
        "Do not use dots, dashes, or any other separators. The date should reflect when the tool "
        "was last meaningfully updated or pushed.",
        'Correct the VERSION line to use YYYYMMDD format:\n'
        '  VERSION::20250320'
    ),
    'status_missing': (
        "Recommended meta-variable STATUS is not set.",
        "STATUS communicates the development readiness of the tool. It helps developers and "
        "automated systems quickly filter which tools are production-ready vs. experimental. "
        "Without it, the tool's reliability is ambiguous.\n"
        "Valid values:\n"
        "  wip        - Work in progress, not yet functional or reliable\n"
        "  working    - Functional and usable, may have minor issues\n"
        "  stable     - Tested, reliable, considered production-ready\n"
        "  deprecated - No longer maintained, may be removed in the future",
        'Add inside the module docstring, on its own line:\n'
        '  STATUS::working'
    ),
    'status_invalid': (
        "STATUS value is not one of the recognized values.",
        "STATUS must be exactly one of: wip, working, stable, deprecated. "
        "Free-form status descriptions are not supported because automated systems "
        "(dashboard filters, website badges, CI reports) depend on matching these exact values. "
        "If you need to add context about the status, use the description text or a TODO section.",
        'Change the STATUS line to one of the valid values:\n'
        '  STATUS::wip\n'
        '  STATUS::working\n'
        '  STATUS::stable\n'
        '  STATUS::deprecated'
    ),
    'syntax_error': (
        "Python syntax error prevents the file from being parsed.",
        "The file contains a syntax error that prevents AST parsing. No metadata can be extracted "
        "and the tool cannot be imported or run. This must be fixed before any other validation "
        "or testing can proceed.",
        'Fix the syntax error at the reported line number, then re-run validation.'
    ),
    'file_read_error': (
        "The file could not be read.",
        "The tool file could not be opened or decoded. This may be caused by encoding issues, "
        "file permissions, or file corruption. Ensure the file is saved as UTF-8.",
        'Re-save the file with UTF-8 encoding and ensure it is not locked by another process.'
    ),
    'duplicate_imports': (
        "Duplicate import statements detected.",
        "The same module is imported more than once in the file. While Python handles this "
        "gracefully at runtime, it adds clutter and can indicate copy-paste errors or "
        "merge artifacts. Removing duplicates improves readability and maintainability.",
        'Remove the duplicate import statement(s) listed above, keeping only one of each.'
    ),
}

#//===========================================================================
@dataclass
class ValidationIssue:
    """Represents a validation issue found in a tool file."""
    severity: str  # "error", "warning", "info"
    field: str
    message: str
    line_number: Optional[int] = None
    remediation_key: str = ""  # key into REMEDIATION_GUIDANCE

    @property
    def remediation(self) -> Dict[str, str]:
        """Get the full remediation guidance for this issue."""
        if self.remediation_key and self.remediation_key in REMEDIATION_GUIDANCE:
            reason, explanation, example = REMEDIATION_GUIDANCE[self.remediation_key]
            return {
                'reason': reason,
                'explanation': explanation,
                'suggested_fix': example,
            }
        return {'reason': self.message, 'explanation': '', 'suggested_fix': ''}

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary for JSON output."""
        d = {
            'severity': self.severity,
            'field': self.field,
            'message': self.message,
        }
        if self.line_number:
            d['line_number'] = self.line_number
        rem = self.remediation
        if rem['explanation']:
            d['reason'] = rem['reason']
            d['explanation'] = rem['explanation']
            d['suggested_fix'] = rem['suggested_fix']
        return d

@dataclass
class ToolMetadata:
    """Parsed and validated tool metadata."""
    file_path: str
    file_name: str
    title: str = ""
    description: str = ""
    version: str = ""
    status: str = ""
    has_todo: bool = False
    has_features: bool = False
    todo_text: str = ""
    features_text: str = ""
    docstring_raw: str = ""
    line_count: int = 0
    class_count: int = 0
    function_count: int = 0
    import_count: int = 0
    imports: List[str] = field(default_factory=list)
    meta_fields: Dict[str, str] = field(default_factory=dict)
    issues: List[ValidationIssue] = field(default_factory=list)
    folder_category: str = "main"  # "main" or "archive"

    @property
    def has_errors(self) -> bool:
        return any(issue.severity == "error" for issue in self.issues)

    @property
    def has_warnings(self) -> bool:
        return any(issue.severity == "warning" for issue in self.issues)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "warning")

    @property
    def info_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "info")


#//===========================================================================
class ToolMetadataValidator:
    """Validates docstring metadata across all tools in the project."""

    REQUIRED_FIELDS = {"version"}
    RECOMMENDED_FIELDS = {"status"}

    def __init__(self, tools_dir: str = None):
        self.tools_dir = os.path.abspath(tools_dir) if tools_dir else TOOLS_DIR
        self.tools: List[ToolMetadata] = []

    def discover_tool_files(self) -> List[str]:
        """Find all .py tool files in the tools directory."""
        tool_files = []
        for root, dirs, files in os.walk(self.tools_dir):
            # Skip ignored directories
            dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRECTORIES]
            for f in files:
                if f.endswith('.py') and f not in NON_TOOL_FILES:
                    tool_files.append(os.path.join(root, f))
        return sorted(tool_files)

    def extract_docstring(self, file_path: str) -> Optional[str]:
        """Extract the module-level docstring from a Python file using AST."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source = f.read()
            tree = ast.parse(source, filename=file_path)
            return ast.get_docstring(tree)
        except Exception:
            return None

    def parse_docstring_metadata(self, docstring: str) -> Dict[str, str]:
        """Extract KEY::VALUE metadata from docstring text."""
        meta = {}
        for match in META_PATTERN.finditer(docstring):
            key = match.group(1).strip().lower()
            value = match.group(2).strip()
            meta[key] = value
        return meta

    def extract_title_and_description(self, docstring: str) -> Tuple[str, str]:
        """Extract the title (first non-empty line) and description from docstring."""
        lines = docstring.strip().split('\n')
        title = ""
        desc_lines = []
        found_title = False

        for line in lines:
            stripped = line.strip()
            if not found_title:
                if stripped:
                    title = stripped
                    found_title = True
            else:
                # Skip separator lines (e.g., "----")
                if stripped and all(c == '-' for c in stripped):
                    continue
                # Stop collecting description at meta fields or TODO/Features sections
                if META_PATTERN.match(stripped):
                    continue
                desc_lines.append(stripped)

        description = '\n'.join(desc_lines).strip()
        return title, description

    def extract_sections(self, docstring: str) -> Dict[str, str]:
        """Extract named sections like TODO:, Features: from docstring."""
        sections = {}
        current_section = None
        current_lines = []

        for line in docstring.split('\n'):
            stripped = line.strip()
            # Check for section headers
            for section_name in ['TODO', 'Features', 'Usage', 'EXAMPLE']:
                if stripped.upper().startswith(section_name.upper() + ':') or stripped.upper().startswith(section_name.upper() + ' :'):
                    if current_section:
                        sections[current_section] = '\n'.join(current_lines).strip()
                    current_section = section_name.lower()
                    # Include text after the colon on the same line
                    remainder = stripped.split(':', 1)[1].strip() if ':' in stripped else ''
                    current_lines = [remainder] if remainder else []
                    break
            else:
                if current_section:
                    current_lines.append(stripped)

        if current_section:
            sections[current_section] = '\n'.join(current_lines).strip()

        return sections

    def count_code_elements(self, file_path: str) -> Dict[str, Any]:
        """Count classes, functions, imports, and lines in a Python file."""
        result = {
            'line_count': 0,
            'class_count': 0,
            'function_count': 0,
            'import_count': 0,
            'imports': [],
        }
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source = f.read()
            result['line_count'] = len(source.split('\n'))

            tree = ast.parse(source, filename=file_path)
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    result['class_count'] += 1
                elif isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                    result['function_count'] += 1
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        mod = alias.name.split('.')[0]
                        result['imports'].append(mod)
                        result['import_count'] += 1
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        mod = node.module.split('.')[0]
                        result['imports'].append(mod)
                        result['import_count'] += 1
        except Exception:
            pass
        return result

    def validate_tool(self, file_path: str) -> ToolMetadata:
        """Validate a single tool file and return its metadata."""
        file_name = os.path.basename(file_path)

        # Determine folder category
        folder_category = "main"
        normalized = file_path.replace('\\', '/')
        if '/archive/' in normalized:
            folder_category = "archive"

        metadata = ToolMetadata(
            file_path=file_path,
            file_name=file_name,
            folder_category=folder_category
        )

        # Check file is parseable
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source = f.read()
            ast.parse(source, filename=file_path)
        except SyntaxError as e:
            metadata.issues.append(ValidationIssue(
                severity="error",
                field="syntax",
                message=f"Syntax error: {e}",
                line_number=getattr(e, 'lineno', None),
                remediation_key='syntax_error'
            ))
            return metadata
        except Exception as e:
            metadata.issues.append(ValidationIssue(
                severity="error",
                field="file",
                message=f"Could not read file: {e}",
                remediation_key='file_read_error'
            ))
            return metadata

        # Extract docstring
        docstring = self.extract_docstring(file_path)
        if not docstring:
            metadata.issues.append(ValidationIssue(
                severity="error",
                field="docstring",
                message="No module-level docstring found",
                remediation_key='docstring_missing'
            ))
        else:
            metadata.docstring_raw = docstring

            # Parse title and description
            title, description = self.extract_title_and_description(docstring)
            metadata.title = title
            metadata.description = description

            if not title:
                metadata.issues.append(ValidationIssue(
                    severity="error",
                    field="title",
                    message="Docstring has no title (first non-empty line)",
                    remediation_key='title_missing'
                ))

            if not description or len(description) < 10:
                metadata.issues.append(ValidationIssue(
                    severity="warning",
                    field="description",
                    message="Docstring description is missing or very short",
                    remediation_key='description_short'
                ))

            # Extract meta fields (KEY::VALUE)
            meta = self.parse_docstring_metadata(docstring)
            metadata.meta_fields = meta

            # VERSION
            if 'version' in meta:
                metadata.version = meta['version']
                if not self._validate_version_format(meta['version']):
                    metadata.issues.append(ValidationIssue(
                        severity="error",
                        field="version",
                        message=f"VERSION must be YYYYMMDD format, got: {meta['version']}",
                        remediation_key='version_bad_format'
                    ))
            else:
                metadata.issues.append(ValidationIssue(
                    severity="warning",
                    field="version",
                    message="No VERSION::YYYYMMDD found in docstring",
                    remediation_key='version_missing'
                ))

            # STATUS
            if 'status' in meta:
                metadata.status = meta['status'].strip().lower()
                if metadata.status not in VALID_STATUS_VALUES:
                    metadata.issues.append(ValidationIssue(
                        severity="error",
                        field="status",
                        message=f"Invalid STATUS '{metadata.status}'. Must be one of: {', '.join(VALID_STATUS_VALUES)}",
                        remediation_key='status_invalid'
                    ))
            else:
                metadata.issues.append(ValidationIssue(
                    severity="info",
                    field="status",
                    message="No STATUS:: field found (recommended: wip, working, stable, deprecated)",
                    remediation_key='status_missing'
                ))

            # Sections
            sections = self.extract_sections(docstring)
            if 'todo' in sections:
                metadata.has_todo = True
                metadata.todo_text = sections['todo']
            if 'features' in sections:
                metadata.has_features = True
                metadata.features_text = sections['features']

        # Code element counts
        counts = self.count_code_elements(file_path)
        metadata.line_count = counts['line_count']
        metadata.class_count = counts['class_count']
        metadata.function_count = counts['function_count']
        metadata.import_count = counts['import_count']
        metadata.imports = counts['imports']

        # Check for duplicate imports
        seen = set()
        dupes = set()
        for imp in metadata.imports:
            if imp in seen:
                dupes.add(imp)
            seen.add(imp)
        if dupes:
            metadata.issues.append(ValidationIssue(
                severity="info",
                field="imports",
                message=f"Duplicate imports found: {', '.join(sorted(dupes))}",
                remediation_key='duplicate_imports'
            ))

        return metadata

    def _validate_version_format(self, version: str) -> bool:
        """Check if version string is in YYYYMMDD format."""
        if not re.match(r'^\d{8}$', version):
            return False
        try:
            datetime.strptime(version, '%Y%m%d')
            return True
        except ValueError:
            return False

    def scan_directory(self) -> List[ToolMetadata]:
        """Scan and validate all tool files."""
        self.tools = []
        files = self.discover_tool_files()
        for fp in files:
            meta = self.validate_tool(fp)
            self.tools.append(meta)
        return self.tools

    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of validation results."""
        total = len(self.tools)
        errors = sum(1 for t in self.tools if t.has_errors)
        warnings = sum(1 for t in self.tools if t.has_warnings and not t.has_errors)
        clean = total - errors - warnings
        total_lines = sum(t.line_count for t in self.tools)
        total_classes = sum(t.class_count for t in self.tools)
        total_functions = sum(t.function_count for t in self.tools)

        return {
            'total_tools': total,
            'tools_with_errors': errors,
            'tools_with_warnings': warnings,
            'tools_clean': clean,
            'total_lines': total_lines,
            'total_classes': total_classes,
            'total_functions': total_functions,
        }

    def _tool_to_dict(self, tool: ToolMetadata) -> Dict[str, Any]:
        """Convert a ToolMetadata to a serializable dict with full context."""
        d = {
            'file_name': tool.file_name,
            'file_path': tool.file_path,
            'folder_category': tool.folder_category,
            'metadata': {
                'title': tool.title or None,
                'description': tool.description or None,
                'version': tool.version or None,
                'status': tool.status or None,
                'has_todo': tool.has_todo,
                'has_features': tool.has_features,
                'meta_fields': tool.meta_fields,
            },
            'code_stats': {
                'line_count': tool.line_count,
                'class_count': tool.class_count,
                'function_count': tool.function_count,
                'import_count': tool.import_count,
                'unique_imports': sorted(set(tool.imports)),
            },
            'validation': {
                'has_errors': tool.has_errors,
                'has_warnings': tool.has_warnings,
                'error_count': tool.error_count,
                'warning_count': tool.warning_count,
                'info_count': tool.info_count,
            },
        }
        if tool.issues:
            d['issues'] = [issue.to_dict() for issue in tool.issues]
        else:
            d['issues'] = []
        return d

    def generate_json(self) -> str:
        """Generate a JSON report with full context and remediation per tool."""
        report = {
            'report_type': 'metadata_validation',
            'generated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'tools_directory': self.tools_dir,
            'summary': self.get_summary(),
            'tools': [
                self._tool_to_dict(tool)
                for tool in sorted(self.tools, key=lambda t: t.file_name)
            ],
        }
        return json.dumps(report, indent=2, ensure_ascii=False)

    def generate_report(self, detailed: bool = False) -> str:
        """Generate a text report of validation results.
        If detailed=True, includes full remediation guidance per issue."""
        lines = []
        lines.append("=" * 80)
        lines.append("SD PROJECT TOOLS - Metadata Validation Report")
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"Tools directory: {self.tools_dir}")
        lines.append("=" * 80)

        summary = self.get_summary()
        lines.append(f"\nTotal tools: {summary['total_tools']}")
        lines.append(f"  Clean: {summary['tools_clean']}")
        lines.append(f"  With warnings: {summary['tools_with_warnings']}")
        lines.append(f"  With errors: {summary['tools_with_errors']}")
        lines.append(f"  Total lines of code: {summary['total_lines']}")
        lines.append(f"  Total classes: {summary['total_classes']}")
        lines.append(f"  Total functions: {summary['total_functions']}")

        # Per-tool details
        lines.append("\n" + "=" * 80)
        lines.append("PER-TOOL DETAILS")
        lines.append("=" * 80)

        for tool in sorted(self.tools, key=lambda t: t.file_name):
            status_icon = "OK" if not tool.has_errors and not tool.has_warnings else "!!" if tool.has_errors else "??"
            lines.append(f"\n[{status_icon}] {tool.file_name}")
            lines.append(f"     Path: {tool.file_path}")
            lines.append(f"     Title: {tool.title or '(none)'}")
            lines.append(f"     Version: {tool.version or '(none)'}")
            lines.append(f"     Status: {tool.status or '(none)'}")
            lines.append(f"     Lines: {tool.line_count}  Classes: {tool.class_count}  Functions: {tool.function_count}")

            if tool.issues:
                for issue in tool.issues:
                    prefix = {"error": "ERROR", "warning": "WARN", "info": "INFO"}[issue.severity]
                    line_info = f" (line {issue.line_number})" if issue.line_number else ""
                    lines.append(f"     [{prefix}] {issue.field}: {issue.message}{line_info}")

                    if detailed:
                        rem = issue.remediation
                        if rem.get('explanation'):
                            lines.append(f"")
                            lines.append(f"            ACTION REQUIRED: {rem['reason']}")
                            for exp_line in rem['explanation'].split('\n'):
                                lines.append(f"            {exp_line}")
                            lines.append(f"")
                            lines.append(f"            HOW TO FIX:")
                            for fix_line in rem['suggested_fix'].split('\n'):
                                lines.append(f"              {fix_line}")
                            lines.append(f"")

        return '\n'.join(lines)


#//===========================================================================
# Default output directory
DEV_OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dev_output')

def main():
    """Run validation from command line."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Validate SD Project Tools metadata.",
        epilog="Examples:\n"
               "  python DEV_tools_metadata_validator.py --format json\n"
               "  python DEV_tools_metadata_validator.py --format txt --detailed\n"
               "  python DEV_tools_metadata_validator.py --tool video_combine.py --format json\n"
               "  python DEV_tools_metadata_validator.py --output my_report.json --format json\n",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--tools-dir', default=TOOLS_DIR, help="Path to tools directory")
    parser.add_argument('--tool', default=None, help="Validate a specific tool file")
    parser.add_argument('--format', choices=['txt', 'json'], default='txt',
                        help="Output format: 'txt' for human-readable text, 'json' for structured JSON (default: txt)")
    parser.add_argument('--detailed', action='store_true',
                        help="Include full remediation guidance per issue in txt output")
    parser.add_argument('--output', default=None,
                        help="Write report to this file path. If not specified, auto-saves to dev_output/")
    parser.add_argument('--quiet', action='store_true',
                        help="Suppress console output (only write to file)")
    args = parser.parse_args()

    validator = ToolMetadataValidator(args.tools_dir)

    if args.tool:
        # Validate single tool
        tool_path = os.path.join(args.tools_dir, args.tool)
        if not os.path.exists(tool_path):
            tool_path = args.tool
        if not os.path.exists(tool_path):
            print(f"Tool file not found: {args.tool}")
            sys.exit(1)
        meta = validator.validate_tool(tool_path)
        validator.tools = [meta]
    else:
        validator.scan_directory()

    # Generate report in requested format
    if args.format == 'json':
        report = validator.generate_json()
        ext = '.json'
    else:
        report = validator.generate_report(detailed=args.detailed)
        ext = '.txt'

    # Print to console unless quiet
    if not args.quiet:
        print(report)

    # Determine output path
    output_path = args.output
    if not output_path:
        os.makedirs(DEV_OUTPUT_DIR, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_path = os.path.join(DEV_OUTPUT_DIR, f"validation_report_{timestamp}{ext}")

    # Write to file
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(report)
    if not args.quiet:
        print(f"\nReport saved to: {output_path}")

    # Return exit code based on errors
    if any(t.has_errors for t in validator.tools):
        sys.exit(1)

if __name__ == "__main__":
    main()
