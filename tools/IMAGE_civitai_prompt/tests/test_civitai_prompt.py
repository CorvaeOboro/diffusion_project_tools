"""
Tests for IMAGE_civitai_prompt.py - extraction/decoding/parsing logic against
synthetic civitai-style jpeg fixtures (fully made-up content, generated locally
by civitai_fixture_builder) plus synthetic edge cases.
"""
import os

import IMAGE_civitai_prompt as civitai_module
import civitai_fixture_builder as fixture_builder

FIXTURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
REF_FILE_NEWER, REF_FILE_OLDER = fixture_builder.ensure_synthetic_fixtures(FIXTURES_DIR)


# ---------- decode_exif_usercomment ----------

class TestDecodeUsercomment:
    def test_utf16be_with_unicode_prefix(self):
        payload = "hello world".encode("utf-16-be")
        raw = b"UNICODE\x00" + payload
        assert civitai_module.decode_exif_usercomment(raw) == "hello world"

    def test_no_prefix_garbage_in_output(self):
        payload = "S A M P L E".encode("utf-16-be")
        raw = b"UNICODE\x00" + payload
        decoded = civitai_module.decode_exif_usercomment(raw)
        assert decoded.startswith("S A M")
        assert "U" != decoded[0] or len(decoded) == 11

    def test_ascii_content(self):
        payload = "plain ascii".encode("ascii")
        raw = b"ASCII\x00\x00\x00" + payload
        assert civitai_module.decode_exif_usercomment(raw) == "plain ascii"

    def test_empty_input(self):
        assert civitai_module.decode_exif_usercomment(b"") == ""
        assert civitai_module.decode_exif_usercomment(None) == ""

    def test_string_passthrough(self):
        assert civitai_module.decode_exif_usercomment("already text") == "already text"

    def test_null_termination_stripped(self):
        payload = "abc\x00\x00".encode("utf-16-be")
        raw = b"UNICODE\x00" + payload
        assert not civitai_module.decode_exif_usercomment(raw).endswith("\x00")


# ---------- parse_civitai_usercomment ----------

SAMPLE_USERCOMMENT = (
    "TITLE LINE // SOMETHING\n"
    "A description paragraph.\n"
    "\n"
    "style tags, masterpiece\n"
    "Negative prompt: bad quality, blurry\n"
    "Steps: 20, Sampler: euler_a, CFG scale: 4.5, Seed: 12345, Size: 1024x1024, "
    "Created Date: 2026-01-01T00:00:00Z, "
    'Civitai resources: [{"type":"checkpoint","modelVersionId":111,"modelName":"TestModel","modelVersionName":"v1"}], '
    'Civitai metadata: {"workflow":"txt2img","cfgScale":4.5,"steps":20,'
    '"prompt":"TITLE LINE // SOMETHING\\nA description paragraph.\\n\\nstyle tags, masterpiece",'
    '"negativePrompt":"bad quality, blurry","seed":12345,'
    '"resources":[{"modelVersionId":111,"strength":1,"type":"Checkpoint"}]}'
)


class TestParseUsercomment:
    def test_full_structure(self):
        parsed = civitai_module.parse_civitai_usercomment(SAMPLE_USERCOMMENT)
        assert "style tags, masterpiece" in parsed["prompt_text"]
        assert parsed["negative_prompt"] == "bad quality, blurry"
        assert parsed["params"]["Steps"] == "20"
        assert parsed["params"]["Sampler"] == "euler_a"
        assert parsed["params"]["CFG scale"] == "4.5"
        assert parsed["params"]["Seed"] == "12345"
        assert len(parsed["resources"]) == 1
        assert parsed["resources"][0]["modelName"] == "TestModel"
        assert parsed["metadata_json"]["workflow"] == "txt2img"

    def test_metadata_json_takes_precedence(self):
        parsed = civitai_module.parse_civitai_usercomment(SAMPLE_USERCOMMENT)
        # the json 'prompt' replaces the plain-text guess
        assert parsed["prompt_text"].startswith("TITLE LINE // SOMETHING")

    def test_empty_input(self):
        parsed = civitai_module.parse_civitai_usercomment("")
        assert parsed["prompt_text"] == ""
        assert parsed["metadata_json"] == {}

    def test_missing_structured_sections(self):
        # just a bare prompt without any of the civitai tails
        parsed = civitai_module.parse_civitai_usercomment("just some prompt text")
        assert parsed["prompt_text"] == "just some prompt text"
        assert parsed["resources"] == []

    def test_broken_json_does_not_crash(self):
        broken = "prompt text\nNegative prompt: x\nSteps: 5, Civitai metadata: {not valid json"
        parsed = civitai_module.parse_civitai_usercomment(broken)
        assert parsed["metadata_json"] == {}
        assert parsed["prompt_text"]  # prompt still extracted

    def test_params_summary_line_pairs(self):
        params = civitai_module.parse_params_summary_line(
            "Steps: 15, Sampler: euler, CFG scale: 2, Seed: 9988776655, Size: 1152x2048")
        assert params == {"Steps": "15", "Sampler": "euler", "CFG scale": "2",
                          "Seed": "9988776655", "Size": "1152x2048"}

    def test_params_line_cuts_off_civitai_tails(self):
        params = civitai_module.parse_params_summary_line(
            'Steps: 15, Seed: 1, Civitai resources: [{"x":1}], Civitai metadata: {"a":2}')
        assert "Civitai resources" not in str(params)
        assert params["Seed"] == "1"


