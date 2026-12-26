import base64
import io
import struct
import wave
from PIL import Image


def make_png_bytes(
    width: int = 24, height: int = 24, rgb: tuple[int, int, int] = (245, 240, 230)
) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), rgb)
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_jpeg_bytes(
    width: int = 24, height: int = 24, rgb: tuple[int, int, int] = (245, 240, 230)
) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), rgb)
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def make_webp_bytes(
    width: int = 24, height: int = 24, rgb: tuple[int, int, int] = (245, 240, 230)
) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), rgb)
    img.save(buf, format="WEBP", lossless=True)
    return buf.getvalue()


def make_wav_b64(
    rate: int = 22050,
    channels: int = 1,
    width: int = 2,
    frames: int = 60,
    tone_val: int = 512,
) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        if width == 2:
            sample = struct.pack("<h", tone_val)
        elif width == 1:
            sample = bytes([140])
        else:
            sample = struct.pack("<i", tone_val << 16)
        w.writeframes(sample * (frames * channels))
    return base64.b64encode(buf.getvalue()).decode()


VALID_PNG = make_png_bytes()
VALID_JPEG = make_jpeg_bytes()
VALID_WEBP = make_webp_bytes()
