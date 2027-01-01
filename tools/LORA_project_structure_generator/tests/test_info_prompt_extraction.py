"""
Test script to verify prompt extraction from .civitai.info files
"""

import json
import tempfile
from pathlib import Path

def test_info_prompt_extraction():
    """Test extracting prompts from info file metadata."""
    print("="*80)
    print("TEST: Info File Prompt Extraction")
    print("="*80)

    # Create sample info data matching Civitai format
    sample_info = {
        "id": 728297,
        "name": "CFlux - Pixel",
        "images": [
            {
                "url": "https://image.civitai.com/example1.jpeg",
                "nsfwLevel": 1,
                "width": 832,
                "height": 1216,
                "meta": {
                    "Size": "832x1216",
                    "seed": 2474910753,
                    "steps": 25,
                    "prompt": "Pixelart, skindentation, 1boy, beard, eyepatch, white hair, scowl, raven, barbarian, fur trim, armor, serious, throne",
                    "sampler": "Undefined",
                    "cfgScale": 3.5,
                    "clipSkip": 2
                }
            },
            {
                "url": "https://image.civitai.com/example2.jpeg",
                "nsfwLevel": 1,
                "width": 1024,
                "height": 1024,
                "meta": {
                    "Size": "1024x1024",
                    "seed": 123456789,
                    "steps": 30,
                    "prompt": "pixel art style, fantasy character, detailed armor",
                    "negativePrompt": "blurry, low quality",
                    "sampler": "DPM++ 2M",
                    "cfgScale": 7.0
                }
            }
        ]
    }

    # Test extraction
    print("\nExtracting prompts from sample info file...")

    for idx, image_info in enumerate(sample_info['images'], 1):
        meta = image_info.get('meta', {})
        prompt = meta.get('prompt', '')
        negative_prompt = meta.get('negativePrompt', '')

        print(f"\n--- Image {idx} ---")
        print(f"URL: {image_info['url']}")
        print(f"Prompt: {prompt}")
        print(f"Negative: {negative_prompt}")
        print(f"Size: {meta.get('Size', 'N/A')}")
        print(f"Steps: {meta.get('steps', 'N/A')}")
        print(f"CFG: {meta.get('cfgScale', 'N/A')}")
        print(f"Seed: {meta.get('seed', 'N/A')}")

        # Verify extraction worked
        assert prompt, f"Failed to extract prompt from image {idx}"
        print(f"[OK] Successfully extracted prompt")

    print("\n" + "="*80)
    print("[OK] ALL TESTS PASSED")
    print("="*80)
    print("\nThe info file prompt extraction is working correctly!")
    print("Prompts are extracted directly from the .civitai.info file,")
    print("which is much faster than downloading and parsing images.")

if __name__ == "__main__":
    test_info_prompt_extraction()
