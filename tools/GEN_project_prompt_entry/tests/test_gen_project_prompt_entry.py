"""
Tests for gen_project_prompt_entry.py — pure prompt transforms, project scanning,
and app-level behavior (debounced saves, batch confirmation) against the real module.
"""
import os
import time
import types

import pytest

import gen_project_prompt_entry as gppe


# ---------- PROMPT transforms (pure functions) ----------

class TestCleanupPromptText:
    def test_collapses_duplicate_commas(self):
        assert gppe.cleanup_prompt_text("a , , b") == "a , b"
        assert gppe.cleanup_prompt_text("a,,,b") == "a,b"

    def test_empty_segment_from_removed_tag(self):
        # simulated leftover after a lora/weight removal
        assert gppe.cleanup_prompt_text("a ,  , b") == "a , b"

    def test_lines_that_become_empty_are_removed(self):
        result = gppe.cleanup_prompt_text("realistic\n,\n4k")
        assert result == "realistic\n4k"

    def test_originally_blank_lines_are_kept(self):
        result = gppe.cleanup_prompt_text("a\n\nb")
        assert result == "a\n\nb"

    def test_leading_comma_stripped(self):
        assert gppe.cleanup_prompt_text(", leading").strip() == "leading"


class TestStripPromptWeights:
    def test_weighted_parens(self):
        assert gppe.strip_prompt_weights("(word:1.3)") == "word"
        assert gppe.strip_prompt_weights("(word:0.9)") == "word"
        assert gppe.strip_prompt_weights("(word:-1.2)") == "word"

    def test_nested_parens_unwrap(self):
        assert gppe.strip_prompt_weights("((word))") == "word"
        assert gppe.strip_prompt_weights("(((deep)))") == "deep"

    def test_plain_parens_and_brackets(self):
        assert gppe.strip_prompt_weights("(word)") == "word"
        assert gppe.strip_prompt_weights("[word]") == "word"

    def test_escaped_parens_untouched(self):
        assert gppe.strip_prompt_weights(r"\(word\)") == r"\(word\)"

    def test_inner_text_kept_in_context(self):
        result = gppe.strip_prompt_weights("a (beautiful landscape:1.4) scene")
        assert result == "a beautiful landscape scene"

    def test_mixed_nesting_with_weights(self):
        assert gppe.strip_prompt_weights("((word:1.2))") == "word"


class TestDedupePromptSegments:
    def test_removes_exact_repeats(self):
        result = gppe.dedupe_prompt_segments("realistic , 4k , realistic")
        assert "realistic" in result
        assert result.count("realistic") == 1

    def test_case_insensitive_and_whitespace(self):
        result = gppe.dedupe_prompt_segments("Realistic , 4k , realistic  , 4K")
        assert result.lower().count("realistic") == 1
        assert result.lower().count("4k") == 1

    def test_multiword_segments_not_single_words(self):
        result = gppe.dedupe_prompt_segments("detailed textures , highly detailed")
        assert "detailed textures" in result
        assert "highly detailed" in result

    def test_dedupes_across_lines(self):
        result = gppe.dedupe_prompt_segments("realistic , 4k\nsharp , realistic")
        assert result.count("realistic") == 1

    def test_first_occurrence_kept(self):
        result = gppe.dedupe_prompt_segments("alpha , beta , alpha")
        assert result.index("alpha") < result.index("beta")


class TestRemoveLoraTags:
    def test_removes_lora_tag(self):
        result = gppe.remove_lora_tags("a , <lora:style:0.8> , b")
        assert "<lora" not in result
        assert "a" in result and "b" in result

    def test_lora_only_lines_dropped(self):
        result = gppe.remove_lora_tags("realistic\n<lora:style:0.8>\n4k")
        assert "<lora" not in result
        assert "realistic" in result and "4k" in result
        assert result.count("\n") == 1

    def test_case_insensitive(self):
        assert "<lora" not in gppe.remove_lora_tags("<LORA:style:0.8>").lower()


