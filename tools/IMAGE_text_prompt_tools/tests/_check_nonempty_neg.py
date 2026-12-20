import sys, os
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
import image_text_prompt_tools as m

# synthetic civitai-style usercomment WITH a multi-line negative containing
# capitalized-colon lines - the hardest realistic split case
synthetic = (
    "TITLE // TEST IMAGE\n"
    "Subject: a cat\n"
    "Composition: close-up\n"
    "Negative prompt: blurry, lowres\n"
    "Note: extra negative line with colon\n"
    "more negative text\n"
    "Steps: 15, Sampler: euler, CFG scale: 2, Seed: 42, Size: 512x512, "
    "Civitai resources: [{\"type\": \"checkpoint\", \"modelName\": \"TestModel\"}], "
    "Civitai metadata: {\"prompt\": \"TITLE // TEST IMAGE\nSubject: a cat\nComposition: close-up\", "
    "\"negativePrompt\": \"blurry, lowres\nNote: extra negative line with colon\nmore negative text\", "
    "\"seed\": 42, \"steps\": 15}"
)

parts = m._parse_civitai_usercomment_text(synthetic)
print("prompt   :", repr(parts["prompt"][:80]))
print("negative :", repr(parts["negative_prompt"]))
print("positive correct:", parts["prompt"] == "TITLE // TEST IMAGE\nSubject: a cat\nComposition: close-up")
print("negative correct:", parts["negative_prompt"] == "blurry, lowres\nNote: extra negative line with colon\nmore negative text")

# and the plain-a1111 path (no civitai json at all)
plain = (
    "a scenic landscape\nwith mountains\n"
    "Negative prompt: ugly\nWarn: multiline negative\nSteps: 20, Sampler: Euler a"
)
parsed_plain = m.parse_a1111_parameters_text(plain)
print()
print("plain a1111 positive correct:", parsed_plain["prompt"] == "a scenic landscape\nwith mountains")
print("plain a1111 negative correct:", parsed_plain["negative_prompt"] == "ugly\nWarn: multiline negative")
print("  got:", repr(parsed_plain["negative_prompt"]))
