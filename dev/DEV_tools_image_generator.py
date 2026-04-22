"""
DEV Tools Image Generator - Treemap Visualization
-----------------------------
Generates PNG images of code structure treemaps for each tool.
Useful for at-a-glance review of tool structure and complexity.

For each tool in /tools/:
1. Parses code using AST to extract classes, functions, and their relationships
2. Creates a treemap visualization with size-proportional rectangles
3. Color-coded by element type (class, function, method)
4. Saves composed image as PNG in /dev/dev_output/treemaps/

Color Scheme:
- Blue: Classes
- Green: Functions (module-level)
- Purple: Methods (inside classes)
- Yellow: Large functions (>50 lines)
- Gray: Small utility functions (<10 lines)

Usage:
    python DEV_tools_image_generator.py                     # generate all
    python DEV_tools_image_generator.py --tool video_combine.py  # generate one

VERSION::20250320
"""

import os
import sys
import ast
import math
from typing import List, Dict, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont
from dataclasses import dataclass, field

#//===========================================================================
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
OUTPUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), 'dev_output', 'treemaps'))
IGNORED_DIRECTORIES = {'archive', 'backup', '__pycache__', 'removed'}

# Image settings
IMG_WIDTH = 1600
IMG_HEIGHT = 900
TITLE_HEIGHT = 70
PADDING = 3
BG_COLOR = (26, 26, 26)
TITLE_BG = (35, 35, 35)
BORDER_COLOR = (64, 64, 64)

# Element colors (muted, dark-friendly)
COLORS = {
    'class': (58, 90, 130),         # Muted blue
    'function': (58, 110, 70),      # Muted green
    'method': (90, 58, 110),        # Muted purple
    'method_interface': (130, 120, 58),  # Muted yellow (large/important)
    'small': (60, 60, 60),          # Gray for tiny items
    'global_var': (90, 70, 50),     # Muted brown
}

TEXT_COLOR = (220, 220, 220)
SUBTEXT_COLOR = (160, 160, 160)
TITLE_COLOR = (240, 240, 240)
META_COLOR = (120, 180, 255)

#//===========================================================================
@dataclass
class CodeElement:
    """Represents a code element (class, function, etc.)."""
    name: str
    element_type: str  # 'class', 'function', 'method'
    line_count: int
    line_start: int
    children: List['CodeElement'] = field(default_factory=list)


