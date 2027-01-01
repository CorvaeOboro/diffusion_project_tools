"""
VIDEO Flow Stutter Analyzer - Intensive optical flow and frame stutter analysis

Analyzes rendered videos for subtle temporal defects:
- Single frames placed in wrong order (temporal discontinuities)
- Stuttering panning motion (motion freeze / micro-stutters)
- Inconsistent camera motion (jerky pans, unstable motion)
- Framerate inconsistencies (duplicate frames, timing gaps)

STATUS:: working
VERSION:: 20270101
DESCRIPTIONSHORT:: Optical-flow video analyzer for frame-order errors, duplicate frames, motion freezes, jerky pans, and temporal coherence problems.
DESCRIPTIONLONG:: PyQt desktop and command-line utility that extracts video frames, computes Farneback optical flow, measures dominant camera motion, frame-to-frame mean-squared error, motion smoothness, and temporal coherence, detects and deduplicates stutter anomalies, visualizes motion graphs with zoomable timeline and flow previews, preloads inspection frames, and exports JSON analysis reports.
NAMESHORT:: Flow Stutter
NAMELONG:: VIDEO Flow Stutter Analyzer
"""

#region IMPORT
import argparse
import json
import math
import os
import sys
from dataclasses import asdict, dataclass
from typing import List, Optional, Tuple

import cv2
import numpy as np
from PyQt5 import QtCore, QtGui, QtWidgets
#endregion


#region CONST
VIDEO_FLOW_STUTTER_WINDOW_BG_COLOR = "#1a1a1a"
VIDEO_FLOW_STUTTER_PANEL_BG_COLOR = "#2b2b2b"
VIDEO_FLOW_STUTTER_BORDER_COLOR = "#404040"
VIDEO_FLOW_STUTTER_INPUT_FIELD_BG_COLOR = "#000000"
VIDEO_FLOW_STUTTER_INPUT_FIELD_FG_COLOR = "#d3d3d3"
VIDEO_FLOW_STUTTER_INPUT_SELECT_BG_COLOR = "#3a5070"
VIDEO_FLOW_STUTTER_STATIC_LABEL_FG_COLOR = "#b8b8b8"
VIDEO_FLOW_STUTTER_BUTTON_FG_COLOR = "#e8e8e8"
VIDEO_FLOW_STUTTER_SCROLLBAR_SLIDER_COLOR = "#1e90ff"
VIDEO_FLOW_STUTTER_SCROLLBAR_SLIDER_ACTIVE_COLOR = "#4dabff"
VIDEO_FLOW_STUTTER_SCROLLBAR_TROUGH_COLOR = "#161616"

VIDEO_FLOW_STUTTER_TIMELINE_BG_COLOR = "#1e1e1e"
VIDEO_FLOW_STUTTER_TIMELINE_AXIS_COLOR = "#505050"
VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR = "#969696"
VIDEO_FLOW_STUTTER_MOTION_GRAPH_COLOR = "#00b4ff"
VIDEO_FLOW_STUTTER_SMOOTH_GRAPH_COLOR = "#00dc78"
VIDEO_FLOW_STUTTER_COHERENCE_GRAPH_COLOR = "#dcb400"
VIDEO_FLOW_STUTTER_CRITICAL_COLOR = "#ff0000"
VIDEO_FLOW_STUTTER_HIGH_COLOR = "#ff6400"
VIDEO_FLOW_STUTTER_MEDIUM_COLOR = "#ffc800"
VIDEO_FLOW_STUTTER_LOW_COLOR = "#c8c8c8"

VIDEO_FLOW_STUTTER_TRANSPORT_BUTTON_STYLE = (
    "QPushButton { background-color: #3d5c42; color: #e8e8e8; font-weight: bold; "
    "border: 1px solid #2e4732; border-radius: 3px; padding: 5px 10px; }"
    "QPushButton:hover { background-color: #4c7252; }"
    "QPushButton:pressed { background-color: #2e4732; }"
    "QPushButton:disabled { background-color: #333333; color: #777777; }"
)
VIDEO_FLOW_STUTTER_ANALYSIS_BUTTON_STYLE = (
    "QPushButton { background-color: #3a5070; color: #e8e8e8; font-weight: bold; "
    "border: 1px solid #2c3e57; border-radius: 3px; padding: 5px 10px; }"
    "QPushButton:hover { background-color: #486388; }"
    "QPushButton:pressed { background-color: #2c3e57; }"
    "QPushButton:disabled { background-color: #333333; color: #777777; }"
)
VIDEO_FLOW_STUTTER_USEREDIT_BUTTON_STYLE = (
    "QPushButton { background-color: #57446e; color: #e8e8e8; font-weight: bold; "
    "border: 1px solid #42344f; border-radius: 3px; padding: 5px 10px; }"
    "QPushButton:hover { background-color: #6a5484; }"
    "QPushButton:pressed { background-color: #42344f; }"
    "QPushButton:disabled { background-color: #333333; color: #777777; }"
)

VIDEO_FLOW_STUTTER_BASE_QSS = """
QWidget {
    background-color: #1a1a1a;
    color: #b8b8b8;
    font-size: 11px;
}
QGroupBox {
    border: 1px solid #404040;
    border-radius: 5px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: bold;
    color: #b8b8b8;
    background-color: #242424;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QTextEdit {
    background-color: #000000;
    border: 1px solid #404040;
    border-radius: 3px;
    padding: 5px;
    color: #d3d3d3;
    selection-background-color: #3a5070;
    selection-color: #d3d3d3;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus {
    border: 1px solid #1e90ff;
}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    background-color: #242424;
    border-left: 1px solid #404040;
    width: 16px;
}
QLabel {
    color: #b8b8b8;
    background-color: transparent;
}
QProgressBar {
    border: 1px solid #404040;
    border-radius: 3px;
    background-color: #000000;
    color: #d3d3d3;
    text-align: center;
}
QProgressBar::chunk {
    background-color: #3a5070;
    border-radius: 3px;
}
QScrollBar:vertical {
    background-color: #161616;
    width: 12px;
    margin: 0px;
}
QScrollBar::handle:vertical {
    background-color: #1e90ff;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background-color: #4dabff;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    background-color: #1e90ff;
    height: 12px;
    subcontrol-position: bottom;
}
QScrollBar::sub-line:vertical {
    subcontrol-position: top;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background-color: #161616;
}
QScrollBar:horizontal {
    background-color: #161616;
    height: 12px;
    margin: 0px;
}
QScrollBar::handle:horizontal {
    background-color: #1e90ff;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background-color: #4dabff;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    background-color: #1e90ff;
    width: 12px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background-color: #161616;
}
QSlider::groove:horizontal {
    background-color: #161616;
    border: 1px solid #404040;
    height: 6px;
}
QSlider::handle:horizontal {
    background-color: #1e90ff;
    width: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QSlider::handle:horizontal:hover {
    background-color: #4dabff;
}
QSlider::sub-page:horizontal {
    background-color: #3a5070;
}
"""
#endregion


#region MODEL
@dataclass
class VideoFlowStutterFrameMetrics:
    frame_idx: int
    timestamp_s: float
    flow_magnitude_mean: float
    flow_magnitude_median: float
    flow_magnitude_std: float
    dominant_angle: float
    dominant_magnitude: float
    camera_dx: float
    camera_dy: float
    motion_smoothness: float
    temporal_coherence: float
    mse_vs_prev: float
    is_duplicate: bool


@dataclass
class VideoFlowStutterAnomaly:
    frame_idx: int
    timestamp_s: float
    anomaly_type: str
    severity: str
    score: float
    description: str


@dataclass
class VideoFlowStutterAnalysisResult:
    video_path: str
    frame_count: int
    fps: float
    duration_s: float
    resolution: Tuple[int, int]
    metrics: List[dict]
    anomalies: List[dict]
    overall_motion_smoothness: float
    overall_temporal_coherence: float
    duplicate_frame_count: int
    critical_anomaly_count: int
    notes: str = ""
#endregion


