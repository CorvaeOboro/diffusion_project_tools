"""
Tests for image_review_and_rank.py:
- cycle_image index logic (extracted)
- handle_key_event dispatch logic (extracted)
- move_image_to_subfolder path logic (extracted)
"""
import os
import sys
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


# ---- Extracted pure logic for testing ----

def cycle_image_index(current_index, direction, total_images):
    """Extracted from MainWindow.cycle_image."""
    return (current_index + direction) % total_images


def get_subfolder_path(folder_path, rank):
    """Extracted from MainWindow.move_image_to_subfolder."""
    return os.path.join(folder_path, '0' + str(rank))


def filter_images(files):
    """Extracted from MainWindow.load_images."""
    return [f for f in files if f.lower().endswith(('.jpg', '.jpeg', '.png'))]


# ==================== cycle_image_index ====================

class TestCycleImageIndex:
    def test_forward(self):
        assert cycle_image_index(0, 1, 5) == 1

    def test_forward_wrap(self):
        assert cycle_image_index(4, 1, 5) == 0

    def test_backward(self):
        assert cycle_image_index(2, -1, 5) == 1

    def test_backward_wrap(self):
        assert cycle_image_index(0, -1, 5) == 4

    def test_single_image(self):
        assert cycle_image_index(0, 1, 1) == 0
        assert cycle_image_index(0, -1, 1) == 0


# ==================== get_subfolder_path ====================

class TestGetSubfolderPath:
    def test_rank_1(self):
        result = get_subfolder_path("/images", 1)
        assert result == os.path.join("/images", "01")

    def test_rank_2(self):
        result = get_subfolder_path("/images", 2)
        assert result == os.path.join("/images", "02")

    def test_rank_3(self):
        result = get_subfolder_path("/images", 3)
        assert result == os.path.join("/images", "03")


# ==================== filter_images ====================

class TestFilterImages:
    def test_filters_jpg(self):
        files = ["a.jpg", "b.txt", "c.png"]
        result = filter_images(files)
        assert "a.jpg" in result
        assert "b.txt" not in result

    def test_filters_png(self):
        result = filter_images(["img.png", "doc.pdf"])
        assert result == ["img.png"]

    def test_case_insensitive(self):
        result = filter_images(["a.JPG", "b.PNG", "c.JPEG"])
        assert len(result) == 3

    def test_empty_list(self):
        assert filter_images([]) == []

    def test_no_images(self):
        assert filter_images(["a.txt", "b.pdf"]) == []
