"""
Probe: can Pillow 10.2 write a nested EXIF IFD UserComment into a jpeg,
and read it back the same way the tools do?

Findings needed for the synthetic civitai fixture builder:
1. whether Image.Exif supports writing the 0x9286 UserComment inside the
   0x8769 EXIF IFD (civitai jpgs store generation metadata there)
2. whether the bytes survive a save/reload round-trip

Output: prints the round-trip result. Probe artifact jpeg goes alongside.
"""
import os

from PIL import Image

RESEARCH_DIR = os.path.dirname(os.path.abspath(__file__))
PROBE_JPG_PATH = os.path.join(RESEARCH_DIR, "01_probe_exif_output.jpg")

EXIF_IFD_POINTER_TAG = 0x8769
EXIF_USERCOMMENT_TAG = 0x9286

probe_comment_text = "probe comment text"
probe_usercomment_bytes = b"UNICODE\x00" + probe_comment_text.encode("utf-16-be")

probe_image = Image.new("RGB", (16, 16), (30, 60, 90))
probe_exif = Image.Exif()

# attempt 1: assign the ifd dict to the pointer tag
try:
    probe_exif[EXIF_IFD_POINTER_TAG] = {EXIF_USERCOMMENT_TAG: probe_usercomment_bytes}
    print("attempt 1: assigning dict to 0x8769 accepted")
except Exception as assign_error:
    print(f"attempt 1: assigning dict to 0x8769 failed: {assign_error}")

probe_image.save(PROBE_JPG_PATH, "JPEG", exif=probe_exif, quality=95)

reloaded_image = Image.open(PROBE_JPG_PATH)
try:
    reloaded_ifd = reloaded_image.getexif().get_ifd(EXIF_IFD_POINTER_TAG)
    reloaded_comment = reloaded_ifd.get(EXIF_USERCOMMENT_TAG)
    print(f"reload: ifd keys = {sorted(reloaded_ifd.keys())}")
    print(f"reload: usercomment = {reloaded_comment!r}")
    if reloaded_comment:
        body = bytes(reloaded_comment)
        print(f"reload: decoded = {body[8:].decode('utf-16-be', errors='replace')!r}")
except Exception as reload_error:
    print(f"reload failed: {reload_error}")

print(f"probe artifact: {PROBE_JPG_PATH}")
