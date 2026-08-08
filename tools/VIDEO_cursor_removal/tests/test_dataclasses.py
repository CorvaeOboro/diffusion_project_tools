"""
Tests for DetectionResult and TrackPoint dataclasses.
Verifies construction, field access, and edge cases.
"""
import pytest
from tools.VIDEO_cursor_removal import DetectionResult, TrackPoint


class TestDetectionResult:
    def test_basic_construction(self):
        det = DetectionResult(frame_index=0, bbox=(10, 20, 30, 40), score=0.95, template_name="cursor")
        assert det.frame_index == 0
        assert det.bbox == (10, 20, 30, 40)
        assert det.score == 0.95
        assert det.template_name == "cursor"

    def test_negative_frame_index(self):
        """GPU matcher uses frame_index=-1 as placeholder."""
        det = DetectionResult(frame_index=-1, bbox=(0, 0, 10, 10), score=0.5, template_name="t@1.00")
        assert det.frame_index == -1

    def test_zero_score(self):
        det = DetectionResult(frame_index=0, bbox=(0, 0, 1, 1), score=0.0, template_name="x")
        assert det.score == 0.0

    def test_equality(self):
        a = DetectionResult(frame_index=1, bbox=(5, 5, 10, 10), score=0.8, template_name="a")
        b = DetectionResult(frame_index=1, bbox=(5, 5, 10, 10), score=0.8, template_name="a")
        assert a == b

    def test_inequality_different_score(self):
        a = DetectionResult(frame_index=1, bbox=(5, 5, 10, 10), score=0.8, template_name="a")
        b = DetectionResult(frame_index=1, bbox=(5, 5, 10, 10), score=0.9, template_name="a")
        assert a != b


class TestTrackPoint:
    def test_basic_construction(self):
        tp = TrackPoint(frame_index=42, bbox=(100, 200, 50, 60), score=0.75)
        assert tp.frame_index == 42
        assert tp.bbox == (100, 200, 50, 60)
        assert tp.score == 0.75

    def test_equality(self):
        a = TrackPoint(frame_index=0, bbox=(0, 0, 10, 10), score=1.0)
        b = TrackPoint(frame_index=0, bbox=(0, 0, 10, 10), score=1.0)
        assert a == b
