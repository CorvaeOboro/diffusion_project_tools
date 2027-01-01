"""
Shared pytest fixtures for IMAGE_civitai_prompt tests.
"""
import os
import sys

# Add the tool directory to sys.path so direct imports work
TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)

REF_DIR = os.path.join(TOOL_DIR, "ref")