# ---------- mini CBOR parser ----------

class TestCborParser:
    def test_text_string(self):
        # 0x65 = text(5) 'jobId'
        value, end_pos = civitai_module.parse_cbor_value(b"\x65jobId")
        assert value == "jobId" and end_pos == 6

    def test_long_text_string(self):
        # 0x78 0x24 = text(36) followed by 36 chars
        uuid_text = "12345678-1234-4234-8234-123456789012"
        encoded = b"\x78\x24" + uuid_text.encode()
        value, _ = civitai_module.parse_cbor_value(encoded)
        assert value == uuid_text

    def test_map(self):
        # a2 66 'engine' 75 'civitai/comfyImageGen'... build exactly the assertion layout
        engine_value = b"civitai/comfyImageGen"
        assert len(engine_value) == 21  # 0x75 = text(21)
        cbor = b"\xa2" + b"\x66engine" + b"\x75" + engine_value + b"\x61x\x01"
        value, _ = civitai_module.parse_cbor_value(cbor)
        assert value == {"engine": "civitai/comfyImageGen", "x": 1}

    def test_uint_and_array(self):
        value, _ = civitai_module.parse_cbor_value(b"\x83\x01\x02\x03")  # array(3) 1 2 3
        assert value == [1, 2, 3]


# ---------- analyze_civitai_image on the synthetic fixture files ----------

class TestAnalyzeSyntheticFixtures:
    def test_newer_file_full_report(self):
        report = civitai_module.analyze_civitai_image(REF_FILE_NEWER)
        assert report["job_uuid"] == fixture_builder.DEMO_NEWER_JOB_UUID
        assert report["c2pa"]["c2pa_present"] is True
        assert report["c2pa"]["engine"] == "civitai/comfyImageGen"
        assert report["c2pa"]["job_id"] == report["job_uuid"]
        parsed = report["parsed"]
        assert len(parsed["prompt_text"]) > 2900
        assert parsed["params"]["Seed"] == str(fixture_builder.DEMO_NEWER_SEED)
        assert len(parsed["resources"]) == 4
        assert parsed["metadata_json"]["ecosystem"] == fixture_builder.DEMO_NEWER_ECOSYSTEM
        assert report["image_width"] == fixture_builder.DEMO_NEWER_IMAGE_WIDTH
        assert report["image_height"] == fixture_builder.DEMO_NEWER_IMAGE_HEIGHT
        # no encoding garbage
        assert all(ord(c) < 128 for c in parsed["title_line"][:10])

    def test_older_file_full_report(self):
        report = civitai_module.analyze_civitai_image(REF_FILE_OLDER)
        assert report["job_uuid"] == fixture_builder.DEMO_OLDER_JOB_UUID
        assert report["c2pa"]["c2pa_present"] is False
        parsed = report["parsed"]
        assert len(parsed["prompt_text"]) > 2900
        assert parsed["params"]["Seed"] == str(fixture_builder.DEMO_OLDER_SEED)
        assert len(parsed["resources"]) == 3
        assert report["image_width"] == fixture_builder.DEMO_OLDER_IMAGE_WIDTH
        assert report["image_height"] == fixture_builder.DEMO_OLDER_IMAGE_HEIGHT

    def test_prompt_contains_synthetic_fragments(self):
        # the embedded prompt must contain the made-up fragments the builder planted
        report = civitai_module.analyze_civitai_image(REF_FILE_NEWER)
        prompt = report["parsed"]["prompt_text"]
        for fragment in fixture_builder.DEMO_NEWER_FRAGMENTS:
            assert fragment in prompt
