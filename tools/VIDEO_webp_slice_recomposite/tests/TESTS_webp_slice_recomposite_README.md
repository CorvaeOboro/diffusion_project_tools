# Tests: VIDEO_webp_slice_recomposite

## Overview
Test suite for `tools/VIDEO_webp_slice_recomposite/VIDEO_webp_slice_recomposite.py` — a Tkinter dark-mode tool that applies an ordered stack of slice operations (move / copy / erase / collapse) to every frame of an animated WebP and re-encodes it with the original timing.

## Test Files

### `test_webp_slice_recomposite.py`
- **norm_rect** - corner sorting, frame clamping, degenerate rejection
- **collapse_band** - single-rect band, two-marker band (gap between inner edges), draw-order invariance, overlapping-marker rejection, horizontal axis
- **collapse_is_full_span** - full vs local classification
- **apply_inplace_op** - erase fill, move (source cleared + patch relocated), copy (source kept), off-canvas paste clipping
- **apply_local_collapse** - column/row shifting within a partial span, fill of vacated strips, both directions
- **process_frame_rgba** - full-span collapse shrinks height/width, disabled ops skipped, overlapping bands merged, in-place ops compose before collapse
- **compute_output_size** - per-axis shrink, ignores local/disabled ops
- **serialize/deserialize** - op stack JSON round-trip

## Running
```bash
pytest tools/VIDEO_webp_slice_recomposite/tests/ -v
```
