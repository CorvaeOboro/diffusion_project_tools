"""
Project Status Dashboard Tool

A GUI tool for managing project items and their property stored in .md files.
Each project item is represented by a .md file with front matter using double colon syntax.

VERSION::20260623
STATUS::active

Features:
    - Spreadsheet-like dashboard for viewing and editing project items
    - Mass editing of property with multi-select support
    - Variables stored in .md front matter matching dataview syntax (e.g., DATEMODIFIED::20250718050312)
    - Full .md file editing in side panel

Usage:
    1. Launch the tool and select a project folder
    2. The tool will scan for .md files in item subfolders
    3. Use the spreadsheet interface to edit property
    4. Select multiple items for batch editing
    5. Click item names to edit full .md content

Project Structure:
    project_folder/
    |-- item_example/                        # Item folder
    |   \-- item_example.md                  # Item property file
    |-- item_example2/                       # Another item folder
    |   \-- item_example2.md                 # Item property file
    \-- ...

property Format in .md files:
    DATEMODIFIED::20250718050312
    STATUS::working
    PRIORITY::1
    DESCRIPTION::Project description here
    
    # Item Content
    Main content of the item goes here...
    
VERSION:: 20261219
STATUS:: working
DESCRIPTIONSHORT:: Project item status dashboard and markdown property editor.
DESCRIPTIONLONG:: Tkinter dashboard for scanning project item folders, editing dataview-style markdown properties in a spreadsheet interface, batch updating selected items, and managing full markdown item content.
NAMESHORT:: Status Dashboard
NAMELONG:: Project Status Dashboard
"""

#region DOCS
# Workflow: launch the dashboard, select a project folder, scan item subfolders for
# matching markdown files, edit properties in the spreadsheet table, select multiple
# rows for batch editing, and open item names in the side panel for full content edits.
# Project layout: each item subfolder contains a markdown file with the same name as
# the folder. Properties use dataview-style KEY::VALUE lines and may appear anywhere
# in the markdown file.
#endregion

#region IMPORT
import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from datetime import datetime
#endregion

#region CONST
PROJECT_STATUS_DASHBOARD_PROPERTY_FIELDS = [
    "STATUS", "PRIORITY", "DATEMODIFIED", "DESCRIPTION",
    "ASSIGNEE", "TAGS", "CATEGORY", "PROGRESS"
]

PROJECT_STATUS_DASHBOARD_EXCLUSION_PATTERNS = [
    "00_ref", "00_backup", "00_archive", "00_temp", "00_old",
    ".git", ".vscode", "__pycache__", "node_modules", "venv",
    "backup", "temp", "tmp", "logs", "cache"
]
#endregion