#region CORE
class VideoFlowStutterAnalyzer:
    def __init__(self, analysis_resize_factor: float = 0.5, optical_flow_window_size: int = 15):
        self.analysis_resize_factor = analysis_resize_factor
        self.optical_flow_window_size = optical_flow_window_size

    def extract_analysis_frames(self, video_file_path: str, maximum_frame_count: Optional[int] = None):
        video_capture = cv2.VideoCapture(video_file_path)
        if not video_capture.isOpened():
            raise RuntimeError(f"Cannot open video: {video_file_path}")
        video_frames_per_second = video_capture.get(cv2.CAP_PROP_FPS)
        total_video_frame_count = int(video_capture.get(cv2.CAP_PROP_FRAME_COUNT))
        original_frame_width = int(video_capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        original_frame_height = int(video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        extracted_gray_frames = []
        frame_timestamps = []
        extracted_frame_count = 0
        print(f"[EXTRACT] Video: {original_frame_width}x{original_frame_height} @ {video_frames_per_second:.2f}fps, {total_video_frame_count} frames")
        while True:
            frame_read_success, video_frame_bgr = video_capture.read()
            if not frame_read_success:
                break
            if maximum_frame_count and extracted_frame_count >= maximum_frame_count:
                break
            if self.analysis_resize_factor != 1.0:
                video_frame_bgr = cv2.resize(
                    video_frame_bgr,
                    None,
                    fx=self.analysis_resize_factor,
                    fy=self.analysis_resize_factor,
                    interpolation=cv2.INTER_AREA,
                )
            grayscale_frame = cv2.cvtColor(video_frame_bgr, cv2.COLOR_BGR2GRAY)
            extracted_gray_frames.append(grayscale_frame)
            frame_timestamps.append(extracted_frame_count / video_frames_per_second if video_frames_per_second > 0 else 0.0)
            extracted_frame_count += 1
            if extracted_frame_count % 100 == 0:
                print(f"[EXTRACT] Read {extracted_frame_count} frames...")
        video_capture.release()
        print(f"[EXTRACT] Done. Extracted {len(extracted_gray_frames)} frames.")
        return extracted_gray_frames, frame_timestamps, video_frames_per_second, (original_frame_width, original_frame_height)

    def compute_optical_flow_fields(self, extracted_gray_frames: List[np.ndarray]) -> List[np.ndarray]:
        optical_flow_fields = []
        print("[FLOW] Computing optical flow...")
        for frame_index in range(1, len(extracted_gray_frames)):
            optical_flow_field = cv2.calcOpticalFlowFarneback(
                extracted_gray_frames[frame_index - 1],
                extracted_gray_frames[frame_index],
                None,
                pyr_scale=0.5,
                levels=3,
                winsize=self.optical_flow_window_size,
                iterations=3,
                poly_n=5,
                poly_sigma=1.2,
                flags=0,
            )
            optical_flow_fields.append(optical_flow_field)
            if frame_index % 100 == 0:
                print(f"[FLOW] Computed {frame_index} flow fields...")
        print(f"[FLOW] Done. {len(optical_flow_fields)} flow fields.")
        return optical_flow_fields

    def compute_frame_mean_squared_errors(self, extracted_gray_frames: List[np.ndarray]) -> List[float]:
        frame_mean_squared_errors = [0.0]
        for frame_index in range(1, len(extracted_gray_frames)):
            frame_difference = cv2.absdiff(extracted_gray_frames[frame_index], extracted_gray_frames[frame_index - 1])
            frame_mean_squared_error = float(np.mean(frame_difference.astype(np.float32) ** 2))
            frame_mean_squared_errors.append(frame_mean_squared_error)
        return frame_mean_squared_errors

    def replace_frame_metric(self, source_frame_metric: VideoFlowStutterFrameMetrics, **metric_update_values) -> VideoFlowStutterFrameMetrics:
        frame_metric_dict = asdict(source_frame_metric)
        frame_metric_dict.update(metric_update_values)
        return VideoFlowStutterFrameMetrics(**frame_metric_dict)

    def analyze_frame_motion(
        self,
        optical_flow_fields: List[np.ndarray],
        extracted_gray_frames: List[np.ndarray],
        frame_timestamps: List[float],
    ) -> List[VideoFlowStutterFrameMetrics]:
        frame_mean_squared_errors = self.compute_frame_mean_squared_errors(extracted_gray_frames)
        frame_metrics_list = []
        optical_flow_magnitude_fields = []
        dominant_motion_x_values = []
        dominant_motion_y_values = []

        for optical_flow_field in optical_flow_fields:
            optical_flow_x_component = optical_flow_field[..., 0]
            optical_flow_y_component = optical_flow_field[..., 1]
            optical_flow_magnitude = np.sqrt(optical_flow_x_component ** 2 + optical_flow_y_component ** 2)
            optical_flow_magnitude_fields.append(optical_flow_magnitude)
            dominant_motion_x = float(np.median(optical_flow_x_component))
            dominant_motion_y = float(np.median(optical_flow_y_component))
            dominant_motion_x_values.append(dominant_motion_x)
            dominant_motion_y_values.append(dominant_motion_y)

        nonzero_frame_mse_values = (
            np.array(frame_mean_squared_errors[1:]) if len(frame_mean_squared_errors) > 1 else np.array([])
        )
        duplicate_frame_threshold = (
            max(np.percentile(nonzero_frame_mse_values, 10) * 0.3, 1.0)
            if len(nonzero_frame_mse_values) > 0
            else 1.0
        )

        for frame_index in range(len(extracted_gray_frames)):
            if frame_index == 0:
                frame_metrics_list.append(VideoFlowStutterFrameMetrics(
                    frame_idx=frame_index,
                    timestamp_s=frame_timestamps[frame_index],
                    flow_magnitude_mean=0.0,
                    flow_magnitude_median=0.0,
                    flow_magnitude_std=0.0,
                    dominant_angle=0.0,
                    dominant_magnitude=0.0,
                    camera_dx=0.0,
                    camera_dy=0.0,
                    motion_smoothness=1.0,
                    temporal_coherence=1.0,
                    mse_vs_prev=frame_mean_squared_errors[frame_index],
                    is_duplicate=False,
                ))
                continue

            optical_flow_index = frame_index - 1
            optical_flow_magnitude = optical_flow_magnitude_fields[optical_flow_index]
            flow_magnitude_mean = float(np.mean(optical_flow_magnitude))
            flow_magnitude_median = float(np.median(optical_flow_magnitude))
            flow_magnitude_std = float(np.std(optical_flow_magnitude))
            dominant_motion_x = dominant_motion_x_values[optical_flow_index]
            dominant_motion_y = dominant_motion_y_values[optical_flow_index]
            dominant_motion_magnitude = math.sqrt(dominant_motion_x ** 2 + dominant_motion_y ** 2)
            dominant_motion_angle = math.atan2(dominant_motion_y, dominant_motion_x) * 180.0 / math.pi
            frame_is_duplicate = bool(frame_mean_squared_errors[frame_index] < duplicate_frame_threshold)

            frame_metrics_list.append(VideoFlowStutterFrameMetrics(
                frame_idx=frame_index,
                timestamp_s=frame_timestamps[frame_index],
                flow_magnitude_mean=flow_magnitude_mean,
                flow_magnitude_median=flow_magnitude_median,
                flow_magnitude_std=flow_magnitude_std,
                dominant_angle=dominant_motion_angle,
                dominant_magnitude=dominant_motion_magnitude,
                camera_dx=dominant_motion_x,
                camera_dy=dominant_motion_y,
                motion_smoothness=0.0,
                temporal_coherence=0.0,
                mse_vs_prev=frame_mean_squared_errors[frame_index],
                is_duplicate=frame_is_duplicate,
            ))

        smoothness_window_radius = 5
        for frame_index in range(len(frame_metrics_list)):
            if frame_index < smoothness_window_radius or frame_index >= len(frame_metrics_list) - smoothness_window_radius:
                frame_metrics_list[frame_index] = self.replace_frame_metric(
                    frame_metrics_list[frame_index],
                    motion_smoothness=1.0,
                )
                continue
            local_motion_x_values = np.array([
                frame_metrics_list[local_frame_index].camera_dx
                for local_frame_index in range(frame_index - smoothness_window_radius, frame_index + smoothness_window_radius + 1)
            ])
            local_motion_y_values = np.array([
                frame_metrics_list[local_frame_index].camera_dy
                for local_frame_index in range(frame_index - smoothness_window_radius, frame_index + smoothness_window_radius + 1)
            ])
            motion_acceleration_x = np.abs(local_motion_x_values[2:] - 2 * local_motion_x_values[1:-1] + local_motion_x_values[:-2])
            motion_acceleration_y = np.abs(local_motion_y_values[2:] - 2 * local_motion_y_values[1:-1] + local_motion_y_values[:-2])
            motion_acceleration_mean = np.mean(motion_acceleration_x) + np.mean(motion_acceleration_y)
            local_motion_magnitude = max(
                np.mean([
                    frame_metrics_list[local_frame_index].dominant_magnitude
                    for local_frame_index in range(frame_index - smoothness_window_radius, frame_index + smoothness_window_radius + 1)
                ]),
                0.1,
            )
            motion_smoothness = max(0.0, 1.0 - min(motion_acceleration_mean / (local_motion_magnitude * 2.0), 1.0))
            frame_metrics_list[frame_index] = self.replace_frame_metric(
                frame_metrics_list[frame_index],
                motion_smoothness=motion_smoothness,
            )

        for frame_index in range(2, len(frame_metrics_list) - 2):
            previous_motion_x = frame_metrics_list[frame_index - 2].camera_dx
            previous_motion_y = frame_metrics_list[frame_index - 2].camera_dy
            next_motion_x = frame_metrics_list[frame_index + 2].camera_dx
            next_motion_y = frame_metrics_list[frame_index + 2].camera_dy
            expected_motion_x = (previous_motion_x + next_motion_x) / 2.0
            expected_motion_y = (previous_motion_y + next_motion_y) / 2.0
            actual_motion_x = frame_metrics_list[frame_index].camera_dx
            actual_motion_y = frame_metrics_list[frame_index].camera_dy
            temporal_motion_difference = math.sqrt((actual_motion_x - expected_motion_x) ** 2 + (actual_motion_y - expected_motion_y) ** 2)
            local_motion_magnitude = max(frame_metrics_list[frame_index].dominant_magnitude, 0.1)
            temporal_coherence = max(0.0, 1.0 - min(temporal_motion_difference / (local_motion_magnitude * 3.0), 1.0))
            frame_metrics_list[frame_index] = self.replace_frame_metric(
                frame_metrics_list[frame_index],
                temporal_coherence=temporal_coherence,
            )

        for frame_index in range(2):
            frame_metrics_list[frame_index] = self.replace_frame_metric(
                frame_metrics_list[frame_index],
                temporal_coherence=1.0,
            )
        for frame_index in range(len(frame_metrics_list) - 2, len(frame_metrics_list)):
            frame_metrics_list[frame_index] = self.replace_frame_metric(
                frame_metrics_list[frame_index],
                temporal_coherence=1.0,
            )

        return frame_metrics_list

    def detect_motion_anomalies(
        self,
        frame_metrics_list: List[VideoFlowStutterFrameMetrics],
        video_frames_per_second: float,
    ) -> List[VideoFlowStutterAnomaly]:
        detected_anomalies = []
        frame_metrics_count = len(frame_metrics_list)
        if frame_metrics_count < 10:
            return detected_anomalies

        motion_smoothness_values = np.array([frame_metric.motion_smoothness for frame_metric in frame_metrics_list])
        temporal_coherence_values = np.array([frame_metric.temporal_coherence for frame_metric in frame_metrics_list])
        dominant_magnitude_values = np.array([frame_metric.dominant_magnitude for frame_metric in frame_metrics_list])

        motion_smoothness_mean = np.mean(motion_smoothness_values)
        motion_smoothness_std = np.std(motion_smoothness_values)
        temporal_coherence_mean = np.mean(temporal_coherence_values)
        temporal_coherence_std = np.std(temporal_coherence_values)
        dominant_magnitude_mean = np.mean(dominant_magnitude_values)
        dominant_magnitude_std = np.std(dominant_magnitude_values)

        motion_smoothness_threshold = max(motion_smoothness_mean - 2.5 * motion_smoothness_std, 0.3)
        temporal_coherence_threshold = max(temporal_coherence_mean - 2.5 * temporal_coherence_std, 0.3)
        dominant_magnitude_high_threshold = dominant_magnitude_mean + 2.5 * dominant_magnitude_std

        # Frame order errors
        for frame_index in range(3, frame_metrics_count - 3):
            if frame_metrics_list[frame_index].is_duplicate:
                continue
            temporal_coherence = frame_metrics_list[frame_index].temporal_coherence
            local_motion_magnitude = frame_metrics_list[frame_index].dominant_magnitude
            if local_motion_magnitude < dominant_magnitude_mean * 0.2:
                continue
            if temporal_coherence < temporal_coherence_threshold:
                anomaly_severity = (
                    'critical' if temporal_coherence < 0.2
                    else 'high' if temporal_coherence < 0.4
                    else 'medium'
                )
                detected_anomalies.append(VideoFlowStutterAnomaly(
                    frame_idx=frame_index,
                    timestamp_s=frame_metrics_list[frame_index].timestamp_s,
                    anomaly_type='frame_order',
                    severity=anomaly_severity,
                    score=1.0 - temporal_coherence,
                    description=f"Temporal coherence drop to {temporal_coherence:.2f} at frame {frame_index} (possible frame order error)",
                ))

        # Stutter detection
        for frame_index in range(2, frame_metrics_count - 2):
            if frame_metrics_list[frame_index].is_duplicate:
                anomaly_severity = 'high' if dominant_magnitude_values[frame_index] > dominant_magnitude_mean * 0.3 else 'medium'
                detected_anomalies.append(VideoFlowStutterAnomaly(
                    frame_idx=frame_index,
                    timestamp_s=frame_metrics_list[frame_index].timestamp_s,
                    anomaly_type='stutter',
                    severity=anomaly_severity,
                    score=0.8,
                    description=f"Duplicate/near-duplicate frame at {frame_index} (MSE={frame_metrics_list[frame_index].mse_vs_prev:.1f})",
                ))
                continue
            local_magnitude_values = dominant_magnitude_values[max(0, frame_index - 2):min(frame_metrics_count, frame_index + 3)]
            if len(local_magnitude_values) >= 5:
                center_motion_magnitude = dominant_magnitude_values[frame_index]
                neighbor_motion_maximum = max(max(local_magnitude_values[:2]), max(local_magnitude_values[-2:]))
                if neighbor_motion_maximum > dominant_magnitude_mean * 0.3 and center_motion_magnitude < neighbor_motion_maximum * 0.15:
                    detected_anomalies.append(VideoFlowStutterAnomaly(
                        frame_idx=frame_index,
                        timestamp_s=frame_metrics_list[frame_index].timestamp_s,
                        anomaly_type='stutter',
                        severity='high',
                        score=0.9,
                        description=f"Motion freeze at frame {frame_index}: mag={center_motion_magnitude:.2f} vs neighbors ~{neighbor_motion_maximum:.2f}",
                    ))

        # Pan jerk
        for frame_index in range(3, frame_metrics_count - 3):
            motion_smoothness = frame_metrics_list[frame_index].motion_smoothness
            local_motion_magnitude = frame_metrics_list[frame_index].dominant_magnitude
            if local_motion_magnitude < dominant_magnitude_mean * 0.2:
                continue
            if motion_smoothness < motion_smoothness_threshold:
                anomaly_severity = (
                    'critical' if motion_smoothness < 0.2
                    else 'high' if motion_smoothness < 0.4
                    else 'medium'
                )
                detected_anomalies.append(VideoFlowStutterAnomaly(
                    frame_idx=frame_index,
                    timestamp_s=frame_metrics_list[frame_index].timestamp_s,
                    anomaly_type='pan_jerk',
                    severity=anomaly_severity,
                    score=1.0 - motion_smoothness,
                    description=f"Jerky pan at frame {frame_index}: smoothness={motion_smoothness:.2f}, motion={local_motion_magnitude:.2f}",
                ))

        # Sudden spikes
        for frame_index in range(2, frame_metrics_count - 2):
            motion_magnitude = dominant_magnitude_values[frame_index]
            if motion_magnitude > dominant_magnitude_high_threshold:
                neighbor_magnitudes = (
                    list(dominant_magnitude_values[frame_index - 2:frame_index])
                    + list(dominant_magnitude_values[frame_index + 1:frame_index + 3])
                )
                neighbor_magnitude_median = np.median(neighbor_magnitudes) if neighbor_magnitudes else dominant_magnitude_mean
                if motion_magnitude > neighbor_magnitude_median * 3.0 and motion_magnitude > dominant_magnitude_mean * 2.0:
                    detected_anomalies.append(VideoFlowStutterAnomaly(
                        frame_idx=frame_index,
                        timestamp_s=frame_metrics_list[frame_index].timestamp_s,
                        anomaly_type='frame_order',
                        severity='high',
                        score=min(motion_magnitude / max(dominant_magnitude_mean, 0.1), 2.0) / 2.0,
                        description=f"Sudden motion spike at frame {frame_index}: mag={motion_magnitude:.2f} vs median={neighbor_magnitude_median:.2f}",
                    ))

        severity_sort_order = {'critical': 0, 'high': 1, 'medium': 2, 'low': 3}
        detected_anomalies.sort(key=lambda motion_anomaly: (severity_sort_order.get(motion_anomaly.severity, 4), motion_anomaly.frame_idx))

        deduplicated_anomalies = []
        for motion_anomaly in detected_anomalies:
            if deduplicated_anomalies:
                previous_anomaly = deduplicated_anomalies[-1]
                if motion_anomaly.anomaly_type == previous_anomaly.anomaly_type and abs(motion_anomaly.frame_idx - previous_anomaly.frame_idx) <= 2:
                    if severity_sort_order.get(motion_anomaly.severity, 4) < severity_sort_order.get(previous_anomaly.severity, 4):
                        deduplicated_anomalies[-1] = motion_anomaly
                    continue
            deduplicated_anomalies.append(motion_anomaly)

        print(f"[ANOMALIES] Detected {len(deduplicated_anomalies)} anomalies")
        for motion_anomaly in deduplicated_anomalies[:10]:
            print(
                f"  {motion_anomaly.severity.upper()}: {motion_anomaly.anomaly_type} at frame {motion_anomaly.frame_idx} "
                f"({motion_anomaly.timestamp_s:.2f}s) - {motion_anomaly.description}"
            )
        if len(deduplicated_anomalies) > 10:
            print(f"  ... and {len(deduplicated_anomalies) - 10} more")
        return deduplicated_anomalies

    def analyze_video_file(
        self,
        video_file_path: str,
        maximum_frame_count: Optional[int] = None,
        progress_callback=None,
    ) -> VideoFlowStutterAnalysisResult:
        extracted_gray_frames, frame_timestamps, video_frames_per_second, video_resolution = self.extract_analysis_frames(
            video_file_path,
            maximum_frame_count,
        )
        if len(extracted_gray_frames) < 3:
            raise RuntimeError("Video too short (need at least 3 frames)")
        if progress_callback:
            progress_callback(10)
        optical_flow_fields = self.compute_optical_flow_fields(extracted_gray_frames)
        if progress_callback:
            progress_callback(50)
        frame_metrics_list = self.analyze_frame_motion(optical_flow_fields, extracted_gray_frames, frame_timestamps)
        if progress_callback:
            progress_callback(80)
        detected_anomalies = self.detect_motion_anomalies(frame_metrics_list, video_frames_per_second)
        if progress_callback:
            progress_callback(95)

        interior_motion_smoothness_scores = [frame_metric.motion_smoothness for frame_metric in frame_metrics_list[3:-3]]
        interior_temporal_coherence_scores = [frame_metric.temporal_coherence for frame_metric in frame_metrics_list[3:-3]]
        duplicate_frame_count = sum(1 for frame_metric in frame_metrics_list if frame_metric.is_duplicate)
        critical_anomaly_count = sum(1 for motion_anomaly in detected_anomalies if motion_anomaly.severity == 'critical')
        overall_motion_smoothness = float(np.mean(interior_motion_smoothness_scores)) if interior_motion_smoothness_scores else 1.0
        overall_temporal_coherence = float(np.mean(interior_temporal_coherence_scores)) if interior_temporal_coherence_scores else 1.0

        analysis_notes = (
            f"Analyzed {len(extracted_gray_frames)} frames at {video_frames_per_second:.2f}fps. "
            f"Motion smoothness: {overall_motion_smoothness:.2f}, Temporal coherence: {overall_temporal_coherence:.2f}. "
            f"Found {len(detected_anomalies)} anomalies ({critical_anomaly_count} critical). "
            f"Duplicate/near-duplicate frames: {duplicate_frame_count}."
        )

        analysis_result = VideoFlowStutterAnalysisResult(
            video_path=os.path.abspath(video_file_path),
            frame_count=len(extracted_gray_frames),
            fps=video_frames_per_second,
            duration_s=frame_timestamps[-1] if frame_timestamps else 0.0,
            resolution=video_resolution,
            metrics=[asdict(frame_metric) for frame_metric in frame_metrics_list],
            anomalies=[asdict(motion_anomaly) for motion_anomaly in detected_anomalies],
            overall_motion_smoothness=overall_motion_smoothness,
            overall_temporal_coherence=overall_temporal_coherence,
            duplicate_frame_count=duplicate_frame_count,
            critical_anomaly_count=critical_anomaly_count,
            notes=analysis_notes,
        )
        if progress_callback:
            progress_callback(100)
        return analysis_result
#endregion


#region TIMELN
class VideoFlowStutterTimelineWidget(QtWidgets.QWidget):
    timeline_frame_selected = QtCore.pyqtSignal(int)

    def __init__(self, parent_widget=None):
        super().__init__(parent_widget)
        self.setMinimumHeight(280)
        self.frame_metric_dicts = []
        self.motion_anomaly_dicts = []
        self.selected_frame_index = 0
        self.timeline_zoom_start_fraction = 0.0
        self.timeline_zoom_end_fraction = 1.0

    def set_timeline_analysis_data(self, frame_metric_dicts: List[dict], motion_anomaly_dicts: List[dict]):
        self.frame_metric_dicts = frame_metric_dicts
        self.motion_anomaly_dicts = motion_anomaly_dicts
        self.selected_frame_index = 0
        self.timeline_zoom_start_fraction = 0.0
        self.timeline_zoom_end_fraction = 1.0
        self.update()

    def set_timeline_zoom_range(self, zoom_start_fraction: float, zoom_end_fraction: float):
        self.timeline_zoom_start_fraction = max(0.0, min(zoom_start_fraction, 1.0))
        self.timeline_zoom_end_fraction = max(0.0, min(zoom_end_fraction, 1.0))
        if self.timeline_zoom_end_fraction <= self.timeline_zoom_start_fraction:
            self.timeline_zoom_end_fraction = self.timeline_zoom_start_fraction + 0.01
        self.update()

    def paintEvent(self, paint_event):
        timeline_painter = QtGui.QPainter(self)
        timeline_painter.setRenderHint(QtGui.QPainter.Antialiasing)
        timeline_painter.fillRect(self.rect(), QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_BG_COLOR))
        if not self.frame_metric_dicts:
            timeline_painter.setPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR))
            timeline_painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "Load video to see timeline")
            return

        timeline_width = self.width()
        timeline_height = self.height()
        timeline_margin = 30
        timeline_plot_width = timeline_width - timeline_margin * 2
        timeline_plot_height = timeline_height - timeline_margin * 2
        frame_metrics_count = len(self.frame_metric_dicts)
        zoom_start_frame_index = int(self.timeline_zoom_start_fraction * (frame_metrics_count - 1))
        zoom_end_frame_index = int(self.timeline_zoom_end_fraction * (frame_metrics_count - 1))
        zoom_end_frame_index = max(zoom_end_frame_index, zoom_start_frame_index + 1)
        zoom_frame_count = zoom_end_frame_index - zoom_start_frame_index + 1

        def frame_index_to_x_coordinate(frame_index):
            zoom_frame_fraction = (frame_index - zoom_start_frame_index) / max(zoom_frame_count - 1, 1)
            return timeline_margin + int(zoom_frame_fraction * timeline_plot_width)

        # Top: magnitude
        magnitude_graph_top_y = timeline_margin
        magnitude_graph_height = int(timeline_plot_height * 0.35)
        motion_magnitude_values = [
            frame_metric_dict['dominant_magnitude']
            for frame_metric_dict in self.frame_metric_dicts[zoom_start_frame_index:zoom_end_frame_index + 1]
        ]
        motion_magnitude_maximum = max(max(motion_magnitude_values), 0.1)

        timeline_painter.setPen(QtGui.QPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_AXIS_COLOR), 1))
        timeline_painter.drawLine(timeline_margin, magnitude_graph_top_y + magnitude_graph_height, timeline_width - timeline_margin, magnitude_graph_top_y + magnitude_graph_height)
        timeline_painter.drawLine(timeline_margin, magnitude_graph_top_y, timeline_margin, magnitude_graph_top_y + magnitude_graph_height)
        timeline_painter.setPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR))
        timeline_painter.drawText(5, magnitude_graph_top_y + 10, "Motion Mag")

        timeline_painter.setPen(QtGui.QPen(QtGui.QColor(VIDEO_FLOW_STUTTER_MOTION_GRAPH_COLOR), 1.5))
        for graph_point_index in range(len(motion_magnitude_values) - 1):
            first_point_x = frame_index_to_x_coordinate(zoom_start_frame_index + graph_point_index)
            second_point_x = frame_index_to_x_coordinate(zoom_start_frame_index + graph_point_index + 1)
            first_point_y = magnitude_graph_top_y + magnitude_graph_height - int((motion_magnitude_values[graph_point_index] / motion_magnitude_maximum) * magnitude_graph_height)
            second_point_y = magnitude_graph_top_y + magnitude_graph_height - int((motion_magnitude_values[graph_point_index + 1] / motion_magnitude_maximum) * magnitude_graph_height)
            timeline_painter.drawLine(first_point_x, first_point_y, second_point_x, second_point_y)

        # Middle: smoothness
        smoothness_graph_top_y = magnitude_graph_top_y + magnitude_graph_height + 5
        smoothness_graph_height = int(timeline_plot_height * 0.30)
        motion_smoothness_values = [
            frame_metric_dict['motion_smoothness']
            for frame_metric_dict in self.frame_metric_dicts[zoom_start_frame_index:zoom_end_frame_index + 1]
        ]

        timeline_painter.setPen(QtGui.QPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_AXIS_COLOR), 1))
        timeline_painter.drawLine(timeline_margin, smoothness_graph_top_y + smoothness_graph_height, timeline_width - timeline_margin, smoothness_graph_top_y + smoothness_graph_height)
        timeline_painter.drawLine(timeline_margin, smoothness_graph_top_y, timeline_margin, smoothness_graph_top_y + smoothness_graph_height)
        timeline_painter.setPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR))
        timeline_painter.drawText(5, smoothness_graph_top_y + 10, "Smooth")

        timeline_painter.setPen(QtGui.QPen(QtGui.QColor(VIDEO_FLOW_STUTTER_SMOOTH_GRAPH_COLOR), 1.5))
        for graph_point_index in range(len(motion_smoothness_values) - 1):
            first_point_x = frame_index_to_x_coordinate(zoom_start_frame_index + graph_point_index)
            second_point_x = frame_index_to_x_coordinate(zoom_start_frame_index + graph_point_index + 1)
            first_point_y = smoothness_graph_top_y + smoothness_graph_height - int(motion_smoothness_values[graph_point_index] * smoothness_graph_height)
            second_point_y = smoothness_graph_top_y + smoothness_graph_height - int(motion_smoothness_values[graph_point_index + 1] * smoothness_graph_height)
            timeline_painter.drawLine(first_point_x, first_point_y, second_point_x, second_point_y)

        # Bottom: coherence
        coherence_graph_top_y = smoothness_graph_top_y + smoothness_graph_height + 5
        coherence_graph_height = timeline_plot_height - (magnitude_graph_height + smoothness_graph_height + 10)
        temporal_coherence_values = [
            frame_metric_dict['temporal_coherence']
            for frame_metric_dict in self.frame_metric_dicts[zoom_start_frame_index:zoom_end_frame_index + 1]
        ]

        timeline_painter.setPen(QtGui.QPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_AXIS_COLOR), 1))
        timeline_painter.drawLine(timeline_margin, coherence_graph_top_y + coherence_graph_height, timeline_width - timeline_margin, coherence_graph_top_y + coherence_graph_height)
        timeline_painter.drawLine(timeline_margin, coherence_graph_top_y, timeline_margin, coherence_graph_top_y + coherence_graph_height)
        timeline_painter.setPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR))
        timeline_painter.drawText(5, coherence_graph_top_y + 10, "Coherence")

        timeline_painter.setPen(QtGui.QPen(QtGui.QColor(VIDEO_FLOW_STUTTER_COHERENCE_GRAPH_COLOR), 1.5))
        for graph_point_index in range(len(temporal_coherence_values) - 1):
            first_point_x = frame_index_to_x_coordinate(zoom_start_frame_index + graph_point_index)
            second_point_x = frame_index_to_x_coordinate(zoom_start_frame_index + graph_point_index + 1)
            first_point_y = coherence_graph_top_y + coherence_graph_height - int(temporal_coherence_values[graph_point_index] * coherence_graph_height)
            second_point_y = coherence_graph_top_y + coherence_graph_height - int(temporal_coherence_values[graph_point_index + 1] * coherence_graph_height)
            timeline_painter.drawLine(first_point_x, first_point_y, second_point_x, second_point_y)

        # Anomaly markers
        anomaly_severity_colors = {
            'critical': QtGui.QColor(255, 0, 0, 200),
            'high': QtGui.QColor(255, 100, 0, 180),
            'medium': QtGui.QColor(255, 200, 0, 160),
            'low': QtGui.QColor(200, 200, 200, 120),
        }
        for motion_anomaly_dict in self.motion_anomaly_dicts:
            anomaly_frame_index = motion_anomaly_dict['frame_idx']
            if zoom_start_frame_index <= anomaly_frame_index <= zoom_end_frame_index:
                anomaly_x_coordinate = frame_index_to_x_coordinate(anomaly_frame_index)
                anomaly_color = anomaly_severity_colors.get(motion_anomaly_dict['severity'], QtGui.QColor(VIDEO_FLOW_STUTTER_LOW_COLOR))
                timeline_painter.setPen(QtGui.QPen(anomaly_color, 2))
                timeline_painter.drawLine(anomaly_x_coordinate, magnitude_graph_top_y, anomaly_x_coordinate, coherence_graph_top_y + coherence_graph_height)

        # Selected frame cursor
        if zoom_start_frame_index <= self.selected_frame_index <= zoom_end_frame_index:
            selected_frame_x_coordinate = frame_index_to_x_coordinate(self.selected_frame_index)
            timeline_painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255), 2))
            timeline_painter.drawLine(selected_frame_x_coordinate, magnitude_graph_top_y, selected_frame_x_coordinate, coherence_graph_top_y + coherence_graph_height)

        # Time labels
        timeline_painter.setPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR))
        for time_label_index in range(5):
            time_label_fraction = time_label_index / 4.0
            time_label_frame_index = zoom_start_frame_index + int(time_label_fraction * (zoom_end_frame_index - zoom_start_frame_index))
            time_label_x_coordinate = frame_index_to_x_coordinate(time_label_frame_index)
            frame_timestamp = self.frame_metric_dicts[time_label_frame_index]['timestamp_s']
            timeline_painter.drawText(time_label_x_coordinate - 15, timeline_height - 5, f"{frame_timestamp:.1f}s")
            timeline_painter.drawLine(time_label_x_coordinate, coherence_graph_top_y + coherence_graph_height, time_label_x_coordinate, coherence_graph_top_y + coherence_graph_height + 3)

    def mousePressEvent(self, mouse_event):
        if not self.frame_metric_dicts:
            return
        timeline_width = self.width()
        timeline_margin = 30
        timeline_plot_width = timeline_width - timeline_margin * 2
        mouse_plot_x = mouse_event.x() - timeline_margin
        if mouse_plot_x < 0 or mouse_plot_x > timeline_plot_width:
            return
        frame_metrics_count = len(self.frame_metric_dicts)
        zoom_start_frame_index = int(self.timeline_zoom_start_fraction * (frame_metrics_count - 1))
        zoom_end_frame_index = int(self.timeline_zoom_end_fraction * (frame_metrics_count - 1))
        zoom_end_frame_index = max(zoom_end_frame_index, zoom_start_frame_index + 1)
        zoom_frame_count = zoom_end_frame_index - zoom_start_frame_index + 1
        mouse_plot_fraction = mouse_plot_x / timeline_plot_width
        selected_frame_index = zoom_start_frame_index + int(mouse_plot_fraction * (zoom_frame_count - 1))
        selected_frame_index = max(0, min(selected_frame_index, frame_metrics_count - 1))
        self.selected_frame_index = selected_frame_index
        self.timeline_frame_selected.emit(selected_frame_index)
        self.update()