class TestBannedClusters:
    def test_parse_comma_and_newline(self):
        clusters = gppe.parse_banned_clusters("word one\ntwo, three")
        assert clusters == ["word one", "two", "three"]

    def test_parse_dedupes_case_insensitive(self):
        clusters = gppe.parse_banned_clusters("word\nWord")
        assert clusters == ["word"]

    def test_remove_banned_whole_words_only(self):
        result = gppe.remove_banned_clusters("cat catalog", ["cat"])
        assert "catalog" in result
        assert result.strip() == "catalog"

    def test_remove_banned_case_insensitive(self):
        result = gppe.remove_banned_clusters("Bad Word here", ["bad word"])
        assert "here" in result
        assert "bad" not in result.lower()

    def test_remove_banned_multiword_cluster(self):
        result = gppe.remove_banned_clusters("a bad quality image , sharp", ["bad quality"])
        assert "bad quality" not in result
        assert "sharp" in result


# ---------- SCAN logic (pure, fixture projects) ----------

def make_prompt_files(prompt_folder, contents=None):
    """Create all blank md files, then overwrite with provided {filename: content}."""
    os.makedirs(prompt_folder, exist_ok=True)
    for md_filename in gppe.PROMPT_MD_FILENAMES:
        open(os.path.join(prompt_folder, md_filename), "w", encoding="utf-8").close()
    for md_filename, content in (contents or {}).items():
        with open(os.path.join(prompt_folder, md_filename), "w", encoding="utf-8") as fh:
            fh.write(content)


class TestValidateEntryName:
    def test_valid_names(self):
        assert gppe.validate_entry_name("item_alpha")
        assert gppe.validate_entry_name("item-alpha 01")
        assert gppe.validate_entry_name("A")

    def test_invalid_names(self):
        assert not gppe.validate_entry_name("")
        assert not gppe.validate_entry_name("bad/name")
        assert not gppe.validate_entry_name("bad.name")
        assert not gppe.validate_entry_name("bad<name>")


class TestReadItemPromptData:
    def test_reads_prompt_folder(self, tmp_path):
        item_folder = tmp_path / "item_x"
        make_prompt_files(str(item_folder / "prompt"), {"prompt_sdxl.md": "sdxl content"})
        data = gppe.read_item_prompt_data(str(item_folder))
        assert data["sdxl_pos"]["content"] == "sdxl content"
        assert data["sdxl_neg"]["content"] == ""
        assert data["sdxl_pos"]["path"].endswith("prompt_sdxl.md")

    def test_falls_back_to_prompts_folder(self, tmp_path):
        item_folder = tmp_path / "item_y"
        make_prompt_files(str(item_folder / "prompts"), {"prompt_flux.md": "flux content"})
        data = gppe.read_item_prompt_data(str(item_folder))
        assert data["flux"]["content"] == "flux content"

    def test_missing_files_read_as_blank(self, tmp_path):
        item_folder = tmp_path / "item_z"
        item_folder.mkdir()
        data = gppe.read_item_prompt_data(str(item_folder))
        for prompt_type_key in gppe.PROMPT_TYPE_CONFIG:
            assert data[prompt_type_key]["content"] == ""

    def test_krea2_file_supported(self, tmp_path):
        item_folder = tmp_path / "item_k"
        make_prompt_files(str(item_folder / "prompt"), {"prompt_krea2.md": "krea content"})
        data = gppe.read_item_prompt_data(str(item_folder))
        assert data["krea2"]["content"] == "krea content"


class TestPickItemSourceFiles:
    def test_exact_name_match_preferred(self, tmp_path):
        folder = tmp_path / "hero"
        folder.mkdir()
        (folder / "hero.psd").write_text("x")
        (folder / "hero_alt_01.psd").write_text("x")
        source, preview = gppe.pick_item_source_files(str(folder), "hero")
        assert source.endswith("hero.psd")

    def test_shortest_variant_fallback(self, tmp_path):
        folder = tmp_path / "hero"
        folder.mkdir()
        (folder / "hero_alt_01.psd").write_text("x")
        (folder / "hero_alt_longer_name.psd").write_text("x")
        source, preview = gppe.pick_item_source_files(str(folder), "hero")
        assert source.endswith("hero_alt_01.psd")

    def test_png_preview_paired_with_psd_variant(self, tmp_path):
        folder = tmp_path / "hero"
        folder.mkdir()
        (folder / "hero_alt_01.psd").write_text("x")
        (folder / "hero_alt_01.png").write_text("x")
        source, preview = gppe.pick_item_source_files(str(folder), "hero")
        assert preview.endswith("hero_alt_01.png")

    def test_unrelated_files_ignored(self, tmp_path):
        folder = tmp_path / "hero"
        folder.mkdir()
        (folder / "other_thing.psd").write_text("x")
        source, preview = gppe.pick_item_source_files(str(folder), "hero")
        assert source is None


