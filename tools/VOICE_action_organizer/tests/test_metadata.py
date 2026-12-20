"""
Tests for module metadata, frontmatter, region structure, and contextual naming
in VOICE_action_organizer.py.
"""
import re
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "VOICE_action_organizer.py"
MODULE_SOURCE = MODULE_PATH.read_text(encoding="utf-8")


class TestModuleMetadata:
    def test_required_frontmatter_fields_present(self):
        for metadata_field in (
            "VERSION", "STATUS", "DESCRIPTIONSHORT", "DESCRIPTIONLONG", "NAMESHORT", "NAMELONG"
        ):
            assert re.search(rf"^{metadata_field}:: .+$", MODULE_SOURCE, re.MULTILINE)

    def test_status_is_spaced_dataview_format(self):
        assert "STATUS:: working" in MODULE_SOURCE
        assert "STATUS: working" not in MODULE_SOURCE

    def test_required_regions_present(self):
        required_regions = {
            "DOCS", "IMPORT", "CONST", "MODEL", "CSV", "EXPLORER", "MOVE",
            "LISTEN", "ACTIONS", "REDIR", "UI", "MAIN"
        }
        region_names = set(re.findall(r"^\s*#region\s+([A-Z]+)\s*$", MODULE_SOURCE, re.MULTILINE))
        assert required_regions <= region_names

    def test_regions_are_balanced_and_short(self):
        region_names = re.findall(r"^\s*#region\s+([A-Z]+)\s*$", MODULE_SOURCE, re.MULTILINE)
        end_count = len(re.findall(r"^\s*#endregion\s*$", MODULE_SOURCE, re.MULTILINE))
        assert len(region_names) == end_count
        assert all(len(region_name) < 10 for region_name in region_names)

    def test_no_legacy_section_dividers(self):
        assert "# ----------" not in MODULE_SOURCE
        assert "# ==========" not in MODULE_SOURCE
        assert "#//====" not in MODULE_SOURCE
        assert "#//----" not in MODULE_SOURCE

    def test_contextual_constants_present(self):
        for constant_name in (
            "VOICE_ORGANIZER_JSON_DATA_PATH",
            "VOICE_ORGANIZER_MATCH_THRESHOLD",
            "VOICE_ORGANIZER_AUDIO_LEVELS",
            "VOICE_ORGANIZER_BACKUP_FOLDER_PATH",
            "VOICE_ORGANIZER_FONT_NAME",
            "VOICE_ORGANIZER_DEFAULT_MODEL_PATH",
            "VOICE_ORGANIZER_SCRIPT_DIR",
            "VOICE_ORGANIZER_RECOGNITION_TIMEOUT_SECONDS",
        ):
            assert constant_name in MODULE_SOURCE

    def test_stale_generic_constant_names_removed(self):
        for stale_name in (
            "JSON_DATA", "MATCH_THRESHOLD", "AUDIO_LEVELS", "BACKUP_FOLDERPATH",
            "FONT_NAME", "DEFAULT_MODEL_PATH",
        ):
            # contextual constants contain these as substrings; check exact standalone usage
            assert not re.search(rf"(?<!VOICE_ORGANIZER_)\b{stale_name}\b", MODULE_SOURCE)

    def test_stale_generic_instance_names_removed(self):
        for stale_source in (
            "self.master", "self.actions_listbox", "self.action_listbox_map",
            "self._action_listbox_map", "self._last_selected_action_idx",
            "self.tts_engine", "self.status_label",
        ):
            assert stale_source not in MODULE_SOURCE
        assert "self.voice_organizer_actions_listbox" in MODULE_SOURCE
        assert "self._voice_organizer_action_listbox_map" in MODULE_SOURCE
        assert "self._voice_organizer_last_selected_action_index" in MODULE_SOURCE

    def test_contextual_parameter_names(self):
        assert "voice_organizer_model_path" in MODULE_SOURCE
        assert "triggered_action_name" in MODULE_SOURCE
        assert "voice_action_data" in MODULE_SOURCE
        assert "voice_organizer_output_text" in MODULE_SOURCE

    def test_no_short_variable_names(self):
        # Allow only xyz-coordinate-style exceptions; scan for single-letter assignments
        short_assignments = re.findall(r"^\s+([a-z])\s*=[^=]", MODULE_SOURCE, re.MULTILINE)
        assert short_assignments == []