#endregion


#region PREVW
class VideoFlowStutterPreviewWidget(QtWidgets.QWidget):
    def __init__(self, parent_widget=None):
        super().__init__(parent_widget)
        self.setMinimumHeight(200)
        self.optical_flow_field = None
        self.preview_frame_image = None

    def set_optical_flow_field(self, optical_flow_field: Optional[np.ndarray]):
        self.optical_flow_field = optical_flow_field
        self.update()

    def set_preview_frame(self, preview_frame_image: Optional[np.ndarray]):
        self.preview_frame_image = preview_frame_image
        self.update()

    def convert_flow_field_to_color_image(self, optical_flow_field: np.ndarray) -> np.ndarray:
        optical_flow_x_component = optical_flow_field[..., 0]
        optical_flow_y_component = optical_flow_field[..., 1]
        optical_flow_magnitude = np.sqrt(optical_flow_x_component ** 2 + optical_flow_y_component ** 2)
        optical_flow_angle = np.arctan2(optical_flow_y_component, optical_flow_x_component) * 180.0 / np.pi
        normalized_flow_magnitude = np.clip(optical_flow_magnitude / (np.mean(optical_flow_magnitude) * 4.0 + 1e-8), 0, 1)
        flow_hsv_image = np.zeros((optical_flow_field.shape[0], optical_flow_field.shape[1], 3), dtype=np.uint8)
        flow_hsv_image[..., 0] = ((optical_flow_angle + 180.0) / 360.0 * 179).astype(np.uint8)
        flow_hsv_image[..., 1] = (normalized_flow_magnitude * 255).astype(np.uint8)
        flow_hsv_image[..., 2] = 200
        flow_rgb_image = cv2.cvtColor(flow_hsv_image, cv2.COLOR_HSV2RGB)
        return flow_rgb_image

    def paintEvent(self, paint_event):
        preview_painter = QtGui.QPainter(self)
        preview_painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        preview_painter.fillRect(self.rect(), QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_BG_COLOR))
        preview_width = self.width()
        preview_height = self.height()
        half_preview_width = preview_width // 2

        if self.optical_flow_field is not None:
            flow_rgb_image = self.convert_flow_field_to_color_image(self.optical_flow_field)
            flow_image_height, flow_image_width = flow_rgb_image.shape[:2]
            flow_qimage = QtGui.QImage(flow_rgb_image.data, flow_image_width, flow_image_height, flow_image_width * 3, QtGui.QImage.Format_RGB888)
            flow_pixmap = QtGui.QPixmap.fromImage(flow_qimage)
            scaled_flow_pixmap = flow_pixmap.scaled(half_preview_width - 10, preview_height - 10, QtCore.Qt.KeepAspectRatio)
            preview_painter.drawPixmap(5, 5, scaled_flow_pixmap)
        else:
            preview_painter.setPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR))
            preview_painter.drawText(5, 5, half_preview_width - 10, preview_height - 10, QtCore.Qt.AlignCenter, "No flow preview")

        if self.preview_frame_image is not None:
            frame_image_height, frame_image_width = self.preview_frame_image.shape[:2]
            if len(self.preview_frame_image.shape) == 2:
                frame_rgb_image = cv2.cvtColor(self.preview_frame_image, cv2.COLOR_GRAY2RGB)
                frame_qimage = QtGui.QImage(frame_rgb_image.data, frame_image_width, frame_image_height, frame_image_width * 3, QtGui.QImage.Format_RGB888)
            else:
                frame_rgb_image = cv2.cvtColor(self.preview_frame_image, cv2.COLOR_BGR2RGB)
                frame_qimage = QtGui.QImage(frame_rgb_image.data, frame_image_width, frame_image_height, frame_image_width * 3, QtGui.QImage.Format_RGB888)
            frame_pixmap = QtGui.QPixmap.fromImage(frame_qimage)
            scaled_frame_pixmap = frame_pixmap.scaled(half_preview_width - 10, preview_height - 10, QtCore.Qt.KeepAspectRatio)
            preview_painter.drawPixmap(half_preview_width + 5, 5, scaled_frame_pixmap)
        else:
            preview_painter.setPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR))
            preview_painter.drawText(half_preview_width + 5, 5, half_preview_width - 10, preview_height - 10, QtCore.Qt.AlignCenter, "No frame preview")

        preview_painter.setPen(QtGui.QColor(VIDEO_FLOW_STUTTER_TIMELINE_LABEL_COLOR))
        preview_painter.drawText(5, preview_height - 5, "Optical Flow")
        preview_painter.drawText(half_preview_width + 5, preview_height - 5, "Frame Preview")
