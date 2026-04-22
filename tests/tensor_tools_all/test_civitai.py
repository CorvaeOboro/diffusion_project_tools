"""
Tests for Civitai API interaction functions in tensor_tools_all.py:
- get_model_info_by_hash
- download_image
- get_preview_image
- scan_civitai_models
"""
import os
import sys
import json
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch, mock_open
sys.modules.setdefault('tkinter', MagicMock())
sys.modules.setdefault('tkinter.filedialog', MagicMock())
sys.modules.setdefault('tkinter.ttk', MagicMock())
sys.modules.setdefault('tkinter.scrolledtext', MagicMock())

from tools.tensor_tools_all import (
    get_model_info_by_hash,
    get_preview_image,
    scan_civitai_models,
    CIVITAI_API_URL,
)


# ==================== get_model_info_by_hash ====================

class TestGetModelInfoByHash:
    @patch('tools.tensor_tools_all.requests.get')
    def test_returns_json_on_200(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"model": {"name": "TestModel"}}
        mock_get.return_value = mock_resp

        result = get_model_info_by_hash("abc123")
        assert result == {"model": {"name": "TestModel"}}
        mock_get.assert_called_once()
        assert "abc123" in mock_get.call_args[0][0]

    @patch('tools.tensor_tools_all.requests.get')
    def test_returns_none_on_404(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        result = get_model_info_by_hash("notfound")
        assert result is None

    @patch('tools.tensor_tools_all.requests.get')
    def test_returns_none_on_500(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_get.return_value = mock_resp

        result = get_model_info_by_hash("servererror")
        assert result is None

    @patch('tools.tensor_tools_all.requests.get')
    def test_returns_none_on_request_exception(self, mock_get):
        import requests
        mock_get.side_effect = requests.RequestException("network error")
        result = get_model_info_by_hash("abc")
        assert result is None

    @patch('tools.tensor_tools_all.requests.get')
    def test_uses_correct_api_url(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {}
        mock_get.return_value = mock_resp

        get_model_info_by_hash("test_hash_value")
        called_url = mock_get.call_args[0][0]
        assert called_url == CIVITAI_API_URL + "test_hash_value"

    @patch('tools.tensor_tools_all.requests.get')
    def test_sends_user_agent_header(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {}
        mock_get.return_value = mock_resp

        get_model_info_by_hash("hash123")
        _, kwargs = mock_get.call_args
        assert 'headers' in kwargs
        assert 'User-Agent' in kwargs['headers']

    @patch('tools.tensor_tools_all.requests.get')
    def test_passes_timeout(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {}
        mock_get.return_value = mock_resp

        get_model_info_by_hash("hash_timeout")
        _, kwargs = mock_get.call_args
        assert 'timeout' in kwargs
        assert kwargs['timeout'] == 30


# ==================== get_preview_image ====================

class TestGetPreviewImage:
    @patch('tools.tensor_tools_all.download_image')
    def test_downloads_first_non_nsfw_image(self, mock_dl):
        mock_dl.return_value = "/fake/path.png"
        model_info = {
            "images": [
                {"url": "https://example.com/img1.png", "nsfw": False, "width": 512}
            ]
        }
        get_preview_image("/fake/model", model_info)
        mock_dl.assert_called_once()

    @patch('tools.tensor_tools_all.download_image')
    def test_skips_nsfw_when_flag_set(self, mock_dl):
        model_info = {
            "images": [
                {"url": "https://example.com/nsfw.png", "nsfw": True, "width": 512},
                {"url": "https://example.com/safe.png", "nsfw": False, "width": 512}
            ]
        }
        mock_dl.return_value = "/fake/safe.png"
        get_preview_image("/fake/model", model_info, skip_nsfw_preview=True)
        # Should have called download with the safe image URL
        call_url = mock_dl.call_args[0][0]
        assert "safe.png" in call_url

    @patch('tools.tensor_tools_all.download_image')
    def test_no_images_key(self, mock_dl):
        model_info = {"model": {"name": "test"}}
        get_preview_image("/fake/model", model_info)
        mock_dl.assert_not_called()

    @patch('tools.tensor_tools_all.download_image')
    def test_empty_images_list(self, mock_dl):
        model_info = {"images": []}
        get_preview_image("/fake/model", model_info)
        mock_dl.assert_not_called()

    @patch('tools.tensor_tools_all.download_image')
    def test_stops_after_first_successful_download(self, mock_dl):
        mock_dl.return_value = "/fake/path.png"
        model_info = {
            "images": [
                {"url": "https://example.com/img1.png", "nsfw": False},
                {"url": "https://example.com/img2.png", "nsfw": False},
            ]
        }
        get_preview_image("/fake/model", model_info)
        assert mock_dl.call_count == 1

    @patch('tools.tensor_tools_all.download_image')
    def test_tries_next_on_failure(self, mock_dl):
        mock_dl.side_effect = [None, "/fake/img2.png"]
        model_info = {
            "images": [
                {"url": "https://example.com/img1.png", "nsfw": False},
                {"url": "https://example.com/img2.png", "nsfw": False},
            ]
        }
        get_preview_image("/fake/model", model_info)
        assert mock_dl.call_count == 2


# ==================== scan_civitai_models ====================

class TestScanCivitaiModels:
    def test_returns_zero_on_empty_dir(self, tmp_path):
        with patch('tools.tensor_tools_all.time.sleep'):
            result = scan_civitai_models(str(tmp_path))
        assert result == 0

    def test_skips_vae_files(self, tmp_path):
        vae_file = tmp_path / "model.vae.safetensors"
        vae_file.write_bytes(b"vae content")
        with patch('tools.tensor_tools_all.time.sleep'):
            result = scan_civitai_models(str(tmp_path))
        assert result == 0

    @patch('tools.tensor_tools_all.get_preview_image')
    @patch('tools.tensor_tools_all.get_model_info_by_hash')
    @patch('tools.tensor_tools_all.compute_sha256_civitai')
    @patch('tools.tensor_tools_all.time.sleep')
    def test_processes_model_without_info(self, mock_sleep, mock_hash, mock_api, mock_preview, tmp_path):
        model_file = tmp_path / "test.safetensors"
        model_file.write_bytes(b"model content")
        mock_hash.return_value = "fakehash123"
        mock_api.return_value = {
            "model": {"name": "Test", "type": "LORA"},
            "images": [{"url": "https://example.com/img.png", "nsfw": False}]
        }
        result = scan_civitai_models(str(tmp_path))
        mock_hash.assert_called_once()
        mock_api.assert_called_once_with("fakehash123")
        # Info file should be created
        info_file = tmp_path / "test.civitai.info"
        assert info_file.exists()

    @patch('tools.tensor_tools_all.get_preview_image')
    @patch('tools.tensor_tools_all.time.sleep')
    def test_uses_existing_info_file(self, mock_sleep, mock_preview, tmp_path):
        model_file = tmp_path / "cached.safetensors"
        model_file.write_bytes(b"model")
        info = {"model": {"name": "Cached"}, "images": []}
        info_file = tmp_path / "cached.civitai.info"
        with open(str(info_file), 'w', encoding='utf-8') as f:
            json.dump(info, f)
        # Should not call compute_sha256 since info already exists
        with patch('tools.tensor_tools_all.compute_sha256_civitai') as mock_hash:
            scan_civitai_models(str(tmp_path))
            mock_hash.assert_not_called()

    def test_progress_callback(self, tmp_path):
        model_file = tmp_path / "prog.safetensors"
        model_file.write_bytes(b"x")
        cb = MagicMock()
        with patch('tools.tensor_tools_all.compute_sha256_civitai', return_value="hash"):
            with patch('tools.tensor_tools_all.get_model_info_by_hash', return_value=None):
                with patch('tools.tensor_tools_all.time.sleep'):
                    scan_civitai_models(str(tmp_path), progress_cb=cb)
        assert cb.call_count > 0