class CodeStructureAnalyzer(ast.NodeVisitor):
    """Analyze Python code structure for visualization."""

    def __init__(self):
        self.global_functions: List[CodeElement] = []
        self.classes: List[CodeElement] = []
        self.global_vars: int = 0

    def analyze(self, file_path: str):
        """Analyze a Python file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source = f.read()
            tree = ast.parse(source, filename=file_path)
        except Exception:
            return

        for node in tree.body:
            if isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                lc = self._count_lines(node)
                self.global_functions.append(CodeElement(
                    name=node.name, element_type='function',
                    line_count=lc, line_start=node.lineno
                ))
            elif isinstance(node, ast.ClassDef):
                class_elem = CodeElement(
                    name=node.name, element_type='class',
                    line_count=self._count_lines(node),
                    line_start=node.lineno
                )
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        method_elem = CodeElement(
                            name=item.name, element_type='method',
                            line_count=self._count_lines(item),
                            line_start=item.lineno
                        )
                        class_elem.children.append(method_elem)
                self.classes.append(class_elem)
            elif isinstance(node, ast.Assign):
                self.global_vars += 1

    def _count_lines(self, node: ast.AST) -> int:
        """Count lines in an AST node."""
        if hasattr(node, 'end_lineno') and hasattr(node, 'lineno'):
            return max(1, node.end_lineno - node.lineno + 1)
        return 1


#//===========================================================================
class TreemapRenderer:
    """Renders code structure as a treemap image."""

    def __init__(self, width: int = IMG_WIDTH, height: int = IMG_HEIGHT):
        self.width = width
        self.height = height
        self.font = None
        self.font_small = None
        self.font_title = None
        self._load_fonts()

    def _load_fonts(self):
        """Load fonts with fallbacks."""
        font_candidates = [
            "C:/Windows/Fonts/consola.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        ]
        for path in font_candidates:
            if os.path.exists(path):
                try:
                    self.font = ImageFont.truetype(path, 12)
                    self.font_small = ImageFont.truetype(path, 10)
                    self.font_title = ImageFont.truetype(path, 18)
                    return
                except Exception:
                    continue
        # Fallback to default
        self.font = ImageFont.load_default()
        self.font_small = self.font
        self.font_title = self.font

    def render(self, analyzer: CodeStructureAnalyzer, tool_name: str,
               metadata: Dict[str, str] = None) -> Image.Image:
        """Render the treemap image."""
        img = Image.new('RGB', (self.width, self.height), BG_COLOR)
        draw = ImageDraw.Draw(img)

        # Title bar
        draw.rectangle([0, 0, self.width, TITLE_HEIGHT], fill=TITLE_BG)

        # Title text
        title_text = tool_name.replace('.py', '')
        draw.text((12, 10), title_text, fill=TITLE_COLOR, font=self.font_title)

        # Metadata line
        meta_parts = []
        if metadata:
            if 'version' in metadata:
                meta_parts.append(f"VERSION: {metadata['version']}")
            if 'status' in metadata:
                meta_parts.append(f"STATUS: {metadata['status']}")
        meta_parts.append(f"Classes: {len(analyzer.classes)}")
        meta_parts.append(f"Functions: {len(analyzer.global_functions)}")
        total_lines = sum(e.line_count for e in analyzer.classes) + sum(e.line_count for e in analyzer.global_functions)
        meta_parts.append(f"~{total_lines} lines")
        meta_text = "  |  ".join(meta_parts)
        draw.text((12, 42), meta_text, fill=META_COLOR, font=self.font_small)

        # Treemap area
        treemap_y = TITLE_HEIGHT + 4
        treemap_h = self.height - treemap_y - 4
        treemap_x = 4
        treemap_w = self.width - 8

        # Build items list: (label, size, color, children_info)
        items = []

        # Global functions on left side
        for func in analyzer.global_functions:
            color = COLORS['function']
            if func.line_count < 10:
                color = COLORS['small']
            items.append({
                'label': func.name,
                'size': max(func.line_count, 3),
                'color': color,
                'type': 'function',
                'children': []
            })

        # Classes (with methods as sub-items)
        for cls in analyzer.classes:
            children = []
            for method in cls.children:
                m_color = COLORS['method']
                if method.line_count > 50:
                    m_color = COLORS['method_interface']
                elif method.line_count < 10:
                    m_color = COLORS['small']
                children.append({
                    'label': method.name,
                    'size': max(method.line_count, 2),
                    'color': m_color,
                })
            items.append({
                'label': cls.name,
                'size': max(cls.line_count, 5),
                'color': COLORS['class'],
                'type': 'class',
                'children': children
            })

        if not items:
            draw.text((treemap_x + 20, treemap_y + 20), "No classes or functions found",
                      fill=SUBTEXT_COLOR, font=self.font)
            return img

        # Layout using squarified treemap
        rects = self._squarify(items, treemap_x, treemap_y, treemap_w, treemap_h)

        for item, rect in rects:
            x, y, w, h = rect
            if w < 2 or h < 2:
                continue

            # Draw filled rectangle
            color = item['color']
            draw.rectangle([x, y, x + w - 1, y + h - 1], fill=color, outline=BORDER_COLOR)

            # Draw label if enough space
            if w > 30 and h > 14:
                label = item['label']
                if len(label) > int(w / 7):
                    label = label[:int(w / 7)] + ".."
                draw.text((x + 3, y + 2), label, fill=TEXT_COLOR, font=self.font_small)

            # Draw children (methods) inside class rectangles
            if item.get('children') and w > 40 and h > 30:
                inner_y = y + 16
                inner_h = h - 18
                inner_x = x + 2
                inner_w = w - 4
                if inner_h > 5 and inner_w > 5:
                    child_rects = self._squarify(item['children'], inner_x, inner_y, inner_w, inner_h)
                    for child, crect in child_rects:
                        cx, cy, cw, ch = crect
                        if cw < 2 or ch < 2:
                            continue
                        draw.rectangle([cx, cy, cx + cw - 1, cy + ch - 1],
                                      fill=child['color'], outline=BORDER_COLOR)
                        if cw > 25 and ch > 12:
                            clabel = child['label']
                            if len(clabel) > int(cw / 7):
                                clabel = clabel[:int(cw / 7)] + ".."
                            draw.text((cx + 2, cy + 1), clabel,
                                     fill=TEXT_COLOR, font=self.font_small)

        return img

    def _squarify(self, items: List[Dict], x: float, y: float,
                  w: float, h: float) -> List[Tuple[Dict, Tuple]]:
        """Simple squarified treemap layout."""
        if not items or w <= 0 or h <= 0:
            return []

        total_size = sum(max(item.get('size', 1), 1) for item in items)
        if total_size == 0:
            return []

        result = []
        remaining = list(items)
        cx, cy, cw, ch = x, y, w, h

        while remaining:
            if cw <= 0 or ch <= 0:
                break

            # Lay out along shorter side
            if cw >= ch:
                # Vertical strip on left
                strip_items = []
                strip_size = 0
                remaining_size = sum(max(it.get('size', 1), 1) for it in remaining)

                if remaining_size == 0:
                    break

                for item in remaining:
                    item_size = max(item.get('size', 1), 1)
                    strip_items.append(item)
                    strip_size += item_size
                    if strip_size / remaining_size >= 0.4 or len(strip_items) >= len(remaining):
                        break

                strip_width = (strip_size / remaining_size) * cw if remaining_size > 0 else cw
                strip_width = max(strip_width, 1)

                # Layout items vertically in strip
                sy = cy
                for item in strip_items:
                    item_size = max(item.get('size', 1), 1)
                    item_h = (item_size / strip_size) * ch if strip_size > 0 else ch / len(strip_items)
                    item_h = max(item_h, 1)
                    result.append((item, (cx, sy, strip_width, item_h)))
                    sy += item_h

                remaining = remaining[len(strip_items):]
                cx += strip_width
                cw -= strip_width
            else:
                # Horizontal strip on top
                strip_items = []
                strip_size = 0
                remaining_size = sum(max(it.get('size', 1), 1) for it in remaining)

                if remaining_size == 0:
                    break

                for item in remaining:
                    item_size = max(item.get('size', 1), 1)
                    strip_items.append(item)
                    strip_size += item_size
                    if strip_size / remaining_size >= 0.4 or len(strip_items) >= len(remaining):
                        break

                strip_height = (strip_size / remaining_size) * ch if remaining_size > 0 else ch
                strip_height = max(strip_height, 1)

                sx = cx
                for item in strip_items:
                    item_size = max(item.get('size', 1), 1)
                    item_w = (item_size / strip_size) * cw if strip_size > 0 else cw / len(strip_items)
                    item_w = max(item_w, 1)
                    result.append((item, (sx, cy, item_w, strip_height)))
                    sx += item_w

                remaining = remaining[len(strip_items):]
                cy += strip_height
                ch -= strip_height

        return result


#//===========================================================================
def discover_tool_files(tools_dir: str) -> List[str]:
    """Find all .py tool files."""
    tool_files = []
    for root, dirs, files in os.walk(tools_dir):
        dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRECTORIES]
        for f in files:
            if f.endswith('.py') and not f.startswith('__'):
                tool_files.append(os.path.join(root, f))
    return sorted(tool_files)


def extract_metadata(file_path: str) -> Dict[str, str]:
    """Extract KEY::VALUE metadata from a tool's docstring."""
    import re
    meta = {}
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            source = f.read()
        tree = ast.parse(source, filename=file_path)
        docstring = ast.get_docstring(tree)
        if docstring:
            for match in re.finditer(r'^(\w+)\s*::\s*(.+)$', docstring, re.MULTILINE):
                meta[match.group(1).strip().lower()] = match.group(2).strip()
    except Exception:
        pass
    return meta