#endregion


#region GUI
class VideoFlowStutterDropLineEdit(QtWidgets.QLineEdit):
    def __init__(self, parent_widget=None, drop_target_name: str = '', accepted_extensions: Optional[Tuple[str, ...]] = None):
        super().__init__(parent_widget)
        self.setAcceptDrops(True)
        self.accepted_file_extensions = tuple(file_extension.lower() for file_extension in (accepted_extensions or ()))
        self.setPlaceholderText(f'Drop {drop_target_name} here or click Browse')

    def dragEnterEvent(self, drag_enter_event: QtGui.QDragEnterEvent) -> None:
        if drag_enter_event.mimeData().hasUrls():
            dropped_file_urls = [dropped_url.toLocalFile() for dropped_url in drag_enter_event.mimeData().urls()]
            if dropped_file_urls:
                dropped_file_path = dropped_file_urls[0]
                if os.path.isfile(dropped_file_path):
                    if not self.accepted_file_extensions or os.path.splitext(dropped_file_path)[1].lower() in self.accepted_file_extensions:
                        drag_enter_event.acceptProposedAction()
                        return
        drag_enter_event.ignore()

    def dropEvent(self, drop_event: QtGui.QDropEvent) -> None:
        dropped_file_urls = [dropped_url.toLocalFile() for dropped_url in drop_event.mimeData().urls()]
        if dropped_file_urls:
            dropped_file_path = dropped_file_urls[0]
            if os.path.isfile(dropped_file_path):
                if not self.accepted_file_extensions or os.path.splitext(dropped_file_path)[1].lower() in self.accepted_file_extensions:
                    self.setText(dropped_file_path)
        drop_event.acceptProposedAction()


