"""
Test script to verify LoRA tag injection functionality
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lora_project_structure_generator import ensure_lora_structure_tag_in_prompt

def test_lora_tag_injection():
    """Test that LoRA tags are properly added to prompts."""
    print("="*80)
    print("TEST: LoRA Tag Injection")
    print("="*80)

    lora_name = "Example_-_Style"

    # Test 1: Prompt without LoRA tag - should add it
    print("\n--- Test 1: Prompt without LoRA tag ---")
    prompt1 = "beautiful landscape, detailed, high quality"
    result1 = ensure_lora_structure_tag_in_prompt(prompt1, lora_name)
    print(f"Input:  {prompt1}")
    print(f"Output: {result1}")
    assert "<lora:Example_-_Style:0.8>" in result1
    assert result1.endswith("<lora:Example_-_Style:0.8>")
    print("[OK] LoRA tag added correctly")

    # Test 2: Prompt already has LoRA tag - should not duplicate
    print("\n--- Test 2: Prompt already has LoRA tag ---")
    prompt2 = "beautiful landscape, <lora:Example_-_Style:1.0>, detailed"
    result2 = ensure_lora_structure_tag_in_prompt(prompt2, lora_name)
    print(f"Input:  {prompt2}")
    print(f"Output: {result2}")
    assert result2 == prompt2
    assert result2.count("<lora:Example_-_Style:") == 1
    print("[OK] Existing LoRA tag preserved, no duplication")

    # Test 3: Empty prompt - should just add LoRA tag
    print("\n--- Test 3: Empty prompt ---")
    prompt3 = ""
    result3 = ensure_lora_structure_tag_in_prompt(prompt3, lora_name)
    print(f"Input:  '{prompt3}'")
    print(f"Output: {result3}")
    assert result3 == "<lora:Example_-_Style:0.8>"
    print("[OK] LoRA tag added to empty prompt")

    # Test 4: Prompt with different LoRA - should add this one too
    print("\n--- Test 4: Prompt with different LoRA ---")
    prompt4 = "pixel art, <lora:another_lora:0.5>, detailed"
    result4 = ensure_lora_structure_tag_in_prompt(prompt4, lora_name)
    print(f"Input:  {prompt4}")
    print(f"Output: {result4}")
    assert "<lora:Example_-_Style:0.8>" in result4
    assert "<lora:another_lora:0.5>" in result4
    assert result4.count("<lora:") == 2
    print("[OK] Additional LoRA tag added correctly")

    # Test 5: Case insensitive check
    print("\n--- Test 5: Case insensitive check ---")
    prompt5 = "beautiful art, <LORA:example_-_style:0.9>, amazing"
    result5 = ensure_lora_structure_tag_in_prompt(prompt5, lora_name)
    print(f"Input:  {prompt5}")
    print(f"Output: {result5}")
    assert result5 == prompt5  # Should not add duplicate
    print("[OK] Case insensitive detection works")

    # Test 6: LoRA name with special characters
    print("\n--- Test 6: LoRA name with special characters ---")
    special_lora = "test-lora_v2.1"
    prompt6 = "beautiful scene"
    result6 = ensure_lora_structure_tag_in_prompt(prompt6, special_lora)
    print(f"LoRA:   {special_lora}")
    print(f"Input:  {prompt6}")
    print(f"Output: {result6}")
    assert f"<lora:{special_lora}:0.8>" in result6
    print("[OK] Special characters handled correctly")

    # Test 7: Custom strength
    print("\n--- Test 7: Custom strength value ---")
    prompt7 = "test prompt"
    result7 = ensure_lora_structure_tag_in_prompt(prompt7, lora_name, default_strength=1.2)
    print(f"Input:  {prompt7}")
    print(f"Output: {result7}")
    assert "<lora:Example_-_Style:1.2>" in result7
    print("[OK] Custom strength applied correctly")

    print("\n" + "="*80)
    print("[OK] ALL TESTS PASSED")
    print("="*80)
    print("\nLoRA tag injection is working correctly!")
    print("- Adds tag when missing")
    print("- Preserves existing tags")
    print("- Handles case insensitive matching")
    print("- Works with special characters")
    print("- Supports custom strength values")

if __name__ == "__main__":
    test_lora_tag_injection()
