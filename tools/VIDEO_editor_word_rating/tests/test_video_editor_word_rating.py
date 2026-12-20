"""
Tests for video_editor_word_rating.py:
- TimelineWidget._merge_regions (extracted as standalone)
- TimelineWidget.get_good_regions / get_bad_regions logic
- _export_filename logic
- SRT timestamp parsing logic
"""
import os
import re
import datetime



# Since the module uses PyQt5 and vosk at import time (class definitions),
# and these become MagicMock parents making class methods inaccessible,
# we extract the pure-logic functions here for testing.

# --- Extracted from TimelineWidget._merge_regions ---
def merge_regions(regions):
    """Exact copy of TimelineWidget._merge_regions."""
    regions = sorted(regions, key=lambda r: (r[2], r[0], r[1]))
    merged = []
    for r in regions:
        if not merged or merged[-1][2] != r[2] or merged[-1][1] < r[0] - 1e-4:
            merged.append(list(r))
        else:
            merged[-1][1] = max(merged[-1][1], r[1])
    return [tuple(x) for x in merged]


def get_good_regions(regions, duration):
    """Mirrors TimelineWidget.get_good_regions."""
    return [(s * duration, e * duration) for s, e, t in regions if t == 'good']


def get_bad_regions(regions, duration):
    """Mirrors TimelineWidget.get_bad_regions."""
    return [(s * duration, e * duration) for s, e, t in regions if t == 'bad']


def export_filename(video_path):
    """Mirrors VideoEditorWindow._export_filename."""
    base, ext = os.path.splitext(os.path.basename(video_path))
    dt = datetime.datetime.now().strftime("_%Y%m%d")
    out_name = f"{base}{dt}{ext}"
    out_path = os.path.join(os.path.dirname(video_path), out_name)
    return out_path


def parse_srt_timestamp(ts_line):
    """Extract start/end from SRT timestamp line."""
    ts_match = re.match(r'(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})', ts_line)
    if ts_match:
        sh, sm, ss, sms, eh, em, es, ems = map(int, ts_match.groups())
        start = sh * 3600 + sm * 60 + ss + sms / 1000.0
        end = eh * 3600 + em * 60 + es + ems / 1000.0
        return start, end
    return None


def parse_youtube_timestamp(ts_line):
    """Extract start time from YouTube-style timestamp (M:SS)."""
    ts_match = re.match(r'(\d+):(\d+)', ts_line)
    if ts_match:
        m, s = int(ts_match.group(1)), int(ts_match.group(2))
        return m * 60 + s
    return None


# ==================== _merge_regions ====================

class TestMergeRegions:
    def test_merges_adjacent_same_type(self):
        regions = [(0.0, 0.3, 'good'), (0.3, 0.6, 'good')]
        result = merge_regions(regions)
        assert len(result) == 1
        assert result[0][2] == 'good'
        assert abs(result[0][0]) < 0.01
        assert abs(result[0][1] - 0.6) < 0.01

    def test_keeps_different_types_separate(self):
        regions = [(0.0, 0.3, 'good'), (0.3, 0.6, 'bad')]
        result = merge_regions(regions)
        assert len(result) == 2

    def test_overlapping_same_type(self):
        regions = [(0.0, 0.5, 'good'), (0.3, 0.8, 'good')]
        result = merge_regions(regions)
        assert len(result) == 1
        assert abs(result[0][1] - 0.8) < 0.01

    def test_empty(self):
        assert merge_regions([]) == []

    def test_single_region(self):
        regions = [(0.2, 0.5, 'bad')]
        result = merge_regions(regions)
        assert len(result) == 1
        assert result[0] == (0.2, 0.5, 'bad')

    def test_non_adjacent_same_type(self):
        regions = [(0.0, 0.2, 'good'), (0.5, 0.8, 'good')]
        result = merge_regions(regions)
        assert len(result) == 2

    def test_sorts_by_type_then_start(self):
        regions = [(0.5, 0.8, 'bad'), (0.0, 0.3, 'good')]
        result = merge_regions(regions)
        # bad sorts before good alphabetically
        assert result[0][2] == 'bad'
        assert result[1][2] == 'good'


# ==================== get_good_regions / get_bad_regions ====================

class TestGetRegions:
    def test_good_regions(self):
        regions = [(0.0, 0.5, 'good'), (0.5, 1.0, 'bad')]
        result = get_good_regions(regions, 100.0)
        assert len(result) == 1
        assert result[0] == (0.0, 50.0)

    def test_bad_regions(self):
        regions = [(0.0, 0.5, 'good'), (0.5, 1.0, 'bad')]
        result = get_bad_regions(regions, 100.0)
        assert len(result) == 1
        assert result[0] == (50.0, 100.0)

    def test_no_good_regions(self):
        regions = [(0.0, 1.0, 'bad')]
        assert get_good_regions(regions, 60.0) == []

    def test_no_bad_regions(self):
        regions = [(0.0, 1.0, 'good')]
        assert get_bad_regions(regions, 60.0) == []

    def test_empty_regions(self):
        assert get_good_regions([], 60.0) == []
        assert get_bad_regions([], 60.0) == []


# ==================== _export_filename ====================

class TestExportFilename:
    def test_contains_date(self):
        result = export_filename("/videos/myclip.mp4")
        today = datetime.datetime.now().strftime("%Y%m%d")
        assert today in result

    def test_preserves_extension(self):
        result = export_filename("/videos/myclip.mp4")
        assert result.endswith(".mp4")

    def test_preserves_directory(self):
        result = export_filename("/videos/myclip.mp4")
        assert os.path.dirname(result) == "/videos"

    def test_preserves_base_name(self):
        result = export_filename("/videos/myclip.mp4")
        assert "myclip" in os.path.basename(result)


