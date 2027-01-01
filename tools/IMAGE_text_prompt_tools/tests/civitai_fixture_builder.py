"""
Synthetic civitai-style jpeg fixture builder.

Builds two fully made-up jpeg fixtures that reproduce the metadata structure of
civitai download images, so tests never depend on real downloaded files:

- synthetic_newer_c2pa.jpg : UTF-16BE EXIF UserComment with the full civitai
  layout (title line, prompt, negative, params tail, Civitai resources array,
  Civitai metadata json) plus fake c2pa bytes (com.civitai.info assertion with
  a CBOR engine/jobId map) embedded in the file.
- synthetic_older_plain.jpg : same UserComment structure but no c2pa bytes;
  the job uuid lives in the EXIF Software tag instead, like older downloads.

All content is invented: made-up titles, prompts, model names, seeds, uuids.
Tests import the DEMO_* constants so assertions stay in sync with the fixtures.

Usage: import and call ensure_synthetic_fixtures(fixtures_dir) - it writes the
two jpgs only when missing and returns their paths.
"""
import json
import os

from PIL import Image

EXIF_IFD_POINTER_TAG = 0x8769
EXIF_USERCOMMENT_TAG = 0x9286
EXIF_SOFTWARE_TAG = 0x0131

NEWER_FIXTURE_FILENAME = "synthetic_newer_c2pa.jpg"
OLDER_FIXTURE_FILENAME = "synthetic_older_plain.jpg"

# ---- newer fixture content (made up) ----
DEMO_NEWER_TITLE_LINE = "DEMO IMAGE // SYNTHETIC EXAMPLE"
DEMO_NEWER_FRAGMENTS = [
    "finest example in history",
    "demo castle courtyard",
    "crisp synthetic linework",
    "dem0style",
]
DEMO_NEWER_SEED = 1234567890
DEMO_NEWER_STEPS = 15
DEMO_NEWER_JOB_UUID = "11111111-1111-4111-8111-111111111111"
DEMO_NEWER_ECOSYSTEM = "DemoEcosystem"
DEMO_NEWER_SIZE = "1152x2048"
DEMO_NEWER_IMAGE_WIDTH = 64
DEMO_NEWER_IMAGE_HEIGHT = 96

# ---- older fixture content (made up) ----
DEMO_OLDER_SPACED_TITLE = "E X A M P L E"
DEMO_OLDER_FRAGMENT = "OPEN MEADOW"
DEMO_OLDER_SEED = 987654321
DEMO_OLDER_STEPS = 20
DEMO_OLDER_JOB_UUID = "22222222-2222-4222-8222-222222222222"
DEMO_OLDER_SIZE = "2048x864"
DEMO_OLDER_IMAGE_WIDTH = 96
DEMO_OLDER_IMAGE_HEIGHT = 64

# made-up resource entries: 1 checkpoint + 3 loras, one lora with weight 1.5
DEMO_RESOURCES = [
    {"type": "checkpoint", "modelVersionId": 1001, "modelName": "DemoCheckpoint",
     "modelVersionName": "v1"},
    {"type": "lora", "modelVersionId": 1002, "modelName": "ExampleLoraAlpha",
     "modelVersionName": "v1", "weight": 1.0},
    {"type": "lora", "modelVersionId": 1003, "modelName": "ExampleLoraBeta",
     "modelVersionName": "v2", "weight": 1.5},
    {"type": "lora", "modelVersionId": 1004, "modelName": "ExampleLoraGamma",
     "modelVersionName": "v1", "weight": 0.7},
]
DEMO_OLDER_RESOURCES = [
    {"type": "checkpoint", "modelVersionId": 2001, "modelName": "SampleCheckpoint",
     "modelVersionName": "v3"},
    {"type": "lora", "modelVersionId": 2002, "modelName": "SampleLoraOne",
     "modelVersionName": "v1", "weight": 0.8},
    {"type": "lora", "modelVersionId": 2003, "modelName": "SampleLoraTwo",
     "modelVersionName": "v1", "weight": 1.0},
]


def build_demo_prompt_text(fragment_list, target_length):
    """Compose a long made-up scene-description prompt containing every fragment."""
    scene_sentences = [
        "a wide establishing shot of the demo castle courtyard at dusk",
        "torchlight reflecting on wet cobblestones",
        "finest example in history of the demo genre",
        "banners hanging from the ramparts",
        "crisp synthetic linework, detailed ink hatching",
        "a lone figure crossing the square",
        "mist rolling in from the demo river",
        "ornate example armor with filigree",
        "dramatic clouds over the towers",
        "dem0style, cinematic composition",
    ]
    prompt_parts = []
    while len(", ".join(prompt_parts)) < target_length:
        for sentence in scene_sentences:
            prompt_parts.append(sentence)
            if len(", ".join(prompt_parts)) >= target_length:
                break
    composed_prompt = ", ".join(prompt_parts)
    for fragment in fragment_list:
        if fragment not in composed_prompt:
            composed_prompt = fragment + ", " + composed_prompt
    return composed_prompt