def generate_treemap(file_path: str, output_dir: str) -> Optional[str]:
    """Generate a treemap image for a single tool."""
    file_name = os.path.basename(file_path)
    print(f"  Generating treemap for: {file_name}")

    analyzer = CodeStructureAnalyzer()
    analyzer.analyze(file_path)

    metadata = extract_metadata(file_path)

    renderer = TreemapRenderer()
    img = renderer.render(analyzer, file_name, metadata)

    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, file_name.replace('.py', '_treemap.png'))
    img.save(output_path, 'PNG')
    print(f"    Saved: {output_path}")
    return output_path


def generate_all_treemaps(tools_dir: str = None, output_dir: str = None) -> List[str]:
    """Generate treemaps for all tools."""
    tools_dir = tools_dir or TOOLS_DIR
    output_dir = output_dir or OUTPUT_DIR
    tool_files = discover_tool_files(tools_dir)

    print(f"Generating treemaps for {len(tool_files)} tools...")
    outputs = []
    for fp in tool_files:
        result = generate_treemap(fp, output_dir)
        if result:
            outputs.append(result)

    print(f"\nGenerated {len(outputs)} treemap images in: {output_dir}")
    return outputs


#//===========================================================================
def main():
    import argparse

    parser = argparse.ArgumentParser(description="Generate treemap visualizations of SD Project Tools")
    parser.add_argument('--tools-dir', default=TOOLS_DIR, help="Path to tools directory")
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help="Output directory for images")
    parser.add_argument('--tool', default=None, help="Generate for a specific tool file")
    args = parser.parse_args()

    if args.tool:
        tool_path = os.path.join(args.tools_dir, args.tool)
        if not os.path.exists(tool_path):
            tool_path = args.tool
        if not os.path.exists(tool_path):
            print(f"Tool file not found: {args.tool}")
            sys.exit(1)
        generate_treemap(tool_path, args.output_dir)
    else:
        generate_all_treemaps(args.tools_dir, args.output_dir)


if __name__ == "__main__":
    main()
