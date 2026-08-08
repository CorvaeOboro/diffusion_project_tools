"""
Shared pytest fixtures for tensor_tools_all tests.
"""
import os
import sys
import json
import pytest
import hashlib

# Ensure the project root is on sys.path so `from tools.X import Y` works
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


@pytest.fixture
def tmp_dir(tmp_path):
    """Provides a clean temporary directory that is auto-cleaned by pytest."""
    return tmp_path


@pytest.fixture
def sample_safetensors_file(tmp_path):
    """Creates a small fake .safetensors file and returns its path."""
    path = tmp_path / "test_model.safetensors"
    path.write_bytes(b"fake safetensors content for testing" * 100)
    return str(path)


@pytest.fixture
def sample_civitai_info(tmp_path):
    """Creates a sample .civitai.info JSON file and returns (info_path, info_dict)."""
    info = {
        "model": {"name": "TestModel", "type": "LORA", "nsfw": False, "poi": False},
        "baseModel": "SDXL",
        "images": [
            {"url": "https://example.com/preview.png", "nsfw": False, "width": 512}
        ]
    }
    info_path = tmp_path / "test_model.civitai.info"
    with open(str(info_path), 'w', encoding='utf-8') as f:
        json.dump(info, f, indent=4)
    return str(info_path), info


@pytest.fixture
def duplicate_files(tmp_path):
    """Creates two identical files and one different file, returns list of paths."""
    content_a = b"identical content block " * 50
    content_b = b"different content block " * 50

    file1 = tmp_path / "file_a.safetensors"
    file1.write_bytes(content_a)

    file2 = tmp_path / "file_a(1).safetensors"
    file2.write_bytes(content_a)

    file3 = tmp_path / "file_b.safetensors"
    file3.write_bytes(content_b)

    return [str(file1), str(file2), str(file3)]


@pytest.fixture
def hash_storage_file(tmp_path):
    """Creates a sample 00_hashes.json file and returns (folder_path, hash_data)."""
    hash_data = {
        "existing_file.safetensors": {
            "hash": "abc123def456",
            "size": 1024,
            "modified": 1234567890.0
        }
    }
    hash_file = tmp_path / "00_hashes.json"
    with open(str(hash_file), 'w', encoding='utf-8') as f:
        json.dump(hash_data, f)
    return str(tmp_path), hash_data


@pytest.fixture
def sample_image_files(tmp_path):
    """Creates sample files with known image headers for header detection tests."""
    # PNG file
    png_path = tmp_path / "test.png"
    png_path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 100)

    # JPEG file
    jpg_path = tmp_path / "test.jpg"
    jpg_path.write_bytes(b'\xFF\xD8\xFF' + b'\x00' * 100)

    # GIF file
    gif_path = tmp_path / "test.gif"
    gif_path.write_bytes(b'GIF89a' + b'\x00' * 100)

    # Unknown file
    unknown_path = tmp_path / "test.bin"
    unknown_path.write_bytes(b'\x01\x02\x03\x04' + b'\x00' * 100)

    return {
        'png': str(png_path),
        'jpg': str(jpg_path),
        'gif': str(gif_path),
        'unknown': str(unknown_path),
    }
