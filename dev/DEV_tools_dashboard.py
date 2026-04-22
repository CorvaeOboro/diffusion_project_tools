"""
DEV Tools Dashboard
-----------------------------
Visual tkinter dashboard for reviewing the project's tool metadata during development.

Features:
- View all tools in sortable/filterable table with metadata columns
- Color-coded validation status (errors, warnings, clean)
- Filter by status, validation state, missing fields
- Detail panel showing full docstring, imports, issues
- Summary statistics bar (total tools, lines, classes, functions)
- Launch validation, linters, testers from the dashboard

VERSION::20250320
"""

import os
import sys
import subprocess
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
from typing import Dict, List, Any, Optional
from datetime import datetime

# Import the validator
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from DEV_tools_metadata_validator import ToolMetadataValidator, ToolMetadata

#//===========================================================================
TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
DEV_DIR = os.path.dirname(os.path.abspath(__file__))

# Dark mode color scheme
COLORS = {
    'bg_dark': '#1a1a1a',
    'bg_medium': '#2d2d2d',
    'bg_light': '#3a3a3a',
    'bg_black': '#000000',
    'fg_text': '#ffffff',
    'fg_dim': '#b0b0b0',
    'accent_blue': '#4a7ba7',
    'accent_green': '#5a8a5a',
    'accent_red': '#a75a5a',
    'accent_yellow': '#a79a5a',
    'accent_purple': '#8a5a8a',
    'border': '#404040',
    'status_clean': '#3a6a3a',
    'status_warn': '#6a6a3a',
    'status_error': '#6a3a3a',
}

