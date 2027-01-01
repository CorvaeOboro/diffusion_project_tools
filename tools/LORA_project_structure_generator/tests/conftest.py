"""
Shared pytest fixtures for LORA_project_structure_generator tests.
"""
import os
import sys
import pytest

# Add the tool directory to sys.path so direct imports work
TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)

@pytest.fixture
def tmp_dir(tmp_path):
    """Provides a clean temporary directory that is auto-cleaned by pytest."""
    return tmp_path
