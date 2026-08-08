# IMAGE Item Planet Extract

A tool to find and extract circular planets from composite space images.

## Overview

- Loads a composite image that contains one or more planets on a dark background.
- Finds each planet circle with Hough circle detection.
- Lets the user add, move, resize, lock, or delete planets with the mouse.
- Reads the text label below each planet with OCR (Tesseract or EasyOCR).
- Exports each planet as a PNG file in two formats:
  - **Masked** (`_masked.png`): circular cutout with transparent background.
  - **Opaque** (`_opaque.png`): square cutout that keeps the natural starfield.
- Writes an `extraction_log.json` that records all exported items.
- Moves the source image to a `completed/` subfolder when the user is done.

## Workflow

1. Start the tool: `python image_ITEM_planet_extract.py`
2. Drag an image onto the window, or use **File > Open Image**.
3. Click **Detect Planets** to find planets automatically.
4. Adjust the results:
   - **Left-click** on empty space: add a hint point for detection.
   - **Left-click** inside a planet: expand the planet radius.
   - **Right-click**: mark a BAD point (the planet will not cover this point).
   - **Middle-click** on a planet: select it.
   - **Middle-drag**: move the selected planet.
   - **Mouse wheel**: change the radius of the selected planet.
   - **Left-drag** on a planet rim: trace the edge to fit the circle.
   - **C key**: clear the traced edge points on the selected planet.
5. Click **Run OCR** to read the text labels.
6. Click **Export Planets** to save the PNG files.

## Detection Settings

| Setting | Purpose |
|---|---|
| Detection method | Circle (Hough), Contour (Auto), or Grid Split |
| Threshold | Hough sensitivity (lower = more detections) |
| Min Radius | Smallest planet radius to find |
| Max | Maximum number of planets (0 = unlimited, 1 = single big planet) |
| Padding % | Border added around each exported planet |
| Circular Mask | Apply a circular transparency mask to masked output |
| Edge Gradient | Add a black fade at the edge of masked output |
| Feather Edge | Soften the mask edge to prevent hard borders |

## Output

The tool writes files to the `wip/` subfolder next to the source image:

```
wip/
  planetname_A_masked.png
  planetname_A_opaque.png
  planetname_B_masked.png
  planetname_B_opaque.png
  extraction_log.json
```

Each planet gets a letter (A, B, C, ...). If two planets have the same name, the second gets a `_v2` suffix.

## Detection Database

The tool saves a `<imagename>_detection_db.json` next to the source image. This file stores:

- **Locked detections**: planets the user confirmed. These stay when the user runs detection again.
- **Rejected regions**: areas the user marked as bad. The tool does not detect planets here again.
- **Negative points**: BAD markers that prevent any planet circle from covering them.
- **Boundary trace points**: rim samples from left-drag tracing.

When the user loads the same image again, the tool reads this file and restores the saved state.

## Dependencies

| Package | Required | Purpose |
|---|---|---|
| PyQt5 | Yes | GUI framework |
| Pillow (PIL) | Yes | Image loading and saving |
| numpy | Yes | Array operations |
| opencv-python (cv2) | No | Circle and edge detection |
| pytesseract | No | OCR text recognition |
| easyocr | No | Alternative OCR engine |
| qdarkstyle | No | Dark theme for the GUI |

## File Structure

```
image_ITEM_planet_extract.py   Main window and core logic (2071 lines)
planet_ui_builder.py           UI construction mixin (436 lines)
planet_interaction.py          Mouse input and planet editing mixin (780 lines)
planet_detection_controller.py Detection and candidate queue mixin (590 lines)
planet_column_ops.py           Column display and item operations mixin (438 lines)
planet_state.py                State lifecycle, DB, constraints, naming (402 lines)
planet_export.py               Export logic (184 lines)
planet_image_processing.py     Image transform functions (547 lines)
planet_detection_helpers.py    Pure CV detection functions (419 lines)
```

The main class `ItemPlanetExtractUI` uses multiple inheritance to combine the four mixins. Each mixin provides a group of methods that use `self` in the same way as the main class.

## Auxiliary Scripts

| Script | Purpose |
|---|---|
| `detection_benchmark.py` | Test detection accuracy on synthetic images |
| `detection_methods.py` | Alternative detection method implementations |
| `detection_method_comparison.py` | Compare detection methods side by side |
| `hypersweep_detection.py` | Sweep Hough parameters to find the best config |
| `export_dataset_pairs.py` | Export image pairs for dataset training |
| `planet_dev_dashboard.py` | Development dashboard for tuning parameters |
