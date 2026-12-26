import base64
import io
import struct
import wave
import zlib

try:
    from PIL import Image as _PILImage
except ImportError:  # pragma: no cover
    _PILImage = None


def make_png_bytes(width: int = 24, height: int = 24, rgb: tuple[int, int, int] = (245, 240, 230)) -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I4s", len(payload), tag) + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(rgb) * width
    raw_scanlines = row * height
    idat = zlib.compress(raw_scanlines)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_jpeg_bytes(width: int = 24, height: int = 24) -> bytes:
    if _PILImage is not None:
        buf = io.BytesIO()
        img = _PILImage.new("RGB", (width, height), (245, 240, 230))
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    # Minimal baseline 1x1 JPEG fallback if Pillow is absent
    return bytes.fromhex(
        "ffd8ffe000104a46494600010101004800480000ffdb004300030202030202030303030403030405"
        "0805050404050a070706080c0a0c0c0b0a0b0b0d0e12100d0e110e0b0b1016101113141515150c0f"
        "171816141812141514ffc0000b080001000101011100ffc400140001000000000000000000000000"
        "00000009ffc40014100100000000000000000000000000000000ffda0008010100003f00d2cf20ffd9"
    )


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