class TestScanTypeA:
    """TypeA: PSDs/PNGs in project root, item subfolders hold the prompts."""

    def build_typea_project(self, root):
        # item_alpha: psd + png + prompts
        (root / "item_alpha.psd").write_text("x")
        (root / "item_alpha.png").write_text("x")
        make_prompt_files(str(root / "item_alpha" / "prompt"), {"prompt_sdxl.md": "alpha sdxl"})
        # item_beta: standalone png, no psd
        (root / "item_beta.png").write_text("x")
        make_prompt_files(str(root / "item_beta" / "prompt"))
        # item_gamma: prompt-only folder
        make_prompt_files(str(root / "item_gamma" / "prompt"), {"prompt_video.md": "gamma video"})

    def test_scans_all_item_kinds(self, tmp_path):
        self.build_typea_project(tmp_path)
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=True, scan_logger=None)
        names = {item["base_name"] for item in items}
        assert {"item_alpha", "item_beta", "item_gamma"} <= names

    def test_psd_item_has_source_and_content(self, tmp_path):
        self.build_typea_project(tmp_path)
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=True, scan_logger=None)
        alpha = next(i for i in items if i["base_name"] == "item_alpha")
        assert alpha["psd_path"].endswith("item_alpha.psd")
        assert alpha["png_path"].endswith("item_alpha.png")
        assert alpha["prompt_sdxl_content"] == "alpha sdxl"

    def test_standalone_png_is_own_preview(self, tmp_path):
        self.build_typea_project(tmp_path)
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=True, scan_logger=None)
        beta = next(i for i in items if i["base_name"] == "item_beta")
        assert beta["psd_path"] == beta["png_path"]

    def test_prompt_only_folder_item(self, tmp_path):
        self.build_typea_project(tmp_path)
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=True, scan_logger=None)
        gamma = next(i for i in items if i["base_name"] == "item_gamma")
        assert gamma["psd_path"] is None
        assert gamma["prompt_video_content"] == "gamma video"

    def test_no_duplicate_items(self, tmp_path):
        self.build_typea_project(tmp_path)
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=True, scan_logger=None)
        names = [item["base_name"] for item in items]
        assert len(names) == len(set(names))

    def test_secondary_upscale_redirects_scan(self, tmp_path):
        upscale = tmp_path / "Upscale"
        upscale.mkdir()
        (upscale / "item_up.psd").write_text("x")
        make_prompt_files(str(upscale / "item_up" / "prompt"), {"prompt_flux.md": "upscale flux"})
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=True,
                                        secondary_folder_name="Upscale", scan_logger=None)
        names = [item["base_name"] for item in items]
        assert "item_up" in names

    def test_missing_project_folder_returns_empty(self):
        items = gppe.scan_project_items("Z:/definitely/not/here", psds_in_root=True, scan_logger=None)
        assert items == []


