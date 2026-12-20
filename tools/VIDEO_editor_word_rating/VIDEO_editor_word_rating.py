"""
VIDEO EDITOR WORD BASED RATING SYSTEM
- Review a video, mark good/bad parts by painting the timeline (left/right click)
- Loop original playback or preview what the output video will look like if skip over 'bad' regions

TRANSCRIPTION
- Analyze audio using Vosk to auto-flag filler words ("uh", "um", "you know", "basically") as 'bad' regions
- load transcriptions from .SRT , or from copied transcription text 
- transcribed words are shown below , enables editing of the video by cutting words ,
 right click words to remove , click to approve

CONTROLS
- middle mouse click to jump to a place on the timeline
- left click = mark good section , right click = mark bad section
- spacebar will play or stop video playback
- consider a cumulative rating for sections with a quick input like up or down arrow ,
these rough indicators could be useful in finding places to cut based on a threshold . 
as well could indicate a highlight or very important moment 

VERSION:: 20261220
STATUS:: working
DESCRIPTIONSHORT:: Review videos and mark good/bad timeline regions with word-level transcription editing.
DESCRIPTIONLONG:: PyQt5 video editor for reviewing footage: paint good/bad regions on a
timeline, loop playback or preview skipping bad regions, transcribe audio with Vosk to
auto-flag filler words, load SRT or text transcriptions for word-level cutting, and
export the edited video with bad regions removed using ffmpeg segment concatenation.
NAMESHORT:: VIDEO_editor_word_rating
NAMELONG:: Video Editor Word Based Rating System
"""

#region DOCS
# WORKFLOW:
# - review a video, mark good/bad parts by painting the timeline (left/right click)
# - loop original playback or preview output skipping 'bad' regions
# TRANSCRIPTION:
# - analyze audio using Vosk to auto-flag filler words ("uh", "um", "you know",
#   "basically") as 'bad' regions
# - load transcriptions from .SRT or copied transcription text
# - transcribed words are shown below: right click words to remove, click to approve
# CONTROLS:
# - middle mouse click jumps to a place on the timeline
# - left click = mark good section, right click = mark bad section
# - spacebar plays or stops video playback
# TODO: consider a cumulative rating for sections with quick input (up/down arrow);
# rough indicators could find cut points by threshold or mark highlight moments
#endregion

#region IMPORT
import os
import sys
import tempfile
import subprocess
import re
import traceback
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QFileDialog, QLineEdit
)
from PyQt5.QtCore import Qt, QTimer, QUrl
from PyQt5.QtGui import QPainter, QColor
from PyQt5.QtWidgets import QScrollArea
from PyQt5.QtWidgets import QSizePolicy
from PyQt5.QtCore import pyqtSignal
from PyQt5.QtMultimedia import QMediaPlayer, QMediaContent
from PyQt5.QtMultimediaWidgets import QVideoWidget
from vosk import Model, KaldiRecognizer
import wave
import json
from PyQt5.QtWidgets import QSplitter
import datetime, shutil

#endregion

#region TLINE
class TimelineWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(32)
        self.setMaximumHeight(32)
        self.setMouseTracking(True)
        self.painted_regions = []  # List of (start_frac, end_frac, 'good'|'bad')
        self.region_dragging = False
        self.region_drag_type = None
        self.region_drag_start = None
        self.playback_position_frac = 0.0
        self.timeline_duration = 1.0

    def set_duration(self, new_duration_seconds):
        self.timeline_duration = max(new_duration_seconds, 1e-6)
        self.update()

    def set_position(self, position_seconds):
        self.playback_position_frac = position_seconds / self.timeline_duration if self.timeline_duration else 0.0
        self.update()

    def paintEvent(self, timeline_paint_event):
        timeline_painter = QPainter(self)
        widget_width, widget_height = self.width(), self.height()
        timeline_painter.fillRect(0, 0, widget_width, widget_height, QColor(40, 40, 40))
        for region_start_frac, region_end_frac, region_type in self.painted_regions:
            region_start_x = int(region_start_frac * widget_width)
            region_end_x = int(region_end_frac * widget_width)
            region_color = QColor(60, 180, 60) if region_type == 'good' else QColor(60, 60, 60)
            timeline_painter.fillRect(region_start_x, 0, region_end_x - region_start_x, widget_height, region_color)
        playback_position_x = int(self.playback_position_frac * widget_width)
        timeline_painter.setPen(QColor(220, 220, 40))
        timeline_painter.drawLine(playback_position_x, 0, playback_position_x, widget_height)

    def mousePressEvent(self, timeline_mouse_event):
        if timeline_mouse_event.button() == Qt.LeftButton:
            self.region_drag_type = 'good'
        elif timeline_mouse_event.button() == Qt.RightButton:
            self.region_drag_type = 'bad'
        else:
            return
        self.region_dragging = True
        self.region_drag_start = timeline_mouse_event.x() / self.width()
        self.region_drag_end = self.region_drag_start
        self.update()

    def mouseMoveEvent(self, timeline_mouse_event):
        if self.region_dragging:
            self.region_drag_end = max(0.0, min(1.0, timeline_mouse_event.x() / self.width()))
            self.update()

    def mouseReleaseEvent(self, timeline_mouse_event):
        if self.region_dragging:
            drag_start_frac = min(self.region_drag_start, self.region_drag_end)
            drag_end_frac = max(self.region_drag_start, self.region_drag_end)
            new_regions = []
            for existing_start_frac, existing_end_frac, existing_region_type in self.painted_regions:
                if existing_region_type == self.region_drag_type and not (existing_end_frac > drag_start_frac and existing_start_frac < drag_end_frac):
                    new_regions.append((existing_start_frac, existing_end_frac, existing_region_type))
                elif existing_region_type != self.region_drag_type:
                    new_regions.append((existing_start_frac, existing_end_frac, existing_region_type))
            if drag_end_frac - drag_start_frac > 0.01:
                new_regions.append((drag_start_frac, drag_end_frac, self.region_drag_type))
            self.painted_regions = self._merge_regions(new_regions)
            self.region_dragging = False
            self.region_drag_type = None
            self.update()

    def _merge_regions(self, input_regions):
        input_regions = sorted(input_regions, key=lambda region_tuple: (region_tuple[2], region_tuple[0], region_tuple[1]))
        merged_regions = []
        for region_tuple in input_regions:
            if not merged_regions or merged_regions[-1][2] != region_tuple[2] or merged_regions[-1][1] < region_tuple[0] - 1e-4:
                merged_regions.append(list(region_tuple))
            else:
                merged_regions[-1][1] = max(merged_regions[-1][1], region_tuple[1])
        return [tuple(merged_region_tuple) for merged_region_tuple in merged_regions]

    def get_good_regions(self):
        return [(region_start_frac * self.timeline_duration, region_end_frac * self.timeline_duration) for region_start_frac, region_end_frac, region_type in self.painted_regions if region_type == 'good']

    def get_bad_regions(self):
        return [(region_start_frac * self.timeline_duration, region_end_frac * self.timeline_duration) for region_start_frac, region_end_frac, region_type in self.painted_regions if region_type == 'bad']

    def clear(self):
        self.painted_regions = []
        self.update()


