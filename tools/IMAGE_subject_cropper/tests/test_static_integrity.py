"""
Static checks on IMAGE_subject_cropper.py: library attributes exist, local calls only use
accepted keyword arguments, Tk anchor/sticky strings are valid, and the #region style rules hold.
"""
import ast
import inspect
import os
import re
import tkinter
from tkinter import filedialog, ttk

import cv2
import numpy as np

import IMAGE_subject_cropper as subject_cropper

with open(subject_cropper.__file__, encoding="utf-8") as source_file:
    SOURCE_TEXT = source_file.read()
SOURCE_TREE = ast.parse(SOURCE_TEXT)
EXTERNAL_MODULES = {"np": np, "cv2": cv2, "os": os, "tk": tkinter, "ttk": ttk, "filedialog": filedialog,
                    "json": __import__("json"), "csv": __import__("csv"), "time": __import__("time"), "hashlib": __import__("hashlib"),
                    "threading": __import__("threading"), "queue": __import__("queue"), "argparse": __import__("argparse")}


def test_external_module_attributes_exist():
    missing_attributes = []
    for attribute_node in ast.walk(SOURCE_TREE):
        if not isinstance(attribute_node, ast.Attribute):
            continue
        chain_parts, base_node = [], attribute_node
        while isinstance(base_node, ast.Attribute):
            chain_parts.insert(0, base_node.attr)
            base_node = base_node.value
        if not isinstance(base_node, ast.Name) or base_node.id not in EXTERNAL_MODULES:
            continue
        resolved_object = EXTERNAL_MODULES[base_node.id]
        for part_name in chain_parts:
            if not hasattr(resolved_object, part_name):
                missing_attributes.append(f"line {attribute_node.lineno}: {base_node.id}.{'.'.join(chain_parts)}")
                break
            resolved_object = getattr(resolved_object, part_name)
    assert not missing_attributes, "\n".join(sorted(set(missing_attributes)))


def test_keyword_arguments_match_local_signatures():
    signatures_by_name = {}
    for member_name, member_object in vars(subject_cropper).items():
        if inspect.isfunction(member_object) and member_object.__module__ == subject_cropper.__name__:
            signatures_by_name[member_name] = inspect.signature(member_object)
        elif inspect.isclass(member_object) and member_object.__module__ == subject_cropper.__name__:
            signatures_by_name[member_name] = inspect.signature(member_object)
            for method_name, method_object in vars(member_object).items():
                if inspect.isfunction(method_object):
                    signatures_by_name.setdefault(method_name, inspect.signature(method_object))
    bad_keyword_calls = []
    for call_node in (node for node in ast.walk(SOURCE_TREE) if isinstance(node, ast.Call) and node.keywords):
        called_function = call_node.func
        callee_name = called_function.id if isinstance(called_function, ast.Name) else \
            called_function.attr if isinstance(called_function, ast.Attribute) and getattr(called_function.value, "id", None) == "self" else None
        callee_signature = signatures_by_name.get(callee_name)
        if callee_signature is None or any(parameter.kind is parameter.VAR_KEYWORD for parameter in callee_signature.parameters.values()):
            continue
        bad_keyword_calls += [f"line {call_node.lineno}: {callee_name}({keyword_node.arg}=)" for keyword_node in call_node.keywords
                              if keyword_node.arg is not None and keyword_node.arg not in callee_signature.parameters]
    assert not bad_keyword_calls, "\n".join(bad_keyword_calls)


def test_tk_option_strings_are_valid():
    invalid_options = []
    for keyword_node in (node for node in ast.walk(SOURCE_TREE) if isinstance(node, ast.keyword)):
        option_value = getattr(keyword_node.value, "value", None)
        if not isinstance(option_value, str):
            continue
        if keyword_node.arg == "anchor" and option_value not in {"n", "ne", "e", "se", "s", "sw", "w", "nw", "center"}:
            invalid_options.append(f"line {keyword_node.value.lineno}: anchor={option_value!r}")
        if keyword_node.arg == "sticky" and not set(option_value) <= set("nsew"):
            invalid_options.append(f"line {keyword_node.value.lineno}: sticky={option_value!r}")
    assert not invalid_options, "\n".join(invalid_options)


def test_regions_are_balanced_and_follow_style():
    open_region_stack = []
    for line_number, line_text in enumerate(SOURCE_TEXT.splitlines(), 1):
        region_match = re.match(r"\s*#(region|endregion)\b\s*(\S*)", line_text)
        if not region_match:
            continue
        if region_match.group(1) == "region":
            assert re.fullmatch(r"[A-Z]{1,9}", region_match.group(2)), f"line {line_number}: bad region name"
            open_region_stack.append(region_match.group(2))
        else:
            assert open_region_stack, f"line {line_number}: #endregion without #region"
            open_region_stack.pop()
    assert not open_region_stack, f"unclosed regions: {open_region_stack}"


def test_feature_tables_are_consistent():
    assert set(subject_cropper.HEURISTIC_FEATURE_WEIGHTS) <= set(subject_cropper.FEATURE_NAMES)
    assert len(set(subject_cropper.FEATURE_NAMES)) == len(subject_cropper.FEATURE_NAMES)
