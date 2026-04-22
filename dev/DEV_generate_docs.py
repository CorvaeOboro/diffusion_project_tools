"""
DEV Generate Documentation & Website
-----------------------------
Generates documentation and website HTML from tool metadata.

Reads each tool's docstring metadata (title, description, VERSION, STATUS, etc.)
and produces:
- docs/index.html: A dark-themed website page listing all tools by category
- docs/tools_catalog.md: A Markdown catalog of all tools with metadata

Tools are grouped by filename prefix category:
- image_*  -> Image Tools
- video_*  -> Video Tools
- VIDEO_*  -> Video Tools
- gen_*    -> Generation Tools
- tensor_* -> Tensor/Model Tools
- voice_*  -> Voice/Audio Tools
- project_* -> Project Tools
- lora_*   -> LoRA Tools

Usage:
    python DEV_generate_docs.py                     # generate all docs
    python DEV_generate_docs.py --output-dir ../docs  # custom output

VERSION::20250320
"""

import os
import sys
from pathlib import Path
from typing import Dict, List, Any
from dataclasses import dataclass, field
from collections import defaultdict
from datetime import datetime

# Import the validator to reuse tool parsing
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from DEV_tools_metadata_validator import ToolMetadataValidator, ToolMetadata

#//===========================================================================
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
DOCS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'docs'))
DEV_OUTPUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), 'dev_output'))

# Category mapping by filename prefix
CATEGORY_MAP = {
    'image_': 'Image Tools',
    'IMAGE_': 'Image Tools',
    'video_': 'Video Tools',
    'VIDEO_': 'Video Tools',
    'gen_': 'Generation Tools',
    'tensor_': 'Tensor / Model Tools',
    'voice_': 'Voice / Audio Tools',
    'audio_': 'Voice / Audio Tools',
    'project_': 'Project Tools',
    'lora_': 'LoRA Tools',
    'sd_': 'SD WebUI Tools',
}

# Category sort order
CATEGORY_ORDER = [
    'Image Tools',
    'Generation Tools',
    'Tensor / Model Tools',
    'Video Tools',
    'Voice / Audio Tools',
    'Project Tools',
    'LoRA Tools',
    'SD WebUI Tools',
    'Other',
]

GITHUB_BASE_URL = "https://github.com/CorvaeOboro/sd_project_tools/blob/main/tools/"

#//===========================================================================
@dataclass
class ToolGroup:
    """Group of tools by category."""
    name: str
    tools: List[ToolMetadata] = field(default_factory=list)


