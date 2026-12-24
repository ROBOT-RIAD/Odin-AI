from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import cloudinary
from cloudinary import uploader

from odin.config import settings

ResourceType = Literal["image", "video", "raw"]


@dataclass(frozen=True)
class CloudinaryAsset:
    public_id: str
    secure_url: str
    resource_type: ResourceType


def _configure_cloudinary() -> None:
    config = settings()
    cloudinary.config(
        cloud_name=config.CLOUDINARY_CLOUD_NAME,
        api_key=config.CLOUDINARY_API_KEY,
        api_secret=config.CLOUDINARY_API_SECRET,
        secure=True,
    )


def upload_file(file_path: str | Path, folder: str | None = None) -> CloudinaryAsset:
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(path)

    config = settings()
    file_size = path.stat().st_size
    if file_size > config.MAX_UPLOAD_BYTES:
        raise ValueError(
            f"File is {file_size} bytes; maximum upload size is "
            f"{config.MAX_UPLOAD_BYTES} bytes."
        )

    _configure_cloudinary()
    options: dict[str, str] = {"resource_type": "auto"}
    if folder is not None:
        options["folder"] = folder
    result = uploader.upload(str(path), **options)

    public_id = result.get("public_id")
    secure_url = result.get("secure_url")
    resource_type = result.get("resource_type")
    if (
        not isinstance(public_id, str)
        or not isinstance(secure_url, str)
        or resource_type not in ("image", "video", "raw")
    ):
        raise RuntimeError("Cloudinary upload response is missing asset metadata.")

    return CloudinaryAsset(
        public_id=public_id,
        secure_url=secure_url,
        resource_type=resource_type,
    )


def delete_file(public_id: str, resource_type: ResourceType) -> bool:
    """Delete an asset; return False when Cloudinary reports it was not found."""
    _configure_cloudinary()
    result = uploader.destroy(public_id, resource_type=resource_type).get("result")
    if result == "ok":
        return True
    if result == "not found":
        return False
    raise RuntimeError(f"Cloudinary delete failed for {public_id!r}: {result!r}")
