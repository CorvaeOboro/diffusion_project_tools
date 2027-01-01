"""
Shared fixtures for IMAGE_subject_cropper tests.

Synthetic "website screenshots" are generated inside each test: a light page with a nav bar,
sidebar links, paragraphs of text, flat buttons, and one photo-like TARGET block at a random
position (optionally a photo-like decoy banner too). The true target box is returned with the
image, so tests can measure prediction accuracy exactly.
"""
import os
import string
import sys

import cv2
import numpy as np
import pytest

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)


#region SYNTHSHOT
SCREENSHOT_WIDTH = 1000
SCREENSHOT_HEIGHT = 720
NAV_BAR_HEIGHT = 56
SIDEBAR_RIGHT_EDGE = 210
BANNER_BOX = (230, 70, 750, 90)


def make_photo_texture(random_generator, photo_height: int, photo_width: int) -> np.ndarray:
    """Colorful smooth background + shaded blob 'object' + sensor noise: looks like a photo/render."""
    coarse_colors = random_generator.integers(0, 256, (6, 6, 3)).astype(np.float32)
    photo = cv2.resize(coarse_colors, (photo_width, photo_height), interpolation=cv2.INTER_CUBIC)
    blob_center = (int(photo_width * random_generator.uniform(0.35, 0.65)), int(photo_height * random_generator.uniform(0.35, 0.65)))
    blob_axes = (int(photo_width * random_generator.uniform(0.15, 0.3)), int(photo_height * random_generator.uniform(0.15, 0.3)))
    blob_mask = np.zeros((photo_height, photo_width), np.float32)
    cv2.ellipse(blob_mask, blob_center, blob_axes, float(random_generator.uniform(0, 180)), 0, 360, 1.0, -1)
    blob_mask = cv2.GaussianBlur(blob_mask, (0, 0), 3)
    shading = np.linspace(1.2, 0.5, photo_width, dtype=np.float32)[None, :, None]
    blob_color = random_generator.integers(40, 256, 3).astype(np.float32)
    photo = photo * (1 - blob_mask[..., None]) + blob_color * shading * blob_mask[..., None]
    photo += random_generator.normal(0, 6, photo.shape).astype(np.float32)
    return np.clip(photo, 0, 255).astype(np.uint8)


def random_words(random_generator, word_count: int) -> str:
    return " ".join("".join(random_generator.choice(list(string.ascii_lowercase), int(random_generator.integers(2, 9))))
                    for _ in range(word_count))


def boxes_overlap(first_box, second_box, margin: int = 6) -> bool:
    return not (first_box[0] + first_box[2] + margin <= second_box[0] or second_box[0] + second_box[2] + margin <= first_box[0]
                or first_box[1] + first_box[3] + margin <= second_box[1] or second_box[1] + second_box[3] + margin <= first_box[1])