class DocsGenerator:
    """Generates documentation from tool metadata."""

    def __init__(self, tools_dir: str = None, output_dir: str = None):
        self.tools_dir = os.path.abspath(tools_dir) if tools_dir else TOOLS_DIR
        self.output_dir = os.path.abspath(output_dir) if output_dir else DOCS_DIR
        self.dev_output_dir = DEV_OUTPUT_DIR
        self.validator = ToolMetadataValidator(self.tools_dir)
        self.groups: Dict[str, ToolGroup] = {}

    def load_tools(self):
        """Load and validate all tools, then group by category."""
        print("Loading tools...")
        self.validator.scan_directory()

        # Filter to main folder tools only
        main_tools = [t for t in self.validator.tools if t.folder_category == 'main']
        print(f"Found {len(main_tools)} main tools")

        # Group by category
        for tool in main_tools:
            category = self._categorize(tool.file_name)
            if category not in self.groups:
                self.groups[category] = ToolGroup(name=category)
            self.groups[category].tools.append(tool)

        # Sort tools within groups by name
        for group in self.groups.values():
            group.tools.sort(key=lambda t: t.file_name.lower())

        print(f"Organized into {len(self.groups)} categories")

    def _categorize(self, file_name: str) -> str:
        """Categorize a tool by its filename prefix."""
        for prefix, category in CATEGORY_MAP.items():
            if file_name.startswith(prefix):
                return category
        return 'Other'

    #//===========================================================================
    # HTML Website Generation
    def generate_html(self) -> str:
        """Generate complete HTML page."""
        parts = []
        parts.append(self._html_header())
        parts.append(self._html_hero())

        sorted_groups = sorted(
            self.groups.values(),
            key=lambda g: CATEGORY_ORDER.index(g.name) if g.name in CATEGORY_ORDER else 999
        )
        for group in sorted_groups:
            parts.append(self._html_group(group))

        parts.append(self._html_footer())
        return '\n'.join(parts)

    def _html_header(self) -> str:
        return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SD Project Tools - Tool Catalog</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif;
            line-height: 1.6; color: #e0e0e0; background: #1a1a1a; padding: 40px 20px;
        }
        .container { max-width: 1400px; margin: 0 auto; }
        .header { margin-bottom: 40px; padding-bottom: 20px; border-bottom: 2px solid #3a3a3a; }
        .header h1 { font-size: 2rem; color: #fff; margin-bottom: 8px; }
        .header p { color: #b0b0b0; margin-bottom: 10px; }
        .header a { color: #4a7ba7; text-decoration: none; }
        .header a:hover { text-decoration: underline; }
        .stats { display: flex; gap: 20px; margin-top: 12px; flex-wrap: wrap; }
        .stat { background: #2d2d2d; padding: 8px 16px; border-radius: 4px; font-size: 0.9rem; }
        .stat-label { color: #888; }
        .stat-value { color: #fff; font-weight: 600; }
        .group-section { margin-bottom: 36px; }
        .group-title {
            font-size: 1.3rem; font-weight: 600; color: #fff;
            margin-bottom: 12px; padding-bottom: 6px;
            border-bottom: 1px solid #3a3a3a; text-transform: uppercase;
        }
        .tool-list { display: flex; flex-direction: column; gap: 6px; }
        .tool-item {
            display: flex; align-items: center; background: #2d2d2d;
            border: 1px solid #3a3a3a; border-radius: 4px; padding: 10px 16px;
            transition: border-color 0.2s;
        }
        .tool-item:hover { border-color: #4a7ba7; }
        .tool-name { font-weight: 600; color: #fff; min-width: 280px; }
        .tool-name a { color: #4a9bd9; text-decoration: none; }
        .tool-name a:hover { text-decoration: underline; }
        .tool-desc { flex: 1; color: #b0b0b0; font-size: 0.9rem; padding: 0 16px; }
        .tool-meta { display: flex; gap: 8px; align-items: center; }
        .badge {
            padding: 2px 8px; border-radius: 3px; font-size: 0.75rem;
            font-weight: 500; text-transform: uppercase;
        }
        .badge-version { background: #2a3a4a; color: #6aa0d0; }
        .badge-status { background: #2a4a2a; color: #6ad06a; }
        .badge-wip { background: #4a4a2a; color: #d0d06a; }
        .badge-deprecated { background: #4a2a2a; color: #d06a6a; }
        .footer { margin-top: 40px; padding-top: 20px; border-top: 1px solid #3a3a3a; color: #666; font-size: 0.85rem; }
    </style>
</head>
<body>
<div class="container">"""

    def _html_hero(self) -> str:
        total_tools = sum(len(g.tools) for g in self.groups.values())
        total_lines = sum(t.line_count for g in self.groups.values() for t in g.tools)
        total_classes = sum(t.class_count for g in self.groups.values() for t in g.tools)

        return f"""
<div class="header">
    <h1>SD Project Tools - Catalog</h1>
    <p>A collection of tools for interacting with image synthesis projects.</p>
    <a href="https://github.com/CorvaeOboro/sd_project_tools">GitHub Repository</a>
    <div class="stats">
        <div class="stat"><span class="stat-label">Tools: </span><span class="stat-value">{total_tools}</span></div>
        <div class="stat"><span class="stat-label">Lines: </span><span class="stat-value">{total_lines:,}</span></div>
        <div class="stat"><span class="stat-label">Classes: </span><span class="stat-value">{total_classes}</span></div>
        <div class="stat"><span class="stat-label">Categories: </span><span class="stat-value">{len(self.groups)}</span></div>
        <div class="stat"><span class="stat-label">Generated: </span><span class="stat-value">{datetime.now().strftime('%Y-%m-%d')}</span></div>
    </div>
</div>"""

    def _html_group(self, group: ToolGroup) -> str:
        items = []
        for tool in group.tools:
            desc = tool.title
            if tool.description:
                # Use first sentence of description
                first_line = tool.description.split('\n')[0].strip()
                if first_line and first_line != tool.title:
                    desc = first_line[:120]

            # Status badge
            status_badge = ""
            if tool.status:
                badge_class = 'badge-status'
                if tool.status == 'wip':
                    badge_class = 'badge-wip'
                elif tool.status == 'deprecated':
                    badge_class = 'badge-deprecated'
                status_badge = f'<span class="badge {badge_class}">{tool.status}</span>'

            version_badge = ""
            if tool.version:
                version_badge = f'<span class="badge badge-version">v{tool.version}</span>'

            url = GITHUB_BASE_URL + tool.file_name
            items.append(f"""
        <div class="tool-item">
            <div class="tool-name"><a href="{url}">{tool.file_name}</a></div>
            <div class="tool-desc">{desc}</div>
            <div class="tool-meta">{version_badge}{status_badge}</div>
        </div>""")

        return f"""
<div class="group-section">
    <h2 class="group-title">{group.name} ({len(group.tools)})</h2>
    <div class="tool-list">{''.join(items)}
    </div>
</div>"""

    def _html_footer(self) -> str:
        return f"""
<div class="footer">
    <p>Generated by DEV_generate_docs.py on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
    <p>License: CC0 1.0 - Free to all</p>
</div>
</div>
</body>
</html>"""

    #//===========================================================================
    # Markdown Catalog Generation
    def generate_markdown(self) -> str:
        """Generate a Markdown catalog of all tools."""
        lines = []
        lines.append("# SD Project Tools - Catalog")
        lines.append("")
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append("")

        total_tools = sum(len(g.tools) for g in self.groups.values())
        total_lines = sum(t.line_count for g in self.groups.values() for t in g.tools)
        lines.append(f"**{total_tools} tools** | **{total_lines:,} lines** | **{len(self.groups)} categories**")
        lines.append("")

        # Table of contents
        lines.append("## Categories")
        sorted_groups = sorted(
            self.groups.values(),
            key=lambda g: CATEGORY_ORDER.index(g.name) if g.name in CATEGORY_ORDER else 999
        )
        for group in sorted_groups:
            anchor = group.name.lower().replace(' ', '-').replace('/', '')
            lines.append(f"- [{group.name}](#{anchor}) ({len(group.tools)} tools)")
        lines.append("")

        # Per-group details
        for group in sorted_groups:
            lines.append(f"## {group.name}")
            lines.append("")
            lines.append("| Tool | Description | Version | Status | Lines |")
            lines.append("|------|------------|---------|--------|-------|")

            for tool in group.tools:
                desc = tool.title[:60] if tool.title else '-'
                version = tool.version or '-'
                status = tool.status or '-'
                url = GITHUB_BASE_URL + tool.file_name
                lines.append(f"| [{tool.file_name}]({url}) | {desc} | {version} | {status} | {tool.line_count} |")
            lines.append("")

        return '\n'.join(lines)

    #//===========================================================================
    # Main generation
    def generate_all(self):
        """Generate all documentation outputs."""
        self.load_tools()

        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(self.dev_output_dir, exist_ok=True)

        # HTML website
        html = self.generate_html()
        html_path = os.path.join(self.dev_output_dir, 'tools_catalog.html')
        with open(html_path, 'w', encoding='utf-8') as f:
            f.write(html)
        print(f"HTML catalog saved to: {html_path}")

        # Markdown catalog
        md = self.generate_markdown()
        md_path = os.path.join(self.dev_output_dir, 'tools_catalog.md')
        with open(md_path, 'w', encoding='utf-8') as f:
            f.write(md)
        print(f"Markdown catalog saved to: {md_path}")

        print(f"\nDocumentation generation complete.")


#//===========================================================================
def main():
    import argparse

    parser = argparse.ArgumentParser(description="Generate documentation for SD Project Tools")
    parser.add_argument('--tools-dir', default=TOOLS_DIR, help="Path to tools directory")
    parser.add_argument('--output-dir', default=None, help="Output directory (default: docs/)")
    args = parser.parse_args()

    generator = DocsGenerator(args.tools_dir, args.output_dir)
    generator.generate_all()


if __name__ == "__main__":
    main()
