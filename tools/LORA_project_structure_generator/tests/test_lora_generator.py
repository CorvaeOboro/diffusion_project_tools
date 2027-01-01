"""
Quick test script for lora_project_structure_generator.py
Tests core functions without GUI
"""

import json
import tempfile
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Import the functions we want to test
from lora_project_structure_generator import (
    find_lora_structure_model_files,
    load_lora_structure_info_file,
    extract_lora_structure_prompt_from_image,
    parse_lora_structure_parameters_string,
    LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE
)

def test_parse_parameters():
    """Test parameter string parsing."""
    print("\n" + "="*80)
    print("TEST: Parameter String Parsing")
    print("="*80)

    test_params = """beautiful landscape, detailed, high quality
Negative prompt: blurry, low quality
Steps: 20, Sampler: DPM++ 2M Karras, CFG scale: 7"""

    prompt, negative = parse_lora_structure_parameters_string(test_params)

    print(f"Input: {test_params[:80]}...")
    print(f"\nExtracted Prompt: {prompt}")
    print(f"Extracted Negative: {negative}")

    assert "beautiful landscape" in prompt
    assert "blurry" in negative
    print("\n[OK] Parameter parsing test PASSED")

def test_find_lora_files():
    """Test LoRA file finding."""
    print("\n" + "="*80)
    print("TEST: Find LoRA Files")
    print("="*80)

    # Create temp directory with test files
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create test files
        test_files = [
            "model1.safetensors",
            "model2.pt",
            "model3.ckpt",
            "not_a_model.txt"
        ]

        for filename in test_files:
            Path(tmpdir, filename).touch()

        # Find LoRA files
        found_files = find_lora_structure_model_files(tmpdir)
        found_names = [f.name for f in found_files]

        print(f"Created test files: {test_files}")
        print(f"Found LoRA files: {found_names}")

        assert len(found_files) == 3
        assert "model1.safetensors" in found_names
        assert "model2.pt" in found_names
        assert "model3.ckpt" in found_names
        assert "not_a_model.txt" not in found_names

        print("\n[OK] File finding test PASSED")

def test_load_info_file():
    """Test info file loading with both naming conventions."""
    print("\n" + "="*80)
    print("TEST: Load Info File (Both Naming Conventions)")
    print("="*80)

    with tempfile.TemporaryDirectory() as tmpdir:
        # Test 1: Base name convention (filename.civitai.info)
        print("\n  Test 1: Base name convention (CFlux_-_Pixel.civitai.info)")
        lora_path1 = Path(tmpdir, "CFlux_-_Pixel.safetensors")
        lora_path1.touch()

        info_path1 = Path(tmpdir, "CFlux_-_Pixel.civitai.info")
        test_data1 = {
            "id": 12345,
            "name": "CFlux Pixel",
            "images": [
                {"url": "https://example.com/image1.png"}
            ]
        }

        with open(info_path1, 'w') as f:
            json.dump(test_data1, f)

        loaded_data1 = load_lora_structure_info_file(lora_path1)

        print(f"  LoRA: {lora_path1.name}")
        print(f"  Info: {info_path1.name}")
        print(f"  Loaded: {loaded_data1 is not None}")

        assert loaded_data1 is not None
        assert loaded_data1["id"] == 12345
        print("  [OK] Base name convention works")

        # Test 2: Full name convention (filename.safetensors.civitai.info)
        print("\n  Test 2: Full name convention (test_model.safetensors.civitai.info)")
        lora_path2 = Path(tmpdir, "test_model.safetensors")
        lora_path2.touch()

        info_path2 = Path(tmpdir, "test_model.safetensors.civitai.info")
        test_data2 = {
            "id": 67890,
            "name": "Test Model",
            "images": [
                {"url": "https://example.com/image2.png"}
            ]
        }

        with open(info_path2, 'w') as f:
            json.dump(test_data2, f)

        loaded_data2 = load_lora_structure_info_file(lora_path2)

        print(f"  LoRA: {lora_path2.name}")
        print(f"  Info: {info_path2.name}")
        print(f"  Loaded: {loaded_data2 is not None}")

        assert loaded_data2 is not None
        assert loaded_data2["id"] == 67890
        print("  [OK] Full name convention works")

        print("\n[OK] Info file loading test PASSED (both conventions)")

def test_sd_parsers_availability():
    """Test sd-parsers availability."""
    print("\n" + "="*80)
    print("TEST: sd-parsers Availability")
    print("="*80)

    print(f"sd-parsers available: {LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE}")

    if LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE:
        print("[OK] sd-parsers is installed - full prompt extraction available")
    else:
        print("(!) sd-parsers not installed - using fallback methods only")
        print("  Install with: pip install sd-parsers")

def run_all_tests():
    """Run all tests."""
    print("\n" + "="*80)
    print("LORA PROJECT GENERATOR - UNIT TESTS")
    print("="*80)

    try:
        test_sd_parsers_availability()
        test_parse_parameters()
        test_find_lora_files()
        test_load_info_file()

        print("\n" + "="*80)
        print("ALL TESTS PASSED [OK]")
        print("="*80)
        print("\nThe tool is ready to use!")
        print("Run: python tools/LORA_project_structure_generator/lora_project_structure_generator.py")

    except AssertionError as e:
        print(f"\n[X] TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
    except Exception as e:
        print(f"\n[X] ERROR: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    run_all_tests()