def make_synthetic_screenshot(seed: int, include_banner: bool = False, target_box=None):
    """Returns (screenshot_bgr, target_box). Same seed -> same screenshot."""
    random_generator = np.random.default_rng(seed)
    page_shade = int(random_generator.integers(238, 256))
    screenshot = np.full((SCREENSHOT_HEIGHT, SCREENSHOT_WIDTH, 3), page_shade, np.uint8)
    nav_color = tuple(int(value) for value in random_generator.integers(20, 90, 3))
    cv2.rectangle(screenshot, (0, 0), (SCREENSHOT_WIDTH, NAV_BAR_HEIGHT), nav_color, -1)
    for nav_item_index in range(6):
        cv2.putText(screenshot, random_words(random_generator, 1).upper(), (30 + nav_item_index * 140, 35),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (240, 240, 240), 1, cv2.LINE_AA)
    for link_index in range(14):
        cv2.putText(screenshot, random_words(random_generator, 2), (20, 100 + link_index * 32), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (180, 90, 30), 1, cv2.LINE_AA)
    content_top = NAV_BAR_HEIGHT + 20
    if include_banner:
        banner_left, banner_top, banner_width, banner_height = BANNER_BOX
        screenshot[banner_top:banner_top + banner_height, banner_left:banner_left + banner_width] = \
            make_photo_texture(random_generator, banner_height, banner_width)
        content_top = banner_top + banner_height + 20
    if target_box is None:
        target_width, target_height = int(random_generator.integers(180, 340)), int(random_generator.integers(150, 300))
        target_box = (int(random_generator.integers(SIDEBAR_RIGHT_EDGE + 30, SCREENSHOT_WIDTH - target_width - 20)),
                      int(random_generator.integers(content_top, SCREENSHOT_HEIGHT - target_height - 20)), target_width, target_height)
    target_left, target_top, target_width, target_height = target_box
    screenshot[target_top:target_top + target_height, target_left:target_left + target_width] = \
        make_photo_texture(random_generator, target_height, target_width)
    occupied_boxes = [target_box]
    for _ in range(3):
        button_box = (int(random_generator.integers(SIDEBAR_RIGHT_EDGE + 20, SCREENSHOT_WIDTH - 140)),
                      int(random_generator.integers(content_top, SCREENSHOT_HEIGHT - 40)), 120, 34)
        if any(boxes_overlap(button_box, occupied_box) for occupied_box in occupied_boxes):
            continue
        button_color = tuple(int(value) for value in random_generator.integers(30, 220, 3))
        cv2.rectangle(screenshot, button_box[:2], (button_box[0] + button_box[2], button_box[1] + button_box[3]), button_color, -1)
        cv2.putText(screenshot, random_words(random_generator, 1).upper(), (button_box[0] + 12, button_box[1] + 23),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        occupied_boxes.append(button_box)
    for text_line_top in range(content_top, SCREENSHOT_HEIGHT - 20, 22):
        line_left = SIDEBAR_RIGHT_EDGE + 30
        while line_left < SCREENSHOT_WIDTH - 60:
            phrase = random_words(random_generator, int(random_generator.integers(2, 6)))
            (phrase_width, _), _ = cv2.getTextSize(phrase, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
            phrase_box = (line_left, text_line_top, phrase_width, 16)
            if line_left + phrase_width < SCREENSHOT_WIDTH - 20 and not any(boxes_overlap(phrase_box, occupied_box) for occupied_box in occupied_boxes):
                cv2.putText(screenshot, phrase, (line_left, text_line_top + 12), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (60, 60, 60), 1, cv2.LINE_AA)
            line_left += phrase_width + 12
    return screenshot, tuple(int(value) for value in target_box)


def write_screenshot_folder(folder_path, seeds, include_banner=False):
    """Write synthetic screenshots as PNG files; returns {path: target_box}."""
    os.makedirs(folder_path, exist_ok=True)
    target_boxes_by_path = {}
    for seed in seeds:
        screenshot, target_box = make_synthetic_screenshot(seed, include_banner=include_banner)
        screenshot_path = os.path.join(str(folder_path), f"shot_{seed:03d}.png")
        cv2.imwrite(screenshot_path, screenshot)
        target_boxes_by_path[screenshot_path] = target_box
    return target_boxes_by_path

#endregion


#region DARKSHOT
# Modeled on real stock-site screenshots: dark browser + page UI, and the TARGET is an image
# block with a FLAT background (gray / white / slate) holding a small pixel-art sprite and
# sparse watermark text - i.e. low texture, recognizable mainly by its framed rectangle.
DARK_SCREENSHOT_WIDTH = 1280
DARK_SCREENSHOT_HEIGHT = 720


def make_dark_ui_screenshot(seed: int):
    """Returns (screenshot_bgr, target_box)."""
    random_generator = np.random.default_rng(seed)
    screenshot = np.full((DARK_SCREENSHOT_HEIGHT, DARK_SCREENSHOT_WIDTH, 3), 22, np.uint8)
    cv2.rectangle(screenshot, (0, 0), (DARK_SCREENSHOT_WIDTH, 34), (48, 48, 48), -1)
    for tab_index in range(14):
        cv2.rectangle(screenshot, (8 + tab_index * 60, 6), (60 + tab_index * 60, 30), (70, 70, 140), -1)
    cv2.rectangle(screenshot, (0, 34), (DARK_SCREENSHOT_WIDTH, 64), (35, 35, 35), -1)
    cv2.putText(screenshot, "site.com/image-vector/" + random_words(random_generator, 3).replace(" ", "-"), (60, 55),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1, cv2.LINE_AA)
    for menu_index in range(8):
        cv2.putText(screenshot, random_words(random_generator, 1).title(), (300 + menu_index * 90, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    (220, 220, 220), 1, cv2.LINE_AA)
    cv2.rectangle(screenshot, (14, 130), (DARK_SCREENSHOT_WIDTH - 14, 160), (40, 40, 40), -1)
    block_side = int(random_generator.integers(300, 380))
    target_box = (int(random_generator.integers(150, 360)), int(random_generator.integers(185, DARK_SCREENSHOT_HEIGHT - block_side - 10)), block_side, block_side)
    target_left, target_top = target_box[:2]
    cv2.rectangle(screenshot, (12, 175), (target_left + block_side + 160, DARK_SCREENSHOT_HEIGHT - 4), (28, 28, 28), -1)
    block_color = [(68, 64, 60), (250, 250, 250), (60, 56, 44)][seed % 3]
    image_block = np.full((block_side, block_side, 3), block_color, np.uint8)
    watermark_color = tuple(int(np.clip(channel + (-25 if sum(block_color) > 400 else 25), 0, 255)) for channel in block_color)
    for _ in range(6):
        cv2.putText(image_block, "stockmark", (int(random_generator.integers(0, block_side - 120)), int(random_generator.integers(30, block_side - 10))),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, watermark_color, 1, cv2.LINE_AA)
    pixel_size = block_side // 24
    sprite_left, sprite_top = block_side // 3, block_side // 3
    for sprite_row in range(10):
        for sprite_column in range(10):
            if random_generator.random() < 0.55:
                sprite_color = tuple(int(value) for value in random_generator.integers(30, 240, 3))
                cv2.rectangle(image_block, (sprite_left + sprite_column * pixel_size, sprite_top + sprite_row * pixel_size),
                              (sprite_left + (sprite_column + 1) * pixel_size - 1, sprite_top + (sprite_row + 1) * pixel_size - 1), sprite_color, -1)
    screenshot[target_top:target_top + block_side, target_left:target_left + block_side] = image_block
    side_panel_left = target_left + block_side + 200
    cv2.rectangle(screenshot, (side_panel_left, 185), (DARK_SCREENSHOT_WIDTH - 20, 480), (60, 60, 60), 1)
    for text_line_index in range(9):
        cv2.putText(screenshot, random_words(random_generator, 4), (side_panel_left + 14, 215 + text_line_index * 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (220, 220, 220), 1, cv2.LINE_AA)
    cv2.rectangle(screenshot, (side_panel_left, 520), (DARK_SCREENSHOT_WIDTH - 20, 556), (40, 30, 120), -1)
    cv2.rectangle(screenshot, (0, DARK_SCREENSHOT_HEIGHT - 34), (DARK_SCREENSHOT_WIDTH, DARK_SCREENSHOT_HEIGHT), (45, 35, 30), -1)
    return screenshot, target_box


def write_dark_screenshot_folder(folder_path, seeds):
    os.makedirs(folder_path, exist_ok=True)
    target_boxes_by_path = {}
    for seed in seeds:
        screenshot, target_box = make_dark_ui_screenshot(seed)
        screenshot_path = os.path.join(str(folder_path), f"dark_{seed:03d}.png")
        cv2.imwrite(screenshot_path, screenshot)
        target_boxes_by_path[screenshot_path] = target_box
    return target_boxes_by_path

#endregion


@pytest.fixture
def training_folder(tmp_path):
    return str(tmp_path / "training")
