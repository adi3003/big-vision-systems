"""Save uploaded files. Empty files, very large files and files that are not a video are refused."""
import io
import uuid
from pathlib import Path

from fastapi import UploadFile
from PIL import Image, ImageOps

from shared.problem import Problem
from shared.video import looks_like_video

MAX_VIDEO_MB = 200                   # a camera needs some minutes to show something useful
MAX_PHOTO_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 40_000_000              # stops a small file that opens into a huge image


async def save_video(file: UploadFile, folder: Path) -> Path:
    """Write the upload to the disk piece by piece, so a large video does not fill the memory."""
    start = await file.read(1 << 20)
    if not start:
        raise Problem("The file is empty.")
    if not looks_like_video(start):
        raise Problem("This is not a video I can read. Use MP4, WebM, MOV or AVI.")
    path = folder / f"{uuid.uuid4().hex}.mp4"      # OpenCV looks at the content, not at the ending
    size = 0
    try:
        with open(path, "wb") as target:
            piece = start
            while piece:
                size += len(piece)
                if size > MAX_VIDEO_MB * 1024 * 1024:
                    raise Problem(f"The video is larger than {MAX_VIDEO_MB} MB. Please cut it first.", 413)
                target.write(piece)
                piece = await file.read(1 << 20)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


async def read_photo(file: UploadFile) -> Image.Image:
    """Open a photo and turn it the right way up."""
    data = await file.read(MAX_PHOTO_BYTES + 1)
    if not data:
        raise Problem("The file is empty.")
    if len(data) > MAX_PHOTO_BYTES:
        raise Problem("The photo is larger than 15 MB.", 413)
    return open_photo(data)


def open_photo(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP", "BMP"])
        if image.width * image.height > MAX_PIXELS:
            raise Problem("The photo is too large. Use one below 40 megapixels.", 413)
        # Phones store rotation as a note in the file. Apply it, so everything matches what people see.
        return ImageOps.exif_transpose(image).convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise Problem("This is not a photo I can read. Use JPG, PNG or WebP.")
