import uuid
from pathlib import Path

from app.core.errors import ValidationFailedError

_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
)
_MEDIA_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def detect_image_extension(data: bytes) -> str | None:
    for signature, extension in _SIGNATURES:
        if data.startswith(signature):
            return extension
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def media_type_for(path: str) -> str:
    return _MEDIA_TYPES.get(Path(path).suffix, "application/octet-stream")


class MediaStorage:
    """Private on-disk storage. Files are never served statically, only through authorized endpoints."""

    def __init__(self, root: Path, max_bytes: int) -> None:
        self.root = root
        self.max_bytes = max_bytes

    def save_vehicle_photo(self, data: bytes) -> str:
        if not data:
            raise ValidationFailedError("Rasm yuklanmadi.", code="photo_empty")
        if len(data) > self.max_bytes:
            raise ValidationFailedError(
                f"Rasm hajmi {self.max_bytes // (1024 * 1024)} MB dan oshmasligi kerak.", code="photo_too_large"
            )
        extension = detect_image_extension(data)
        if extension is None:
            raise ValidationFailedError("Faqat JPG, PNG yoki WEBP rasm yuklang.", code="photo_bad_type")
        relative = f"vehicles/{uuid.uuid4().hex}{extension}"
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return relative

    def resolve(self, relative: str) -> Path | None:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root.resolve()) or not path.is_file():
            return None
        return path

    def delete(self, relative: str | None) -> None:
        if relative and (path := self.resolve(relative)):
            path.unlink(missing_ok=True)
