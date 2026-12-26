import io
import warnings
from PIL import Image, UnidentifiedImageError

MAX_UPLOAD_BYTES = 5_000_000
MIN_IMAGE_DIM = 1
MAX_IMAGE_DIM = 8192
MAX_IMAGE_PIXELS = 25_000_000

_FORMAT_MAP: dict[str, tuple[str, str]] = {
    "JPEG": ("image/jpeg", "bill.jpg"),
    "PNG": ("image/png", "bill.png"),
    "WEBP": ("image/webp", "bill.webp"),
}


class UploadValidationError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _detect_signature_format(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def _check_dimensions(width: int, height: int) -> None:
    if width < MIN_IMAGE_DIM or height < MIN_IMAGE_DIM:
        raise UploadValidationError("Image dimensions are invalid.")
    if width > MAX_IMAGE_DIM or height > MAX_IMAGE_DIM:
        raise UploadValidationError(
            f"Image dimensions ({width}x{height}) exceed the {MAX_IMAGE_DIM}px limit."
        )
    if width * height > MAX_IMAGE_PIXELS:
        raise UploadValidationError("Image pixel count exceeds the 25 MP safety limit.")


def validate_upload_bytes(data: bytes) -> dict:
    if not data:
        raise UploadValidationError("Uploaded image is empty.", status_code=400)
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadValidationError("Image is too large.", status_code=413)

    sig_format = _detect_signature_format(data)
    if sig_format is None:
        raise UploadValidationError(
            "Unsupported or malformed image. Upload a clear JPEG, PNG, or WebP photo.",
            status_code=400,
        )

    old_max = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            # Pass 1: header & structural verification
            with Image.open(io.BytesIO(data)) as img:
                detected_fmt = (img.format or "").upper()
                if detected_fmt != sig_format or detected_fmt not in _FORMAT_MAP:
                    raise UploadValidationError(
                        "Image content does not match a supported JPEG, PNG, or WebP format.",
                        status_code=400,
                    )
                _check_dimensions(*img.size)
                img.verify()

            # Pass 2: re-open after verify() and force full pixel decoding via load()
            with Image.open(io.BytesIO(data)) as decoded:
                decoded.load()
                width, height = decoded.size
                _check_dimensions(width, height)
    except UploadValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise UploadValidationError(
            "Image pixel count exceeds the 25 MP safety limit.", status_code=400
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError) as exc:
        raise UploadValidationError(
            "Malformed or unreadable image data. Try taking a fresh photo.",
            status_code=400,
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = old_max

    mime, safe_name = _FORMAT_MAP[sig_format]
    return {
        "safe_filename": safe_name,
        "mime_type": mime,
        "width": width,
        "height": height,
        "size_bytes": len(data),
    }