class VideoFlowStutterEmittingStream(QtCore.QObject):
    stream_text_written = QtCore.pyqtSignal(str)

    def __init__(self, console_output_stream=None):
        super().__init__()
        self.console_output_stream = console_output_stream

    def write(self, output_text):
        output_text = str(output_text)
        self.stream_text_written.emit(output_text)
        if self.console_output_stream is not None:
            try:
                self.console_output_stream.write(output_text)
            except Exception:
                pass

    def flush(self):
        if self.console_output_stream is not None:
            try:
                self.console_output_stream.flush()
            except Exception:
                pass


class VideoFlowStutterAnalysisWorker(QtCore.QThread):
    analysis_finished_ok = QtCore.pyqtSignal(VideoFlowStutterAnalysisResult)
    analysis_failed = QtCore.pyqtSignal(str)
    analysis_log_text = QtCore.pyqtSignal(str)
    analysis_progress = QtCore.pyqtSignal(int)

    def __init__(self, analysis_video_path: str, analysis_resize_factor: float, maximum_frame_count: Optional[int], parent_widget=None):
        super().__init__(parent_widget)
        self.analysis_video_path = analysis_video_path
        self.analysis_resize_factor = analysis_resize_factor
        self.maximum_frame_count = maximum_frame_count

    def run(self):
        previous_stdout_stream = sys.stdout
        emitting_output_stream = VideoFlowStutterEmittingStream(previous_stdout_stream)
        emitting_output_stream.stream_text_written.connect(self.analysis_log_text.emit)
        sys.stdout = emitting_output_stream
        try:
            flow_stutter_analyzer = VideoFlowStutterAnalyzer(analysis_resize_factor=self.analysis_resize_factor)
            analysis_result = flow_stutter_analyzer.analyze_video_file(
                self.analysis_video_path,
                maximum_frame_count=self.maximum_frame_count,
                progress_callback=lambda progress_value: self.analysis_progress.emit(progress_value),
            )
            self.analysis_finished_ok.emit(analysis_result)
        except Exception as analysis_error:
            self.analysis_failed.emit(str(analysis_error))
        finally:
            sys.stdout = previous_stdout_stream


