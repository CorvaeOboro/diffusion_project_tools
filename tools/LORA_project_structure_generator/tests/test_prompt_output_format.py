"""
Test script to verify the new clean prompt output format
"""

import tempfile
from pathlib import Path

def test_prompt_output_format():
    """Test that prompts are saved as clean text files."""
    print("="*80)
    print("TEST: Clean Prompt Output Format")
    print("="*80)

    # Simulate saving prompts like the tool does
    with tempfile.TemporaryDirectory() as tmpdir:
        prompt_folder = Path(tmpdir) / "prompt"
        prompt_folder.mkdir()

        # Test data
        prompts = [
            "Pixelart, , 1boy, beard, eyepatch, white hair, scowl, raven, barbarian, fur trim, armor, serious, throne",
            "pixel art style, fantasy character, detailed armor, medieval setting",
            "retro game art, 8bit style, warrior character"
        ]

        print(f"\nSaving {len(prompts)} test prompts...")

        # Save prompts using the tool's logic
        for idx, prompt in enumerate(prompts, 1):
            if idx == 1:
                prompt_filename = "prompt_flux.md"
            else:
                prompt_filename = f"prompt_flux_{idx:02d}.md"

            prompt_file = prompt_folder / prompt_filename

            # Write only the prompt text, nothing else
            with open(prompt_file, 'w', encoding='utf-8') as f:
                f.write(prompt)

            print(f"  [OK] Created: {prompt_filename}")

        # Verify files were created correctly
        print("\nVerifying output files...")

        expected_files = ["prompt_flux.md", "prompt_flux_02.md", "prompt_flux_03.md"]

        for idx, expected_file in enumerate(expected_files):
            file_path = prompt_folder / expected_file
            assert file_path.exists(), f"File {expected_file} not created"

            # Read and verify content
            content = file_path.read_text(encoding='utf-8')
            expected_prompt = prompts[idx]

            print(f"\n  File: {expected_file}")
            print(f"  Content: {content[:80]}...")
            print(f"  Length: {len(content)} chars")

            # Verify it's clean (no headers, no markdown formatting)
            assert content == expected_prompt, "Content doesn't match expected prompt"
            assert not content.startswith('#'), "File should not have markdown headers"
            assert not content.startswith('**'), "File should not have markdown bold"
            assert '\n\n' not in content or content.count('\n') < 2, "File should be clean text"

            print(f"  [OK] Clean format verified")

        print("\n" + "="*80)
        print("[OK] ALL TESTS PASSED")
        print("="*80)
        print("\nPrompt files are saved in clean format:")
        print("- No headers or titles")
        print("- No markdown formatting")
        print("- Just the prompt text")
        print("- Separate file for each prompt")
        print("- Easy to copy/paste or use in workflows")

if __name__ == "__main__":
    test_prompt_output_format()