#//===========================================================================
class ToolsDashboard:
    """Main dashboard application for SD Project Tools development."""

    def __init__(self, root):
        self.root = root
        self.validator = ToolMetadataValidator(TOOLS_DIR)
        self.tools: List[ToolMetadata] = []
        self.filtered_tools: List[ToolMetadata] = []
        self.selected_tool: Optional[ToolMetadata] = None
        self.sort_column = 'file_name'
        self.sort_reverse = False

        self.apply_dark_theme()
        self.setup_ui()
        self.load_tools()

    def apply_dark_theme(self):
        """Apply dark mode theme to the application."""
        self.root.configure(bg=COLORS['bg_dark'])
        style = ttk.Style()
        style.theme_use('clam')

        style.configure('.', background=COLORS['bg_medium'], foreground=COLORS['fg_text'],
                        fieldbackground=COLORS['bg_light'], bordercolor=COLORS['border'],
                        darkcolor=COLORS['bg_dark'], lightcolor=COLORS['bg_light'])

        style.configure('Treeview', background=COLORS['bg_medium'], foreground=COLORS['fg_text'],
                        fieldbackground=COLORS['bg_medium'], borderwidth=0, rowheight=24)
        style.configure('Treeview.Heading', background=COLORS['bg_dark'],
                        foreground=COLORS['fg_text'], relief='flat')
        style.map('Treeview.Heading', background=[('active', COLORS['bg_light'])])
        style.map('Treeview', background=[('selected', COLORS['accent_blue'])])

        style.configure('TButton', background=COLORS['accent_blue'], foreground=COLORS['fg_text'],
                        borderwidth=1, relief='flat', padding=6)
        style.map('TButton', background=[('active', COLORS['bg_light'])])

        style.configure('Green.TButton', background=COLORS['accent_green'], foreground=COLORS['fg_text'])
        style.map('Green.TButton', background=[('active', '#6a9a6a')])

        style.configure('Red.TButton', background=COLORS['accent_red'], foreground=COLORS['fg_text'])
        style.map('Red.TButton', background=[('active', '#b76a6a')])

        style.configure('Purple.TButton', background=COLORS['accent_purple'], foreground=COLORS['fg_text'])
        style.map('Purple.TButton', background=[('active', '#9a6a9a')])

        style.configure('TCombobox', fieldbackground=COLORS['bg_black'],
                        background=COLORS['bg_black'], foreground=COLORS['fg_text'],
                        arrowcolor=COLORS['fg_text'], borderwidth=1, relief='flat')
        style.map('TCombobox', fieldbackground=[('readonly', COLORS['bg_black'])],
                  selectbackground=[('readonly', COLORS['bg_black'])],
                  selectforeground=[('readonly', COLORS['fg_text'])])

        style.configure('TLabel', background=COLORS['bg_medium'], foreground=COLORS['fg_text'])
        style.configure('TFrame', background=COLORS['bg_medium'])
        style.configure('Dark.TFrame', background=COLORS['bg_dark'])
        style.configure('TNotebook', background=COLORS['bg_medium'], borderwidth=0)
        style.configure('TNotebook.Tab', background=COLORS['bg_dark'],
                        foreground=COLORS['fg_text'], padding=[10, 5])
        style.map('TNotebook.Tab', background=[('selected', COLORS['bg_medium'])],
                  foreground=[('selected', COLORS['fg_text'])])

        style.configure('Vertical.TScrollbar', background=COLORS['accent_blue'],
                        troughcolor=COLORS['bg_black'], borderwidth=0)
        style.configure('Horizontal.TScrollbar', background=COLORS['accent_blue'],
                        troughcolor=COLORS['bg_black'], borderwidth=0)

    def setup_ui(self):
        """Setup the user interface."""
        self.root.title("SD Project Tools - DEV Dashboard")
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        win_w = int(screen_w * 0.9)
        win_h = int(screen_h * 0.85)
        x = (screen_w - win_w) // 2
        y = (screen_h - win_h) // 2
        self.root.geometry(f"{win_w}x{win_h}+{x}+{y}")

        # Main container
        main_frame = ttk.Frame(self.root, style='Dark.TFrame')
        main_frame.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # Top bar: summary + filters + actions
        self._build_top_bar(main_frame)

        # Paned window: left = table, right = detail
        paned = ttk.PanedWindow(main_frame, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, pady=(4, 0))

        # Left: Treeview table
        left_frame = ttk.Frame(paned)
        paned.add(left_frame, weight=3)
        self._build_treeview(left_frame)

        # Right: Detail panel
        right_frame = ttk.Frame(paned)
        paned.add(right_frame, weight=2)
        self._build_detail_panel(right_frame)

        # Bottom: status bar
        self._build_status_bar(main_frame)

    def _build_top_bar(self, parent):
        """Build the top bar with summary stats, filters, and action buttons."""
        top = ttk.Frame(parent, style='Dark.TFrame')
        top.pack(fill=tk.X, padx=4, pady=4)

        # Summary labels
        summary_frame = ttk.Frame(top, style='Dark.TFrame')
        summary_frame.pack(side=tk.LEFT, padx=(0, 20))

        self.lbl_total = tk.Label(summary_frame, text="Tools: 0", bg=COLORS['bg_dark'],
                                   fg=COLORS['fg_text'], font=("Segoe UI", 11, "bold"))
        self.lbl_total.pack(side=tk.LEFT, padx=6)

        self.lbl_lines = tk.Label(summary_frame, text="Lines: 0", bg=COLORS['bg_dark'],
                                   fg=COLORS['fg_dim'], font=("Segoe UI", 10))
        self.lbl_lines.pack(side=tk.LEFT, padx=6)

        self.lbl_classes = tk.Label(summary_frame, text="Classes: 0", bg=COLORS['bg_dark'],
                                     fg=COLORS['fg_dim'], font=("Segoe UI", 10))
        self.lbl_classes.pack(side=tk.LEFT, padx=6)

        self.lbl_functions = tk.Label(summary_frame, text="Functions: 0", bg=COLORS['bg_dark'],
                                       fg=COLORS['fg_dim'], font=("Segoe UI", 10))
        self.lbl_functions.pack(side=tk.LEFT, padx=6)

        self.lbl_errors = tk.Label(summary_frame, text="Errors: 0", bg=COLORS['bg_dark'],
                                    fg=COLORS['accent_red'], font=("Segoe UI", 10, "bold"))
        self.lbl_errors.pack(side=tk.LEFT, padx=6)

        self.lbl_warnings = tk.Label(summary_frame, text="Warnings: 0", bg=COLORS['bg_dark'],
                                      fg=COLORS['accent_yellow'], font=("Segoe UI", 10))
        self.lbl_warnings.pack(side=tk.LEFT, padx=6)

        # Filters
        filter_frame = ttk.Frame(top, style='Dark.TFrame')
        filter_frame.pack(side=tk.LEFT, padx=10)

        tk.Label(filter_frame, text="Filter:", bg=COLORS['bg_dark'],
                 fg=COLORS['fg_dim'], font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(0, 4))

        self.filter_var = tk.StringVar(value="All")
        filter_combo = ttk.Combobox(filter_frame, textvariable=self.filter_var, width=16,
                                     state='readonly', values=["All", "Has Errors", "Has Warnings",
                                                                "Clean", "Missing VERSION", "Missing STATUS",
                                                                "Has TODO", "WIP", "Working", "Stable"])
        filter_combo.pack(side=tk.LEFT, padx=2)
        filter_combo.bind('<<ComboboxSelected>>', lambda e: self.apply_filter())

        # Search
        tk.Label(filter_frame, text="Search:", bg=COLORS['bg_dark'],
                 fg=COLORS['fg_dim'], font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(10, 4))
        self.search_var = tk.StringVar()
        search_entry = tk.Entry(filter_frame, textvariable=self.search_var, width=20,
                                bg=COLORS['bg_black'], fg=COLORS['fg_text'],
                                insertbackground=COLORS['fg_text'], relief='flat', bd=2)
        search_entry.pack(side=tk.LEFT, padx=2)
        self.search_var.trace_add('write', lambda *a: self.apply_filter())

        # Action buttons
        btn_frame = ttk.Frame(top, style='Dark.TFrame')
        btn_frame.pack(side=tk.RIGHT, padx=4)

        ttk.Button(btn_frame, text="Refresh", style='Green.TButton',
                   command=self.load_tools).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="Run Validator", style='TButton',
                   command=self.run_validator_report).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="Run Linters", style='Purple.TButton',
                   command=self.run_linters).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="Run Tests", style='Purple.TButton',
                   command=self.run_tests).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="Open in Editor", style='TButton',
                   command=self.open_selected_in_editor).pack(side=tk.LEFT, padx=2)

    def _build_treeview(self, parent):
        """Build the sortable treeview table."""
        columns = ('status_icon', 'file_name', 'title', 'version', 'status', 'lines', 'classes', 'functions', 'errors', 'warnings')
        col_config = {
            'status_icon': ('', 40),
            'file_name': ('File Name', 240),
            'title': ('Title', 260),
            'version': ('Version', 90),
            'status': ('Status', 80),
            'lines': ('Lines', 70),
            'classes': ('Classes', 70),
            'functions': ('Funcs', 70),
            'errors': ('Err', 50),
            'warnings': ('Warn', 50),
        }

        tree_frame = ttk.Frame(parent)
        tree_frame.pack(fill=tk.BOTH, expand=True)

        self.tree = ttk.Treeview(tree_frame, columns=columns, show='headings', selectmode='browse')

        for col_id, (heading, width) in col_config.items():
            self.tree.heading(col_id, text=heading, command=lambda c=col_id: self.sort_by_column(c))
            anchor = tk.CENTER if col_id in ('status_icon', 'lines', 'classes', 'functions', 'errors', 'warnings', 'version') else tk.W
            self.tree.column(col_id, width=width, minwidth=40, anchor=anchor)

        # Scrollbars
        vsb = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        self.tree.grid(row=0, column=0, sticky='nsew')
        vsb.grid(row=0, column=1, sticky='ns')
        hsb.grid(row=1, column=0, sticky='ew')
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)

        self.tree.bind('<<TreeviewSelect>>', self.on_tree_select)

        # Tag colors for rows
        self.tree.tag_configure('error', background=COLORS['status_error'])
        self.tree.tag_configure('warning', background=COLORS['status_warn'])
        self.tree.tag_configure('clean', background=COLORS['status_clean'])

    def _build_detail_panel(self, parent):
        """Build the right-side detail panel with tabs."""
        notebook = ttk.Notebook(parent)
        notebook.pack(fill=tk.BOTH, expand=True)

        # Tab 1: Overview
        overview_frame = ttk.Frame(notebook)
        notebook.add(overview_frame, text="Overview")

        self.detail_text = scrolledtext.ScrolledText(
            overview_frame, wrap=tk.WORD, font=("Consolas", 10),
            bg=COLORS['bg_black'], fg=COLORS['fg_text'],
            insertbackground=COLORS['fg_text'], relief='flat', bd=2
        )
        self.detail_text.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # Tab 2: Docstring
        docstring_frame = ttk.Frame(notebook)
        notebook.add(docstring_frame, text="Docstring")

        self.docstring_text = scrolledtext.ScrolledText(
            docstring_frame, wrap=tk.WORD, font=("Consolas", 10),
            bg=COLORS['bg_black'], fg=COLORS['fg_text'],
            insertbackground=COLORS['fg_text'], relief='flat', bd=2
        )
        self.docstring_text.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # Tab 3: Issues
        issues_frame = ttk.Frame(notebook)
        notebook.add(issues_frame, text="Issues")

        self.issues_text = scrolledtext.ScrolledText(
            issues_frame, wrap=tk.WORD, font=("Consolas", 10),
            bg=COLORS['bg_black'], fg=COLORS['fg_text'],
            insertbackground=COLORS['fg_text'], relief='flat', bd=2
        )
        self.issues_text.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # Tab 4: Imports
        imports_frame = ttk.Frame(notebook)
        notebook.add(imports_frame, text="Imports")

        self.imports_text = scrolledtext.ScrolledText(
            imports_frame, wrap=tk.WORD, font=("Consolas", 10),
            bg=COLORS['bg_black'], fg=COLORS['fg_text'],
            insertbackground=COLORS['fg_text'], relief='flat', bd=2
        )
        self.imports_text.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

    def _build_status_bar(self, parent):
        """Build the bottom status bar."""
        bar = tk.Frame(parent, bg=COLORS['bg_dark'], height=24)
        bar.pack(fill=tk.X, side=tk.BOTTOM, padx=4, pady=2)
        self.status_label = tk.Label(bar, text="Ready", bg=COLORS['bg_dark'],
                                      fg=COLORS['fg_dim'], font=("Segoe UI", 9), anchor=tk.W)
        self.status_label.pack(side=tk.LEFT, fill=tk.X)

    #//===========================================================================
    # Data loading
    def load_tools(self):
        """Load and validate all tools."""
        self.status_label.config(text="Scanning tools...")
        self.root.update_idletasks()

        self.tools = self.validator.scan_directory()
        self.apply_filter()
        self.update_summary()

        self.status_label.config(text=f"Loaded {len(self.tools)} tools from {TOOLS_DIR}")

    def update_summary(self):
        """Update summary labels."""
        summary = self.validator.get_summary()
        self.lbl_total.config(text=f"Tools: {summary['total_tools']}")
        self.lbl_lines.config(text=f"Lines: {summary['total_lines']:,}")
        self.lbl_classes.config(text=f"Classes: {summary['total_classes']}")
        self.lbl_functions.config(text=f"Functions: {summary['total_functions']}")
        err_count = summary['tools_with_errors']
        warn_count = summary['tools_with_warnings']
        self.lbl_errors.config(text=f"Errors: {err_count}")
        self.lbl_warnings.config(text=f"Warnings: {warn_count}")

    #//===========================================================================
    # Filtering and sorting
    def apply_filter(self):
        """Apply current filter and search to tool list."""
        filt = self.filter_var.get()
        search = self.search_var.get().lower().strip()

        filtered = list(self.tools)

        # Apply filter
        if filt == "Has Errors":
            filtered = [t for t in filtered if t.has_errors]
        elif filt == "Has Warnings":
            filtered = [t for t in filtered if t.has_warnings]
        elif filt == "Clean":
            filtered = [t for t in filtered if not t.has_errors and not t.has_warnings]
        elif filt == "Missing VERSION":
            filtered = [t for t in filtered if not t.version]
        elif filt == "Missing STATUS":
            filtered = [t for t in filtered if not t.status]
        elif filt == "Has TODO":
            filtered = [t for t in filtered if t.has_todo]
        elif filt == "WIP":
            filtered = [t for t in filtered if t.status == "wip"]
        elif filt == "Working":
            filtered = [t for t in filtered if t.status == "working"]
        elif filt == "Stable":
            filtered = [t for t in filtered if t.status == "stable"]

        # Apply search
        if search:
            filtered = [t for t in filtered if search in t.file_name.lower()
                        or search in t.title.lower()
                        or search in t.description.lower()]

        self.filtered_tools = filtered
        self.populate_treeview()

    def sort_by_column(self, col):
        """Sort treeview by a given column."""
        if self.sort_column == col:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_column = col
            self.sort_reverse = False

        numeric_cols = {'lines', 'classes', 'functions', 'errors', 'warnings'}

        def sort_key(tool):
            if col == 'file_name':
                return tool.file_name.lower()
            elif col == 'title':
                return tool.title.lower()
            elif col == 'version':
                return tool.version or ''
            elif col == 'status':
                return tool.status or ''
            elif col == 'lines':
                return tool.line_count
            elif col == 'classes':
                return tool.class_count
            elif col == 'functions':
                return tool.function_count
            elif col == 'errors':
                return tool.error_count
            elif col == 'warnings':
                return tool.warning_count
            return ''

        self.filtered_tools.sort(key=sort_key, reverse=self.sort_reverse)
        self.populate_treeview()

    def populate_treeview(self):
        """Populate the treeview with filtered tools."""
        self.tree.delete(*self.tree.get_children())

        for tool in self.filtered_tools:
            if tool.has_errors:
                icon = "!!"
                tag = 'error'
            elif tool.has_warnings:
                icon = "??"
                tag = 'warning'
            else:
                icon = "OK"
                tag = 'clean'

            values = (
                icon,
                tool.file_name,
                tool.title[:50] if tool.title else '(none)',
                tool.version or '-',
                tool.status or '-',
                tool.line_count,
                tool.class_count,
                tool.function_count,
                tool.error_count,
                tool.warning_count,
            )
            self.tree.insert('', tk.END, iid=tool.file_name, values=values, tags=(tag,))

    #//===========================================================================
    # Selection and detail display
    def on_tree_select(self, event):
        """Handle treeview selection."""
        selection = self.tree.selection()
        if not selection:
            return

        file_name = selection[0]
        tool = next((t for t in self.tools if t.file_name == file_name), None)
        if not tool:
            return

        self.selected_tool = tool
        self.show_detail(tool)

    def show_detail(self, tool: ToolMetadata):
        """Show tool details in the detail panel."""
        # Overview tab
        self.detail_text.config(state=tk.NORMAL)
        self.detail_text.delete('1.0', tk.END)

        info = []
        info.append(f"FILE: {tool.file_name}")
        info.append(f"PATH: {tool.file_path}")
        info.append(f"TITLE: {tool.title or '(none)'}")
        info.append(f"VERSION: {tool.version or '(none)'}")
        info.append(f"STATUS: {tool.status or '(none)'}")
        info.append(f"CATEGORY: {tool.folder_category}")
        info.append("")
        info.append(f"LINES: {tool.line_count}")
        info.append(f"CLASSES: {tool.class_count}")
        info.append(f"FUNCTIONS: {tool.function_count}")
        info.append(f"IMPORTS: {tool.import_count}")
        info.append("")
        info.append(f"ERRORS: {tool.error_count}")
        info.append(f"WARNINGS: {tool.warning_count}")
        info.append(f"INFO: {tool.info_count}")
        info.append("")

        if tool.has_todo:
            info.append("--- TODO ---")
            info.append(tool.todo_text)
            info.append("")

        if tool.has_features:
            info.append("--- FEATURES ---")
            info.append(tool.features_text)
            info.append("")

        info.append("--- META FIELDS ---")
        for k, v in tool.meta_fields.items():
            info.append(f"  {k}:: {v}")

        self.detail_text.insert('1.0', '\n'.join(info))
        self.detail_text.config(state=tk.DISABLED)

        # Docstring tab
        self.docstring_text.config(state=tk.NORMAL)
        self.docstring_text.delete('1.0', tk.END)
        self.docstring_text.insert('1.0', tool.docstring_raw or "(no docstring)")
        self.docstring_text.config(state=tk.DISABLED)

        # Issues tab
        self.issues_text.config(state=tk.NORMAL)
        self.issues_text.delete('1.0', tk.END)
        if tool.issues:
            for issue in tool.issues:
                prefix = {"error": "ERROR", "warning": "WARN", "info": "INFO"}[issue.severity]
                line_info = f" (line {issue.line_number})" if issue.line_number else ""
                self.issues_text.insert(tk.END, f"[{prefix}] {issue.field}: {issue.message}{line_info}\n\n")
        else:
            self.issues_text.insert('1.0', "No issues found.")
        self.issues_text.config(state=tk.DISABLED)

        # Imports tab
        self.imports_text.config(state=tk.NORMAL)
        self.imports_text.delete('1.0', tk.END)
        if tool.imports:
            unique = sorted(set(tool.imports))
            self.imports_text.insert('1.0', f"Unique imports ({len(unique)}):\n\n")
            for imp in unique:
                count = tool.imports.count(imp)
                dupe_marker = "  [DUPLICATE]" if count > 1 else ""
                self.imports_text.insert(tk.END, f"  {imp}{dupe_marker}\n")
        else:
            self.imports_text.insert('1.0', "No imports found.")
        self.imports_text.config(state=tk.DISABLED)

    #//===========================================================================
    # Actions
    def run_validator_report(self):
        """Run the validator and show/save the report."""
        report = self.validator.generate_report()
        output_path = os.path.join(DEV_DIR, 'dev_output', 'validation_report.txt')
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(report)
        self.status_label.config(text=f"Validation report saved to {output_path}")
        messagebox.showinfo("Validator", f"Report saved to:\n{output_path}")

    def run_linters(self):
        """Launch the linter runner script."""
        linter_script = os.path.join(DEV_DIR, 'DEV_run_linters.py')
        if os.path.exists(linter_script):
            subprocess.Popen([sys.executable, linter_script], cwd=DEV_DIR)
            self.status_label.config(text="Linter runner launched...")
        else:
            messagebox.showwarning("Linters", "DEV_run_linters.py not found in dev/ folder.")

    def run_tests(self):
        """Launch the tester script."""
        test_script = os.path.join(DEV_DIR, 'DEV_tools_tester.py')
        if os.path.exists(test_script):
            subprocess.Popen([sys.executable, test_script], cwd=DEV_DIR)
            self.status_label.config(text="Tester launched...")
        else:
            messagebox.showwarning("Tests", "DEV_tools_tester.py not found in dev/ folder.")

    def open_selected_in_editor(self):
        """Open the selected tool file in the default editor or VS Code."""
        if not self.selected_tool:
            return
        path = self.selected_tool.file_path
        try:
            # Try VS Code first
            subprocess.Popen(['code', path], shell=True)
        except Exception:
            try:
                os.startfile(path)
            except Exception:
                messagebox.showerror("Error", f"Could not open:\n{path}")


#//===========================================================================
def main():
    root = tk.Tk()
    app = ToolsDashboard(root)
    root.mainloop()

if __name__ == "__main__":
    main()