class TestScanTypeB:
    """TypeB: one item per category subfolder, named after the folder."""

    def test_single_item_per_folder(self, tmp_path):
        hero = tmp_path / "hero"
        hero.mkdir()
        (hero / "hero.psd").write_text("x")
        (hero / "hero.png").write_text("x")
        make_prompt_files(str(hero / "prompt"), {"prompt_sd15.md": "hero sd15"})
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=False, scan_logger=None)
        assert len(items) == 1
        assert items[0]["base_name"] == "hero"
        assert items[0]["prompt_sd15_content"] == "hero sd15"
        assert items[0]["psd_path"].endswith("hero.psd")

    def test_dated_variants_are_not_items(self, tmp_path):
        hero = tmp_path / "hero"
        hero.mkdir()
        (hero / "hero.psd").write_text("x")
        (hero / "hero_2024_backup.psd").write_text("x")
        (hero / "hero_alt.psd").write_text("x")
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=False, scan_logger=None)
        assert len(items) == 1

    def test_folder_filter_selects_one_category(self, tmp_path):
        for name in ("alpha", "beta"):
            folder = tmp_path / name
            folder.mkdir()
            (folder / f"{name}.psd").write_text("x")
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=False,
                                        folder_filter="alpha", scan_logger=None)
        assert [item["base_name"] for item in items] == ["alpha"]

    def test_secondary_multiitem_folder(self, tmp_path):
        upscale = tmp_path / "hero" / "Upscale"
        upscale.mkdir(parents=True)
        (upscale / "hero_big.psd").write_text("x")
        make_prompt_files(str(upscale / "hero_big" / "prompt"), {"prompt_video.md": "big video"})
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=False,
                                        secondary_folder_name="Upscale", scan_logger=None)
        names = [item["base_name"] for item in items]
        assert "hero_big" in names
        big = next(i for i in items if i["base_name"] == "hero_big")
        assert big["prompt_video_content"] == "big video"

    def test_prompt_only_category_folder(self, tmp_path):
        folder = tmp_path / "emptyhero"
        make_prompt_files(str(folder / "prompt"))
        items = gppe.scan_project_items(str(tmp_path), psds_in_root=False, scan_logger=None)
        assert len(items) == 1
        assert items[0]["base_name"] == "emptyhero"
        assert items[0]["psd_path"] is None


class TestCreateMdFiles:
    def test_creates_all_md_files(self, tmp_path):
        item_folder = tmp_path / "item_new"
        item_folder.mkdir()
        gppe.create_prompt_md_files_for_item(str(item_folder))
        prompt_folder = item_folder / "prompt"
        for md_filename in gppe.PROMPT_MD_FILENAMES:
            assert (prompt_folder / md_filename).is_file()
        assert "prompt_krea2.md" in gppe.PROMPT_MD_FILENAMES

    def test_does_not_overwrite_existing(self, tmp_path):
        item_folder = tmp_path / "item_keep"
        make_prompt_files(str(item_folder / "prompt"), {"prompt_flux.md": "keep me"})
        gppe.create_prompt_md_files_for_item(str(item_folder))
        assert (item_folder / "prompt" / "prompt_flux.md").read_text() == "keep me"

    def test_create_md_files_for_psd(self, tmp_path):
        gppe.create_md_files_for_psd("item_x.psd", str(tmp_path))
        assert (tmp_path / "item_x" / "prompt" / "prompt_sdxl.md").is_file()


# ---------- App-level behavior (real Tk, no mainloop) ----------

def build_typea_app_project(root):
    from PIL import Image
    (root / "item_alpha.psd").write_text("x")
    Image.new("RGB", (64, 64), (200, 100, 50)).save(str(root / "item_alpha.png"))
    make_prompt_files(str(root / "item_alpha" / "prompt"), {
        "prompt_sdxl.md": "masterpiece , <lora:style:0.8> , realistic"})
    make_prompt_files(str(root / "item_blank" / "prompt"))


@pytest.fixture
def app(tmp_path):
    """A real app instance on a small TypeA fixture project. Destroyed after each test."""
    build_typea_app_project(tmp_path)
    app_instance = gppe.ProjectPromptEntryApp(str(tmp_path))
    app_instance.scan_folder()
    yield app_instance
    try:
        app_instance._on_app_close()
    except Exception:
        pass


class TestAppScanAndFilter:
    def test_scan_populates_items(self, app):
        assert len(app.scanned_items_data) >= 2
        names = {i["base_name"] for i in app.scanned_items_data}
        assert "item_alpha" in names and "item_blank" in names

    def test_search_filter(self, app):
        app.item_search_filter_var.set("alpha")
        visible = app._visible_items()
        assert all("alpha" in i["base_name"] for i in visible)
        assert len(visible) == 1

    def test_blank_only_filter(self, app):
        app.filter_blank_only_var.set(True)
        visible = app._visible_items()
        assert all(not i["prompt_sdxl_content"].strip() for i in visible)
        assert any(i["base_name"] == "item_blank" for i in visible)
        assert not any(i["base_name"] == "item_alpha" for i in visible)

    def test_backwards_compatible_alias(self):
        assert gppe.ItemDataEntryUI is gppe.ProjectPromptEntryApp


