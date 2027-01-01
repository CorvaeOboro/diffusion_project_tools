"""
Shared pytest fixtures for tensor_namefix tests.
"""
import os
import sys
import pytest

# Add the tool directory to sys.path so direct imports work
TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)


@pytest.fixture
def tmp_dir(tmp_path):
    """Provides a clean temporary directory that is auto-cleaned by pytest."""
    return tmp_path


@pytest.fixture
def sample_safetensors_file(tmp_path):
    """Creates a small fake .safetensors file and returns its path."""
    path = tmp_path / "V1.safetensors"
    path.write_bytes(b"fake safetensors content for testing" * 100)
    return str(path)


@pytest.fixture
def sample_model_info():
    """Returns a sample Civitai model-version info dict."""
    return {
        "id": 123456,
        "modelId": 7890,
        "name": "v2.0",
        "baseModel": "SDXL 1.0",
        "model": {"name": "Test Model Name", "type": "LORA", "nsfw": False, "poi": False},
        "files": [
            {"name": "Test_Model_v2.safetensors",
             "hashes": {"SHA256": "abc123def456", "CRC32": "00ff00ff"}}
        ],
        "images": [{"url": "https://example.com/preview.png", "nsfw": False, "width": 512}]
    }


@pytest.fixture
def staged_project(tmp_path):
    """Creates a small fake project tree with badly named safetensors and sidecars."""
    content = b"fake safetensors content " * 200

    bad_dir = tmp_path / "project_a" / "loras"
    bad_dir.mkdir(parents=True)
    bad_file = bad_dir / "V1.safetensors"
    bad_file.write_bytes(content)
    (bad_dir / "V1.civitai.info").write_text("{}", encoding="utf-8")
    (bad_dir / "V1.preview.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)

    ok_dir = tmp_path / "project_b"
    ok_dir.mkdir(parents=True)
    (ok_dir / "MyCoolLora_v2.safetensors").write_bytes(content)
    (ok_dir / "V1_23092359688433834.safetensors").write_bytes(content)

    return str(tmp_path)
