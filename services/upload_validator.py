import io
import struct
import zlib

try:
    from PIL import Image as _PILImage
except ImportError:  # pragma: no cover
    _PILImage = None

MAX_UPLOAD_BYTES = 5_000_000
MIN_IMAGE_DIM = 1
MAX_IMAGE_DIM = 8192
MAX_IMAGE_PIXELS = 25_000_000
_MAX_DECOMPRESSED_PNG_BYTES = MAX_IMAGE_PIXELS * 4 + 65536


class UploadValidationError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _check_dimensions(width: int, height: int) -> None:
    if width < MIN_IMAGE_DIM or height < MIN_IMAGE_DIM:
        raise UploadValidationError("Image dimensions are invalid.")
    if width > MAX_IMAGE_DIM or height > MAX_IMAGE_DIM:
        raise UploadValidationError(
            f"Image dimensions ({width}x{height}) exceed the {MAX_IMAGE_DIM}px limit."
        )
    if width * height > MAX_IMAGE_PIXELS:
        raise UploadValidationError("Image pixel count exceeds the 25 MP safety limit.")


def _validate_png(data: bytes) -> tuple[int, int]:
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise UploadValidationError("Malformed PNG file.")
    pos = 8
    width = height = None
    saw_idat = False
    saw_iend = False
    decomp = zlib.decompressobj()
    decompressed_total = 0

    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        if pos + length + 4 > len(data):
            raise UploadValidationError("Truncated PNG chunk.")
        chunk_data = data[pos : pos + length]
        expected_crc = struct.unpack(">I", data[pos + length : pos + length + 4])[0]
        actual_crc = zlib.crc32(ctype + chunk_data) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise UploadValidationError("Corrupted PNG chunk checksum.")
        pos += length + 4

        if ctype == b"IHDR":
            if width is not None or length != 13:
                raise UploadValidationError("Invalid PNG header.")
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                ">IIBBBBB", chunk_data
            )
            if bit_depth not in (1, 2, 4, 8, 16) or color_type not in (0, 2, 3, 4, 6) or comp != 0:
                raise UploadValidationError("Unsupported PNG encoding.")
            _check_dimensions(width, height)
        elif ctype == b"IDAT":
            if width is None:
                raise UploadValidationError("PNG data appeared before header.")
            saw_idat = True
            try:
                out = decomp.decompress(
                    chunk_data, max(1, _MAX_DECOMPRESSED_PNG_BYTES - decompressed_total)
                )
            except zlib.error as exc:
                raise UploadValidationError("Corrupted PNG image data.") from exc
            decompressed_total += len(out)
            if decomp.unconsumed_tail or decompressed_total > _MAX_DECOMPRESSED_PNG_BYTES:
                raise UploadValidationError("PNG decompressed pixel stream exceeds safety limit.")
        elif ctype == b"IEND":
            saw_iend = True
            break

    if width is None or not saw_idat or not saw_iend:
        raise UploadValidationError("Incomplete PNG image.")
    try:
        tail = decomp.flush()
        decompressed_total += len(tail)
    except zlib.error as exc:
        raise UploadValidationError("Corrupted PNG compressed stream.") from exc
    if decompressed_total == 0:
        raise UploadValidationError("Empty PNG pixel stream.")
    return width, height


