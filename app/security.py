"""Security utilities: sanitization, EXIF-stripping image pipeline, and rate limiting."""

from __future__ import annotations

import base64
import hashlib
import io
import re
import threading
import time
from collections import defaultdict, deque
from typing import Tuple

from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import Config

ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}
_PROMPT_TAG_RE = re.compile(r"</?untrusted_user_data[^>]*>", re.IGNORECASE)


class ImageValidationError(ValueError):
    """Raised when an uploaded image fails security or size validation."""


def wrap_untrusted_for_prompt(label: str, text: str) -> str:
    """Safely isolate untrusted user text inside delimited XML tags for AI prompts."""
    safe_text = _PROMPT_TAG_RE.sub("", str(text or "")).strip()
    return f'<untrusted_user_data field="{label}">\n{safe_text}\n</untrusted_user_data>'


def process_uploaded_image(raw_bytes: bytes) -> Tuple[bytes, str, str, int, int]:
    """Validate, strip EXIF metadata, resize, and compress an uploaded image.

    Returns:
        (clean_bytes, mime_type, sha256_hex, width, height)
    """
    if not raw_bytes:
        raise ImageValidationError("Uploaded image file is empty.")
    if len(raw_bytes) > Config.MAX_IMAGE_BYTES:
        raise ImageValidationError("Image exceeds the 5 MB upload size limit.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as verify_img:
            img_format = (verify_img.format or "").upper()
            verify_img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError("Invalid or corrupted image file. Allowed: JPEG, PNG, WebP.") from exc

    if img_format not in ALLOWED_IMAGE_FORMATS:
        raise ImageValidationError(f"Unsupported image format '{img_format}'. Allowed: JPEG, PNG, WebP.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as src_img:
            # Apply orientation before stripping EXIF so rotated phone photos stay upright
            oriented = ImageOps.exif_transpose(src_img)
            # Strip metadata by copying pixel data into a fresh image
            mode = "RGB" if oriented.mode not in ("RGB", "RGBA") else oriented.mode
            if mode == "RGBA":
                # Flatten alpha onto warm cream background for uniform JPEG/WebP compression
                bg = Image.new("RGB", oriented.size, (244, 240, 232))
                bg.paste(oriented, mask=oriented.split()[3])
                clean_img = bg
            else:
                clean_img = oriented.convert("RGB")

            max_dim = Config.MAX_IMAGE_DIMENSION
            clean_img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            # Encode as WebP (or fallback JPEG) and step down quality if needed for Firestore bounds
            quality = 82
            output_bytes = b""
            mime_type = "image/webp"
            while quality >= 40:
                buf = io.BytesIO()
                clean_img.save(buf, format="WEBP", quality=quality, method=4)
                candidate = buf.getvalue()
                if len(base64.b64encode(candidate)) <= Config.FIRESTORE_IMAGE_MAX_B64_BYTES:
                    output_bytes = candidate
                    break
                quality -= 12

            if not output_bytes:
                # Resize further as last resort
                clean_img.thumbnail((640, 640), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                clean_img.save(buf, format="JPEG", quality=70, optimize=True)
                output_bytes = buf.getvalue()
                mime_type = "image/jpeg"

            width, height = clean_img.size
            sha256_hex = hashlib.sha256(output_bytes).hexdigest()
            return output_bytes, mime_type, sha256_hex, width, height
    except ImageValidationError:
        raise
    except Exception as exc:
        raise ImageValidationError("Could not safely process image.") from exc


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-key sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()
