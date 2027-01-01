# Tests - VIDEO_cursor_removal.py

Test suite for `tools/VIDEO_cursor_removal.py`, a Tkinter GUI for detecting, tracking,
masking, and inpainting cursors in video footage.

**140 tests** across 8 modules: pure logic, static source checks, and end-to-end runs of the
app (hidden Tk window) on synthetic footage generated fresh inside each test.

Run from the tool folder: `python -m pytest tests -q` (~20 s).

---

## Test Modules

### test_dataclasses.py - `DetectionResult` & `TrackPoint`

Tests the two core data structures that flow through the entire detection->tracking->mask pipeline.

| Test | What it verifies | Tool relevance |
|------|-----------------|----------------|
| `test_basic_construction` | `DetectionResult` fields are stored correctly | Every detection creates one of these - field order matters because GPU matcher previously had a constructor bug (wrong kwargs) |
| `test_negative_frame_index` | `frame_index=-1` is valid | `GpuTemplateMatcher.detect()` returns `-1` as a placeholder index before the app assigns the real frame number |
| `test_zero_score` | `score=0.0` doesn't cause issues | Edge case - a zero-confidence detection should still be a valid object |
| `test_equality` | Two identical results compare equal | Used in deduplication and cache lookups |
| `test_inequality_different_score` | Different scores make results unequal | Ensures dataclass equality checks all fields |
| `test_basic_construction` (TrackPoint) | `TrackPoint` fields stored correctly | TrackPoints are created by the CSRT/KCF tracking stage |
| `test_equality` (TrackPoint) | Two identical TrackPoints compare equal | Same reasoning as DetectionResult equality |

**7 tests** - These are fast structural tests. They guard against regressions like the
`DetectionResult(name=, scale=)` constructor bug that was found during review.

---

### test_utilities.py - Pure Functions

Tests the standalone utility functions that are used across multiple pipeline stages.

#### `TestCreateMaskFromBbox` - `create_mask_from_bbox()`

This function generates a binary mask from a bounding box, used in the mask generation
stage to create inpainting masks from detections.

| Test | What it verifies | Tool relevance |
|------|-----------------|----------------|
| `test_basic_shape` | Output shape matches frame dimensions | Mask must match frame size for `cv2.inpaint()` |
| `test_bbox_region_filled` | Bbox interior is 255, exterior is 0 | Core correctness - wrong mask = wrong inpainting |
| `test_entire_bbox_filled_no_dilation` | Full bbox region is white with `dilation=0` | Verifies no off-by-one errors in bbox->mask conversion |
| `test_dilation_expands_mask` | `dilation>0` produces more white pixels | Dilation slider in the UI controls mask expansion |
| `test_bbox_at_origin` | Bbox at (0,0) works correctly | Edge case - cursor detected in top-left corner |
| `test_bbox_clamped_to_frame` | Bbox extending past frame edge doesn't crash | Detections near frame borders produce oversized bboxes |
| `test_negative_bbox_coords` | Negative coords clamped to 0 | Tracking can produce slightly negative coordinates |
| `test_zero_dilation` | Boundary pixels are exact with no dilation | Validates the base case before dilation morphology |
| `test_all_black_when_bbox_outside_frame` | Fully out-of-bounds bbox -> all-black mask | Stale detections from a different frame size shouldn't crash |

**9 tests** - This is the most thoroughly tested function because it sits at the
intersection of detection, mask generation, and inpainting. A bug here silently
corrupts every downstream stage.

#### `TestDrawBbox` - `draw_bbox()`

Visualization helper that draws detection rectangles on frames.

| Test | What it verifies | Tool relevance |
|------|-----------------|----------------|
| `test_draws_rectangle` | Green pixels appear at bbox corner | Used in DETECTION preview mode to show detected cursors |
| `test_with_label` | Label text doesn't crash | Labels show score and template name in the UI |
| `test_without_label` | Default color (green) applied | Fallback when no label is provided |

**3 tests** - Light coverage since this is a pure visualization function with no
impact on processing correctness.

#### `TestImreadGrayscale` - `imread_grayscale()`

Reads an image file as a grayscale numpy array. Used to load cursor template images
from the `cursor/` directory.