class VideoFlowStutterAnalyzerGUI(QtWidgets.QWidget):
    #region INIT
    def __init__(self):
        super().__init__()
        self.setWindowTitle('VIDEO Flow Stutter Analyzer')
        self.setMinimumSize(1400, 950)
        self.analysis_worker: Optional[VideoFlowStutterAnalysisWorker] = None
        self.analysis_result: Optional[VideoFlowStutterAnalysisResult] = None
        self.preview_frames_gray: List[np.ndarray] = []
        self.preview_frames_color: List[np.ndarray] = []
        self.preview_flow_fields: List[np.ndarray] = []
        self.video_frames_per_second = 30.0
        self.build_flow_stutter_ui()
    #endregion

    #region BUILD
    def build_flow_stutter_ui(self):
        self.setStyleSheet(VIDEO_FLOW_STUTTER_BASE_QSS)

        main_layout = QtWidgets.QVBoxLayout(self)

        # Inputs
        input_settings_groupbox = QtWidgets.QGroupBox('Inputs & Settings')
        input_settings_layout = QtWidgets.QGridLayout(input_settings_groupbox)

        self.video_file_path_edit = VideoFlowStutterDropLineEdit(
            drop_target_name='video (.mp4/.mov/.avi)',
            accepted_extensions=('.mp4', '.mov', '.avi', '.mkv'),
        )
        self.browse_video_button = QtWidgets.QPushButton('Browse')
        self.browse_video_button.setStyleSheet(VIDEO_FLOW_STUTTER_TRANSPORT_BUTTON_STYLE)
        self.browse_video_button.clicked.connect(self.browse_video_file)

        input_settings_layout.addWidget(QtWidgets.QLabel('Video'), 0, 0)
        input_settings_layout.addWidget(self.video_file_path_edit, 0, 1)
        input_settings_layout.addWidget(self.browse_video_button, 0, 2)

        self.resize_factor_spinbox = QtWidgets.QDoubleSpinBox()
        self.resize_factor_spinbox.setRange(0.1, 1.0)
        self.resize_factor_spinbox.setSingleStep(0.1)
        self.resize_factor_spinbox.setDecimals(1)
        self.resize_factor_spinbox.setValue(0.5)
        input_settings_layout.addWidget(QtWidgets.QLabel('Resize Factor'), 1, 0)
        input_settings_layout.addWidget(self.resize_factor_spinbox, 1, 1)

        self.maximum_frames_spinbox = QtWidgets.QSpinBox()
        self.maximum_frames_spinbox.setRange(0, 100000)
        self.maximum_frames_spinbox.setSingleStep(100)
        self.maximum_frames_spinbox.setValue(0)
        self.maximum_frames_spinbox.setSpecialValueText('All frames')
        input_settings_layout.addWidget(QtWidgets.QLabel('Max Frames (0 = all)'), 2, 0)
        input_settings_layout.addWidget(self.maximum_frames_spinbox, 2, 1)

        main_layout.addWidget(input_settings_groupbox)

        # Timeline
        timeline_groupbox = QtWidgets.QGroupBox('Timeline Analysis')
        timeline_layout = QtWidgets.QVBoxLayout(timeline_groupbox)

        timeline_legend_layout = QtWidgets.QHBoxLayout()
        timeline_legend_layout.addWidget(QtWidgets.QLabel('Graphs:'))
        motion_graph_legend_label = QtWidgets.QLabel('Motion Mag')
        motion_graph_legend_label.setStyleSheet(f'color: {VIDEO_FLOW_STUTTER_MOTION_GRAPH_COLOR}; font-weight: bold;')
        timeline_legend_layout.addWidget(motion_graph_legend_label)
        smoothness_graph_legend_label = QtWidgets.QLabel('Smoothness')
        smoothness_graph_legend_label.setStyleSheet(f'color: {VIDEO_FLOW_STUTTER_SMOOTH_GRAPH_COLOR}; font-weight: bold;')
        timeline_legend_layout.addWidget(smoothness_graph_legend_label)
        coherence_graph_legend_label = QtWidgets.QLabel('Coherence')
        coherence_graph_legend_label.setStyleSheet(f'color: {VIDEO_FLOW_STUTTER_COHERENCE_GRAPH_COLOR}; font-weight: bold;')
        timeline_legend_layout.addWidget(coherence_graph_legend_label)
        timeline_legend_layout.addWidget(QtWidgets.QLabel('  |  Anomalies:'))
        critical_legend_label = QtWidgets.QLabel('Critical')
        critical_legend_label.setStyleSheet(f'color: {VIDEO_FLOW_STUTTER_CRITICAL_COLOR}; font-weight: bold;')
        timeline_legend_layout.addWidget(critical_legend_label)
        high_legend_label = QtWidgets.QLabel('High')
        high_legend_label.setStyleSheet(f'color: {VIDEO_FLOW_STUTTER_HIGH_COLOR}; font-weight: bold;')
        timeline_legend_layout.addWidget(high_legend_label)
        medium_legend_label = QtWidgets.QLabel('Medium')
        medium_legend_label.setStyleSheet(f'color: {VIDEO_FLOW_STUTTER_MEDIUM_COLOR}; font-weight: bold;')
        timeline_legend_layout.addWidget(medium_legend_label)
        timeline_legend_layout.addStretch(1)
        timeline_layout.addLayout(timeline_legend_layout)

        self.flow_stutter_timeline_widget = VideoFlowStutterTimelineWidget()
        self.flow_stutter_timeline_widget.timeline_frame_selected.connect(self.handle_timeline_frame_selected)
        timeline_layout.addWidget(self.flow_stutter_timeline_widget)

        # Zoom controls
        zoom_controls_layout = QtWidgets.QHBoxLayout()
        zoom_controls_layout.addWidget(QtWidgets.QLabel('Zoom:'))
        self.zoom_start_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.zoom_start_slider.setRange(0, 1000)
        self.zoom_start_slider.setValue(0)
        self.zoom_start_slider.valueChanged.connect(self.handle_zoom_controls_changed)
        zoom_controls_layout.addWidget(self.zoom_start_slider)

        self.zoom_end_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.zoom_end_slider.setRange(0, 1000)
        self.zoom_end_slider.setValue(1000)
        self.zoom_end_slider.valueChanged.connect(self.handle_zoom_controls_changed)
        zoom_controls_layout.addWidget(self.zoom_end_slider)

        zoom_controls_layout.addWidget(QtWidgets.QLabel('Frame:'))
        self.goto_frame_spinbox = QtWidgets.QSpinBox()
        self.goto_frame_spinbox.setRange(0, 0)
        self.goto_frame_spinbox.valueChanged.connect(self.handle_goto_frame_changed)
        zoom_controls_layout.addWidget(self.goto_frame_spinbox)
        timeline_layout.addLayout(zoom_controls_layout)

        main_layout.addWidget(timeline_groupbox)

        # Preview
        flow_preview_groupbox = QtWidgets.QGroupBox('Flow & Frame Preview')
        flow_preview_layout = QtWidgets.QVBoxLayout(flow_preview_groupbox)
        self.flow_stutter_preview_widget = VideoFlowStutterPreviewWidget()
        flow_preview_layout.addWidget(self.flow_stutter_preview_widget)
        main_layout.addWidget(flow_preview_groupbox)

        # Controls and results
        controls_results_layout = QtWidgets.QHBoxLayout()

        analysis_controls_groupbox = QtWidgets.QGroupBox('Analysis')
        analysis_controls_layout = QtWidgets.QVBoxLayout(analysis_controls_groupbox)

        self.run_analysis_button = QtWidgets.QPushButton('Run Analysis')
        self.run_analysis_button.clicked.connect(self.start_flow_stutter_analysis)
        self.run_analysis_button.setStyleSheet(
            VIDEO_FLOW_STUTTER_ANALYSIS_BUTTON_STYLE
            + "QPushButton { padding: 10px 20px; font-size: 13px; }"
        )
        analysis_controls_layout.addWidget(self.run_analysis_button)

        self.analysis_progress_bar = QtWidgets.QProgressBar()
        self.analysis_progress_bar.setRange(0, 100)
        self.analysis_progress_bar.setValue(0)
        analysis_controls_layout.addWidget(self.analysis_progress_bar)

        self.analysis_status_label = QtWidgets.QLabel('Idle')
        self.analysis_status_label.setStyleSheet('color: #888888; font-size: 12px;')
        analysis_controls_layout.addWidget(self.analysis_status_label)

        controls_results_layout.addWidget(analysis_controls_groupbox)

        # Results summary
        results_summary_groupbox = QtWidgets.QGroupBox('Results Summary')
        results_summary_layout = QtWidgets.QVBoxLayout(results_summary_groupbox)

        self.results_summary_label = QtWidgets.QLabel('No analysis run yet.')
        self.results_summary_label.setStyleSheet('font-family: monospace; font-size: 11px; color: #b8b8b8;')
        results_summary_layout.addWidget(self.results_summary_label)

        self.export_report_button = QtWidgets.QPushButton('Export JSON Report')
        self.export_report_button.setStyleSheet(VIDEO_FLOW_STUTTER_TRANSPORT_BUTTON_STYLE)
        self.export_report_button.clicked.connect(self.export_analysis_report)
        self.export_report_button.setEnabled(False)
        results_summary_layout.addWidget(self.export_report_button)

        controls_results_layout.addWidget(results_summary_groupbox)
        main_layout.addLayout(controls_results_layout)

        # Log
        self.processing_log_textedit = QtWidgets.QTextEdit()
        self.processing_log_textedit.setReadOnly(True)
        self.processing_log_textedit.setPlaceholderText('Logs will appear here')
        main_layout.addWidget(self.processing_log_textedit, 1)
    #endregion

    #region LOG
    def append_flow_stutter_log(self, log_text: str, mirror_to_console: bool = False):
        self.processing_log_textedit.moveCursor(QtGui.QTextCursor.End)
        self.processing_log_textedit.insertPlainText(log_text)
        self.processing_log_textedit.moveCursor(QtGui.QTextCursor.End)
        if mirror_to_console:
            if isinstance(sys.stdout, VideoFlowStutterEmittingStream) and sys.stdout.console_output_stream is not None:
                sys.stdout.console_output_stream.write(log_text)
                sys.stdout.console_output_stream.flush()
            else:
                print(log_text, end='')
    #endregion

    #region ANALYZ
    def browse_video_file(self):
        selected_video_path, _selected_file_filter = QtWidgets.QFileDialog.getOpenFileName(
            self,
            'Select Video',
            '',
            'Video Files (*.mp4 *.mov *.avi *.mkv);;All Files (*)',
        )
        if selected_video_path:
            self.video_file_path_edit.setText(selected_video_path)

    def start_flow_stutter_analysis(self):
        selected_video_path = self.video_file_path_edit.text().strip()
        if not selected_video_path or not os.path.isfile(selected_video_path):
            self.append_flow_stutter_log('[ERROR] Invalid video file\n', mirror_to_console=True)
            self.analysis_status_label.setText('Invalid video')
            self.analysis_status_label.setStyleSheet('color: #cc0000;')
            return

        analysis_resize_factor = float(self.resize_factor_spinbox.value())
        maximum_frame_count = self.maximum_frames_spinbox.value()
        if maximum_frame_count == 0:
            maximum_frame_count = None

        self.processing_log_textedit.clear()
        self.analysis_status_label.setText('Running')
        self.analysis_status_label.setStyleSheet('color: #00aa00;')
        self.run_analysis_button.setEnabled(False)
        self.analysis_progress_bar.setValue(0)

        self.analysis_worker = VideoFlowStutterAnalysisWorker(selected_video_path, analysis_resize_factor, maximum_frame_count)
        self.analysis_worker.analysis_log_text.connect(self.append_flow_stutter_log)
        self.analysis_worker.analysis_progress.connect(self.analysis_progress_bar.setValue)
        self.analysis_worker.analysis_finished_ok.connect(self.handle_analysis_finished_ok)
        self.analysis_worker.analysis_failed.connect(self.handle_analysis_failed)
        self.analysis_worker.finished.connect(self.handle_analysis_any_finished)
        self.analysis_worker.start()

    def handle_analysis_finished_ok(self, analysis_result: VideoFlowStutterAnalysisResult):
        self.analysis_result = analysis_result
        self.append_flow_stutter_log('\n[GUI] Analysis complete.\n', mirror_to_console=True)
        self.analysis_status_label.setText('Done')
        self.analysis_status_label.setStyleSheet('color: #0088cc;')
        self.export_report_button.setEnabled(True)

        # Update timeline
        self.flow_stutter_timeline_widget.set_timeline_analysis_data(analysis_result.metrics, analysis_result.anomalies)
        self.goto_frame_spinbox.setRange(0, analysis_result.frame_count - 1)

        # Update summary
        analysis_summary_text = (
            f"Frames: {analysis_result.frame_count}  FPS: {analysis_result.fps:.2f}  Duration: {analysis_result.duration_s:.1f}s\n"
            f"Resolution: {analysis_result.resolution[0]}x{analysis_result.resolution[1]}\n"
            f"Motion Smoothness: {analysis_result.overall_motion_smoothness:.3f}\n"
            f"Temporal Coherence: {analysis_result.overall_temporal_coherence:.3f}\n"
            f"Duplicate Frames: {analysis_result.duplicate_frame_count}\n"
            f"Anomalies: {len(analysis_result.anomalies)} ({analysis_result.critical_anomaly_count} critical)\n"
        )
        self.results_summary_label.setText(analysis_summary_text)

        # Pre-load frames for preview
        self.preload_preview_frames(analysis_result.video_path, analysis_result.frame_count)
        self.handle_timeline_frame_selected(0)

    def handle_analysis_failed(self, failure_message: str):
        self.append_flow_stutter_log(f"\n[GUI] Failed: {failure_message}\n", mirror_to_console=True)
        self.analysis_status_label.setText('Failed')
        self.analysis_status_label.setStyleSheet('color: #cc0000;')

    def handle_analysis_any_finished(self):
        self.run_analysis_button.setEnabled(True)

    def preload_preview_frames(self, video_file_path: str, maximum_frame_count: int):
        video_capture = cv2.VideoCapture(video_file_path)
        self.preview_frames_gray = []
        self.preview_frames_color = []
        self.preview_flow_fields = []
        loaded_frame_count = 0
        preview_resize_factor = float(self.resize_factor_spinbox.value())
        self.append_flow_stutter_log("[PRELOAD] Loading frames for preview...\n", mirror_to_console=True)
        while loaded_frame_count < maximum_frame_count:
            frame_read_success, video_frame_bgr = video_capture.read()
            if not frame_read_success:
                break
            if preview_resize_factor != 1.0:
                video_frame_bgr = cv2.resize(
                    video_frame_bgr,
                    None,
                    fx=preview_resize_factor,
                    fy=preview_resize_factor,
                    interpolation=cv2.INTER_AREA,
                )
            self.preview_frames_color.append(video_frame_bgr)
            self.preview_frames_gray.append(cv2.cvtColor(video_frame_bgr, cv2.COLOR_BGR2GRAY))
            loaded_frame_count += 1
        video_capture.release()
        # Compute flows for preview
        for frame_index in range(1, len(self.preview_frames_gray)):
            preview_flow_field = cv2.calcOpticalFlowFarneback(
                self.preview_frames_gray[frame_index - 1],
                self.preview_frames_gray[frame_index],
                None,
                pyr_scale=0.5,
                levels=3,
                winsize=15,
                iterations=3,
                poly_n=5,
                poly_sigma=1.2,
                flags=0,
            )
            self.preview_flow_fields.append(preview_flow_field)
        self.append_flow_stutter_log(
            f"[PRELOAD] Loaded {len(self.preview_frames_color)} frames, {len(self.preview_flow_fields)} flows.\n",
            mirror_to_console=True,
        )
    #endregion

    #region PREVW
    def handle_timeline_frame_selected(self, selected_frame_index: int):
        self.goto_frame_spinbox.blockSignals(True)
        self.goto_frame_spinbox.setValue(selected_frame_index)
        self.goto_frame_spinbox.blockSignals(False)

        if not self.preview_frames_color:
            return

        if 0 <= selected_frame_index < len(self.preview_frames_color):
            self.flow_stutter_preview_widget.set_preview_frame(self.preview_frames_color[selected_frame_index])
        if selected_frame_index > 0 and (selected_frame_index - 1) < len(self.preview_flow_fields):
            self.flow_stutter_preview_widget.set_optical_flow_field(self.preview_flow_fields[selected_frame_index - 1])
        elif self.preview_flow_fields:
            self.flow_stutter_preview_widget.set_optical_flow_field(self.preview_flow_fields[0])

    def handle_goto_frame_changed(self, goto_frame_index: int):
        self.flow_stutter_timeline_widget.selected_frame_index = goto_frame_index
        self.flow_stutter_timeline_widget.update()
        self.handle_timeline_frame_selected(goto_frame_index)

    def handle_zoom_controls_changed(self):
        zoom_start_fraction = self.zoom_start_slider.value() / 1000.0
        zoom_end_fraction = self.zoom_end_slider.value() / 1000.0
        if zoom_end_fraction <= zoom_start_fraction:
            zoom_end_fraction = zoom_start_fraction + 0.05
        self.flow_stutter_timeline_widget.set_timeline_zoom_range(zoom_start_fraction, zoom_end_fraction)
    #endregion

    #region EXPORT
    def export_analysis_report(self):
        if self.analysis_result is None:
            return
        selected_report_path, _selected_file_filter = QtWidgets.QFileDialog.getSaveFileName(self, 'Save Report', '', 'JSON (*.json)')
        if selected_report_path:
            if os.path.splitext(selected_report_path)[1].lower() != '.json':
                selected_report_path = os.path.splitext(selected_report_path)[0] + '.json'
            try:
                with open(selected_report_path, 'w', encoding='utf-8') as analysis_report_file:
                    json.dump(asdict(self.analysis_result), analysis_report_file, indent=2)
                self.append_flow_stutter_log(f'[EXPORT] Report saved to {selected_report_path}\n', mirror_to_console=True)
            except Exception as export_error:
                self.append_flow_stutter_log(f'[EXPORT] Failed: {export_error}\n', mirror_to_console=True)
    #endregion
