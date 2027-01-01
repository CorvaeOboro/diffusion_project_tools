"""Manual diagnostic: compare this tool's extraction against the standalone
IMAGE_civitai_prompt tool over the synthetic civitai fixtures (made-up content,
locally generated). Paths are repo-relative."""
import os, sys
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_ROOT = os.path.dirname(os.path.dirname(TESTS_DIR))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
sys.path.insert(0, os.path.join(TOOLS_ROOT, "IMAGE_civitai_prompt"))
sys.path.insert(0, TESTS_DIR)
import image_text_prompt_tools as m
import IMAGE_civitai_prompt as civ
import civitai_fixture_builder as fixture_builder

fixtures_dir = os.path.join(TESTS_DIR, "fixtures")
fixture_builder.ensure_synthetic_fixtures(fixtures_dir)

for fn in sorted(os.listdir(fixtures_dir)):
    if not fn.lower().endswith(".jpg"):
        continue
    p = os.path.join(fixtures_dir, fn)
    print("="*60)
    print(fn)
    mine = m.extract_image_generation_data(p)
    theirs = civ.analyze_civitai_image(p)
    tp = theirs["parsed"]["prompt_text"]
    tn = theirs["parsed"]["negative_prompt"]
    print(f"  civitai tool : prompt={len(tp)}ch neg={len(tn)}ch")
    print(f"  this tool    : prompt={len(mine['prompt'])}ch neg={len(mine['negative_prompt'])}ch")
    print(f"  prompt match : {mine['prompt'] == tp}")
    if mine['prompt'] != tp:
        print(f"  mine starts  : {mine['prompt'][:100]!r}")
        print(f"  theirs starts: {tp[:100]!r}")
        print(f"  mine ends    : {mine['prompt'][-100:]!r}")
        print(f"  theirs ends  : {tp[-100:]!r}")