class TestFolderNavigation:
    @staticmethod
    def navigation_event_for_row(listbox_widget, row_index):
        listbox_widget.update()
        row_bbox = listbox_widget.bbox(row_index)
        assert row_bbox is not None
        return types.SimpleNamespace(x=5, y=row_bbox[1] + 1)

    def test_navigation_lists_parent_and_direct_child_folders(self, app):
        navigation_entries = list(app.folder_navigation_listbox.get(0, "end"))
        assert navigation_entries[0] == gppe.PARENT_FOLDER_NAVIGATION_ENTRY
        assert "item_alpha" in navigation_entries
        assert "item_blank" in navigation_entries

    def test_single_click_does_not_load_another_folder(self, app):
        initial_folder = app.loaded_project_folder_path
        navigation_entries = list(app.folder_navigation_listbox.get(0, "end"))
        item_row_index = navigation_entries.index("item_alpha")
        row_event = self.navigation_event_for_row(app.folder_navigation_listbox, item_row_index)
        app.folder_navigation_listbox.event_generate("<Button-1>", x=row_event.x, y=row_event.y)
        app.update()
        assert app.loaded_project_folder_path == initial_folder
        assert app.folder_navigation_listbox.bind("<<ListboxSelect>>") == ""
        assert app.folder_navigation_listbox.bind("<Double-Button-1>") != ""

    def test_double_click_child_folder_loads_it_and_refreshes_navigation(self, app, tmp_path):
        navigation_entries = list(app.folder_navigation_listbox.get(0, "end"))
        item_row_index = navigation_entries.index("item_alpha")
        row_event = self.navigation_event_for_row(app.folder_navigation_listbox, item_row_index)
        app.on_folder_navigation_double_clicked(row_event)

        expected_folder = os.path.normpath(str(tmp_path / "item_alpha"))
        assert os.path.normcase(app.loaded_project_folder_path) == os.path.normcase(expected_folder)
        assert os.path.normcase(app.project_folder_var.get()) == os.path.normcase(expected_folder)
        refreshed_entries = list(app.folder_navigation_listbox.get(0, "end"))
        assert "prompt" in refreshed_entries

    def test_double_click_parent_entry_returns_to_parent_folder(self, app, tmp_path):
        original_folder = os.path.normpath(str(tmp_path))
        navigation_entries = list(app.folder_navigation_listbox.get(0, "end"))
        item_row_index = navigation_entries.index("item_alpha")
        app.on_folder_navigation_double_clicked(
            self.navigation_event_for_row(app.folder_navigation_listbox, item_row_index))
        assert os.path.normcase(app.loaded_project_folder_path) != os.path.normcase(original_folder)

        parent_row_index = list(app.folder_navigation_listbox.get(0, "end")).index(
            gppe.PARENT_FOLDER_NAVIGATION_ENTRY)
        app.on_folder_navigation_double_clicked(
            self.navigation_event_for_row(app.folder_navigation_listbox, parent_row_index))
        assert os.path.normcase(app.loaded_project_folder_path) == os.path.normcase(original_folder)

    def test_double_click_empty_listbox_space_does_not_navigate(self, app):
        initial_folder = app.loaded_project_folder_path
        app.folder_navigation_listbox.update()
        last_row_index = app.folder_navigation_listbox.size() - 1
        last_row_bbox = app.folder_navigation_listbox.bbox(last_row_index)
        empty_space_event = types.SimpleNamespace(x=5, y=last_row_bbox[1] + last_row_bbox[3] + 5)
        app.on_folder_navigation_double_clicked(empty_space_event)
        assert app.loaded_project_folder_path == initial_folder