#endregion

#region WORDS
class WordsTimelineWidget(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.words_inner_widget = QWidget()
        self.setWidget(self.words_inner_widget)
        self.words_layout = QVBoxLayout(self.words_inner_widget)
        self.words_inner_widget.setLayout(self.words_layout)
        self.words_inner_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.word_entries = []  # list of dicts: {word, start, end, row, status}
        self.words_duration = 1.0
        self.word_row_count = 1
        self.hovered_word_entry = None
        self.word_height = 18
        self.row_gap = 2
        self.srt_blocks = None

    def set_words(self, word_entries, video_length_seconds, srt_blocks=None):
        self.words_duration = max(video_length_seconds, 1e-6)
        self.word_entries = word_entries
        self.srt_blocks = srt_blocks
        # Clear layout
        while self.words_layout.count():
            layout_item = self.words_layout.takeAt(0)
            layout_widget = layout_item.widget()
            if layout_widget:
                layout_widget.deleteLater()
        if srt_blocks:
            for srt_block_dict in srt_blocks:
                self.words_layout.addWidget(SRTBlockTimeline(srt_block_dict, self.words_duration, self))
        else:
            # fallback: all words in one row
            self.words_layout.addWidget(SRTBlockTimeline({'words': word_entries, 'start': 0, 'end': self.words_duration}, self.words_duration, self))
        self.words_inner_widget.setMinimumHeight(len(srt_blocks or [1]) * (self.word_height + self.row_gap + 8))
        self.update()


#endregion

#region SRT
class SRTBlockTimeline(QWidget):
    wordStatusChanged = pyqtSignal(dict)
    jumpToWord = pyqtSignal(dict)

    def __init__(self, srt_block_dict, video_length_seconds, parent=None):
        super().__init__(parent)
        self.srt_block = srt_block_dict
        self.block_word_entries = srt_block_dict['words']
        self.block_start_time = srt_block_dict['start']
        self.block_end_time = srt_block_dict['end']
        self.word_height = 22
        self.row_gap = 2
        self.setMinimumHeight(self.word_height + self.row_gap + 8)
        # self.setMaximumHeight(self.word_height + self.row_gap + 8)  # Allow block to expand
        self.setMouseTracking(True)
        self.hovered_word_entry = None
        self.wordStatusChanged.connect(self._relay_word_status_changed)
        self.jumpToWord.connect(self._relay_jump_to_word)

    def _relay_word_status_changed(self, word_entry):
        # Bubble up to main window
        ancestor_widget = self.parent()
        while ancestor_widget and not hasattr(ancestor_widget, 'on_word_status_changed'):
            ancestor_widget = ancestor_widget.parent()
        if ancestor_widget:
            ancestor_widget.on_word_status_changed(word_entry)

    def _relay_jump_to_word(self, word_entry):
        ancestor_widget = self.parent()
        while ancestor_widget and not hasattr(ancestor_widget, 'jump_to_word'):
            ancestor_widget = ancestor_widget.parent()
        if ancestor_widget:
            ancestor_widget.jump_to_word(word_entry)

    def paintEvent(self, word_block_paint_event):
        word_block_painter = QPainter(self)
        widget_width, widget_height = self.width(), self.height()
        word_block_painter.fillRect(0, 0, widget_width, widget_height, QColor(28, 28, 28))
        block_duration_seconds = max(self.block_end_time - self.block_start_time, 1e-6)
        for word_entry in self.block_word_entries:
            # Localize word position to srt_block_dict
            frac_start = (word_entry['start'] - self.block_start_time) / block_duration_seconds
            frac_end = (word_entry['end'] - self.block_start_time) / block_duration_seconds
            word_start_x = int(frac_start * widget_width)
            word_end_x = int(frac_end * widget_width)
            word_color = QColor(90, 90, 90)
            if word_entry.get('status') == 'approved':
                word_color = QColor(60, 180, 60)
            elif word_entry.get('status') == 'removed':
                word_color = QColor(200, 60, 60)
            elif self.hovered_word_entry == word_entry:
                word_color = QColor(120, 120, 180)
            word_block_painter.fillRect(word_start_x, 4, max(18, word_end_x - word_start_x), self.word_height, word_color)
            word_block_painter.setPen(QColor(255,255,255))
            word_block_painter.drawText(word_start_x+3, 4+self.word_height-4, word_entry['word'])

    def mouseMoveEvent(self, word_block_mouse_event):
        self.hovered_word_entry = self._word_at(word_block_mouse_event.pos())
        self.update()

    def leaveEvent(self, word_block_leave_event):
        self.hovered_word_entry = None
        self.update()

    def mousePressEvent(self, word_block_mouse_event):
        word_entry = self._word_at(word_block_mouse_event.pos())
        if not word_entry:
            return
        if word_block_mouse_event.button() == Qt.LeftButton:
            word_entry['status'] = 'approved'
            self.wordStatusChanged.emit(word_entry)
        elif word_block_mouse_event.button() == Qt.RightButton:
            word_entry['status'] = 'removed'
            self.wordStatusChanged.emit(word_entry)
        elif word_block_mouse_event.button() == Qt.MiddleButton:
            self.jumpToWord.emit(word_entry)
        self.update()

    def _word_at(self, mouse_position):
        widget_width = self.width()
        block_duration_seconds = max(self.block_end_time - self.block_start_time, 1e-6)
        for word_entry in self.block_word_entries:
            frac_start = (word_entry['start'] - self.block_start_time) / block_duration_seconds
            frac_end = (word_entry['end'] - self.block_start_time) / block_duration_seconds
            word_start_x = int(frac_start * widget_width)
            word_end_x = int(frac_end * widget_width)
            word_rect = (word_start_x, 4, max(18, word_end_x - word_start_x), self.word_height)
            if word_rect[0] <= mouse_position.x() <= word_rect[0]+word_rect[2] and word_rect[1] <= mouse_position.y() <= word_rect[1]+word_rect[3]:
                return word_entry
        return None


#endregion

#region EDITOR
class VideoEditorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Video Editor Filler Flagger")
        self.setGeometry(100, 100, 1000, 900)
        self.editor_video_path = None
        self.editor_video_duration = 0
        self.playback_position_seconds = 0
        self.filter_words = ["uh", "um", "you know", "basically"]

        self.editor_central_widget = QWidget()
        self.setCentralWidget(self.editor_central_widget)
        self.editor_main_layout = QVBoxLayout(self.editor_central_widget)
        self.editor_central_widget.setStyleSheet("background-color: #111;")

        # --- Video and timelines splitter ---
        self.editor_splitter = QSplitter(Qt.Vertical)
        self.editor_main_layout.addWidget(self.editor_splitter, stretch=1)

        # Video playback and timelines splitter (ONLY ONCE)
        self.editor_media_player = QMediaPlayer(self)
        self.video_playback_widget = QVideoWidget(self)
        self.editor_splitter.addWidget(self.video_playback_widget)
        self.editor_media_player.setVideoOutput(self.video_playback_widget)
        self.editor_media_player.positionChanged.connect(self.on_position_changed)
        self.editor_media_player.durationChanged.connect(self.on_duration_changed)

        self.timeline = TimelineWidget(self)
        self.editor_splitter.addWidget(self.timeline)
        self.words_timeline = WordsTimelineWidget(self)
        self.editor_splitter.addWidget(self.words_timeline)
        self.editor_splitter.setSizes([400, 32, 300])

        # --- Filter words UI ---
        filter_words_row = QHBoxLayout()
        self.filter_words_label = QLabel("Auto-filter words:")
        self.filter_words_label.setStyleSheet("color: #bbb; font-size: 13px;")
        filter_words_row.addWidget(self.filter_words_label)
        self.filter_words_list_label = QLabel(", ".join(self.filter_words))
        self.filter_words_list_label.setStyleSheet("color: #7fd; font-size: 13px;")
        filter_words_row.addWidget(self.filter_words_list_label)
        self.filter_word_input = QLineEdit()
        self.filter_word_input.setPlaceholderText("Add new word...")
        self.filter_word_input.setStyleSheet("background: #222; color: #fff; border: 1px solid #444; padding: 2px 6px;")
        filter_words_row.addWidget(self.filter_word_input)
        self.add_filter_button = QPushButton("Add")
        self.add_filter_button.clicked.connect(self.add_filter_word)
        self.add_filter_button.setStyleSheet("background-color: #292947; color: #b7b7ff; border-radius: 6px; padding: 4px 12px;")
        filter_words_row.addWidget(self.add_filter_button)
        filter_words_row.addStretch(1)
        self.editor_main_layout.addLayout(filter_words_row)

        self.open_video_button = QPushButton("Open Video")
        self.open_video_button.clicked.connect(self.open_video)
        self.open_video_button.setStyleSheet("background-color: #1a2b21; color: #7fd; border-radius: 6px; padding: 6px 18px; font-weight: bold;")
        self.editor_main_layout.addWidget(self.open_video_button)

        self.editor_status_label = QLabel("")
        self.editor_status_label.setStyleSheet("color: #b7b7ff; font-size: 13px;")
        self.editor_main_layout.addWidget(self.editor_status_label)

        playback_controls_row = QHBoxLayout()
        self.play_loop_button = QPushButton("Play (Loop)")
        self.play_loop_button.clicked.connect(self.play_loop)
        self.play_loop_button.setStyleSheet("background-color: #223b3b; color: #7fd; border-radius: 6px; padding: 6px 18px;")
        self.play_skip_bad_button = QPushButton("Play (Skip Bad)")
        self.play_skip_bad_button.clicked.connect(self.play_skip_bad)
        self.play_skip_bad_button.setStyleSheet("background-color: #23234b; color: #b7b7ff; border-radius: 6px; padding: 6px 18px;")
        self.analyze_voice_button = QPushButton("Analyze Voice")
        self.analyze_voice_button.clicked.connect(self.analyze_voice)
        self.analyze_voice_button.setStyleSheet("background-color: #2c1a2b; color: #e7a7ff; border-radius: 6px; padding: 6px 18px;")
        self.save_progress_button = QPushButton("Save Progress")
        self.save_progress_button.clicked.connect(self.save_progress)
        self.save_progress_button.setStyleSheet("background-color: #1a2b21; color: #7fd; border-radius: 6px; padding: 6px 18px; font-weight: bold;")
        self.load_progress_button = QPushButton("Load Progress")
        self.load_progress_button.clicked.connect(self.load_progress)
        self.load_progress_button.setStyleSheet("background-color: #292947; color: #b7b7ff; border-radius: 6px; padding: 6px 18px;")
        self.export_video_button = QPushButton("Export Edited Video")
        self.export_video_button.clicked.connect(self.export_edited_video)
        self.export_video_button.setStyleSheet("background-color: #2c1a2b; color: #e7a7ff; border-radius: 6px; padding: 6px 18px; font-weight: bold;")
        self.load_transcript_button = QPushButton("Load Transcript")
        self.load_transcript_button.clicked.connect(self.load_transcript)
        self.load_transcript_button.setStyleSheet("background-color: #23234b; color: #b7b7ff; border-radius: 6px; padding: 6px 18px;")
        self.load_srt_button = QPushButton("Load SRT Transcript")
        self.load_srt_button.clicked.connect(self.load_srt_transcript)
        self.load_srt_button.setStyleSheet("background-color: #23234b; color: #e7a7ff; border-radius: 6px; padding: 6px 18px;")
        playback_controls_row.addWidget(self.play_loop_button)
        playback_controls_row.addWidget(self.play_skip_bad_button)
        playback_controls_row.addWidget(self.analyze_voice_button)
        playback_controls_row.addWidget(self.save_progress_button)
        playback_controls_row.addWidget(self.load_progress_button)
        playback_controls_row.addWidget(self.export_video_button)
        playback_controls_row.addWidget(self.load_transcript_button)
        playback_controls_row.addWidget(self.load_srt_button)
        self.editor_main_layout.addLayout(playback_controls_row)

        self.skip_bad_mode = False
        self.skip_bad_regions = []
        self.skip_check_timer = QTimer(self)
        self.skip_check_timer.timeout.connect(self.check_skip)
        self.transcript_words = []
        self.setFocusPolicy(Qt.StrongFocus)

    #endregion

    #region ACTIONS
    def add_filter_word(self):
        new_filter_word = self.filter_word_input.text().strip()
        if new_filter_word and new_filter_word not in self.filter_words:
            self.filter_words.append(new_filter_word)
            self.filter_words_list_label.setText(", ".join(self.filter_words))
            self.filter_word_input.clear()

    def keyPressEvent(self, editor_key_event):
        if editor_key_event.key() == Qt.Key_Space:
            if self.editor_media_player:
                if self.editor_media_player.state() == QMediaPlayer.PlayingState:
                    self.editor_media_player.pause()
                else:
                    self.editor_media_player.play()

    def on_word_status_changed(self, word_entry):
        # Update main timeline regions for this word
        word_start_seconds, word_end_seconds = word_entry['start'], word_entry['end']
        frac_start = word_start_seconds / self.timeline.timeline_duration
        frac_end = word_end_seconds / self.timeline.timeline_duration
        # Remove any existing region for this word
        self.timeline.painted_regions = [existing_region for existing_region in self.timeline.painted_regions if not (abs(existing_region[0]-frac_start)<1e-4 and abs(existing_region[1]-frac_end)<1e-4)]
        if word_entry.get('status') == 'approved':
            self.timeline.painted_regions.append((frac_start, frac_end, 'good'))
        elif word_entry.get('status') == 'removed':
            self.timeline.painted_regions.append((frac_start, frac_end, 'bad'))
        self.timeline.painted_regions = self.timeline._merge_regions(self.timeline.painted_regions)
        self.timeline.update()

    def jump_to_word(self, word_entry):
        if self.editor_media_player:
            self.editor_media_player.setPosition(int(word_entry['start'] * 1000))

    def save_progress(self):
        progress_data = {
            'video_path': self.editor_video_path,
            'timeline': self.timeline.painted_regions,
            'words': self.transcript_words,
            'filter_words': self.filter_words,
        }
        progress_file_path, _ = QFileDialog.getSaveFileName(self, "Save Progress", "progress.json", "JSON Files (*.json)")
        if progress_file_path:
            try:
                with open(progress_file_path, 'w', encoding='utf-8') as progress_file_handle:
                    json.dump(progress_data, progress_file_handle, indent=2)
                self.editor_status_label.setText(f"Progress saved to {os.path.basename(progress_file_path)}")
            except Exception as save_exception:
                self.editor_status_label.setText(f"Error saving: {save_exception}")

    def load_progress(self):
        progress_file_path, _ = QFileDialog.getOpenFileName(self, "Load Progress", "", "JSON Files (*.json)")
        if progress_file_path:
            try:
                with open(progress_file_path, 'r', encoding='utf-8') as progress_file_handle:
                    progress_data = json.load(progress_file_handle)
                self.editor_video_path = progress_data.get('video_path')
                self.timeline.painted_regions = progress_data.get('timeline', [])
                self.timeline.update()
                self.transcript_words = progress_data.get('words', [])
                self.words_timeline.set_words(self.transcript_words, self.timeline.timeline_duration)
                self.filter_words = progress_data.get('filter_words', ["uh", "um", "you know", "basically"])
                self.filter_words_list_label.setText(", ".join(self.filter_words))
                # Load video if path exists
                if self.editor_video_path and os.path.exists(self.editor_video_path):
                    self.open_loaded_video(self.editor_video_path)
                self.editor_status_label.setText(f"Progress loaded from {os.path.basename(progress_file_path)}")
            except Exception as load_exception:
                self.editor_status_label.setText(f"Error loading: {load_exception}")

    #endregion

    #region LOAD
    def open_loaded_video(self, input_video_file_path):
        # Like open_video, but skip file dialog and don't clear markers
        if hasattr(self, 'editor_temp_proxy_path') and self.editor_temp_proxy_path and os.path.exists(self.editor_temp_proxy_path):
            try:
                os.remove(self.editor_temp_proxy_path)
            except Exception:
                pass
        self.editor_video_path = input_video_file_path
        video_file_stem = os.path.splitext(os.path.basename(input_video_file_path))[0]
        system_temp_dir = tempfile.gettempdir()
        playback_proxy_path = os.path.join(system_temp_dir, video_file_stem + "_proxy.mpg")
        self.editor_status_label.setText("Converting for playback...")
        QApplication.processEvents()
        if not os.path.exists(playback_proxy_path) or os.path.getsize(playback_proxy_path) == 0:
            editor_ffmpeg_command = [
                "ffmpeg", "-y", "-i", input_video_file_path,
                "-c:v", "mpeg1video", "-c:a", "mp2",
                "-b:v", "2M", "-b:a", "192k",
                "-vf", "scale=960:720:force_original_aspect_ratio=decrease",
                playback_proxy_path
            ]
            try:
                subprocess.run(editor_ffmpeg_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            except Exception as ffmpeg_exception:
                self.editor_status_label.setText(f"ffmpeg failed: {ffmpeg_exception}")
                return
        self.editor_temp_proxy_path = playback_proxy_path
        self.editor_media_player.setMedia(QMediaContent(QUrl.fromLocalFile(playback_proxy_path)))
        self.editor_media_player.setPosition(0)
        self.editor_media_player.pause()
        self.editor_status_label.setText(f"Loaded: {os.path.basename(input_video_file_path)} (proxy)")

    #endregion

    #region EXPORT
    def export_edited_video(self):
        if not self.editor_video_path or not os.path.exists(self.editor_video_path):
            self.editor_status_label.setText("No original video loaded!")
            return
        bad_region_fracs = [(bad_region_tuple[0], bad_region_tuple[1]) for bad_region_tuple in self.timeline.painted_regions if bad_region_tuple[2] == 'bad']
        # Merge and sort bads
        bad_region_fracs = sorted(bad_region_fracs, key=lambda bad_region_frac: bad_region_frac[0])
        # Compute keep regions (all not-bad)
        keep_region_fracs = []
        last_keep_end_frac = 0.0
        for bad_region_frac_tuple in bad_region_fracs:
            if bad_region_frac_tuple[0] > last_keep_end_frac:
                keep_region_fracs.append((last_keep_end_frac, bad_region_frac_tuple[0]))
            last_keep_end_frac = max(last_keep_end_frac, bad_region_frac_tuple[1])
        export_timeline_seconds = self.timeline.timeline_duration
        if last_keep_end_frac < 1.0:
            keep_region_fracs.append((last_keep_end_frac, 1.0))
        # If no bads, just copy
        if not bad_region_fracs or keep_region_fracs == [(0.0, 1.0)]:
            export_output_path = self._export_filename()
            shutil.copy2(self.editor_video_path, export_output_path)
            self.editor_status_label.setText(f"Exported (no edits): {os.path.basename(export_output_path)}")
            return
        # Get actual times
        keep_times = [(float(segment_start_seconds)*export_timeline_seconds, float(segment_end_seconds)*export_timeline_seconds) for segment_start_seconds, segment_end_seconds in keep_region_fracs if segment_end_seconds > segment_start_seconds]
        if not keep_times:
            self.editor_status_label.setText("Nothing to export!")
            return
        # Export each segment
        system_temp_dir = tempfile.gettempdir()
        segment_files = []
        for export_segment_index, (segment_start_seconds, segment_end_seconds) in enumerate(keep_times):
            segment_file_path = os.path.join(system_temp_dir, f"segment_{export_segment_index}.mp4")
            editor_ffmpeg_command = [
                "ffmpeg", "-y", "-i", self.editor_video_path,
                "-ss", f"{segment_start_seconds:.3f}", "-to", f"{segment_end_seconds:.3f}",
                "-c", "copy", segment_file_path
            ]
            subprocess.run(editor_ffmpeg_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if not os.path.exists(segment_file_path) or os.path.getsize(segment_file_path) == 0:
                self.editor_status_label.setText(f"ffmpeg segment failed at {segment_start_seconds:.2f}-{segment_end_seconds:.2f}")
                # Clean up
                for segment_file in segment_files:
                    try: os.remove(segment_file)
                    except: pass
                return
            segment_files.append(segment_file_path)
        # Create concat file
        concat_list_path = os.path.join(system_temp_dir, "concat_list.txt")
        with open(concat_list_path, 'w', encoding='utf-8') as segment_file:
            for segment_path_entry in segment_files:
                seg_fixed = segment_path_entry.replace('\\', '/')
                segment_file.write(f"file '{seg_fixed}'\n")
        export_output_path = self._export_filename()
        editor_ffmpeg_command = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_list_path,
            "-c", "copy", export_output_path
        ]
        subprocess.run(editor_ffmpeg_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        # Clean up segments
        for segment_file in segment_files:
            try: os.remove(segment_file)
            except: pass
        try: os.remove(concat_list_path)
        except: pass
        if os.path.exists(export_output_path) and os.path.getsize(export_output_path) > 0:
            self.editor_status_label.setText(f"Exported: {os.path.basename(export_output_path)}")
        else:
            self.editor_status_label.setText("Export failed!")

    def _export_filename(self):
        video_file_stem, video_extension = os.path.splitext(os.path.basename(self.editor_video_path))
        export_date_suffix = datetime.datetime.now().strftime("_%Y%m%d")
        export_file_name = f"{video_file_stem}{export_date_suffix}{video_extension}"
        export_output_path = os.path.join(os.path.dirname(self.editor_video_path), export_file_name)
        return export_output_path

    #endregion

    #region OPEN
    def open_video(self):
        chosen_video_path, _ = QFileDialog.getOpenFileName(self, "Open Video", "", "Video Files (*.mp4 *.avi *.mov *.mkv)")
        if chosen_video_path:
            # Clean up previous temp file if exists
            if hasattr(self, 'editor_temp_proxy_path') and self.editor_temp_proxy_path and os.path.exists(self.editor_temp_proxy_path):
                try:
                    os.remove(self.editor_temp_proxy_path)
                except Exception:
                    pass
            self.editor_video_path = chosen_video_path
            # Create temp MPEG-1 proxy for playback
            video_file_stem = os.path.splitext(os.path.basename(chosen_video_path))[0]
            system_temp_dir = tempfile.gettempdir()
            playback_proxy_path = os.path.join(system_temp_dir, video_file_stem + "_proxy.mpg")
            self.editor_status_label.setText("Converting for playback...")
            QApplication.processEvents()
            if not os.path.exists(playback_proxy_path) or os.path.getsize(playback_proxy_path) == 0:
                editor_ffmpeg_command = [
                    "ffmpeg", "-y", "-i", chosen_video_path,
                    "-c:v", "mpeg1video", "-c:a", "mp2",
                    "-b:v", "2M", "-b:a", "192k",
                    "-vf", "scale=960:720:force_original_aspect_ratio=decrease",
                    playback_proxy_path
                ]
                try:
                    subprocess.run(editor_ffmpeg_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                except Exception as ffmpeg_exception:
                    self.editor_status_label.setText(f"ffmpeg failed: {ffmpeg_exception}")
                    return
            self.editor_temp_proxy_path = playback_proxy_path
            self.editor_media_player.setMedia(QMediaContent(QUrl.fromLocalFile(playback_proxy_path)))
            self.editor_media_player.setPosition(0)
            self.editor_media_player.pause()
            self.editor_status_label.setText(f"Loaded: {os.path.basename(chosen_video_path)} (proxy)")
            self.timeline.painted_regions = []
            self.timeline.update()
            self.transcript_words = []
            self.words_timeline.set_words([], 1.0)
            self.filter_words = ["uh", "um", "you know", "basically"]
            self.filter_words_list_label.setText(", ".join(self.filter_words))
    #endregion

    #region PLAYBK
    def play_loop(self):
        if self.editor_media_player:
            self.skip_bad_mode = False
            self.editor_media_player.setPosition(0)
            self.editor_media_player.play()
            self.skip_check_timer.stop()

    def play_skip_bad(self):
        if self.editor_media_player:
            self.skip_bad_mode = True
            self.editor_media_player.setPosition(0)
            self.editor_media_player.play()
            self.skip_check_timer.start(100)

    def check_skip(self):
        if self.editor_media_player:
            playback_pos_seconds = self.editor_media_player.position() / 1000.0
            for bad_region_start, bad_region_end in self.timeline.get_bad_regions():
                if bad_region_start <= playback_pos_seconds < bad_region_end:
                    self.skip_to_next_good()
                    break

    def skip_to_next_good(self):
        good_regions_list = sorted(self.timeline.get_good_regions())
        for good_region_start, good_region_end in good_regions_list:
            if good_region_end > self.playback_position_seconds:
                self.editor_media_player.setPosition(int(good_region_start * 1000))
                return
        self.editor_media_player.stop()
        self.skip_check_timer.stop()

    #endregion

    #region VOSK
    def analyze_voice(self):
        if not self.editor_video_path:
            self.editor_status_label.setText("No video loaded!")
            print("[VOSK] No video loaded!")
            return
        self.editor_status_label.setText("Extracting audio...")
        QApplication.processEvents()
        extracted_wav_path = self.extract_audio_wav()
        print(f"[VOSK] Extracted wav path: {extracted_wav_path}")
        if not extracted_wav_path or not os.path.exists(extracted_wav_path):
            self.editor_status_label.setText("Audio extraction failed.")
            print(f"[VOSK] Audio extraction failed: {extracted_wav_path}")
            return
        self.editor_status_label.setText("Analyzing audio...")
        QApplication.processEvents()
        transcribed_words = self.transcribe_words(extracted_wav_path)
        if not transcribed_words:
            self.editor_status_label.setText("No words detected.")
            print("[VOSK] No words detected.")
            self.transcript_words = []
            self.words_timeline.set_words([], self.timeline.timeline_duration)
            return
        self.transcript_words = transcribed_words
        self.words_timeline.set_words(self.transcript_words, self.timeline.timeline_duration)
        # Auto-flag filter words as 'bad' on main timeline
        filter_set = set(filter_word.lower() for filter_word in self.filter_words)
        for transcript_word_entry in self.transcript_words:
            if transcript_word_entry['word'].lower() in filter_set:
                transcript_word_entry['status'] = 'removed'
                self.on_word_status_changed(transcript_word_entry)
        self.words_timeline.update()
        self.editor_status_label.setText(f"Analyzed {len(transcribed_words)} words.")
        print(f"[VOSK] Analyzed {len(transcribed_words)} words.")
        # --- Save Vosk transcript as JSON ---
        if self.editor_video_path:
            video_file_stem = os.path.splitext(os.path.basename(self.editor_video_path))[0]
            video_output_dir = os.path.dirname(self.editor_video_path)
            vosk_json_path = os.path.join(video_output_dir, video_file_stem + ".vosk.json")
            try:
                with open(vosk_json_path, 'w', encoding='utf-8') as vosk_json_handle:
                    json.dump(self.transcript_words, vosk_json_handle, ensure_ascii=False, indent=2)
                print(f"[VOSK] Transcript saved to {vosk_json_path}")
            except Exception as vosk_save_exception:
                print(f"[VOSK] Failed to save transcript: {vosk_save_exception}")


    #endregion

    #region EVENTS
    def on_position_changed(self, position_milliseconds):
        self.playback_position_seconds = position_milliseconds / 1000.0
        self.timeline.set_position(self.playback_position_seconds)
        if self.skip_bad_mode:
            for bad_region_start, bad_region_end in self.timeline.get_bad_regions():
                if bad_region_start <= self.playback_position_seconds < bad_region_end:
                    self.skip_to_next_good()
                    break

    def on_duration_changed(self, duration_milliseconds):
        self.editor_video_duration = duration_milliseconds / 1000.0
        self.timeline.set_duration(self.editor_video_duration)
        self.words_timeline.words_duration = self.editor_video_duration
        self.timeline.update()
        self.words_timeline.update()

    #endregion

    #region AUDIO
    def transcribe_words(self, extracted_wav_path):
        vosk_model_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vosk-model-en-us-0.42-gigaspeech")
        print(f"[VOSK] Model path: {vosk_model_path}")
        if not os.path.exists(vosk_model_path):
            self.editor_status_label.setText("Vosk model not found!")
            print("[VOSK] Model not found!")
            return []
        try:
            editor_vosk_model = Model(vosk_model_path)
            print("[VOSK] Model loaded.")
        except Exception as vosk_exception:
            print(f"[VOSK] Model load failed: {vosk_exception}")
            traceback.print_exc()
            self.editor_status_label.setText(f"Vosk model load failed: {vosk_exception}")
            return []
        try:
            wav_file_handle = wave.open(extracted_wav_path, "rb")
            print(f"[VOSK] WAV file opened: nchannels={wav_file_handle.getnchannels()}, sampwidth={wav_file_handle.getsampwidth()}, framerate={wav_file_handle.getframerate()}, nframes={wav_file_handle.getnframes()}")
        except Exception as vosk_exception:
            print(f"[VOSK] WAV open failed: {vosk_exception}")
            traceback.print_exc()
            self.editor_status_label.setText(f"WAV open failed: {vosk_exception}")
            return []
        vosk_recognizer = KaldiRecognizer(editor_vosk_model, 16000)
        transcribed_words = []
        wav_chunk_size = 4000
        wav_chunk_count = 0
        try:
            while True:
                wav_data_chunk = wav_file_handle.readframes(wav_chunk_size)
                if len(wav_data_chunk) == 0:
                    break
                wav_chunk_count += 1
                if vosk_recognizer.AcceptWaveform(wav_data_chunk):
                    recognition_result = vosk_recognizer.Result()
                    print(f"[VOSK] Chunk {wav_chunk_count} result: {recognition_result}")
                    recognition_result = json.loads(recognition_result)
                    if "result" in recognition_result:
                        for vosk_word_result in recognition_result["result"]:
                            transcribed_words.append({
                                'word': vosk_word_result["word"],
                                'start': vosk_word_result["start"],
                                'end': vosk_word_result["end"],
                                'status': None
                            })
            recognition_result = vosk_recognizer.FinalResult()
            print(f"[VOSK] Final result: {recognition_result}")
            recognition_result = json.loads(recognition_result)
            if "result" in recognition_result:
                for vosk_word_result in recognition_result["result"]:
                    transcribed_words.append({
                        'word': vosk_word_result["word"],
                        'start': vosk_word_result["start"],
                        'end': vosk_word_result["end"],
                        'status': None
                    })
            wav_file_handle.close()
        except Exception as vosk_exception:
            print(f"[ERROR] Vosk recognition failed: {vosk_exception}")
            traceback.print_exc()
            self.editor_status_label.setText(f"Vosk error: {vosk_exception}")
        print(f"[VOSK] Total words: {len(transcribed_words)}")
        return transcribed_words

    def extract_audio_wav(self):
        video_file_stem = os.path.splitext(os.path.basename(self.editor_video_path))[0]
        extracted_wav_path = os.path.join(tempfile.gettempdir(), video_file_stem + "_audio.wav")
        editor_ffmpeg_command = [
            "ffmpeg", "-y", "-i", self.editor_video_path,
            "-ar", "16000", "-ac", "1", "-f", "wav", extracted_wav_path
        ]
        try:
            subprocess.run(editor_ffmpeg_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            return extracted_wav_path
        except Exception as ffmpeg_exception:
            print(f"[ERROR] ffmpeg audio extraction failed: {ffmpeg_exception}")
            return None

    #endregion

    #region TRANSCT
    def load_transcript(self):
        transcript_file_path, _ = QFileDialog.getOpenFileName(self, "Load Transcript", "", "Text Files (*.txt);;JSON Files (*.json)")
        if not transcript_file_path:
            return

        # Try to load as JSON first (for Vosk transcripts)
        if transcript_file_path.lower().endswith('.json'):
            try:
                with open(transcript_file_path, 'r', encoding='utf-8') as transcript_file_handle:
                    transcript_data = json.load(transcript_file_handle)
                # Check if this is a Vosk transcript (list of dicts with word/start/end)
                if isinstance(transcript_data, list) and all(isinstance(transcript_word_dict, dict) and 'word' in transcript_word_dict and 'start' in transcript_word_dict and 'end' in transcript_word_dict for transcript_word_dict in transcript_data):
                    self.transcript_words = transcript_data
                    self.words_timeline.set_words(self.transcript_words, self.timeline.timeline_duration)
                    self.editor_status_label.setText(f"Loaded Vosk transcript: {os.path.basename(transcript_file_path)} ({len(self.transcript_words)} words)")
                    return
                else:
                    self.editor_status_label.setText("JSON file format not recognized as Vosk transcript.")
                    return
            except Exception as transcript_load_exception:
                self.editor_status_label.setText(f"Error loading JSON transcript: {transcript_load_exception}")
                return
        # Otherwise, fallback to legacy text transcript parsing
        with open(transcript_file_path, 'r', encoding='utf-8') as transcript_file_handle:
            transcript_lines = [transcript_line.strip() for transcript_line in transcript_file_handle if transcript_line.strip()]
        # Expect alternating timestamp/text lines (YouTube format)
        transcript_entries = []
        line_index = 0
        while line_index < len(transcript_lines) - 1:
            timestamp_line = transcript_lines[line_index]
            caption_text_line = transcript_lines[line_index+1]
            # Parse timestamp
            timestamp_match = re.match(r'(\d+):(\d+)', timestamp_line)
            if timestamp_match:
                timestamp_minutes, timestamp_seconds = int(timestamp_match.group(1)), int(timestamp_match.group(2))
                line_start_time = timestamp_minutes*60 + timestamp_seconds
                text_line_words = caption_text_line.split()
                for word_index, text_word in enumerate(text_line_words):
                    word_start_time = line_start_time + word_index * 0.5  # crude estimate: 0.5s per word
                    word_end_time = word_start_time + 0.5
                    transcript_entries.append({'word': text_word, 'start': word_start_time, 'end': word_end_time, 'status': None})
            line_index += 2
        # Only keep words within video duration
        editor_video_duration_seconds = getattr(self, 'editor_video_duration', 0) or 0
        filtered_transcript_entries = [transcript_word_dict for transcript_word_dict in transcript_entries if transcript_word_dict['start'] < editor_video_duration_seconds]
        if not filtered_transcript_entries:
            self.editor_status_label.setText("No transcript words within video duration or transcript format not recognized.")
            self.transcript_words = []
            self.words_timeline.set_words([], self.timeline.timeline_duration)
            return
        self.transcript_words = filtered_transcript_entries
        self.words_timeline.set_words(self.transcript_words, self.timeline.timeline_duration)
        self.editor_status_label.setText(f"Loaded transcript: {os.path.basename(transcript_file_path)} ({len(self.transcript_words)} words in video)")

    def load_srt_transcript(self):
        srt_file_path, _ = QFileDialog.getOpenFileName(self, "Load SRT Transcript", "", "SRT Files (*.srt)")
        if not srt_file_path:
            return
        with open(srt_file_path, 'r', encoding='utf-8') as srt_file_handle:
            srt_content = srt_file_handle.read()
        # Parse SRT blocks
        srt_block_texts = re.split(r'\n\s*\n', srt_content)
        srt_blocks = []
        editor_video_duration_seconds = getattr(self, 'editor_video_duration', 0) or 0
        for srt_block_text in srt_block_texts:
            srt_block_lines = srt_block_text.strip().splitlines()
            if len(srt_block_lines) >= 3:
                timestamp_line = srt_block_lines[1]
                caption_text_line = ' '.join(srt_block_lines[2:])
                timestamp_match = re.match(r'(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})', timestamp_line)
                if timestamp_match:
                    start_hour, start_minute, start_second, start_millis, end_hour, end_minute, end_second, end_millis = map(int, timestamp_match.groups())
                    block_start_seconds = start_hour*3600 + start_minute*60 + start_second + start_millis/1000.0
                    block_end_seconds = end_hour*3600 + end_minute*60 + end_second + end_millis/1000.0
                    if block_start_seconds >= editor_video_duration_seconds:
                        continue
                    block_end_seconds = min(block_end_seconds, editor_video_duration_seconds)
                    caption_words = caption_text_line.split()
                    caption_word_count = len(caption_words)
                    if caption_word_count > 0 and block_end_seconds > block_start_seconds:
                        caption_word_duration = (block_end_seconds - block_start_seconds) / caption_word_count
                        caption_word_entries = []
                        for word_index, caption_word in enumerate(caption_words):
                            word_start_time = block_start_seconds + word_index * caption_word_duration
                            word_end_time = word_start_time + caption_word_duration
                            if word_start_time < block_end_seconds:
                                caption_word_entries.append({'word': caption_word, 'start': word_start_time, 'end': word_end_time, 'status': None})
                        if caption_word_entries:
                            srt_blocks.append({'start': block_start_seconds, 'end': block_end_seconds, 'words': caption_word_entries})
        if not srt_blocks:
            self.editor_status_label.setText("No SRT words within video duration or SRT format not recognized.")
            self.transcript_words = []
            self.words_timeline.set_words([], self.timeline.timeline_duration, srt_blocks=None)
            return
        # Flatten all words for save/load compatibility
        flattened_word_entries = [word_entry for srt_block_text in srt_blocks for word_entry in srt_block_text['words']]
        self.transcript_words = flattened_word_entries
        self.words_timeline.set_words(self.transcript_words, self.timeline.timeline_duration, srt_blocks=srt_blocks)
        self.editor_status_label.setText(f"Loaded SRT: {os.path.basename(srt_file_path)} ({len(self.transcript_words)} words in video)")

        srt_file_path, _ = QFileDialog.getOpenFileName(self, "Load Transcript", "", "Text Files (*.txt)")
        if not srt_file_path:
            return
        with open(srt_file_path, 'r', encoding='utf-8') as srt_file_handle:
            srt_block_lines = [srt_line.strip() for srt_line in srt_file_handle if srt_line.strip()]
        # Expect alternating timestamp/text lines (YouTube format)
        transcript_entries = []
        line_index = 0
        while line_index < len(srt_block_lines) - 1:
            timestamp_line = srt_block_lines[line_index]
            caption_text_line = srt_block_lines[line_index+1]
            # Parse timestamp
            timestamp_match = re.match(r'(\d+):(\d+)', timestamp_line)
            if timestamp_match:
                timestamp_minutes, timestamp_seconds = int(timestamp_match.group(1)), int(timestamp_match.group(2))
                block_start_seconds = timestamp_minutes*60 + timestamp_seconds
                caption_words = caption_text_line.split()
                for word_index, caption_word in enumerate(caption_words):
                    word_start_time = block_start_seconds + word_index * 0.5  # crude estimate: 0.5s per word
                    word_end_time = word_start_time + 0.5
                    transcript_entries.append({'word': caption_word, 'start': word_start_time, 'end': word_end_time, 'status': None})
            line_index += 2
        if not transcript_entries:
            self.editor_status_label.setText("Transcript format not recognized or empty.")
            return
        self.transcript_words = transcript_entries
        self.words_timeline.set_words(self.transcript_words, self.timeline.timeline_duration)
        self.editor_status_label.setText(f"Loaded transcript: {os.path.basename(srt_file_path)} ({len(self.transcript_words)} words)")

    #endregion

    #region FILLER
    def find_filler_words(self, extracted_wav_path):
        vosk_model_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vosk-model-en-us-0.42-gigaspeech")
        if not os.path.exists(vosk_model_path):
            self.editor_status_label.setText("Vosk model not found!")
            return []
        editor_vosk_model = Model(vosk_model_path)
        vosk_recognizer = KaldiRecognizer(editor_vosk_model, 16000)
        filler_word_set = {"uh", "um", "you know", "basically"}
        filler_regions = []
        try:
            wav_file_handle = wave.open(extracted_wav_path, "rb")
            wav_chunk_size = 4000
            while True:
                wav_data_chunk = wav_file_handle.readframes(wav_chunk_size)
                if len(wav_data_chunk) == 0:
                    break
                if vosk_recognizer.AcceptWaveform(wav_data_chunk):
                    recognition_result = json.loads(vosk_recognizer.Result())
                    if "result" in recognition_result:
                        for vosk_word_result in recognition_result["result"]:
                            lowercased_word = vosk_word_result["word"].lower()
                            if lowercased_word in filler_word_set:
                                filler_start_time = max(0, vosk_word_result["start"] - 0.25)
                                filler_end_time = vosk_word_result["end"] + 0.25
                                filler_regions.append((filler_start_time, filler_end_time))
            recognition_result = json.loads(vosk_recognizer.FinalResult())
            if "result" in recognition_result:
                for vosk_word_result in recognition_result["result"]:
                    lowercased_word = vosk_word_result["word"].lower()
                    if lowercased_word in filler_word_set:
                        filler_start_time = max(0, vosk_word_result["start"] - 0.25)
                        filler_end_time = vosk_word_result["end"] + 0.25
                        filler_regions.append((filler_start_time, filler_end_time))
            wav_file_handle.close()
        except Exception as vosk_exception:
            print(f"[ERROR] Vosk recognition failed: {vosk_exception}")
        return filler_regions

#endregion

#region MAIN
if __name__ == "__main__":
    word_rating_app = QApplication(sys.argv)
    editor_window = VideoEditorWindow()
    editor_window.show()
    word_rating_app.exec_()
#endregion
