"""
 PLANET EXPORT
 Export logic for planet extraction.

 Extracted from image_ITEM_planet_extract.py to separate export logic
 from UI code. The ExportManager class handles exporting detected
 planets as masked (transparent) and opaque (with background) PNGs.

 Classes:
   ExportManager - Handles exporting planets to files

VERSION::20260808
"""

#region IMPORTS
# OS, regex, JSON, NumPy, PIL, image processing functions
from __future__ import annotations

import os
import re
import json
import numpy as np
from datetime import datetime
from PIL import Image

from planet_image_processing import (
    create_circular_square_image,
    create_square_with_background,
    get_wide_bg_crop,
)
#endregion


class ExportManager:
    """Handles exporting detected planets to files.

    Produces two export types:
      - Masked (_masked.png): Circular transparent mask, planet centered
      - Opaque (_opaque.png): Natural background preserved, planet centered

    Also writes an extraction_log.json summarizing the export.
    """

    #region EXP_UTIL
    # Export utilities: unique path generation, name sanitization
    @staticmethod
    def get_unique_path(output_path):
        """Get unique file path if file already exists."""
        if os.path.exists(output_path):
            base, ext = os.path.splitext(output_path)
            counter = 1
            while os.path.exists(f"{base}_{counter}{ext}"):
                counter += 1
            return f"{base}_{counter}{ext}"
        return output_path

    @staticmethod
    def _sanitize_name(name, bbox=None):
        """Sanitize a name for filesystem use."""
        safe_name = re.sub(r'[<>:"/\\|?*]', '_', name)
        if not safe_name and bbox:
            safe_name = f"planet_{bbox[0]}_{bbox[1]}"
        elif not safe_name:
            safe_name = "planet_unnamed"
        return safe_name

#endregion

    #region EXP_MAIN
    # Main export: masked + opaque PNGs with extraction log JSON
    def export_items(self, circle_items, bg_items, output_folder,
                     source_image, all_planets, padding_percent,
                     circular_mask=True, feather_edge=False, feather_px=3,
                     edge_gradient=False, edge_gradient_px=6,
                     theme_words="", detection_method="", source_image_path="",
                     debug=False):
        """Export planets from both columns with _masked and _opaque suffixes.

        Args:
            circle_items: List of item dicts for masked export
            bg_items: List of item dicts for opaque export
            output_folder: Destination folder
            source_image: PIL Image of the full source image
            all_planets: List of all planet dicts (for wide crop extent limiting)
            padding_percent: Padding fraction (0.0 to 0.5)
            circular_mask: Whether to apply circular mask to masked export
            feather_edge: Whether to feather the mask edge
            feather_px: Feather radius in pixels
            edge_gradient: Whether to apply edge gradient to masked export
            edge_gradient_px: Edge gradient falloff in pixels
            theme_words: Theme string for log
            detection_method: Detection method name for log
            source_image_path: Path to source image for log
            debug: If True, print errors

        Returns:
            (exported_circle_count, exported_bg_count)
        """
        if not circle_items and not bg_items:
            return 0, 0

        if not output_folder:
            return 0, 0

        os.makedirs(output_folder, exist_ok=True)

        exported_circle = []
        exported_bg = []

        # Export circle-only items (transparent background) with _masked suffix
        if circle_items:
            for item in circle_items:
                safe_name = self._sanitize_name(item["name"], item.get("bbox"))

                output_path = os.path.join(output_folder, f"{safe_name}_masked.png")
                output_path = self.get_unique_path(output_path)

                try:
                    final_img = create_circular_square_image(
                        item["image"],
                        padding_percent,
                        item.get("radius"),
                        circular_mask=circular_mask,
                        feather_edge=feather_edge,
                        feather_px=feather_px,
                        edge_gradient=edge_gradient,
                        edge_gradient_px=edge_gradient_px,
                    )
                    final_img.save(output_path, "PNG")
                    exported_circle.append({
                        "name": item["name"],
                        "letter": item.get("letter"),
                        "file": os.path.basename(output_path),
                        "type": "masked",
                        "center": item.get("center"),
                        "radius": item.get("radius"),
                        "output_size": final_img.size[0]
                    })
                except Exception as e:
                    if debug:
                        print(f"Error saving masked: {e}")

        # Export with-background items (preserves stars/rings/nebula) with _opaque suffix
        # Re-crop from source image with wider region to include natural background
        if bg_items:
            for item in bg_items:
                safe_name = self._sanitize_name(item["name"], item.get("bbox"))

                output_path = os.path.join(output_folder, f"{safe_name}_opaque.png")
                output_path = self.get_unique_path(output_path)

                try:
                    # Get wide crop from source image (includes natural background)
                    wide_img = get_wide_bg_crop(source_image, item, all_planets, debug=debug)
                    final_img = create_square_with_background(
                        wide_img,
                        padding_percent,
                        item.get("radius")
                    )
                    final_img.save(output_path, "PNG")
                    exported_bg.append({
                        "name": item["name"],
                        "letter": item.get("letter"),
                        "file": os.path.basename(output_path),
                        "type": "opaque",
                        "center": item.get("center"),
                        "radius": item.get("radius"),
                        "output_size": final_img.size[0]
                    })
                except Exception as e:
                    if debug:
                        print(f"Error saving opaque: {e}")

        # Save log
        log_path = os.path.join(output_folder, "extraction_log.json")
        log_data = {
            "source_image": source_image_path,
            "extraction_date": datetime.now().isoformat(),
            "theme_words": theme_words,
            "detection_method": detection_method,
            "masked_planets": exported_circle,
            "opaque_planets": exported_bg
        }

        with open(log_path, "w", encoding="utf-8") as f:
            json.dump(log_data, f, indent=2)

        return len(exported_circle), len(exported_bg)
#endregion