#endregion


#region ENTRY
def run_video_flow_stutter_gui():
    qt_application = QtWidgets.QApplication(sys.argv)
    flow_stutter_gui = VideoFlowStutterAnalyzerGUI()
    flow_stutter_gui.show()
    sys.exit(qt_application.exec_())


def run_video_flow_stutter_cli(command_line_arguments=None):
    argument_parser = argparse.ArgumentParser(
        description='Analyze video for optical flow defects and frame stutters.'
    )
    argument_parser.add_argument('--video', required=True, help='Path to input video')
    argument_parser.add_argument('--report', required=False, default=None, help='Path to JSON report output')
    argument_parser.add_argument('--resize', type=float, default=0.5, help='Resize factor for analysis (default 0.5)')
    argument_parser.add_argument('--max-frames', type=int, default=0, help='Max frames to analyze (0 = all)')
    parsed_arguments = argument_parser.parse_args(command_line_arguments)

    input_video_path = parsed_arguments.video
    if not os.path.isfile(input_video_path):
        print(f'[ERROR] Video not found: {input_video_path}')
        sys.exit(2)

    maximum_frame_count = parsed_arguments.max_frames if parsed_arguments.max_frames > 0 else None
    try:
        flow_stutter_analyzer = VideoFlowStutterAnalyzer(analysis_resize_factor=parsed_arguments.resize)
        analysis_result = flow_stutter_analyzer.analyze_video_file(input_video_path, maximum_frame_count=maximum_frame_count)

        if parsed_arguments.report:
            with open(parsed_arguments.report, 'w', encoding='utf-8') as analysis_report_file:
                json.dump(asdict(analysis_result), analysis_report_file, indent=2)
            print(f'[REPORT] Saved to {parsed_arguments.report}')

        print(f'\n[RESULT] {analysis_result.notes}')
        if analysis_result.critical_anomaly_count > 0:
            sys.exit(1)
        sys.exit(0)
    except Exception as analysis_error:
        print(f'[FATAL] {analysis_error}')
        sys.exit(1)


if __name__ == '__main__':
    run_video_flow_stutter_gui()
#endregion
