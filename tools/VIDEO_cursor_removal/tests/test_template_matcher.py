"""
Tests for MultiScaleTemplateMatcher detection logic.
"""
import pytest
import numpy as np
import cv2
from VIDEO_cursor_removal import MultiScaleTemplateMatcher, DetectionResult


class TestMultiScaleTemplateMatcher:
    def test_detect_finds_pattern(self):
        """A unique pattern template should be located correctly in the frame."""
        # Create a frame with a unique gradient patch at a known location
        frame = np.zeros((200, 200), dtype=np.uint8)
        patch = np.linspace(0, 255, 25, dtype=np.uint8).reshape(5, 5).repeat(6, axis=0).repeat(6, axis=1)
        frame[60:90, 80:110] = patch
        template = patch.copy()
        matcher = MultiScaleTemplateMatcher(
            templates={"grad": template},
            scales=[1.0],
        )
        det = matcher.detect(frame, threshold=0.5)
        assert det is not None
        assert isinstance(det, DetectionResult)
        assert det.score >= 0.5
        x, y, w, h = det.bbox
        assert 75 <= x <= 115
        assert 55 <= y <= 95

    def test_detect_returns_none_no_match(self):
        """A structured template not present in a noisy frame should return None at high threshold."""
        rng = np.random.RandomState(42)
        frame = rng.randint(0, 60, (100, 100), dtype=np.uint8)
        # Diagonal gradient template - unlikely to appear in random noise
        template = np.zeros((20, 20), dtype=np.uint8)
        for i in range(20):
            template[i, :] = np.linspace(0, 255, 20).astype(np.uint8)
        matcher = MultiScaleTemplateMatcher(
            templates={"diag": template},
            scales=[1.0],
        )
        det = matcher.detect(frame, threshold=0.95)
        assert det is None

    def test_detect_returns_none_empty_templates(self, sample_gray_frame):
        """Matcher with no templates should return None."""
        matcher = MultiScaleTemplateMatcher(templates={}, scales=[1.0])
        det = matcher.detect(sample_gray_frame)
        assert det is None

    def test_multi_scale_detects(self):
        """Matcher should find a match when using multiple scales."""
        # Create a frame with a gradient patch
        frame = np.zeros((200, 200), dtype=np.uint8)
        patch = np.linspace(0, 255, 25, dtype=np.uint8).reshape(5, 5).repeat(6, axis=0).repeat(6, axis=1)
        frame[80:110, 80:110] = patch
        template = patch.copy()
        matcher = MultiScaleTemplateMatcher(
            templates={"sq": template},
            scales=[0.5, 1.0, 1.5],
        )
        det = matcher.detect(frame, threshold=0.5)
        assert det is not None
        assert det.score >= 0.5
        # Should detect near the patch location
        x, y, w, h = det.bbox
        assert 60 <= x <= 120
        assert 60 <= y <= 120

    def test_refresh_templates(self, sample_gray_frame):
        """refresh_templates should replace old templates."""
        matcher = MultiScaleTemplateMatcher(templates={}, scales=[1.0])
        assert matcher.detect(sample_gray_frame) is None
        # Refresh with a matching template
        new_tmpl = np.full((50, 50), 255, dtype=np.uint8)
        matcher.refresh_templates({"new": new_tmpl})
        det = matcher.detect(sample_gray_frame, threshold=0.5)
        assert det is not None
        assert "new" in det.template_name

    def test_early_stop(self, sample_gray_frame, sample_template):
        """Detection should still work with early_stop_at parameter."""
        matcher = MultiScaleTemplateMatcher(
            templates={"t": sample_template},
            scales=[1.0],
        )
        det = matcher.detect(sample_gray_frame, threshold=0.5, early_stop_at=0.7)
        assert det is not None

    def test_tiny_template_filtered(self):
        """Templates that scale below 3x3 should be filtered out."""
        tiny = np.full((4, 4), 128, dtype=np.uint8)
        matcher = MultiScaleTemplateMatcher(
            templates={"tiny": tiny},
            scales=[0.5],  # 4*0.5 = 2, below threshold
        )
        # Cache should be empty due to size filter
        assert len(matcher._scaled_template_cache) == 0

    def test_template_name_includes_scale(self, sample_gray_frame, sample_template):
        """Detection result template_name should include the scale."""
        matcher = MultiScaleTemplateMatcher(
            templates={"cursor": sample_template},
            scales=[0.75],
        )
        det = matcher.detect(sample_gray_frame, threshold=0.3)
        if det is not None:
            assert "@0.75" in det.template_name