| Test | What it verifies | Tool relevance |
|------|-----------------|----------------|
| `test_reads_valid_image` | Returns 2D array of correct size | Templates must load as grayscale for `cv2.matchTemplate()` |
| `test_returns_none_for_missing_file` | Returns None, doesn't crash | User may delete template files between runs |
| `test_returns_none_for_non_image_file` | Non-image file returns None | The `cursor/` directory might contain `.json` or other files |

**3 tests** - Guards the template loading path. A crash here prevents the tool from starting.

#### `TestInpaintFrame` - `inpaint_frame()`

Wraps `cv2.inpaint()` with method selection (Telea vs Navier-Stokes). This is the
final processing step that removes the cursor from each frame.

| Test | What it verifies | Tool relevance |
|------|-----------------|----------------|
| `test_telea_method` | Telea inpainting changes masked pixels | Default inpainting method used by the tool |
| `test_ns_method` | Navier-Stokes method works | Alternative method selectable in the UI |
| `test_empty_mask_returns_original` | All-zero mask -> frame unchanged | Frames marked "good" (no cursor) pass through unmodified |

**3 tests** - Verifies both inpainting methods and the passthrough case. Does not test
visual quality of inpainting (that's subjective and resolution-dependent).

---

### test_template_matcher.py - `MultiScaleTemplateMatcher`

Tests the core detection engine that finds cursors in video frames using multi-scale
template matching with `cv2.matchTemplate(TM_CCOEFF_NORMED)`.

| Test | What it verifies | Tool relevance |
|------|-----------------|----------------|
| `test_detect_finds_pattern` | Gradient patch detected at correct location | Core detection - must find cursors where they exist |
| `test_detect_returns_none_no_match` | Structured template on noisy frame -> None at high threshold | Must not false-positive on random video content |
| `test_detect_returns_none_empty_templates` | No templates -> None | Tool starts with no templates until user loads cursor images |
| `test_multi_scale_detects` | Detection works across scales [0.5, 1.0, 1.5] | Cursors vary in size - multi-scale is essential |
| `test_refresh_templates` | `refresh_templates()` replaces template set | User adds/removes cursor images during a session |
| `test_early_stop` | `early_stop_at` parameter doesn't break detection | Optimization that stops scanning after a high-confidence match |
| `test_tiny_template_filtered` | Templates scaling below 3x3 are excluded from cache | Prevents `cv2.matchTemplate` errors on degenerate inputs |
| `test_template_name_includes_scale` | Result's `template_name` contains `@scale` | UI displays which template and scale produced each detection |

**8 tests** - Uses structured gradient patches (not uniform white) because
`TM_CCOEFF_NORMED` returns 0.0 for zero-variance templates. This was a lesson learned
during initial test development (see `notes/project_structure_decisions.md` (section)6).

---

### test_video_reader.py - `VideoReader`

Tests the video file I/O wrapper that provides frame-by-frame access to video files.

| Test | What it verifies | Tool relevance |
|------|-----------------|----------------|
| `test_open_valid_video` | Frame count, dimensions, FPS read correctly | First thing the tool does when a video is opened |
| `test_read_frame_zero` | First frame readable with correct shape | Frame 0 is the starting point for detection |
| `test_read_frame_last` | Last frame readable | Needed for full-video processing |
| `test_read_frame_out_of_bounds_negative` | Negative index -> None | `prev_frame()` at frame 0 (after the double-decrement fix) |
| `test_read_frame_out_of_bounds_high` | Index beyond frame count -> None | `next_frame()` past the end |
| `test_open_nonexistent_video` | Missing file -> `frame_count=0`, no crash | User may drag-drop a deleted file |
| `test_release_twice_no_crash` | Double release is safe | App calls release on close, video switch, and destruction |

**7 tests** - Uses a synthetic 5-frame 32x32 mp4 created by the `sample_video` fixture.
No real video files are needed, keeping tests fast and portable.

---

### conftest.py - Synthetic media (`SYNTHMEDIA` region)

`synthetic_project` builds a new project per test in `tmp_path`: a lossless FFV1 `screen.avi`
(160x120, 24 frames, static textured background, a 20x20 cursor sprite moving on a known path,
hidden on frames 8-11) plus `cursor/` with three cursor samples, which `open_video()` auto-loads.
Tests compare results against the known cursor positions and the clean background.

### test_app_pipeline.py - End-to-end app workflow

Drives the real `VideoCursorRemovalApp` (file dialogs and message boxes monkeypatched).
Background tasks run on their worker thread while the test runs the real Tk `mainloop()`
(workers read Tk variables, which tkinter only allows inside the main loop); the log is
checked for swallowed worker tracebacks.

| Class | Covers |
|-------|--------|
| `TestOpenVideo` | metadata, sample auto-load, first render, workflow hint, folder without samples |
| `TestDetection` | every visible frame detected at the right bbox, hidden frames rejected, downscaled detection, ROI search from `prev_bbox` / last UI detection |
| `TestBackgroundTasks` | task progress/cancel/failure reporting, detections.jsonl + no-detection list, retry pass, masks, Telea and temporal inpaint, temporal hole fallback, exports, tracking, harvesting |
| `TestReviewActions` | mark good / toggle / good run / all review good, persistence, wrong-box right-click and `B`, left-click sample, thumbnail removal |
| `TestPreviewAndTimeline` | all four preview modes, async live detection, fast render, every timeline lane, scrubbing, time readout, frame entry, progress summary, mask overlay video |
| `TestProxyAndSettings` | preview proxy build and use, proxy off, GPU fallback, advanced panel, wheel resize |
| `TestTrueform` | trueform build from varied samples and its use for masks, preset crops |

### test_static_integrity.py - Source checks

Parses the tool's source to catch rename accidents without running it: library attributes
that don't exist (`np.aligned_stack`), `self.x` read but never assigned, keyword arguments a
local function doesn't accept, invalid Tk `anchor=`/`sticky=` strings, timeline lane keys,
and the `#region` style rules (ALL CAPS, max 9 chars, balanced, no old banners).

---

## What Is NOT Tested

| Component | Why not tested | Lines in tool |
|-----------|---------------|---------------|
| `GpuTemplateMatcher` detection | Requires a CUDA-capable GPU (only the CPU fallback is tested) | ~60 |
| Real mouse/keyboard input and on-screen layout | The test window is withdrawn; handlers are called with synthetic events | - |
| Playback timing (`_update_loop`) | Wall-clock driven; not deterministic | ~30 |

---

## Bugs Caught by These Tests

These tests were written alongside a refactoring review that found several bugs. The tests
now serve as **regression guards** for those fixes:

| Bug | Fix | Guarding test |
|-----|-----|--------------|
| `DetectionResult(name=, scale=)` - wrong kwargs in GPU matcher | Changed to `template_name=`, `frame_index=` | `test_basic_construction`, `test_negative_frame_index` |
| `prev_frame()` double-decrement - skipped a frame every call | Removed second decrement line | `test_read_frame_out_of_bounds_negative` (boundary behavior) |
| `any` used instead of `Any` in type hints | Import `Any` from typing | (caught by mypy, not pytest) |
| Orientation binning `% 180` with 360 deg checks | Fixed bin boundaries | (logic fix, not directly testable without trueform samples) |
| Code-style rename damage: `os.path` -> `os.video_path`, `np.stack`/`np.cov` renamed, Tk option strings and kwargs renamed, task/lane/cache dict keys out of sync, `inpaint_frame` old kwargs, lost last-detection ROI | Restored | `test_static_integrity.py`, `test_app_pipeline.py` (each fix verified by re-injecting the bug) |

---

## Adding Tests

When adding new tests to this suite:

1. **Identify the function/class** in `tools/VIDEO_cursor_removal.py`
2. **Check if it needs the app** - if yes, use the `cursor_app` / `detected_app` / `masked_app` fixtures in `test_app_pipeline.py`
3. **Create or extend** a `test_{component}.py` file
4. **Import directly**: `from tools.VIDEO_cursor_removal import {function_or_class}`
5. **Use structured test data** - gradient patches, random noise with seeds, not uniform arrays
6. **Generate data inside the test** - extend `synthetic_project` rather than committing media files
7. **Run**: `python -m pytest tools/VIDEO_cursor_removal/tests/ -v`