# ==================== SRT timestamp parsing ====================

class TestParseSrtTimestamp:
    def test_simple_timestamp(self):
        start, end = parse_srt_timestamp("00:01:30,500 --> 00:01:35,000")
        assert abs(start - 90.5) < 0.01
        assert abs(end - 95.0) < 0.01

    def test_zero_timestamp(self):
        start, end = parse_srt_timestamp("00:00:00,000 --> 00:00:05,000")
        assert abs(start) < 0.01
        assert abs(end - 5.0) < 0.01

    def test_hours(self):
        start, end = parse_srt_timestamp("01:00:00,000 --> 01:00:10,000")
        assert abs(start - 3600.0) < 0.01
        assert abs(end - 3610.0) < 0.01

    def test_invalid_returns_none(self):
        assert parse_srt_timestamp("not a timestamp") is None

    def test_milliseconds(self):
        start, end = parse_srt_timestamp("00:00:01,500 --> 00:00:02,750")
        assert abs(start - 1.5) < 0.01
        assert abs(end - 2.75) < 0.01


# ==================== YouTube timestamp parsing ====================

class TestParseYoutubeTimestamp:
    def test_simple(self):
        assert parse_youtube_timestamp("1:30") == 90

    def test_zero(self):
        assert parse_youtube_timestamp("0:00") == 0

    def test_large_minutes(self):
        assert parse_youtube_timestamp("10:00") == 600

    def test_invalid(self):
        assert parse_youtube_timestamp("no timestamp") is None


# ==================== frontmatter + region metadata ====================

class TestModuleMetadata:
    @staticmethod
    def _source():
        tool_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        module_path = os.path.join(tool_dir, "VIDEO_editor_word_rating.py")
        with open(module_path, encoding="utf-8") as source_file_handle:
            return source_file_handle.read()

    def test_frontmatter_fields_present(self):
        source = self._source()
        for field in ("VERSION::", "STATUS::", "DESCRIPTIONSHORT::",
                      "DESCRIPTIONLONG::", "NAMESHORT::", "NAMELONG::"):
            assert field in source, f"missing frontmatter field {field}"

    def test_status_working_spaced_format(self):
        source = self._source()
        assert "STATUS:: working" in source

    def test_required_regions_present(self):
        source = self._source()
        for region in ("DOCS", "IMPORT", "TLINE", "WORDS", "SRT", "EDITOR",
                       "ACTIONS", "LOAD", "EXPORT", "OPEN", "PLAYBK", "VOSK",
                       "EVENTS", "AUDIO", "TRANSCT", "FILLER", "MAIN"):
            assert f"#region {region}" in source, f"missing region {region}"

    def test_regions_balanced_and_short(self):
        source = self._source()
        opens = re.findall(r"#region (\w+)", source)
        closes = re.findall(r"#endregion", source)
        assert len(opens) == len(closes), f"{len(opens)} opens vs {len(closes)} closes"
        for region_name in opens:
            assert len(region_name) < 10, f"region {region_name} too long"
            assert region_name.isupper(), f"region {region_name} not uppercase"

    def test_no_legacy_section_dividers(self):
        source = self._source()
        assert "# -----" not in source
        assert "#//" not in source

    def test_contextual_variable_names(self):
        source = self._source()
        for expected_name in ("painted_regions", "editor_video_path",
                              "editor_media_player", "editor_status_label",
                              "transcript_words", "word_rating_app", "editor_window",
                              "vosk_recognizer", "playback_proxy_path"):
            assert expected_name in source, f"missing contextual name {expected_name}"

    def test_stale_generic_names_removed(self):
        import ast
        tree = ast.parse(self._source())
        assigned = set()
        class NameCollector(ast.NodeVisitor):
            def visit_Name(self, node):
                if isinstance(node.ctx, ast.Store):
                    assigned.add(node.id)
                self.generic_visit(node)
            def visit_arg(self, node):
                assigned.add(node.arg)
                self.generic_visit(node)
        NameCollector().visit(tree)
        for stale_name in ("app", "win", "file", "data", "word", "event", "pos",
                           "regions", "words", "merged", "result", "model", "rec", "wf"):
            assert stale_name not in assigned, f"stale name still present: {stale_name}"

    def test_no_single_letter_assignments(self):
        import ast
        tree = ast.parse(self._source())
        offenders = []
        class NameCollector(ast.NodeVisitor):
            def visit_Name(self, node):
                if isinstance(node.ctx, ast.Store) and len(node.id) == 1 and node.id not in ("x", "y", "z", "_"):
                    offenders.append(node.id)
                self.generic_visit(node)
        NameCollector().visit(tree)
        assert not offenders, f"single-letter assignments: {offenders}"

    def test_attribute_string_references_consistent(self):
        source = self._source()
        assert "getattr(self, 'editor_video_duration', 0)" in source
        assert "hasattr(self, 'editor_temp_proxy_path')" in source
        assert "getattr(self, 'duration', 0)" not in source
        assert "hasattr(self, 'temp_proxy')" not in source or "editor_temp_proxy_path" in source

    def test_word_dict_keys_preserved(self):
        source = self._source()
        for dict_key in ("'word'", "'start'", "'end'", "'status'",
                         "'video_path'", "'timeline'", "'words'", "'filter_words'"):
            assert dict_key in source, f"missing dict key {dict_key}"
