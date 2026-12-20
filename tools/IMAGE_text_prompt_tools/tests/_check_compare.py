import os, sys
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
sys.path.insert(0, r"D:\CODE\SD_PROJECT_TOOLS\tools\IMAGE_civitai_prompt")
import image_text_prompt_tools as m
import IMAGE_civitai_prompt as civ

REF = r"D:\CODE\SD_PROJECT_TOOLS\tools\IMAGE_civitai_prompt\ref"
for fn in sorted(os.listdir(REF)):
    if not fn.lower().endswith(".jpg"):
        continue
    p = os.path.join(REF, fn)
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