def _validate_jpeg(data: bytes) -> tuple[int, int]:
    if len(data) < 20 or data[:3] != b"\xff\xd8\xff":
        raise UploadValidationError("Malformed JPEG file.")
    pos = 2
    n = len(data)
    width = height = None
    saw_sos = False

    sof_markers = {
        0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
        0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
    }
    standalone = {0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0x01}

    while pos < n:
        if data[pos] != 0xFF:
            raise UploadValidationError("Malformed JPEG marker structure.")
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = data[pos]
        pos += 1
        if marker == 0xD9:  # EOI
            break
        if marker in standalone:
            continue
        if pos + 2 > n:
            raise UploadValidationError("Truncated JPEG segment length.")
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            raise UploadValidationError("Truncated JPEG segment.")
        seg = data[pos + 2 : pos + seg_len]
        if marker in sof_markers:
            if len(seg) < 6:
                raise UploadValidationError("Invalid JPEG frame header.")
            _, height, width, comps = struct.unpack(">BHHB", seg[:6])
            if comps not in (1, 3, 4):
                raise UploadValidationError("Unsupported JPEG color components.")
            _check_dimensions(width, height)
        elif marker == 0xDA:  # SOS
            saw_sos = True
            scan_start = pos + seg_len
            eoi_pos = data.rfind(b"\xff\xd9", scan_start)
            if eoi_pos == -1 or eoi_pos == scan_start:
                raise UploadValidationError("Truncated JPEG scan data.")
            break
        pos += seg_len

    if width is None or height is None or not saw_sos:
        raise UploadValidationError("Incomplete or corrupt JPEG image.")
    return width, height


def _validate_webp(data: bytes) -> tuple[int, int]:
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise UploadValidationError("Malformed WebP file.")
    riff_size = struct.unpack("<I", data[4:8])[0]
    if riff_size + 8 > len(data):
        raise UploadValidationError("Truncated WebP container.")
    chunk_tag = data[12:16]
    chunk_len = struct.unpack("<I", data[16:20])[0]
    if 20 + chunk_len > len(data):
        raise UploadValidationError("Truncated WebP frame.")
    payload = data[20 : 20 + chunk_len]

    if chunk_tag == b"VP8X" and len(payload) >= 10:
        width = 1 + int.from_bytes(payload[4:7], "little")
        height = 1 + int.from_bytes(payload[7:10], "little")
    elif chunk_tag == b"VP8 " and len(payload) >= 10:
        if payload[3:6] != b"\x9d\x01\x2a":
            raise UploadValidationError("Invalid VP8 WebP signature.")
        width = struct.unpack("<H", payload[6:8])[0] & 0x3FFF
        height = struct.unpack("<H", payload[8:10])[0] & 0x3FFF
    elif chunk_tag == b"VP8L" and len(payload) >= 5:
        if payload[0] != 0x2F:
            raise UploadValidationError("Invalid VP8L WebP signature.")
        bits = struct.unpack("<I", payload[1:5])[0]
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
    else:
        raise UploadValidationError("Unsupported WebP chunk layout.")

    _check_dimensions(width, height)
    return width, height


def validate_upload_bytes(data: bytes) -> dict:
    if not data:
        raise UploadValidationError("Uploaded image is empty.", status_code=400)
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadValidationError("Image is too large.", status_code=413)

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        width, height = _validate_png(data)
        mime, safe_name = "image/png", "bill.png"
    elif data.startswith(b"\xff\xd8\xff"):
        width, height = _validate_jpeg(data)
        mime, safe_name = "image/jpeg", "bill.jpg"
    elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        width, height = _validate_webp(data)
        mime, safe_name = "image/webp", "bill.webp"
    else:
        raise UploadValidationError(
            "Unsupported or malformed image. Upload a clear JPEG, PNG, or WebP photo.",
            status_code=400,
        )

    if _PILImage is not None:
        old_max = _PILImage.MAX_IMAGE_PIXELS
        _PILImage.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
        try:
            with _PILImage.open(io.BytesIO(data)) as img:
                img.load()
                width, height = img.size
                _check_dimensions(width, height)
        except UploadValidationError:
            raise
        except Exception as exc:
            raise UploadValidationError("Malformed or unreadable image data.", status_code=400) from exc
        finally:
            _PILImage.MAX_IMAGE_PIXELS = old_max

    return {
        "safe_filename": safe_name,
        "mime_type": mime,
        "width": width,
        "height": height,
        "size_bytes": len(data),
    }
