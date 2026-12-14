"""
Static checks on VIDEO_cursor_removal.py source that guard against rename accidents:
library attributes that don't exist (np.aligned_stack), instance attributes read but
never assigned, keyword arguments a function doesn't accept, corrupted Tk option strings
(anchor="placed_widget"), and the #region style rules.
"""
import ast
import inspect
import os
import re
import tkinter
from tkinter import filedialog, messagebox, ttk

import cv2
import numpy as np
import pytest

import VIDEO_cursor_removal as cursor_removal_module

SOURCE_PATH = cursor_removal_module.__file__
with open(SOURCE_PATH, encoding="utf-8") as source_file:
    SOURCE_TEXT = source_file.read()
SOURCE_TREE = ast.parse(SOURCE_TEXT)

EXTERNAL_MODULES = {
    "np": np, "cv2": cv2, "os": os, "tk": tkinter, "ttk": ttk, "filedialog": filedialog, "messagebox": messagebox,
    "json": __import__("json"), "time": __import__("time"), "glob": __import__("glob"), "sys": __import__("sys"),
    "threading": __import__("threading"), "queue": __import__("queue"), "hashlib": __import__("hashlib"),
    "tempfile": __import__("tempfile"), "traceback": __import__("traceback"),
}
VALID_TK_ANCHORS = {"n", "ne", "e", "se", "s", "sw", "w", "nw", "center"}


def dotted_attribute_chain(attribute_node):
    """np.linalg.eig -> ['np', 'linalg', 'eig'] (None if not rooted at a plain name)."""
    chain_parts = []
    while isinstance(attribute_node, ast.Attribute):
        chain_parts.append(attribute_node.attr)
        attribute_node = attribute_node.value
    if not isinstance(attribute_node, ast.Name):
        return None
    chain_parts.append(attribute_node.id)
    return chain_parts[::-1]


def hasattr_guarded_names():
    """Attribute names the code probes with hasattr(...) - optional by design (cv2.cuda, cv2.legacy...)."""
    return {call_node.args[1].value for call_node in ast.walk(SOURCE_TREE)
            if isinstance(call_node, ast.Call) and getattr(call_node.func, "id", None) == "hasattr"
            and len(call_node.args) == 2 and isinstance(call_node.args[1], ast.Constant)}


def test_external_module_attributes_exist():
    optional_names = hasattr_guarded_names() | {"startfile"}
    missing_attributes = []
    for attribute_node in ast.walk(SOURCE_TREE):
        if not isinstance(attribute_node, ast.Attribute) or isinstance(getattr(attribute_node, "ctx", None), ast.Store):
            continue
        chain_parts = dotted_attribute_chain(attribute_node)
        if not chain_parts or chain_parts[0] not in EXTERNAL_MODULES:
            continue
        resolved_object = EXTERNAL_MODULES[chain_parts[0]]
        for part_name in chain_parts[1:]:
            if part_name in optional_names:
                break
            if not hasattr(resolved_object, part_name):
                missing_attributes.append(f"line {attribute_node.lineno}: {'.'.join(chain_parts)}")
                break
            resolved_object = getattr(resolved_object, part_name)
    assert not missing_attributes, "\n".join(sorted(set(missing_attributes)))


@pytest.mark.parametrize("class_node", [node for node in SOURCE_TREE.body if isinstance(node, ast.ClassDef)],
                         ids=lambda class_node: class_node.name)
def test_instance_attributes_read_are_defined(class_node):
    runtime_class = getattr(cursor_removal_module, class_node.name)
    assigned_names, read_names = set(), {}
    for node in ast.walk(class_node):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
            if isinstance(node.ctx, ast.Store):
                assigned_names.add(node.attr)
            else:
                read_names.setdefault(node.attr, node.lineno)
    undefined_reads = [f"line {line_number}: self.{attribute_name}" for attribute_name, line_number in read_names.items()
                       if attribute_name not in assigned_names and not hasattr(runtime_class, attribute_name)]
    assert not undefined_reads, "\n".join(sorted(undefined_reads))


