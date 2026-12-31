"""Read and write videos and pictures with OpenCV."""
from pathlib import Path

import cv2

from shared.problem import Problem

MAX_OUTPUT_WIDTH = 960


def looks_like_video(start: bytes) -> bool:
    """Check the first bytes, because a file name can say anything."""
    is_mp4 = start[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free")   # MP4 and MOV
    is_webm = start[:4] == b"\x1aE\xdf\xa3"
    is_avi = start[:4] == b"RIFF" and start[8:12] == b"AVI "
    return is_mp4 or is_webm or is_avi


def video_info(path: Path, looks_per_second: float) -> dict:
    """Read size and speed of a video, and decide how many frames to skip."""
    video = cv2.VideoCapture(str(path))
    try:
        good, _ = video.read()
        fps, frames = video.get(cv2.CAP_PROP_FPS), int(video.get(cv2.CAP_PROP_FRAME_COUNT))
        width, height = int(video.get(cv2.CAP_PROP_FRAME_WIDTH)), int(video.get(cv2.CAP_PROP_FRAME_HEIGHT))
    finally:
        video.release()
    if not good:
        raise Problem("This is not a video I can read. Use MP4, WebM, MOV or AVI.")
    if not 1 <= fps <= 240:
        fps = 30.0                   # some files do not store their speed
    step = max(1, round(fps / looks_per_second))
    return {"fps": fps, "step": step, "looks_per_second": fps / step, "looks": max(frames, 0) // step, "width": width, "height": height}


def read_frames(path: Path, info: dict):
    """Yield (seconds, frame) for every step-th frame. Time comes from the frame number, never from the clock of the computer."""
    video = cv2.VideoCapture(str(path))
    try:
        number = 0
        while video.grab():
            if number % info["step"] == 0:
                good, frame = video.retrieve()
                if good:
                    yield number / info["fps"], frame
            number += 1
    finally:
        video.release()


def first_picture(path: Path):
    """The first frame of a video. A camera is set up on this picture."""
    video = cv2.VideoCapture(str(path))
    try:
        good, frame = video.read()
    finally:
        video.release()
    if not good:
        raise Problem("This is not a video I can read. Use MP4, WebM, MOV or AVI.")
    return frame


def smaller(frame, width: int = MAX_OUTPUT_WIDTH):
    """Shrink a large picture. Video formats want even numbers."""
    scale = min(1, width / frame.shape[1])
    size = max(2, int(frame.shape[1] * scale) // 2 * 2), max(2, int(frame.shape[0] * scale) // 2 * 2)
    return frame if size == (frame.shape[1], frame.shape[0]) else cv2.resize(frame, size, interpolation=cv2.INTER_AREA)


def save_picture(path: Path, frame, width: int = MAX_OUTPUT_WIDTH):
    """Save a JPEG. imencode and write_bytes also work when the folder name has letters like é or न."""
    path.write_bytes(cv2.imencode(".jpg", smaller(frame, width), [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())


class VideoWriter:
    """Writes a WebM video (VP8). It plays in every modern browser and needs no extra program. Without a path it writes nothing."""

    def __init__(self, path: Path | None, fps: float):
        self.path, self.fps, self.writer = path, fps, None
        self.name = path.name if path else ""

    def write(self, frame):
        if not self.path:
            return
        frame = smaller(frame)
        if self.writer is None:
            self.writer = cv2.VideoWriter(str(self.path), cv2.VideoWriter_fourcc(*"VP80"), self.fps, (frame.shape[1], frame.shape[0]))
        self.writer.write(frame)

    def __enter__(self):
        return self

    def __exit__(self, *error):
        if self.writer:
            self.writer.release()


# ---------- Drawing ----------

GREEN, RED, YELLOW, WHITE, BLACK = (79, 158, 34), (60, 60, 220), (0, 200, 255), (255, 255, 255), (0, 0, 0)    # blue, green, red


def draw_box(frame, box, text: str = "", colour=GREEN):
    """A frame around an object with a small label. OpenCV can only write plain letters."""
    size = max(0.5, frame.shape[1] / 1600)
    thick = max(2, round(size * 2))
    x1, y1, x2, y2 = (round(value) for value in box)
    cv2.rectangle(frame, (x1, y1), (x2, y2), colour, thick)
    if text:
        (wide, high), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, size, thick)
        top = max(high + 8, y1)
        cv2.rectangle(frame, (x1, top - high - 8), (x1 + wide + 8, top), colour, -1)
        cv2.putText(frame, text, (x1 + 4, top - 5), cv2.FONT_HERSHEY_SIMPLEX, size, WHITE, thick, cv2.LINE_AA)


def draw_shape(frame, points, colour=YELLOW, closed: bool = True):
    """A line or an area, from points in pixels."""
    points = [(round(x), round(y)) for x, y in points]
    pairs = list(zip(points, points[1:] + points[:1])) if closed else list(zip(points, points[1:]))
    for start, end in pairs:
        cv2.line(frame, start, end, colour, max(2, frame.shape[1] // 480), cv2.LINE_AA)


def draw_title(frame, text: str):
    """One line of text on a dark bar at the top left."""
    size = max(0.6, frame.shape[1] / 1200)
    thick = max(2, round(size * 2))
    (wide, high), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, size, thick)
    cv2.rectangle(frame, (0, 0), (wide + 24, high + 24), BLACK, -1)
    cv2.putText(frame, text, (12, high + 12), cv2.FONT_HERSHEY_SIMPLEX, size, WHITE, thick, cv2.LINE_AA)
