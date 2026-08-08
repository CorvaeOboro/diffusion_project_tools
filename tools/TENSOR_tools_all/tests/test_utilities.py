"""
Tests for utility classes and helper functions in tensor_tools_all.py:
- FileStats dataclass
- TextRedirector
- OutputMultiplexer
- get_extension_from_url
- get_extension_from_content_type
- get_full_size_image_url
- is_valid_image_header
"""
import os
import sys
import io
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch

# Mock tkinter so tests run in headless environments
sys.modules.setdefault('tkinter', MagicMock())
sys.modules.setdefault('tkinter.filedialog', MagicMock())
sys.modules.setdefault('tkinter.ttk', MagicMock())
sys.modules.setdefault('tkinter.scrolledtext', MagicMock())

from tools.tensor_tools_all import (
    FileStats,
    TextRedirector,
    OutputMultiplexer,
    get_extension_from_url,
    get_extension_from_content_type,
    get_full_size_image_url,
    is_valid_image_header,
)


# ==================== FileStats ====================

class TestFileStats:
    def test_default_values(self):
        stats = FileStats()
        assert stats.total_files == 0
        assert stats.unique_sizes == 0
        assert stats.potential_duplicates == 0
        assert stats.bytes_saved == 0
        assert stats.files_deleted == 0

    def test_custom_values(self):
        stats = FileStats(total_files=10, unique_sizes=5, potential_duplicates=3,
                          bytes_saved=1024, files_deleted=2)
        assert stats.total_files == 10
        assert stats.unique_sizes == 5
        assert stats.potential_duplicates == 3
        assert stats.bytes_saved == 1024
        assert stats.files_deleted == 2

    def test_mutable_fields(self):
        stats = FileStats()
        stats.total_files = 42
        stats.bytes_saved = 999
        assert stats.total_files == 42
        assert stats.bytes_saved == 999


# ==================== get_extension_from_url ====================

class TestGetExtensionFromUrl:
    def test_simple_png_url(self):
        assert get_extension_from_url("https://example.com/image.png") == ".png"

    def test_url_with_query_params(self):
        assert get_extension_from_url("https://example.com/image.jpg?width=512&quality=90") == ".jpg"

    def test_webp_url(self):
        assert get_extension_from_url("https://cdn.example.com/path/to/file.webp") == ".webp"

    def test_mp4_url(self):
        assert get_extension_from_url("https://cdn.example.com/video.mp4") == ".mp4"

    def test_no_extension_returns_none(self):
        result = get_extension_from_url("https://example.com/path/no-extension")
        assert result is None or result == ""

    def test_url_with_width_path(self):
        assert get_extension_from_url("https://cdn.com/width=200/image.png") == ".png"


# ==================== get_extension_from_content_type ====================

class TestGetExtensionFromContentType:
    def test_jpeg(self):
        assert get_extension_from_content_type("image/jpeg") == ".jpg"

    def test_png(self):
        assert get_extension_from_content_type("image/png") == ".png"

    def test_gif(self):
        assert get_extension_from_content_type("image/gif") == ".gif"

    def test_webp(self):
        assert get_extension_from_content_type("image/webp") == ".webp"

    def test_mp4(self):
        assert get_extension_from_content_type("video/mp4") == ".mp4"

    def test_webm(self):
        assert get_extension_from_content_type("video/webm") == ".webm"

    def test_with_charset_suffix(self):
        assert get_extension_from_content_type("image/png; charset=utf-8") == ".png"

    def test_unknown_type(self):
        assert get_extension_from_content_type("application/octet-stream") is None

    def test_case_insensitive(self):
        assert get_extension_from_content_type("IMAGE/JPEG") == ".jpg"


# ==================== get_full_size_image_url ====================

class TestGetFullSizeImageUrl:
    def test_replaces_width_param(self):
        url = "https://cdn.example.com/width=200/image.png"
        result = get_full_size_image_url(url, 1024)
        assert "/width=1024/" in result

    def test_preserves_rest_of_url(self):
        url = "https://cdn.example.com/width=200/image.png"
        result = get_full_size_image_url(url, 512)
        assert result.startswith("https://cdn.example.com/")
        assert result.endswith("/image.png")

    def test_no_width_param_unchanged(self):
        url = "https://cdn.example.com/image.png"
        result = get_full_size_image_url(url, 512)
        assert result == url


# ==================== is_valid_image_header ====================