def module_and_method_signatures():
    """Callable name -> inspect.Signature for module functions and every class method."""
    signatures_by_name = {}
    for member_name, member_object in vars(cursor_removal_module).items():
        if inspect.isfunction(member_object) and member_object.__module__ == cursor_removal_module.__name__:
            signatures_by_name[member_name] = inspect.signature(member_object)
        elif inspect.isclass(member_object) and member_object.__module__ == cursor_removal_module.__name__:
            signatures_by_name[member_name] = inspect.signature(member_object.__init__)
            for method_name, method_object in vars(member_object).items():
                if inspect.isfunction(method_object):
                    signatures_by_name.setdefault(method_name, inspect.signature(method_object))
    return signatures_by_name


def test_keyword_arguments_match_local_signatures():
    """Calls to this module's own functions/methods only use keywords those functions accept."""
    signatures_by_name = module_and_method_signatures()
    bad_keyword_calls = []
    for call_node in ast.walk(SOURCE_TREE):
        if not isinstance(call_node, ast.Call) or not call_node.keywords:
            continue
        called_function = call_node.func
        if isinstance(called_function, ast.Name):
            callee_name = called_function.id
        elif isinstance(called_function, ast.Attribute) and isinstance(called_function.value, ast.Name) and called_function.value.id == "self":
            callee_name = called_function.attr
        else:
            continue
        callee_signature = signatures_by_name.get(callee_name)
        if callee_signature is None or any(parameter.kind is parameter.VAR_KEYWORD for parameter in callee_signature.parameters.values()):
            continue
        for keyword_node in call_node.keywords:
            if keyword_node.arg is not None and keyword_node.arg not in callee_signature.parameters:
                bad_keyword_calls.append(f"line {call_node.lineno}: {callee_name}({keyword_node.arg}=...)")
    assert not bad_keyword_calls, "\n".join(bad_keyword_calls)


def test_tk_option_strings_are_valid():
    invalid_options = []
    for keyword_node in (node for node in ast.walk(SOURCE_TREE) if isinstance(node, ast.keyword)):
        if not isinstance(keyword_node.value, ast.Constant) or not isinstance(keyword_node.value.value, str):
            continue
        option_value = keyword_node.value.value
        if keyword_node.arg == "anchor" and option_value not in VALID_TK_ANCHORS:
            invalid_options.append(f"line {keyword_node.value.lineno}: anchor={option_value!r}")
        if keyword_node.arg == "sticky" and not set(option_value) <= set("nsew"):
            invalid_options.append(f"line {keyword_node.value.lineno}: sticky={option_value!r}")
    assert not invalid_options, "\n".join(invalid_options)


def test_timeline_lane_keys_are_all_drawn():
    """_draw_timeline must build a frame set for every TIMELINE_LANES key."""
    draw_method_source = inspect.getsource(cursor_removal_module.VideoCursorRemovalApp._draw_timeline)
    for lane_key, _, _ in cursor_removal_module.TIMELINE_LANES:
        assert f'"{lane_key}":' in draw_method_source, lane_key


def test_regions_are_balanced_and_follow_style():
    open_region_stack = []
    for line_number, line_text in enumerate(SOURCE_TEXT.splitlines(), 1):
        region_match = re.match(r"\s*#(region|endregion)\b\s*(\S*)", line_text)
        if not region_match:
            continue
        if region_match.group(1) == "region":
            region_name = region_match.group(2)
            assert re.fullmatch(r"[A-Z]{1,9}", region_name), f"line {line_number}: bad region name {region_name!r}"
            open_region_stack.append(region_name)
        else:
            assert open_region_stack, f"line {line_number}: #endregion without #region"
            open_region_stack.pop()
    assert not open_region_stack, f"unclosed regions: {open_region_stack}"
    assert not re.search(r"^\s*# ?(={4,}|-{4,})", SOURCE_TEXT, re.MULTILINE), "old-style banner comment found"
