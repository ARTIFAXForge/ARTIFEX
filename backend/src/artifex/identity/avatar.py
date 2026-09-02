from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError


MAX_AVATAR_UPLOAD_BYTES = 1024 * 1024
MAX_AVATAR_DIMENSION = 4096
MAX_AVATAR_PIXELS = 16_000_000
AVATAR_OUTPUT_DIMENSION = 512

SUPPORTED_AVATAR_TYPES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
    }
)

_FORMAT_CONTENT_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


class AvatarValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class NormalizedAvatar:
    content_type: str
    content: bytes
    checksum_sha256: str


def _validate_dimensions(width: int, height: int) -> None:
    if (
        width <= 0
        or height <= 0
        or width > MAX_AVATAR_DIMENSION
        or height > MAX_AVATAR_DIMENSION
        or width * height > MAX_AVATAR_PIXELS
    ):
        raise AvatarValidationError(
            "invalid_dimensions",
            "头像尺寸无效或像素数量过大",
        )


def normalize_avatar(content: bytes, declared_content_type: str | None) -> NormalizedAvatar:
    if declared_content_type not in SUPPORTED_AVATAR_TYPES:
        raise AvatarValidationError(
            "unsupported_type",
            "头像仅支持 PNG、JPEG 或 WebP",
        )
    if not content:
        raise AvatarValidationError("invalid_image", "头像文件为空")
    if len(content) > MAX_AVATAR_UPLOAD_BYTES:
        raise AvatarValidationError("file_too_large", "头像大小不能超过 1 MB")

    try:
        with Image.open(BytesIO(content)) as source:
            content_type = _FORMAT_CONTENT_TYPES.get(source.format or "")
            if content_type is None or content_type != declared_content_type:
                raise AvatarValidationError(
                    "unsupported_type",
                    "头像内容与文件类型不匹配",
                )
            _validate_dimensions(source.width, source.height)
            source.verify()

        with Image.open(BytesIO(content)) as source:
            image = ImageOps.exif_transpose(source)
            image.seek(0)
            image.thumbnail(
                (AVATAR_OUTPUT_DIMENSION, AVATAR_OUTPUT_DIMENSION),
                Image.Resampling.LANCZOS,
            )
            output = BytesIO()
            if content_type == "image/jpeg":
                image.convert("RGB").save(
                    output,
                    format="JPEG",
                    quality=88,
                    optimize=True,
                    progressive=True,
                )
            elif content_type == "image/png":
                image.convert("RGBA").save(output, format="PNG", optimize=True)
            else:
                image.convert("RGBA").save(
                    output,
                    format="WEBP",
                    quality=88,
                    method=6,
                )
    except AvatarValidationError:
        raise
    except (Image.DecompressionBombError, OSError, UnidentifiedImageError) as error:
        raise AvatarValidationError("invalid_image", "无法读取这张头像图片") from error

    normalized = output.getvalue()
    if not normalized or len(normalized) > MAX_AVATAR_UPLOAD_BYTES:
        raise AvatarValidationError(
            "file_too_large",
            "处理后的头像大小不能超过 1 MB",
        )
    return NormalizedAvatar(
        content_type=content_type,
        content=normalized,
        checksum_sha256=sha256(normalized).hexdigest(),
    )
