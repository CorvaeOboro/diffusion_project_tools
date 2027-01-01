# Tests - project_status_dashboard

## Overview
Unit tests for `tools/project_status_dashboard.py`, covering folder exclusion logic, MD file parsing with double-colon property syntax, default MD content generation, dashboard constants, frontmatter metadata, and region structure.

## Test Files
- `test_project_status_dashboard.py` - 34 tests covering constants, should_exclude_folder pattern matching, parse_md_content property extraction, create_default_md_content structure, frontmatter metadata, and region structure

## Running
```bash
python -m pytest tools/PROJECT_status_dashboard/tests -v
```