class TestDebouncedSave:
    def test_flush_writes_immediately(self, app, tmp_path):
        alpha = next(i for i in app.scanned_items_data if i["base_name"] == "item_alpha")
        app.save_item_prompt_content(alpha, "sdxl_pos", "flushed content")
        sdxl_path = alpha["prompt_sdxl_path"]
        assert sdxl_path in app.pending_file_save_after_ids
        app._flush_pending_file_saves()
        prompt_path = tmp_path / "item_alpha" / "prompt" / "prompt_sdxl.md"
        assert prompt_path.read_text(encoding="utf-8") == "flushed content"
        assert not app.pending_file_save_after_ids

    def test_debounced_save_fires_after_delay(self, app, tmp_path):
        alpha = next(i for i in app.scanned_items_data if i["base_name"] == "item_alpha")
        app.save_item_prompt_content(alpha, "flux", "debounced content")
        time.sleep(0.7)
        app.update()  # pump the event loop so the after() timer fires
        prompt_path = tmp_path / "item_alpha" / "prompt" / "prompt_flux.md"
        assert prompt_path.read_text(encoding="utf-8") == "debounced content"

    def test_memory_updated_before_file_write(self, app):
        alpha = next(i for i in app.scanned_items_data if i["base_name"] == "item_alpha")
        app.save_item_prompt_content(alpha, "video", "in memory now")
        assert alpha["prompt_video_content"] == "in memory now"

    def test_rewrite_preserves_latest_content_only(self, app):
        alpha = next(i for i in app.scanned_items_data if i["base_name"] == "item_alpha")
        app.save_item_prompt_content(alpha, "florence", "first edit")
        app.save_item_prompt_content(alpha, "florence", "second edit")
        app._flush_pending_file_saves()
        assert alpha["prompt_florence_content"] == "second edit"


class TestBatchInlineConfirm:
    def test_batch_shows_confirm_bar_instead_of_writing(self, app, tmp_path):
        app.batch_target_var.set("SDXL Positive")
        app.batch_remove_lora()
        assert app.pending_batch_action is not None
        assert app.batch_confirm_frame.winfo_manager() == "pack"
        # file not yet overwritten
        prompt_path = tmp_path / "item_alpha" / "prompt" / "prompt_sdxl.md"
        assert "<lora" in prompt_path.read_text(encoding="utf-8")

    def test_confirm_executes_batch(self, app, tmp_path):
        app.batch_target_var.set("SDXL Positive")
        app.batch_remove_lora()
        app._confirm_pending_batch()
        prompt_path = tmp_path / "item_alpha" / "prompt" / "prompt_sdxl.md"
        content = prompt_path.read_text(encoding="utf-8")
        assert "<lora" not in content
        assert "realistic" in content

    def test_cancel_aborts_batch(self, app, tmp_path):
        app.batch_target_var.set("SDXL Positive")
        app.batch_remove_lora()
        app._cancel_pending_batch()
        assert app.pending_batch_action is None
        prompt_path = tmp_path / "item_alpha" / "prompt" / "prompt_sdxl.md"
        assert "<lora" in prompt_path.read_text(encoding="utf-8")

    def test_nothing_to_change_shows_no_confirm(self, app):
        # item_blank prompts are already empty of loras; filter to only blanks
        app.item_search_filter_var.set("blank")
        app.batch_target_var.set("SDXL Positive")
        app.batch_remove_lora()
        assert app.pending_batch_action is None

    def test_batch_copy_if_empty(self, app):
        alpha = next(i for i in app.scanned_items_data if i["base_name"] == "item_alpha")
        app.item_search_filter_var.set("alpha")
        app.batch_source_var.set("SDXL Positive")
        app.batch_target_var.set("Flux")
        app.batch_copy_if_empty()
        app._confirm_pending_batch()
        assert alpha["prompt_flux_content"] != ""
        app.item_search_filter_var.set("")

    def test_copy_if_empty_leaves_nonempty_target(self, app, tmp_path):
        alpha = next(i for i in app.scanned_items_data if i["base_name"] == "item_alpha")
        app.write_item_prompt_content_now(alpha, "flux", "existing flux")
        app.item_search_filter_var.set("alpha")
        app.batch_source_var.set("SDXL Positive")
        app.batch_target_var.set("Flux")
        app.batch_copy_if_empty()
        # nothing should be pending: flux is not empty
        assert app.pending_batch_action is None
        app.item_search_filter_var.set("")