def build_civitai_usercomment_text(title_line, prompt_body, negative_text, steps, seed,
                                   size_text, resources_list, ecosystem_name):
    """Assemble the full civitai-style UserComment text with both json tails."""
    params_line = (
        f"Steps: {steps}, Sampler: euler, CFG scale: 2, Seed: {seed}, Size: {size_text}, "
        "Created Date: 2026-01-02T00:00:00Z"
    )
    metadata_json = {
        "workflow": "txt2img",
        "ecosystem": ecosystem_name,
        "cfgScale": 2,
        "steps": steps,
        "prompt": prompt_body,
        "negativePrompt": negative_text,
        "seed": seed,
        "resources": [
            {"modelVersionId": entry["modelVersionId"], "type": entry["type"],
             "strength": entry.get("weight", 1)}
            for entry in resources_list
        ],
    }
    return (
        f"{title_line}\n"
        "A made-up description paragraph for the synthetic fixture.\n"
        "\n"
        f"{prompt_body}\n"
        f"Negative prompt: {negative_text}\n"
        f"{params_line}, "
        f"Civitai resources: {json.dumps(resources_list)}, "
        f"Civitai metadata: {json.dumps(metadata_json)}"
    )


def encode_usercomment_utf16(comment_text):
    return b"UNICODE\x00" + comment_text.encode("utf-16-be")


def build_fake_c2pa_bytes(job_uuid):
    """Minimal bytes the c2pa scanner keys on: the assertion label, then a CBOR
    map laid out exactly like the real com.civitai.info assertion
    (map header byte, then text(6) 'engine', text(21) value, text(5) 'jobId',
    text(36) uuid)."""
    engine_value = b"civitai/comfyImageGen"
    assert len(engine_value) == 21
    uuid_bytes = job_uuid.encode("ascii")
    assert len(uuid_bytes) == 36
    cbor_map = (
        b"\xa2"
        + b"\x66engine"
        + b"\x75" + engine_value
        + b"\x65jobId"
        + b"\x78\x24" + uuid_bytes
    )
    return b"\x00\x00com.civitai.info\x00\x00" + cbor_map


def write_civitai_style_jpeg(output_path, usercomment_text, image_size, software_tag="",
                             embed_c2pa_uuid=""):
    """Write a jpeg with the civitai-style EXIF UserComment. Optionally embeds the
    Software tag and/or fake c2pa bytes (appended inside the header region)."""
    width, height = image_size
    fixture_image = Image.new("RGB", (width, height), (40, 50, 70))
    fixture_exif = Image.Exif()
    if software_tag:
        fixture_exif[EXIF_SOFTWARE_TAG] = software_tag
    fixture_exif[EXIF_IFD_POINTER_TAG] = {
        EXIF_USERCOMMENT_TAG: encode_usercomment_utf16(usercomment_text)
    }
    fixture_image.save(output_path, "JPEG", exif=fixture_exif, quality=95)
    if embed_c2pa_uuid:
        with open(output_path, "ab") as jpeg_file_handle:
            jpeg_file_handle.write(build_fake_c2pa_bytes(embed_c2pa_uuid))


def ensure_synthetic_fixtures(fixtures_dir):
    """Write both synthetic fixtures into fixtures_dir when missing.
    Returns (newer_path, older_path)."""
    os.makedirs(fixtures_dir, exist_ok=True)
    newer_path = os.path.join(fixtures_dir, NEWER_FIXTURE_FILENAME)
    older_path = os.path.join(fixtures_dir, OLDER_FIXTURE_FILENAME)

    if not os.path.isfile(newer_path):
        newer_prompt_body = build_demo_prompt_text(DEMO_NEWER_FRAGMENTS, 3050)
        newer_comment = build_civitai_usercomment_text(
            DEMO_NEWER_TITLE_LINE, newer_prompt_body, "blurry, low quality, watermark",
            DEMO_NEWER_STEPS, DEMO_NEWER_SEED, DEMO_NEWER_SIZE,
            DEMO_RESOURCES, DEMO_NEWER_ECOSYSTEM)
        write_civitai_style_jpeg(
            newer_path, newer_comment,
            (DEMO_NEWER_IMAGE_WIDTH, DEMO_NEWER_IMAGE_HEIGHT),
            embed_c2pa_uuid=DEMO_NEWER_JOB_UUID)

    if not os.path.isfile(older_path):
        older_prompt_body = (
            DEMO_OLDER_SPACED_TITLE + "\n"
            + build_demo_prompt_text([DEMO_OLDER_FRAGMENT], 3200)
        )
        older_comment = build_civitai_usercomment_text(
            DEMO_OLDER_SPACED_TITLE, older_prompt_body, "blurry, low quality",
            DEMO_OLDER_STEPS, DEMO_OLDER_SEED, DEMO_OLDER_SIZE,
            DEMO_OLDER_RESOURCES, "PlainEcosystem")
        write_civitai_style_jpeg(
            older_path, older_comment,
            (DEMO_OLDER_IMAGE_WIDTH, DEMO_OLDER_IMAGE_HEIGHT),
            software_tag=DEMO_OLDER_JOB_UUID)

    return newer_path, older_path


if __name__ == "__main__":
    output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
    newer_fixture, older_fixture = ensure_synthetic_fixtures(output_dir)
    print(f"newer fixture: {newer_fixture} ({os.path.getsize(newer_fixture)} bytes)")
    print(f"older fixture: {older_fixture} ({os.path.getsize(older_fixture)} bytes)")