class TestIsValidImageHeader:
    def test_detects_png(self, sample_image_files):
        assert is_valid_image_header(sample_image_files['png']) == '.png'

    def test_detects_jpg(self, sample_image_files):
        assert is_valid_image_header(sample_image_files['jpg']) == '.jpg'

    def test_detects_gif(self, sample_image_files):
        assert is_valid_image_header(sample_image_files['gif']) == '.gif'

    def test_unknown_header_returns_none(self, sample_image_files):
        assert is_valid_image_header(sample_image_files['unknown']) is None

    def test_nonexistent_file_returns_none(self, tmp_path):
        assert is_valid_image_header(str(tmp_path / "nonexistent.bin")) is None


# ==================== TextRedirector ====================

class TestTextRedirector:
    def test_write_inserts_and_scrolls(self):
        mock_widget = MagicMock()
        redirector = TextRedirector(mock_widget)
        redirector.write("hello")
        mock_widget.configure.assert_called()
        mock_widget.insert.assert_called_once()
        mock_widget.see.assert_called_once()

    def test_flush_does_not_raise(self):
        mock_widget = MagicMock()
        redirector = TextRedirector(mock_widget)
        redirector.flush()  # should be a no-op


# ==================== OutputMultiplexer ====================

class TestOutputMultiplexer:
    def test_writes_to_all_streams(self):
        stream1 = io.StringIO()
        stream2 = io.StringIO()
        mux = OutputMultiplexer(stream1, stream2)
        mux.write("test message")
        assert stream1.getvalue() == "test message"
        assert stream2.getvalue() == "test message"

    def test_flush_calls_all_streams(self):
        s1 = MagicMock()
        s2 = MagicMock()
        mux = OutputMultiplexer(s1, s2)
        mux.flush()
        s1.flush.assert_called_once()
        s2.flush.assert_called_once()

    def test_raises_on_no_streams(self):
        with pytest.raises(ValueError, match="At least one"):
            OutputMultiplexer()

    def test_raises_on_stream_without_write(self):
        class NoWrite:
            def flush(self): pass
        with pytest.raises(TypeError, match="write"):
            OutputMultiplexer(NoWrite())

    def test_raises_on_stream_without_flush(self):
        class NoFlush:
            def write(self, t): pass
        with pytest.raises(TypeError, match="flush"):
            OutputMultiplexer(NoFlush())

    def test_continues_on_partial_failure(self):
        good_stream = io.StringIO()
        bad_stream = MagicMock()
        bad_stream.write.side_effect = RuntimeError("broken")
        bad_stream.flush = MagicMock()
        mux = OutputMultiplexer(bad_stream, good_stream)
        mux.write("hello")
        assert good_stream.getvalue() == "hello"

    def test_converts_non_string_to_str(self):
        stream = io.StringIO()
        mux = OutputMultiplexer(stream)
        mux.write(42)
        assert stream.getvalue() == "42"


# ==================== module metadata ====================

class TestModuleMetadata:
    def test_docstring_has_version(self):
        import tools.tensor_tools_all as tt
        assert "VERSION::" in tt.__doc__

    def test_docstring_has_status(self):
        import tools.tensor_tools_all as tt
        assert "STATUS::" in tt.__doc__

    def test_has_main_guard(self):
        """Module should not launch GUI on import (verified by reaching this point)."""
        import tools.tensor_tools_all as tt
        assert hasattr(tt, 'TensorToolsUI')


# ==================== get_file_priority ====================

class TestGetFilePriority:
    def test_returns_tuple_of_correct_types(self, tmp_path):
        from tools.tensor_tools_all import get_file_priority
        f = tmp_path / "test.safetensors"
        f.write_bytes(b"data")
        result = get_file_priority(str(f))
        assert isinstance(result, tuple)
        assert len(result) == 3
        assert isinstance(result[0], float)
        assert isinstance(result[1], bool)
        assert isinstance(result[2], int)

    def test_suffix_file_has_true_flag(self, tmp_path):
        from tools.tensor_tools_all import get_file_priority
        f = tmp_path / "model(1).safetensors"
        f.write_bytes(b"data")
        result = get_file_priority(str(f))
        assert result[1] is True

    def test_normal_file_has_false_flag(self, tmp_path):
        from tools.tensor_tools_all import get_file_priority
        f = tmp_path / "model.safetensors"
        f.write_bytes(b"data")
        result = get_file_priority(str(f))
        assert result[1] is False

    def test_fallback_returns_int_not_float(self):
        from tools.tensor_tools_all import get_file_priority
        result = get_file_priority("/nonexistent/path/file.safetensors")
        assert isinstance(result[2], int)