#region DASH
class ProjectStatusDashboard(tk.Tk):
    #region CONFIG
    def __init__(self):
        super().__init__()
        self.title("Project Status Dashboard")
        self.geometry("1800x900")
        
        # Dark theme styling
        self.configure(bg="black")
        self.dashboard_ttk_style = ttk.Style(self)
        self.dashboard_ttk_style.theme_use("clam")
        
        # Configure dark theme
        self.dashboard_ttk_style.configure("TLabel", background="black", foreground="white")
        self.dashboard_ttk_style.configure("TButton", background="#3c3c3c", foreground="white")
        self.dashboard_ttk_style.configure("TEntry", background="#404040", foreground="white", insertcolor="white", selectbackground="#606060")
        self.dashboard_ttk_style.configure("TFrame", background="black")
        self.dashboard_ttk_style.configure("TCheckbutton", background="black", foreground="white")
        self.dashboard_ttk_style.configure("Treeview", background="#2c2c2c", foreground="white", fieldbackground="#2c2c2c")
        self.dashboard_ttk_style.configure("Treeview.Heading", background="#3c3c3c", foreground="white")
        
        # Color-coded button styles with muted colors
        # Muted Green for primary actions (Browse, Load, Refresh)
        self.dashboard_ttk_style.configure("Green.TButton", background="#4a6741", foreground="white", focuscolor="none")
        self.dashboard_ttk_style.map("Green.TButton", background=[('active', '#5a7751'), ('pressed', '#3a5731')])
        
        # Muted Blue for secondary actions (Populate MD, Update Selected)
        self.dashboard_ttk_style.configure("Blue.TButton", background="#3d5a7a", foreground="white", focuscolor="none")
        self.dashboard_ttk_style.map("Blue.TButton", background=[('active', '#4d6a8a'), ('pressed', '#2d4a6a')])
        
        # Muted Purple for selection actions (Select All, Clear Selection)
        self.dashboard_ttk_style.configure("Purple.TButton", background="#5a4a7a", foreground="white", focuscolor="none")
        self.dashboard_ttk_style.map("Purple.TButton", background=[('active', '#6a5a8a'), ('pressed', '#4a3a6a')])
        
        # Red for destructive actions (Remove Item)
        self.dashboard_ttk_style.configure("Red.TButton", background="#8b4444", foreground="white", focuscolor="none")
        self.dashboard_ttk_style.map("Red.TButton", background=[('active', '#9b5454'), ('pressed', '#7b3434')])
        
        # Data storage
        self.dashboard_project_folder_path = ""
        self.dashboard_items_data = []
        self.selected_dashboard_item_ids = set()
        
        # Property fields to display in the dashboard
        self.dashboard_property_fields = list(PROJECT_STATUS_DASHBOARD_PROPERTY_FIELDS)
        
        # Exclusion patterns for folders to skip when populating .md files
        self.dashboard_exclusion_patterns = list(PROJECT_STATUS_DASHBOARD_EXCLUSION_PATTERNS)
        
        self.create_widgets()
        
    #endregion

    #region UI
    def create_widgets(self):
        """Create the main UI components"""
        # Top toolbar
        dashboard_toolbar_frame = ttk.Frame(self)
        dashboard_toolbar_frame.pack(fill=tk.X, padx=5, pady=5)
        
        # Project folder selection
        ttk.Label(dashboard_toolbar_frame, text="Project Folder:").pack(side=tk.LEFT, padx=(0, 5))
        
        self.project_folder_text_var = tk.StringVar()
        project_folder_entry_widget = tk.Entry(dashboard_toolbar_frame, textvariable=self.project_folder_text_var, width=60, 
                               bg="#404040", fg="white", insertbackground="white", selectbackground="#606060")
        project_folder_entry_widget.pack(side=tk.LEFT, padx=(0, 5))
        
        # Primary actions - Muted Green
        ttk.Button(dashboard_toolbar_frame, text="Browse", command=self.browse_folder, style="Green.TButton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(dashboard_toolbar_frame, text="Load", command=self.load_project, style="Green.TButton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(dashboard_toolbar_frame, text="Refresh", command=self.refresh_data, style="Green.TButton").pack(side=tk.LEFT, padx=(0, 10))
        
        # Secondary actions - Muted Blue
        ttk.Button(dashboard_toolbar_frame, text="Populate MD", command=self.populate_md_files, style="Blue.TButton").pack(side=tk.LEFT, padx=(0, 5))
        
        # Destructive action - Red
        ttk.Button(dashboard_toolbar_frame, text="Remove Item", command=self.remove_selected_item, style="Red.TButton").pack(side=tk.LEFT, padx=(0, 5))
        
        # Batch operations
        ttk.Label(dashboard_toolbar_frame, text="Batch:").pack(side=tk.LEFT, padx=(10, 5))
        ttk.Button(dashboard_toolbar_frame, text="Update Selected", command=self.batch_update_dialog, style="Blue.TButton").pack(side=tk.LEFT, padx=(0, 5))
        
        # Selection actions - Muted Purple
        ttk.Button(dashboard_toolbar_frame, text="Select All", command=self.select_all, style="Purple.TButton").pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(dashboard_toolbar_frame, text="Clear Selection", command=self.clear_selection, style="Purple.TButton").pack(side=tk.LEFT)
        
        # Main content area
        dashboard_main_content_frame = ttk.Frame(self)
        dashboard_main_content_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Left panel - Dashboard table
        dashboard_table_panel = ttk.Frame(dashboard_main_content_frame)
        dashboard_table_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))
        
        # Create treeview for spreadsheet-like interface
        self.create_treeview(dashboard_table_panel)
        
        # Right panel - Item editor
        item_editor_side_panel = ttk.Frame(dashboard_main_content_frame, width=400)
        item_editor_side_panel.pack(side=tk.RIGHT, fill=tk.Y)
        item_editor_side_panel.pack_propagate(False)
        
        self.create_editor_panel(item_editor_side_panel)
        
        # Status bar
        self.dashboard_status_message_var = tk.StringVar(value="Ready")
        dashboard_status_bar_label = ttk.Label(self, textvariable=self.dashboard_status_message_var, relief=tk.SUNKEN)
        dashboard_status_bar_label.pack(side=tk.BOTTOM, fill=tk.X)
        
    def create_treeview(self, parent_widget):
        """Create the main treeview widget for the dashboard"""
        dashboard_treeview_frame = ttk.Frame(parent_widget)
        dashboard_treeview_frame.pack(fill=tk.BOTH, expand=True)
        
        # Columns: checkbox, item name, and property fields
        dashboard_treeview_column_names = ["Select", "Item Name"] + self.dashboard_property_fields
        
        self.dashboard_treeview = ttk.Treeview(dashboard_treeview_frame, columns=dashboard_treeview_column_names, show="headings", height=20, selectmode="extended")
        
        # Configure columns
        self.dashboard_treeview.heading("Select", text="[ ]")
        self.dashboard_treeview.column("Select", width=50, minwidth=50)
        
        self.dashboard_treeview.heading("Item Name", text="Item Name", command=lambda: self.sort_by_column("Item Name"))
        self.dashboard_treeview.column("Item Name", width=200, minwidth=150)
        
        for property_field_key in self.dashboard_property_fields:
            self.dashboard_treeview.heading(property_field_key, text=property_field_key, command=lambda sorted_property_field_key=property_field_key: self.sort_by_column(sorted_property_field_key))
            self.dashboard_treeview.column(property_field_key, width=120, minwidth=80)
        
        # Scrollbars
        treeview_vertical_scrollbar = ttk.Scrollbar(dashboard_treeview_frame, orient=tk.VERTICAL, command=self.dashboard_treeview.yview)
        treeview_horizontal_scrollbar = ttk.Scrollbar(dashboard_treeview_frame, orient=tk.HORIZONTAL, command=self.dashboard_treeview.xview)
        self.dashboard_treeview.configure(yscrollcommand=treeview_vertical_scrollbar.set, xscrollcommand=treeview_horizontal_scrollbar.set)
        
        # Pack scrollbars and tree
        self.dashboard_treeview.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        treeview_vertical_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        treeview_horizontal_scrollbar.pack(side=tk.BOTTOM, fill=tk.X)
        
        # Bind events
        self.dashboard_treeview.bind("<Button-1>", self.on_tree_click)
        self.dashboard_treeview.bind("<Double-1>", self.on_tree_double_click)
        self.dashboard_treeview.bind("<KeyPress>", self.on_tree_keypress)
        self.dashboard_treeview.bind("<Button-3>", self.on_tree_right_click)  # Right-click context menu
        self.dashboard_treeview.bind("<Return>", self.on_tree_enter)
        self.dashboard_treeview.bind("<F2>", self.start_edit_cell)
        
    def create_editor_panel(self, parent_widget):
        """Create the right panel for editing item details"""
        ttk.Label(parent_widget, text="Item Editor", font=("Arial", 12, "bold")).pack(pady=(0, 10))
        
        # Current item info
        self.current_item_label_var = tk.StringVar(value="No item selected")
        ttk.Label(parent_widget, textvariable=self.current_item_label_var).pack(pady=(0, 10))
        
        # Quick property editor
        quick_property_editor_frame = ttk.LabelFrame(parent_widget, text="Quick property Edit")
        quick_property_editor_frame.pack(fill=tk.X, pady=(0, 10))
        
        self.quick_property_vars = {}
        for property_field_key in self.dashboard_property_fields[:4]:  # Show first 4 fields for quick edit
            quick_property_row_frame = ttk.Frame(quick_property_editor_frame)
            quick_property_row_frame.pack(fill=tk.X, padx=5, pady=2)
            
            ttk.Label(quick_property_row_frame, text=f"{property_field_key}:", width=12).pack(side=tk.LEFT)
            quick_property_value_var = tk.StringVar()
            quick_property_entry_widget = tk.Entry(quick_property_row_frame, textvariable=quick_property_value_var, bg="#404040", fg="white", 
                           insertbackground="white", selectbackground="#606060")
            quick_property_entry_widget.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(5, 0))
            quick_property_entry_widget.bind("<KeyRelease>", lambda quick_property_key_event, edited_property_field_key=property_field_key: self.on_property_change(edited_property_field_key))
            
            self.quick_property_vars[property_field_key] = quick_property_value_var
        
        # Full content editor
        item_content_editor_frame = ttk.LabelFrame(parent_widget, text="Full Content")
        item_content_editor_frame.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        
        # Text editor with scrollbar
        item_content_text_frame = ttk.Frame(item_content_editor_frame)
        item_content_text_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        self.item_content_text_widget = tk.Text(item_content_text_frame, bg="#2c2c2c", fg="white", insertbackground="white",
                                   wrap=tk.WORD, font=("Consolas", 10))
        item_content_scrollbar = ttk.Scrollbar(item_content_text_frame, orient=tk.VERTICAL, command=self.item_content_text_widget.yview)
        self.item_content_text_widget.configure(yscrollcommand=item_content_scrollbar.set)
        
        self.item_content_text_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        item_content_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # Bind content change event
        self.item_content_text_widget.bind("<KeyRelease>", self.on_content_change)
        
        # Save button
        ttk.Button(item_content_editor_frame, text="Save Content", command=self.save_current_item).pack(pady=5)
        
        self.current_item_data = None
        
        # In-place editing variables
        self.edited_cell_item_id = None
        self.edited_cell_column_id = None
        self.cell_edit_entry_widget = None
        
        # Sorting variables
        self.current_sort_column_name = None
        self.current_sort_reversed = False
        
        # Multi-cell batch editing variables
        self.selected_dashboard_cells = set()  # Set of (item_id, column_index) tuples
        self.batch_edit_column_index = None  # Current column for batch editing
        self.cell_tag_backup_by_item_id = {}  # Store original cell colors for restoration
        
    #endregion

    #region FILES
    def browse_folder(self):
        """Open folder browser dialog"""
        project_folder_path = filedialog.askdirectory(title="Select Project Folder")
        if project_folder_path:
            self.project_folder_text_var.set(project_folder_path)
            
    def load_project(self):
        """Load project from the selected folder"""
        project_folder_path = self.project_folder_text_var.get().strip()
        if not project_folder_path or not os.path.exists(project_folder_path):
            messagebox.showerror("Error", "Please select a valid project folder")
            return
            
        self.dashboard_project_folder_path = project_folder_path
        self.scan_project_items()
        self.refresh_treeview()
        self.dashboard_status_message_var.set(f"Loaded {len(self.dashboard_items_data)} items from {project_folder_path}")
        
    def populate_md_files(self):
        """Create .md files for item folders that don't have them, skipping exclusion folders"""
        if not self.dashboard_project_folder_path or not os.path.exists(self.dashboard_project_folder_path):
            messagebox.showerror("Error", "Please load a project folder first")
            return
            
        created_markdown_file_count = 0
        skipped_excluded_folder_count = 0
        
        try:
            for dashboard_item_name in os.listdir(self.dashboard_project_folder_path):
                item_folder_path = os.path.join(self.dashboard_project_folder_path, dashboard_item_name)
                
                # Skip files, only process directories
                if not os.path.isdir(item_folder_path):
                    continue
                    
                # Check if folder should be excluded
                if self.should_exclude_folder(dashboard_item_name):
                    skipped_excluded_folder_count += 1
                    continue
                    
                # Check if .md file already exists
                markdown_file_path = os.path.join(item_folder_path, f"{dashboard_item_name}.md")
                
                if not os.path.exists(markdown_file_path):
                    # Create the .md file with default property
                    self.create_default_md_file(markdown_file_path, dashboard_item_name)
                    created_markdown_file_count += 1
                    
            # Refresh the data after creating files
            self.scan_project_items()
            self.refresh_treeview()
            
            populate_markdown_status_message = f"Created {created_markdown_file_count} .md files"
            if skipped_excluded_folder_count > 0:
                populate_markdown_status_message += f" (skipped {skipped_excluded_folder_count} excluded folders)"
                
            self.dashboard_status_message_var.set(populate_markdown_status_message)
            
            if created_markdown_file_count > 0:
                messagebox.showinfo("Success", populate_markdown_status_message)
            else:
                messagebox.showinfo("Info", "All item folders already have .md files")
                
        except Exception as populate_markdown_error:
            messagebox.showerror("Error", f"Failed to populate .md files: {populate_markdown_error}")
            
    def should_exclude_folder(self, item_folder_name):
        """Check if a folder should be excluded based on exclusion patterns"""
        item_folder_name_lowercase = item_folder_name.lower()
        
        for exclusion_pattern in self.dashboard_exclusion_patterns:
            if exclusion_pattern.lower() in item_folder_name_lowercase or item_folder_name_lowercase.startswith(exclusion_pattern.lower()):
                return True
                
        return False
        
    def create_default_md_file(self, markdown_file_path, dashboard_item_name):
        """Create a default .md file with basic property"""
        current_timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        
        default_markdown_frontmatter_start = "---"
        default_markdown_status_line = "STATUS::new"
        default_markdown_priority_line = "PRIORITY::3"
        default_markdown_datemodified_line = f"DATEMODIFIED::{current_timestamp}"
        default_markdown_frontmatter_end = "---"
        default_markdown_title_line = f"# {dashboard_item_name}"
        default_markdown_body_text = ""
        
        # Combine all content parts with newlines
        default_markdown_file_content = "\n".join([
            default_markdown_frontmatter_start,
            default_markdown_status_line,
            default_markdown_priority_line,
            default_markdown_datemodified_line,
            default_markdown_frontmatter_end,
            "",  # Empty line after front matter
            default_markdown_title_line,
            default_markdown_body_text
        ])
        
        # Ensure the directory exists
        os.makedirs(os.path.dirname(markdown_file_path), exist_ok=True)
        
        # Write the file
        with open(markdown_file_path, 'w', encoding='utf-8') as markdown_file_handle:
            markdown_file_handle.write(default_markdown_file_content)
        
    def scan_project_items(self):
        """Scan the project folder for .md files in item subfolders"""
        self.dashboard_items_data = []
        
        if not os.path.exists(self.dashboard_project_folder_path):
            return
            
        for dashboard_item_name in os.listdir(self.dashboard_project_folder_path):
            item_folder_path = os.path.join(self.dashboard_project_folder_path, dashboard_item_name)
            
            # Skip files, only process directories
            if not os.path.isdir(item_folder_path):
                continue
                
            # Look for .md file with same name as folder
            markdown_file_path = os.path.join(item_folder_path, f"{dashboard_item_name}.md")
            
            if os.path.exists(markdown_file_path):
                dashboard_item_data = self.parse_md_file(markdown_file_path, dashboard_item_name)
                if dashboard_item_data:
                    self.dashboard_items_data.append(dashboard_item_data)
                    
    def parse_md_file(self, markdown_file_path, dashboard_item_name):
        """Parse a .md file and extract property using double colon syntax from anywhere in the file"""
        try:
            with open(markdown_file_path, 'r', encoding='utf-8') as markdown_file_handle:
                markdown_file_content = markdown_file_handle.read()
                
            # Extract all property with double colon syntax from anywhere in the file
            parsed_markdown_properties = {}
            markdown_file_lines = markdown_file_content.split('\n')
            
            # Scan all lines for double colon property
            for markdown_file_line in markdown_file_lines:
                markdown_file_line = markdown_file_line.strip()
                # Look for KEY::VALUE pattern, but skip markdown headers and comments
                if '::' in markdown_file_line and not markdown_file_line.startswith('#') and not markdown_file_line.startswith('<!--'):
                    # Split only on the first :: to handle values that might contain ::
                    property_line_parts = markdown_file_line.split('::', 1)
                    if len(property_line_parts) == 2:
                        property_key = property_line_parts[0].strip()
                        property_value = property_line_parts[1].strip()
                        # Only accept keys that look like property (uppercase, no spaces)
                        if property_key.isupper() and ' ' not in property_key and (property_key.isalnum() or '_' in property_key):
                            parsed_markdown_properties[property_key] = property_value
            
            # For main content, we'll keep everything as-is since property can be anywhere
            # We'll just remove the property lines when displaying "clean" content if needed
            markdown_main_content_lines = []
            for markdown_file_line in markdown_file_lines:
                stripped_markdown_file_line = markdown_file_line.strip()
                # Skip property lines when building main content
                if '::' in stripped_markdown_file_line and not stripped_markdown_file_line.startswith('#'):
                    property_line_parts = stripped_markdown_file_line.split('::', 1)
                    if len(property_line_parts) == 2:
                        property_key = property_line_parts[0].strip()
                        if property_key.isupper() and ' ' not in property_key and (property_key.isalnum() or '_' in property_key):
                            continue  # Skip this property line
                markdown_main_content_lines.append(markdown_file_line)
            
            markdown_main_content = '\n'.join(markdown_main_content_lines).strip()
            
            return {
                'name': dashboard_item_name,
                'file_path': markdown_file_path,
                'property': parsed_markdown_properties,
                'content': markdown_main_content,
                'full_content': markdown_file_content
            }
            
        except Exception as markdown_parse_error:
            print(f"Error parsing {markdown_file_path}: {markdown_parse_error}")
            return None
            
    #endregion

    #region TABLE
    def refresh_treeview(self):
        """Refresh the treeview with current items data"""
        # Clear existing items
        for treeview_item_id in self.dashboard_treeview.get_children():
            self.dashboard_treeview.delete(treeview_item_id)
            
        # Add items
        for dashboard_item_data in self.dashboard_items_data:
            treeview_row_values = ["[ ]", dashboard_item_data['name']]
            
            # Add property values
            for property_field_key in self.dashboard_property_fields:
                property_value = dashboard_item_data['property'].get(property_field_key, "")
                treeview_row_values.append(property_value)
                
            self.dashboard_treeview.insert("", tk.END, values=treeview_row_values)
            
    def sort_by_column(self, sort_column_name):
        """Sort the treeview by the specified column"""
        # End any current editing
        self.end_edit_cell()
        
        # Determine if we're reversing the sort
        if self.current_sort_column_name == sort_column_name:
            self.current_sort_reversed = not self.current_sort_reversed
        else:
            self.current_sort_column_name = sort_column_name
            self.current_sort_reversed = False
            
        # Get all items with their data
        treeview_rows_with_data = []
        for treeview_item_id in self.dashboard_treeview.get_children():
            treeview_row_values = self.dashboard_treeview.item(treeview_item_id)["values"]
            treeview_rows_with_data.append((treeview_item_id, treeview_row_values))
            
        # Determine column index for sorting
        if sort_column_name == "Item Name":
            sort_column_index = 1
        elif sort_column_name in self.dashboard_property_fields:
            sort_column_index = self.dashboard_property_fields.index(sort_column_name) + 2  # +2 for Select and Item Name columns
        else:
            return  # Unknown column
            
        # Sort function that handles different data types
        def sort_key(treeview_sort_entry):
            treeview_row_values = treeview_sort_entry[1]
            if sort_column_index >= len(treeview_row_values):
                return ""
            sortable_cell_value = treeview_row_values[sort_column_index]
            
            # Handle different data types for better sorting
            if sort_column_name == "PRIORITY":
                # Treat as numeric, empty as highest priority (0)
                try:
                    return int(sortable_cell_value) if sortable_cell_value else 0
                except ValueError:
                    return 999  # Non-numeric priorities go to end
            elif sort_column_name == "DATEMODIFIED":
                # Sort dates chronologically
                return sortable_cell_value if sortable_cell_value else "0"
            elif sort_column_name == "PROGRESS":
                # Treat as numeric
                try:
                    return int(sortable_cell_value) if sortable_cell_value else 0
                except ValueError:
                    return 0
            else:
                # String sorting (case-insensitive) - handle mixed types
                if sortable_cell_value:
                    return str(sortable_cell_value).lower()
                else:
                    return ""
                
        # Sort the items
        treeview_rows_with_data.sort(key=sort_key, reverse=self.current_sort_reversed)
        
        # Clear and repopulate the treeview in sorted order
        for treeview_item_id in self.dashboard_treeview.get_children():
            self.dashboard_treeview.delete(treeview_item_id)
            
        for treeview_item_id, treeview_row_values in treeview_rows_with_data:
            self.dashboard_treeview.insert("", tk.END, values=treeview_row_values)
            
        # Update column headers to show sort indicators
        self.update_column_headers()
        
        # Update status
        sort_direction = "descending" if self.current_sort_reversed else "ascending"
        self.dashboard_status_message_var.set(f"Sorted by {sort_column_name} ({sort_direction})")
        
    def update_column_headers(self):
        """Update column headers to show sort indicators"""
        # Reset all headers first
        self.dashboard_treeview.heading("Item Name", text="Item Name")
        for property_field_key in self.dashboard_property_fields:
            self.dashboard_treeview.heading(property_field_key, text=property_field_key)
            
        # Add sort indicator to current sort column
        if self.current_sort_column_name:
            sort_direction_indicator = " v" if self.current_sort_reversed else " ^"
            sorted_column_heading_text = self.current_sort_column_name + sort_direction_indicator
            
            if self.current_sort_column_name == "Item Name":
                self.dashboard_treeview.heading("Item Name", text=sorted_column_heading_text)
            elif self.current_sort_column_name in self.dashboard_property_fields:
                self.dashboard_treeview.heading(self.current_sort_column_name, text=sorted_column_heading_text)
            
    #endregion

    #region EVENTS
    def on_tree_click(self, treeview_event):
        """Handle tree click events with multi-cell selection support"""
        # End any current editing
        self.end_edit_cell()
        
        treeview_click_region = self.dashboard_treeview.identify_region(treeview_event.x, treeview_event.y)
        if treeview_click_region == "cell":
            treeview_column_id = self.dashboard_treeview.identify_column(treeview_event.x)
            treeview_item_id = self.dashboard_treeview.identify_row(treeview_event.y)
            treeview_column_index = int(treeview_column_id.replace('#', '')) - 1
            
            if treeview_column_id == "#1":  # Select column
                self.toggle_item_selection(treeview_item_id)
            elif treeview_column_id == "#2":  # Item name column
                self.select_item_for_editing(treeview_item_id)
            elif treeview_column_index >= 2:  # property columns
                # Set the target column for batch editing
                self.set_batch_edit_column(treeview_column_index)
                # Update status to show what will be batch edited
                self.update_batch_edit_status()
                
    def on_tree_double_click(self, treeview_event):
        """Handle double-click to start in-place editing"""
        treeview_click_region = self.dashboard_treeview.identify_region(treeview_event.x, treeview_event.y)
        if treeview_click_region == "cell":
            treeview_column_id = self.dashboard_treeview.identify_column(treeview_event.x)
            treeview_item_id = self.dashboard_treeview.identify_row(treeview_event.y)
            
            # Only allow editing property columns (not select or item name)
            treeview_column_index = int(treeview_column_id.replace('#', '')) - 1
            if treeview_column_index >= 2:  # property columns start at index 2
                self.start_edit_cell(treeview_event, treeview_item_id, treeview_column_id)
            elif treeview_column_id == "#2":  # Item name column - open in editor panel
                self.select_item_for_editing(treeview_item_id)
                
    def on_tree_keypress(self, treeview_key_event):
        """Handle keyboard shortcuts"""
        if treeview_key_event.keysym == "space":
            # Toggle selection with spacebar
            selected_treeview_item_ids = self.dashboard_treeview.selection()
            if selected_treeview_item_ids:
                for treeview_item_id in selected_treeview_item_ids:
                    self.toggle_item_selection(treeview_item_id)
        elif treeview_key_event.keysym == "Delete":
            # Clear selected cells
            if self.selected_dashboard_cells:
                self.clear_cell_selection()
            else:
                self.clear_selected_cells()
        elif treeview_key_event.keysym == "Escape":
            # Clear cell selection
            self.clear_cell_selection()
        elif treeview_key_event.char and treeview_key_event.char.isprintable():
            # Start typing to edit cell
            if self.selected_dashboard_cells:
                # Start batch editing with the typed character
                self.start_batch_edit_with_char(treeview_key_event.char)
            else:
                selected_treeview_item_ids = self.dashboard_treeview.selection()
                if len(selected_treeview_item_ids) == 1:
                    # Find the focused column and start editing
                    self.start_edit_cell_with_char(selected_treeview_item_ids[0], treeview_key_event.char)
                
    def on_tree_right_click(self, treeview_event):
        """Handle right-click context menu"""
        treeview_click_region = self.dashboard_treeview.identify_region(treeview_event.x, treeview_event.y)
        if treeview_click_region == "cell":
            treeview_item_id = self.dashboard_treeview.identify_row(treeview_event.y)
            treeview_column_id = self.dashboard_treeview.identify_column(treeview_event.x)
            
            # Select the item if not already selected
            if treeview_item_id not in self.dashboard_treeview.selection():
                self.dashboard_treeview.selection_set(treeview_item_id)
                
            self.show_context_menu(treeview_event, treeview_item_id, treeview_column_id)
            
    def on_tree_enter(self, treeview_event):
        """Handle Enter key to start batch editing or confirm edit"""
        if self.cell_edit_entry_widget:
            self.end_edit_cell()
        else:
            selected_treeview_item_ids = self.dashboard_treeview.selection()
            if selected_treeview_item_ids and self.batch_edit_column_index is not None:
                # Start batch editing mode for selected rows and target column
                self.start_batch_edit_mode_for_rows()
            elif len(selected_treeview_item_ids) == 1:
                # Start editing the first property column
                self.start_edit_cell(treeview_event, selected_treeview_item_ids[0], "#3")  # First property column
                
    #endregion

    #region BATCH
    def select_cell(self, treeview_item_id, treeview_column_index):
        """Select a single cell for batch editing"""
        self.selected_dashboard_cells.add((treeview_item_id, treeview_column_index))
        self.batch_edit_column_index = treeview_column_index
        self.update_cell_visual_feedback()
        self.update_status_for_selection()
        
    def set_batch_edit_column(self, treeview_column_index):
        """Set the target column for batch editing based on selected rows"""
        self.batch_edit_column_index = treeview_column_index
        # Clear any previous cell-specific selections since we're using row selection now
        self.selected_dashboard_cells.clear()
        
    def update_batch_edit_status(self):
        """Update status bar to show batch edit info based on selected rows"""
        selected_treeview_item_ids = self.dashboard_treeview.selection()
        if not selected_treeview_item_ids or self.batch_edit_column_index is None:
            self.dashboard_status_message_var.set("Ready")
            return
            
        property_field_name = self.dashboard_property_fields[self.batch_edit_column_index - 2] if self.batch_edit_column_index >= 2 else "Unknown"
        selected_item_count = len(selected_treeview_item_ids)
        
        if selected_item_count == 1:
            self.dashboard_status_message_var.set(f"Selected 1 item for {property_field_name} editing - Press Enter to edit")
        else:
            self.dashboard_status_message_var.set(f"Selected {selected_item_count} items for {property_field_name} batch editing - Press Enter to edit")
        
    def start_batch_edit_mode_for_rows(self):
        """Start batch editing mode for selected rows and target column"""
        selected_treeview_item_ids = self.dashboard_treeview.selection()
        if not selected_treeview_item_ids or self.batch_edit_column_index is None:
            return
            
        property_field_name = self.dashboard_property_fields[self.batch_edit_column_index - 2]
        selected_item_count = len(selected_treeview_item_ids)
        
        # Create batch edit dialog
        batch_edit_dialog = tk.Toplevel(self)
        batch_edit_dialog.title(f"Batch Edit {property_field_name}")
        batch_edit_dialog.geometry("400x200")
        batch_edit_dialog.configure(bg="black")
        batch_edit_dialog.transient(self)
        batch_edit_dialog.grab_set()
        
        # Center the dialog
        batch_edit_dialog.geometry("+%d+%d" % (self.winfo_rootx() + 50, self.winfo_rooty() + 50))
        
        # Dialog content
        ttk.Label(batch_edit_dialog, text=f"Set {property_field_name} for {selected_item_count} selected items:", 
                 background="black", foreground="white").pack(pady=10)
        
        # Entry field
        batch_edit_value_var = tk.StringVar()
        batch_edit_entry_widget = tk.Entry(batch_edit_dialog, textvariable=batch_edit_value_var, bg="#404040", fg="white", 
                        insertbackground="white", selectbackground="#666666")
        batch_edit_entry_widget.pack(pady=10, padx=20, fill=tk.X)
        batch_edit_entry_widget.focus_set()
        
        # Buttons frame
        batch_edit_button_frame = tk.Frame(batch_edit_dialog, bg="black")
        batch_edit_button_frame.pack(pady=10)
        
        def apply_batch_edit():
            new_property_value = batch_edit_value_var.get().strip()
            self.apply_batch_edit_to_rows(selected_treeview_item_ids, property_field_name, new_property_value)
            batch_edit_dialog.destroy()
            
        def cancel_batch_edit():
            batch_edit_dialog.destroy()
            
        # Buttons
        tk.Button(batch_edit_button_frame, text="Apply", command=apply_batch_edit, 
                 bg="#404040", fg="white", activebackground="#666666").pack(side=tk.LEFT, padx=5)
        tk.Button(batch_edit_button_frame, text="Cancel", command=cancel_batch_edit,
                 bg="#404040", fg="white", activebackground="#666666").pack(side=tk.LEFT, padx=5)
        
        # Bind Enter key to apply
        batch_edit_entry_widget.bind('<Return>', lambda batch_edit_dialog_key_event: apply_batch_edit())
        batch_edit_dialog.bind('<Escape>', lambda batch_edit_dialog_key_event: cancel_batch_edit())
        
    def apply_batch_edit_to_rows(self, selected_treeview_item_ids, property_field_name, new_property_value):
        """Apply batch edit to all selected rows for the specified field"""
        updated_item_count = 0
        
        for treeview_item_id in selected_treeview_item_ids:
            treeview_row_values = self.dashboard_treeview.item(treeview_item_id)["values"]
            dashboard_item_name = treeview_row_values[1]
            
            # Find the item data
            dashboard_item_data = next((dashboard_item_data_candidate for dashboard_item_data_candidate in self.dashboard_items_data if dashboard_item_data_candidate['name'] == dashboard_item_name), None)
            if not dashboard_item_data:
                continue
                
            # Update the property
            dashboard_item_data['property'][property_field_name] = new_property_value
            
            # Save to file
            if self.save_item_properties(dashboard_item_data):
                updated_item_count += 1
                
                # Update the treeview display
                property_field_index = self.dashboard_property_fields.index(property_field_name)
                treeview_column_index = property_field_index + 2  # Account for checkbox and name columns
                
                # Update the values in the treeview
                updated_treeview_row_values = list(treeview_row_values)
                updated_treeview_row_values[treeview_column_index] = new_property_value
                self.dashboard_treeview.item(treeview_item_id, values=updated_treeview_row_values)
        
        # Update status
        self.dashboard_status_message_var.set(f"Updated {property_field_name} for {updated_item_count} items")
        
        # Clear batch edit state
        self.batch_edit_column_index = None
        
    def save_item_properties(self, dashboard_item_data):
        """Save updated properties back to the .md file"""
        try:
            markdown_file_path = dashboard_item_data['file_path']
            
            # Read the current file content
            with open(markdown_file_path, 'r', encoding='utf-8') as markdown_file_handle:
                markdown_file_content = markdown_file_handle.read()
            
            markdown_file_lines = markdown_file_content.split('\n')
            updated_markdown_lines = []
            property_keys_updated = set()
            
            # Process each line, updating existing property or keeping as-is
            for markdown_file_line in markdown_file_lines:
                stripped_markdown_file_line = markdown_file_line.strip()
                
                # Check if this is a property line
                if '::' in stripped_markdown_file_line and not stripped_markdown_file_line.startswith('#') and not stripped_markdown_file_line.startswith('<!--'):
                    property_line_parts = stripped_markdown_file_line.split('::', 1)
                    if len(property_line_parts) == 2:
                        property_key = property_line_parts[0].strip()
                        # Check if this is a valid property key that we might have updated
                        if property_key.isupper() and ' ' not in property_key and (property_key.isalnum() or '_' in property_key):
                            if property_key in dashboard_item_data['property']:
                                # Update this property line with new value
                                new_property_value = dashboard_item_data['property'][property_key]
                                # Preserve original line indentation
                                original_line_indent = markdown_file_line[:len(markdown_file_line) - len(markdown_file_line.lstrip())]
                                updated_markdown_lines.append(f"{original_line_indent}{property_key}::{new_property_value}")
                                property_keys_updated.add(property_key)
                            else:
                                # Keep the original line if we don't have this key in our property
                                updated_markdown_lines.append(markdown_file_line)
                        else:
                            # Not a valid property key, keep original line
                            updated_markdown_lines.append(markdown_file_line)
                    else:
                        # Not a proper :: format, keep original line
                        updated_markdown_lines.append(markdown_file_line)
                else:
                    # Not a property line, keep as-is
                    updated_markdown_lines.append(markdown_file_line)
            
            # Add any new property keys that weren't in the original file
            added_property_lines = []
            for property_key, property_value in dashboard_item_data['property'].items():
                if property_key not in property_keys_updated and property_value:  # Only add non-empty values
                    added_property_lines.append(f"{property_key}::{property_value}")
            
            # If we have new property, add it at the top of the file
            if added_property_lines:
                # Insert new property after any existing front matter or at the beginning
                property_insert_line_index = 0
                # Look for a good place to insert (after any existing property block)
                for markdown_line_index, markdown_file_line in enumerate(updated_markdown_lines):
                    if markdown_file_line.strip() and not markdown_file_line.strip().startswith('#') and '::' not in markdown_file_line:
                        property_insert_line_index = markdown_line_index
                        break
                
                # Insert new property lines
                for markdown_line_index, added_property_line in enumerate(added_property_lines):
                    updated_markdown_lines.insert(property_insert_line_index + markdown_line_index, added_property_line)
            
            # Write the updated content back to the file
            updated_markdown_content = '\n'.join(updated_markdown_lines)
            with open(markdown_file_path, 'w', encoding='utf-8') as markdown_file_handle:
                markdown_file_handle.write(updated_markdown_content)
            
            return True
            
        except Exception as property_save_error:
            print(f"Error saving property for {dashboard_item_data['name']}: {property_save_error}")
            return False
        
    def clear_cell_selection(self):
        """Clear all cell selections"""
        # Restore original colors
        for treeview_item_id, treeview_column_index in self.selected_dashboard_cells:
            self.restore_cell_color(treeview_item_id, treeview_column_index)
            
        self.selected_dashboard_cells.clear()
        self.batch_edit_column_index = None
        self.update_status_for_selection()
        
    def update_cell_visual_feedback(self):
        """Update visual feedback for selected cells"""
        # First restore all cells to normal
        for treeview_item_id in self.dashboard_treeview.get_children():
            for treeview_column_index in range(2, len(self.dashboard_property_fields) + 2):
                self.restore_cell_color(treeview_item_id, treeview_column_index)
                
        # Highlight selected cells
        for treeview_item_id, treeview_column_index in self.selected_dashboard_cells:
            self.highlight_cell(treeview_item_id, treeview_column_index)
            
    def highlight_cell(self, treeview_item_id, treeview_column_index):
        """Highlight a cell to show it's selected for batch editing"""
        try:
            # Store original tags if not already stored
            if treeview_item_id not in self.cell_tag_backup_by_item_id:
                self.cell_tag_backup_by_item_id[treeview_item_id] = {}
                
            # Create a unique tag for this cell
            selected_cell_tag_name = f"selected_cell_{treeview_item_id}_{treeview_column_index}"
            
            # Configure the tag with highlight colors
            self.dashboard_treeview.tag_configure(selected_cell_tag_name, background="#4a6741", foreground="white")
            
            # Apply the tag to the item
            treeview_item_tag_names = list(self.dashboard_treeview.item(treeview_item_id, "tags"))
            if selected_cell_tag_name not in treeview_item_tag_names:
                treeview_item_tag_names.append(selected_cell_tag_name)
                self.dashboard_treeview.item(treeview_item_id, tags=treeview_item_tag_names)
                
        except Exception as cell_highlight_error:
            print(f"Error highlighting cell: {cell_highlight_error}")
            
    def restore_cell_color(self, treeview_item_id, treeview_column_index):
        """Restore a cell to its original color"""
        try:
            selected_cell_tag_name = f"selected_cell_{treeview_item_id}_{treeview_column_index}"
            treeview_item_tag_names = list(self.dashboard_treeview.item(treeview_item_id, "tags"))
            
            if selected_cell_tag_name in treeview_item_tag_names:
                treeview_item_tag_names.remove(selected_cell_tag_name)
                self.dashboard_treeview.item(treeview_item_id, tags=treeview_item_tag_names)
                
        except Exception as cell_color_restore_error:
            print(f"Error restoring cell color: {cell_color_restore_error}")
            
    def update_status_for_selection(self):
        """Update status bar to show current selection info"""
        if not self.selected_dashboard_cells:
            self.dashboard_status_message_var.set("Ready")
            return
            
        property_field_name = self.dashboard_property_fields[self.batch_edit_column_index - 2] if self.batch_edit_column_index and self.batch_edit_column_index >= 2 else "Unknown"
        selected_cell_count = len(self.selected_dashboard_cells)
        
        # Count unique items (rows) affected
        selected_cell_item_ids = set(treeview_item_id for treeview_item_id, treeview_column_index in self.selected_dashboard_cells)
        selected_item_count = len(selected_cell_item_ids)
        
        if selected_cell_count == 1:
            self.dashboard_status_message_var.set(f"Selected 1 cell in {property_field_name} column (1 item) - Press Enter to batch edit")
        else:
            if selected_item_count == 1:
                self.dashboard_status_message_var.set(f"Selected {selected_cell_count} cells in {property_field_name} column (1 item) - Press Enter to batch edit")
            else:
                self.dashboard_status_message_var.set(f"Selected {selected_cell_count} cells in {property_field_name} column ({selected_item_count} items) - Press Enter to batch edit")
            
    def start_batch_edit_with_char(self, typed_edit_character):
        """Start batch editing and pre-fill with the typed character"""
        if not self.selected_dashboard_cells or self.batch_edit_column_index is None:
            return
            
        property_field_name = self.dashboard_property_fields[self.batch_edit_column_index - 2]
        selected_cell_count = len(self.selected_dashboard_cells)
        
        # Create batch edit dialog with pre-filled character
        batch_edit_dialog = tk.Toplevel(self)
        batch_edit_dialog.title(f"Batch Edit {property_field_name}")
        batch_edit_dialog.geometry("400x200")
        batch_edit_dialog.configure(bg="black")
        batch_edit_dialog.transient(self)
        batch_edit_dialog.grab_set()
        
        # Center the dialog
        batch_edit_dialog.geometry("+%d+%d" % (self.winfo_rootx() + 50, self.winfo_rooty() + 50))
        
        # Dialog content
        ttk.Label(batch_edit_dialog, text=f"Set {property_field_name} for {selected_cell_count} selected items:", 
                 background="black", foreground="white").pack(pady=10)
        
        # Entry field with pre-filled character
        batch_edit_value_var = tk.StringVar(value=typed_edit_character)
        batch_edit_entry_widget = tk.Entry(batch_edit_dialog, textvariable=batch_edit_value_var, bg="#404040", fg="white", 
                        insertbackground="white", selectbackground="#606060", font=('Arial', 12))
        batch_edit_entry_widget.pack(pady=10, padx=20, fill=tk.X)
        batch_edit_entry_widget.focus()
        batch_edit_entry_widget.icursor(tk.END)  # Position cursor at end
        
        # Buttons
        batch_edit_button_frame = tk.Frame(batch_edit_dialog, bg="black")
        batch_edit_button_frame.pack(pady=10)
        
        def apply_batch_edit():
            batch_edit_value = batch_edit_value_var.get()
            self.apply_batch_edit_value(batch_edit_value)
            batch_edit_dialog.destroy()
            
        def cancel_batch_edit():
            batch_edit_dialog.destroy()
            
        tk.Button(batch_edit_button_frame, text="Apply", command=apply_batch_edit, 
                 bg="#4a6741", fg="white", padx=20).pack(side=tk.LEFT, padx=5)
        tk.Button(batch_edit_button_frame, text="Cancel", command=cancel_batch_edit, 
                 bg="#3c3c3c", fg="white", padx=20).pack(side=tk.LEFT, padx=5)
        
        # Bind Enter key
        batch_edit_entry_widget.bind("<Return>", lambda batch_edit_dialog_key_event: apply_batch_edit())
        batch_edit_dialog.bind("<Escape>", lambda batch_edit_dialog_key_event: cancel_batch_edit())
        
    def apply_batch_edit_value(self, batch_edit_value):
        """Apply the batch edit value to all selected cells with safe sequential updates"""
        if not self.selected_dashboard_cells or self.batch_edit_column_index is None:
            return
            
        property_field_name = self.dashboard_property_fields[self.batch_edit_column_index - 2]
        updated_item_count = 0
        failed_item_count = 0
        
        # Update each selected cell sequentially to avoid file corruption
        for treeview_item_id, treeview_column_index in self.selected_dashboard_cells:
            try:
                # Update treeview display
                treeview_row_values = list(self.dashboard_treeview.item(treeview_item_id)["values"])
                if treeview_column_index < len(treeview_row_values):
                    treeview_row_values[treeview_column_index] = batch_edit_value
                    self.dashboard_treeview.item(treeview_item_id, values=treeview_row_values)
                    
                    # Update data and save to file (sequential, not parallel)
                    self.update_item_property(treeview_item_id, treeview_column_index - 2, batch_edit_value)
                    updated_item_count += 1
                    
                    # Small delay to prevent file system overload
                    self.update_idletasks()
                    
            except Exception as batch_cell_update_error:
                print(f"Error updating item {treeview_item_id}: {batch_cell_update_error}")
                failed_item_count += 1
                
        # Clear selection after successful batch edit
        self.clear_cell_selection()
        
        # Update status
        if failed_item_count == 0:
            self.dashboard_status_message_var.set(f"Successfully updated {property_field_name} for {updated_item_count} items")
        else:
            self.dashboard_status_message_var.set(f"Updated {updated_item_count} items, {failed_item_count} failed")
                
    #endregion

    #region CELLS
    def start_edit_cell(self, treeview_event=None, treeview_item_id=None, treeview_column_id=None):
        """Start in-place editing of a cell"""
        # End any current editing first
        self.end_edit_cell()
        
        # Determine what to edit
        if treeview_item_id is None or treeview_column_id is None:
            if treeview_event:
                treeview_click_region = self.dashboard_treeview.identify_region(treeview_event.x, treeview_event.y)
                if treeview_click_region == "cell":
                    treeview_column_id = self.dashboard_treeview.identify_column(treeview_event.x, treeview_event.y)
                    treeview_item_id = self.dashboard_treeview.identify_row(treeview_event.y)
            else:
                # Use current selection
                selected_treeview_item_ids = self.dashboard_treeview.selection()
                if selected_treeview_item_ids:
                    treeview_item_id = selected_treeview_item_ids[0]
                    treeview_column_id = "#3"  # Default to first property column
                    
        if not treeview_item_id or not treeview_column_id:
            return
            
        # Only allow editing property columns
        treeview_column_index = int(treeview_column_id.replace('#', '')) - 1
        if treeview_column_index < 2:  # Skip select and item name columns
            return
            
        # Get current value
        treeview_row_values = self.dashboard_treeview.item(treeview_item_id)["values"]
        if treeview_column_index >= len(treeview_row_values):
            return
            
        current_cell_value = treeview_row_values[treeview_column_index]
        
        # Get cell position
        cell_bounding_box = self.dashboard_treeview.bbox(treeview_item_id, treeview_column_id)
        if not cell_bounding_box:
            return
            
        # Create entry widget for editing
        self.edited_cell_item_id = treeview_item_id
        self.edited_cell_column_id = treeview_column_id
        
        self.cell_edit_entry_widget = tk.Entry(self.dashboard_treeview, bg="#404040", fg="white", insertbackground="white")
        self.cell_edit_entry_widget.place(x=cell_bounding_box[0], y=cell_bounding_box[1], width=cell_bounding_box[2], height=cell_bounding_box[3])
        self.cell_edit_entry_widget.insert(0, current_cell_value)
        self.cell_edit_entry_widget.select_range(0, tk.END)
        self.cell_edit_entry_widget.focus()
        
        # Bind events
        self.cell_edit_entry_widget.bind("<Return>", lambda cell_edit_entry_event: self.end_edit_cell(save_cell_value=True))
        self.cell_edit_entry_widget.bind("<Escape>", lambda cell_edit_entry_event: self.end_edit_cell(save_cell_value=False))
        self.cell_edit_entry_widget.bind("<FocusOut>", lambda cell_edit_entry_event: self.end_edit_cell(save_cell_value=True))
        
    def start_edit_cell_with_char(self, treeview_item_id, typed_edit_character):
        """Start editing a cell and insert the typed character"""
        self.start_edit_cell(treeview_item_id=treeview_item_id, treeview_column_id="#3")  # Default to first property column
        if self.cell_edit_entry_widget:
            self.cell_edit_entry_widget.delete(0, tk.END)
            self.cell_edit_entry_widget.insert(0, typed_edit_character)
            
    def end_edit_cell(self, save_cell_value=True):
        """End in-place editing and optionally save the value"""
        if not self.cell_edit_entry_widget:
            return
            
        if save_cell_value and self.edited_cell_item_id and self.edited_cell_column_id:
            # Get new value
            new_property_value = self.cell_edit_entry_widget.get()
            
            # Update the treeview
            treeview_row_values = list(self.dashboard_treeview.item(self.edited_cell_item_id)["values"])
            treeview_column_index = int(self.edited_cell_column_id.replace('#', '')) - 1
            treeview_row_values[treeview_column_index] = new_property_value
            self.dashboard_treeview.item(self.edited_cell_item_id, values=treeview_row_values)
            
            # Update the data and save to file
            self.update_item_property(self.edited_cell_item_id, treeview_column_index - 2, new_property_value)  # -2 because property starts at index 2
            
        # Clean up
        if self.cell_edit_entry_widget:
            self.cell_edit_entry_widget.destroy()
        self.cell_edit_entry_widget = None
        self.edited_cell_item_id = None
        self.edited_cell_column_id = None
        
    def clear_selected_cells(self):
        """Clear the values of selected cells"""
        selected_treeview_item_ids = self.dashboard_treeview.selection()
        if not selected_treeview_item_ids:
            return
            
        # For now, clear the first property column of selected items
        for treeview_item_id in selected_treeview_item_ids:
            treeview_row_values = list(self.dashboard_treeview.item(treeview_item_id)["values"])
            if len(treeview_row_values) > 2:  # Has property columns
                treeview_row_values[2] = ""  # Clear first property column (STATUS)
                self.dashboard_treeview.item(treeview_item_id, values=treeview_row_values)
                self.update_item_property(treeview_item_id, 0, "")  # Update STATUS field
                
    def show_context_menu(self, treeview_event, treeview_item_id, treeview_column_id):
        """Show context menu for spreadsheet operations"""
        dashboard_context_menu = tk.Menu(self, tearoff=0, bg="#3c3c3c", fg="white")
        
        # Get column info
        treeview_column_index = int(treeview_column_id.replace('#', '')) - 1
        if treeview_column_index >= 2:  # property column
            property_field_name = self.dashboard_property_fields[treeview_column_index - 2]
            
            dashboard_context_menu.add_command(label=f"Edit {property_field_name}", 
                                   command=lambda: self.start_edit_cell(treeview_item_id=treeview_item_id, treeview_column_id=treeview_column_id))
            dashboard_context_menu.add_separator()
            
            # Quick set options for common fields
            if property_field_name == "STATUS":
                for status_choice in ["new", "working", "review", "done", "blocked"]:
                    dashboard_context_menu.add_command(label=f"Set to '{status_choice}'", 
                                           command=lambda selected_status_choice=status_choice: self.set_selected_field_value(property_field_name, selected_status_choice))
            elif property_field_name == "PRIORITY":
                for priority_choice in ["1", "2", "3", "4", "5"]:
                    dashboard_context_menu.add_command(label=f"Priority {priority_choice}", 
                                           command=lambda selected_priority_choice=priority_choice: self.set_selected_field_value(property_field_name, selected_priority_choice))
                                           
        dashboard_context_menu.add_separator()
        dashboard_context_menu.add_command(label="Clear Cell", command=lambda: self.clear_cell(treeview_item_id, treeview_column_index))
        
        try:
            dashboard_context_menu.tk_popup(treeview_event.x_root, treeview_event.y_root)
        finally:
            dashboard_context_menu.grab_release()
            
    def set_selected_field_value(self, property_field_name, new_property_value):
        """Set a field value for all selected items"""
        selected_treeview_item_ids = self.dashboard_treeview.selection()
        if not selected_treeview_item_ids:
            return
            
        property_field_index = self.dashboard_property_fields.index(property_field_name) if property_field_name in self.dashboard_property_fields else -1
        if property_field_index == -1:
            return
            
        updated_item_count = 0
        for treeview_item_id in selected_treeview_item_ids:
            # Update treeview
            treeview_row_values = list(self.dashboard_treeview.item(treeview_item_id)["values"])
            treeview_column_index = property_field_index + 2  # +2 because property starts at column 2
            if treeview_column_index < len(treeview_row_values):
                treeview_row_values[treeview_column_index] = new_property_value
                self.dashboard_treeview.item(treeview_item_id, values=treeview_row_values)
                
                # Update data and save
                self.update_item_property(treeview_item_id, property_field_index, new_property_value)
                updated_item_count += 1
                
        self.dashboard_status_message_var.set(f"Updated {property_field_name} for {updated_item_count} items")
        
    def clear_cell(self, treeview_item_id, treeview_column_index):
        """Clear a specific cell"""
        if treeview_column_index >= 2:  # Only property columns
            treeview_row_values = list(self.dashboard_treeview.item(treeview_item_id)["values"])
            if treeview_column_index < len(treeview_row_values):
                treeview_row_values[treeview_column_index] = ""
                self.dashboard_treeview.item(treeview_item_id, values=treeview_row_values)
                self.update_item_property(treeview_item_id, treeview_column_index - 2, "")
                
    def update_item_property(self, treeview_item_id, property_field_index, new_property_value):
        """Update an item's properties and save to file"""
        print(f"DEBUG: update_item_property called - item_id: {treeview_item_id}, field_index: {property_field_index}, new_value: '{new_property_value}'")
        
        # Get item name
        treeview_row_values = self.dashboard_treeview.item(treeview_item_id)["values"]
        dashboard_item_name = treeview_row_values[1]
        print(f"DEBUG: Updating item: {dashboard_item_name}")
        
        # Find the item data
        dashboard_item_data = next((dashboard_item_data_candidate for dashboard_item_data_candidate in self.dashboard_items_data if dashboard_item_data_candidate['name'] == dashboard_item_name), None)
        if not dashboard_item_data:
            print(f"ERROR: Could not find item data for {dashboard_item_name}")
            return
        
        print(f"DEBUG: Found item data with keys: {list(dashboard_item_data.keys())}")
            
        # Update properties
        if property_field_index < len(self.dashboard_property_fields):
            property_field_name = self.dashboard_property_fields[property_field_index]
            print(f"DEBUG: Updating field '{property_field_name}' to '{new_property_value}'")
            print(f"DEBUG: Current property keys: {list(dashboard_item_data.get('property', {}).keys())}")
            
            if 'property' not in dashboard_item_data:
                print(f"ERROR: Item data missing 'property' key for {dashboard_item_name}")
                print(f"ERROR: Available keys: {list(dashboard_item_data.keys())}")
                return
                
            dashboard_item_data['property'][property_field_name] = new_property_value
            print(f"DEBUG: Successfully set {property_field_name} = '{new_property_value}'")
            
            # Auto-update DATEMODIFIED
            current_timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            dashboard_item_data['property']['DATEMODIFIED'] = current_timestamp
            print(f"DEBUG: Updated DATEMODIFIED to {current_timestamp}")
            
            # Save to file
            try:
                print(f"DEBUG: Attempting to save item {dashboard_item_name} to disk")
                self.save_item_to_disk(dashboard_item_data)
                print(f"DEBUG: Successfully saved {dashboard_item_name} to disk")
                
                # Update DATEMODIFIED in treeview if it's visible
                if 'DATEMODIFIED' in self.dashboard_property_fields:
                    datemodified_column_index = self.dashboard_property_fields.index('DATEMODIFIED') + 2
                    if datemodified_column_index < len(treeview_row_values):
                        treeview_row_values = list(self.dashboard_treeview.item(treeview_item_id)["values"])
                        treeview_row_values[datemodified_column_index] = current_timestamp
                        self.dashboard_treeview.item(treeview_item_id, values=treeview_row_values)
                        
            except Exception as item_property_save_error:
                print(f"ERROR: Exception occurred while saving {dashboard_item_name}:")
                print(f"ERROR: Exception type: {type(item_property_save_error).__name__}")
                print(f"ERROR: Exception message: {str(item_property_save_error)}")
                print(f"ERROR: Item data structure: {dashboard_item_data}")
                import traceback
                print("ERROR: Full traceback:")
                traceback.print_exc()
                messagebox.showerror("Error", f"Failed to save {dashboard_item_name}: {item_property_save_error}")
                
    #endregion

    #region ITEMS
    def toggle_item_selection(self, treeview_item_id):
        """Toggle selection state of an item"""
        current_treeview_row_values = list(self.dashboard_treeview.item(treeview_item_id)["values"])
        
        if treeview_item_id in self.selected_dashboard_item_ids:
            self.selected_dashboard_item_ids.remove(treeview_item_id)
            current_treeview_row_values[0] = "[ ]"
        else:
            self.selected_dashboard_item_ids.add(treeview_item_id)
            current_treeview_row_values[0] = "[x]"
            
        self.dashboard_treeview.item(treeview_item_id, values=current_treeview_row_values)
        
    def select_item_for_editing(self, treeview_item_id):
        """Select an item for editing in the right panel"""
        treeview_row_values = self.dashboard_treeview.item(treeview_item_id)["values"]
        dashboard_item_name = treeview_row_values[1]
        
        # Find the item data
        dashboard_item_data = next((dashboard_item_data_candidate for dashboard_item_data_candidate in self.dashboard_items_data if dashboard_item_data_candidate['name'] == dashboard_item_name), None)
        if not dashboard_item_data:
            print(f"Warning: Could not find item data for {dashboard_item_name}")
            return
            
        self.current_item_data = dashboard_item_data
        self.current_item_label_var.set(f"Editing: {dashboard_item_name}")
        
        # Update property fields in the right panel
        for property_field_key in self.dashboard_property_fields[:4]:  # First 4 fields for quick edit
            if property_field_key in self.quick_property_vars:
                property_value = dashboard_item_data['property'].get(property_field_key, "")
                self.quick_property_vars[property_field_key].set(property_value)
                
        # Update content editor with full content
        self.item_content_text_widget.delete("1.0", tk.END)
        self.item_content_text_widget.insert("1.0", dashboard_item_data['full_content'])
        
        # Update status
        self.dashboard_status_message_var.set(f"Selected item: {dashboard_item_name}")
        
    def on_property_change(self, property_field_key):
        """Handle property field changes"""
        if not self.current_item_data:
            return
            
        new_property_value = self.quick_property_vars[property_field_key].get()
        self.current_item_data['property'][property_field_key] = new_property_value
        
        # Update the treeview
        self.update_treeview_item(self.current_item_data['name'])
        
        # Auto-save
        self.save_current_item()
        
    def on_content_change(self, content_change_event):
        """Handle content editor changes"""
        if not self.current_item_data:
            return
            
        # Update the full content
        self.current_item_data['full_content'] = self.item_content_text_widget.get("1.0", tk.END + "-1c")
        
    def update_treeview_item(self, dashboard_item_name):
        """Update a specific item in the treeview"""
        for treeview_item_id in self.dashboard_treeview.get_children():
            treeview_row_values = self.dashboard_treeview.item(treeview_item_id)["values"]
            if treeview_row_values[1] == dashboard_item_name:
                # Update the values
                dashboard_item_data = next((dashboard_item_data_candidate for dashboard_item_data_candidate in self.dashboard_items_data if dashboard_item_data_candidate['name'] == dashboard_item_name), None)
                if dashboard_item_data:
                    updated_treeview_row_values = [treeview_row_values[0], dashboard_item_name]  # Keep selection state and name
                    for property_field_key in self.dashboard_property_fields:
                        updated_treeview_row_values.append(dashboard_item_data['property'].get(property_field_key, ""))
                    self.dashboard_treeview.item(treeview_item_id, values=updated_treeview_row_values)
                break
                
    def save_current_item(self):
        """Save the currently selected item to disk"""
        if not self.current_item_data:
            return
            
        try:
            # Reconstruct the file content with property front matter
            output_markdown_content_lines = []
            
            # Add properties with double colon syntax
            for property_field_key in self.dashboard_property_fields:
                if property_field_key in self.current_item_data['property'] and self.current_item_data['property'][property_field_key]:
                    output_markdown_content_lines.append(f"{property_field_key}::{self.current_item_data['property'][property_field_key]}")
                    
            # Add a blank line before main content if there's property
            if output_markdown_content_lines:
                output_markdown_content_lines.append("")
                
            # Add main content (everything after property)
            full_markdown_content = self.current_item_data['full_content']
            markdown_file_lines = full_markdown_content.split('\n')
            
            # Find where main content starts (after property)
            markdown_main_content_start_index = 0
            for markdown_line_index, markdown_file_line in enumerate(markdown_file_lines):
                if '::' not in markdown_file_line or markdown_file_line.startswith('#'):
                    markdown_main_content_start_index = markdown_line_index
                    break
                    
            # Skip empty lines at the start of main content
            while markdown_main_content_start_index < len(markdown_file_lines) and markdown_file_lines[markdown_main_content_start_index].strip() == '':
                markdown_main_content_start_index += 1
                
            if markdown_main_content_start_index < len(markdown_file_lines):
                output_markdown_content_lines.extend(markdown_file_lines[markdown_main_content_start_index:])
                
            # Write to file
            final_markdown_file_content = '\n'.join(output_markdown_content_lines)
            with open(self.current_item_data['file_path'], 'w', encoding='utf-8') as markdown_file_handle:
                markdown_file_handle.write(final_markdown_file_content)
                
            # Update DATEMODIFIED
            current_timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            self.current_item_data['property']['DATEMODIFIED'] = current_timestamp
            
            if 'DATEMODIFIED' in self.quick_property_vars:
                self.quick_property_vars['DATEMODIFIED'].set(current_timestamp)
                
            self.update_treeview_item(self.current_item_data['name'])
            self.dashboard_status_message_var.set(f"Saved {self.current_item_data['name']}")
            
        except Exception as current_item_save_error:
            messagebox.showerror("Error", f"Failed to save item: {current_item_save_error}")
            
    def select_all(self):
        """Select all items"""
        for treeview_item_id in self.dashboard_treeview.get_children():
            if treeview_item_id not in self.selected_dashboard_item_ids:
                self.toggle_item_selection(treeview_item_id)
                
    def clear_selection(self):
        """Clear all selections"""
        for treeview_item_id in list(self.selected_dashboard_item_ids):
            self.toggle_item_selection(treeview_item_id)
            
    #endregion

    #region REMOVE
    def remove_selected_item(self):
        """Remove selected items' .md files and remove from dashboard"""
        selected_treeview_item_ids = self.dashboard_treeview.selection()
        if not selected_treeview_item_ids:
            messagebox.showwarning("Warning", "No items selected for removal")
            return
        
        # Collect item information for all selected items
        items_to_remove = []
        for treeview_item_id in selected_treeview_item_ids:
            treeview_row_values = self.dashboard_treeview.item(treeview_item_id)["values"]
            dashboard_item_name = treeview_row_values[1]
            
            # Find the item data
            dashboard_item_data = next((dashboard_item_data_candidate for dashboard_item_data_candidate in self.dashboard_items_data if dashboard_item_data_candidate['name'] == dashboard_item_name), None)
            if dashboard_item_data:
                items_to_remove.append({
                    'id': treeview_item_id,
                    'name': dashboard_item_name,
                    'data': dashboard_item_data
                })
        
        if not items_to_remove:
            messagebox.showerror("Error", "Could not find data for selected items")
            return
        
        # Create confirmation message listing all items
        if len(items_to_remove) == 1:
            removal_item_info = items_to_remove[0]
            removal_confirmation_message = (
                f"Are you sure you want to remove '{removal_item_info['name']}'?\n\n"
                f"This will permanently delete the .md file:\n{removal_item_info['data']['file_path']}\n\n"
                f"This action cannot be undone."
            )
        else:
            removal_item_list_text = "\n".join([f"* {removal_item_info['name']} ({removal_item_info['data']['file_path']})" for removal_item_info in items_to_remove])
            removal_confirmation_message = (
                f"Are you sure you want to remove {len(items_to_remove)} items?\n\n"
                f"Items to be deleted:\n{removal_item_list_text}\n\n"
                f"This will permanently delete all .md files.\n"
                f"This action cannot be undone."
            )
        
        # Single confirmation dialog for all items
        removal_confirmation_result = messagebox.askyesno(
            "Confirm Removal",
            removal_confirmation_message,
            icon="warning"
        )
        
        if not removal_confirmation_result:
            return
        
        # Remove all selected items
        removed_item_count = 0
        removed_item_names = []
        
        try:
            for removal_item_info in items_to_remove:
                try:
                    # Delete the .md file
                    if os.path.exists(removal_item_info['data']['file_path']):
                        os.remove(removal_item_info['data']['file_path'])
                        print(f"DEBUG: Deleted file {removal_item_info['data']['file_path']}")
                    
                    # Remove from items_data
                    self.dashboard_items_data = [retained_dashboard_item_data for retained_dashboard_item_data in self.dashboard_items_data if retained_dashboard_item_data['name'] != removal_item_info['name']]
                    
                    # Remove from treeview
                    self.dashboard_treeview.delete(removal_item_info['id'])
                    
                    # Clear current item if it was one of the deleted ones
                    if self.current_item_data and self.current_item_data['name'] == removal_item_info['name']:
                        self.current_item_data = None
                        self.current_item_label_var.set("No item selected")
                        self.item_content_text_widget.delete("1.0", tk.END)
                        for property_field_key in self.dashboard_property_fields[:4]:
                            if property_field_key in self.quick_property_vars:
                                self.quick_property_vars[property_field_key].set("")
                    
                    removed_item_count += 1
                    removed_item_names.append(removal_item_info['name'])
                    print(f"DEBUG: Successfully removed item {removal_item_info['name']}")
                    
                except Exception as item_removal_error:
                    print(f"ERROR: Failed to remove {removal_item_info['name']}: {item_removal_error}")
                    messagebox.showerror("Error", f"Failed to remove {removal_item_info['name']}: {str(item_removal_error)}")
            
            # Update status
            if removed_item_count == 1:
                self.dashboard_status_message_var.set(f"Removed item: {removed_item_names[0]}")
            else:
                self.dashboard_status_message_var.set(f"Removed {removed_item_count} items: {', '.join(removed_item_names)}")
                
        except Exception as bulk_item_removal_error:
            print(f"ERROR: Exception during bulk removal: {bulk_item_removal_error}")
            messagebox.showerror("Error", f"Failed to remove items: {str(bulk_item_removal_error)}")
            
    #endregion

    #region UPDATE
    def batch_update_dialog(self):
        """Open dialog for batch updating selected items"""
        if not self.selected_dashboard_item_ids:
            messagebox.showwarning("Warning", "No items selected for batch update")
            return
            
        # Create batch update dialog
        batch_update_dialog_widget = tk.Toplevel(self)
        batch_update_dialog_widget.title("Batch Update")
        batch_update_dialog_widget.geometry("400x300")
        batch_update_dialog_widget.configure(bg="black")
        
        # Apply dark theme to dialog
        batch_update_dialog_style = ttk.Style()
        batch_update_dialog_style.configure("Dialog.TLabel", background="black", foreground="white")
        batch_update_dialog_style.configure("Dialog.TFrame", background="black")
        
        ttk.Label(batch_update_dialog_widget, text=f"Update {len(self.selected_dashboard_item_ids)} selected items:", 
                 style="Dialog.TLabel").pack(pady=10)
        
        # Fields to update
        batch_update_field_vars = {}
        for property_field_key in self.dashboard_property_fields:
            batch_update_field_frame = ttk.Frame(batch_update_dialog_widget, style="Dialog.TFrame")
            batch_update_field_frame.pack(fill=tk.X, padx=20, pady=2)
            
            batch_update_value_var = tk.StringVar()
            batch_update_enabled_var = tk.BooleanVar()
            
            ttk.Checkbutton(batch_update_field_frame, text=property_field_key, variable=batch_update_enabled_var, 
                           style="Dialog.TCheckbutton").pack(side=tk.LEFT)
            ttk.Entry(batch_update_field_frame, textvariable=batch_update_value_var, width=20).pack(side=tk.RIGHT)
            
            batch_update_field_vars[property_field_key] = (batch_update_enabled_var, batch_update_value_var)
            
        # Buttons
        batch_update_button_frame = ttk.Frame(batch_update_dialog_widget, style="Dialog.TFrame")
        batch_update_button_frame.pack(pady=20)
        
        def apply_batch_update():
            self.apply_batch_update(batch_update_field_vars)
            batch_update_dialog_widget.destroy()
            
        ttk.Button(batch_update_button_frame, text="Apply", command=apply_batch_update).pack(side=tk.LEFT, padx=5)
        ttk.Button(batch_update_button_frame, text="Cancel", command=batch_update_dialog_widget.destroy).pack(side=tk.LEFT, padx=5)
        
    def apply_batch_update(self, batch_update_field_vars):
        """Apply batch updates to selected items"""
        updated_item_count = 0
        
        for treeview_item_id in self.selected_dashboard_item_ids:
            treeview_row_values = self.dashboard_treeview.item(treeview_item_id)["values"]
            dashboard_item_name = treeview_row_values[1]
            
            # Find the item data
            dashboard_item_data = next((dashboard_item_data_candidate for dashboard_item_data_candidate in self.dashboard_items_data if dashboard_item_data_candidate['name'] == dashboard_item_name), None)
            if not dashboard_item_data:
                continue
                
            # Apply updates
            for property_field_key, (batch_update_enabled_var, batch_update_value_var) in batch_update_field_vars.items():
                if batch_update_enabled_var.get():  # Field is selected for update
                    new_property_value = batch_update_value_var.get()
                    dashboard_item_data['property'][property_field_key] = new_property_value
                    
            # Save the item
            try:
                self.save_item_to_disk(dashboard_item_data)
                updated_item_count += 1
            except Exception as batch_update_error:
                print(f"Error updating {dashboard_item_name}: {batch_update_error}")
                
        # Refresh the display
        self.refresh_treeview()
        self.dashboard_status_message_var.set(f"Updated {updated_item_count} items")
        
    def save_item_to_disk(self, dashboard_item_data):
        """Save an item's data to its .md file"""
        print(f"DEBUG: save_item_to_disk called for item: {dashboard_item_data.get('name', 'UNKNOWN')}")
        print(f"DEBUG: item_data keys: {list(dashboard_item_data.keys())}")
        
        output_markdown_content_lines = []
        
        # Add property
        for property_field_key in self.dashboard_property_fields:
            if property_field_key in dashboard_item_data['property'] and dashboard_item_data['property'][property_field_key]:
                output_markdown_content_lines.append(f"{property_field_key}::{dashboard_item_data['property'][property_field_key]}")
                print(f"DEBUG: Added property {property_field_key}::{dashboard_item_data['property'][property_field_key]}")
                
        # Add blank line and main content
        if output_markdown_content_lines:
            output_markdown_content_lines.append("")
            
        # Extract main content (non-property part)
        if 'content' in dashboard_item_data and dashboard_item_data['content']:
            output_markdown_content_lines.append(dashboard_item_data['content'])
            
        # Write to file
        with open(dashboard_item_data['file_path'], 'w', encoding='utf-8') as markdown_file_handle:
            markdown_file_handle.write('\n'.join(output_markdown_content_lines))
            
        # Update modification time
        current_timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        dashboard_item_data['property']['DATEMODIFIED'] = current_timestamp
        
    def refresh_data(self):
        """Refresh data from disk"""
        if self.dashboard_project_folder_path:
            self.scan_project_items()
            self.refresh_treeview()
            self.dashboard_status_message_var.set(f"Refreshed {len(self.dashboard_items_data)} items")

    #endregion
#endregion

#region MAIN
def main():
    project_status_dashboard_app = ProjectStatusDashboard()
    project_status_dashboard_app.mainloop()

if __name__ == "__main__":
    main()
#endregion
