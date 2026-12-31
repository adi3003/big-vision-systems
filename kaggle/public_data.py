"""Download the public test data of the five systems. Nothing here needs a login, a key or a payment.

Downloads are kept in one folder, so a second run is fast. The licences are named next to the addresses.
"""
import csv
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

import cv2
import numpy as np

DATA = Path(tempfile.gettempdir()) / "big-vision-data"
NVIDIA = "https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces/resolve/main/"                        # CC BY 4.0, made by a computer
CROSSING = "https://zenodo.org/api/records/7727882/files/IntersectionMonitoring.zip/content"                   # CC BY 4.0
CARS = "https://github.com/intel-iot-devkit/sample-videos/raw/master/person-bicycle-car-detection.mp4"         # CC BY 4.0
VISA = "https://amazon-visual-anomaly.s3.us-west-2.amazonaws.com/VisA_20220922.tar"                            # CC BY 4.0


# ---------- Download ----------

def ask(url: str, headers: dict | None = None, attempts: int = 6) -> tuple[bytes, dict]:
    """Read a URL. Returns the data and the headers. Waits and tries again when the network fails or the server is busy."""
    request = urllib.request.Request(url, headers={"User-Agent": "dataset-download/1.0", **(headers or {})})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=60) as reply:
                return reply.read(), reply.headers
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == attempts - 1:
                raise
            wait = error.headers.get("Retry-After", "")
            time.sleep(min(60, int(wait)) if wait.isdigit() else 5 * attempt + 5)
        except (OSError, HTTPException):     # also when the connection stops in the middle
            if attempt == attempts - 1:
                raise
            time.sleep(5 * attempt + 2)


def fetch(url: str, name: str) -> Path:
    """Download a large file once, straight to the disk."""
    path = DATA / name
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "dataset-download/1.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=60) as reply, open(f"{path}.part", "wb") as file:
                total, done = reply.length or 0, 0
                while block := reply.read(1 << 20):
                    file.write(block)
                    done += len(block)
            if total and done < total:
                raise OSError(f"{name} stopped before the end")
            os.replace(f"{path}.part", path)
            return path
        except (OSError, HTTPException):
            if attempt == 3:
                raise
            time.sleep(10 * attempt + 5)


class RemoteFile(io.RawIOBase):
    """Reads parts of a file on a server. With it, ZipFile can read the table of contents without the whole 11 GB."""

    def __init__(self, url: str):
        self.url, self.place = url, 0
        self.size = int(ask(url, {"Range": "bytes=0-0"})[1]["Content-Range"].split("/")[1])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.place

    def seek(self, offset, origin=io.SEEK_SET):
        self.place = {io.SEEK_SET: 0, io.SEEK_CUR: self.place, io.SEEK_END: self.size}[origin] + offset
        return self.place

    def readinto(self, buffer):
        data = self.part(self.place, len(buffer))
        buffer[:len(data)] = data
        self.place += len(data)
        return len(data)

    def part(self, start: int, length: int) -> bytes:
        end = min(start + length, self.size) - 1
        if end < start:
            return b""
        return ask(self.url, {"Range": f"bytes={start}-{end}"})[0]

    def member(self, info) -> bytes:
        """One file of the ZIP with a single request."""
        data = self.part(info.header_offset, 30 + 2 * len(info.filename.encode()) + 500 + info.compress_size)
        begin = 30 + int.from_bytes(data[26:28], "little") + int.from_bytes(data[28:30], "little")       # after the name and the extra field
        content = data[begin:begin + info.compress_size]
        return zlib.decompress(content, -15) if info.compress_type == ZIP_DEFLATED else content


# ---------- Videos ----------

def ffmpeg(*options: str):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *options], check=True)


def first_part(path: Path, seconds: int) -> Path:
    """The first seconds of a video, copied without a new compression."""
    target = path.with_name(f"{path.stem}-{seconds}s.mp4")
    if not target.exists():
        part = path.with_name(f"{path.stem}-{seconds}s.part.mp4")
        ffmpeg("-i", str(path), "-t", str(seconds), "-c", "copy", "-an", str(part))
        os.replace(part, target)
    return target


def small_clip(path: Path, target: Path, start: float, seconds: float):
    """A short clip for the repository: 1280 pixels wide, 10 pictures per second."""
    ffmpeg("-ss", f"{start:.2f}", "-i", str(path), "-t", f"{seconds:.2f}", "-vf", "scale=1280:-2,fps=10", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "28", "-preset", "fast", "-an", str(target))


def write_webm(target: Path, frames, fps: float):
    writer = None
    for frame in frames:
        if writer is None:
            writer = cv2.VideoWriter(str(target), cv2.VideoWriter_fourcc(*"VP80"), fps, (frame.shape[1], frame.shape[0]))
        writer.write(frame)
    writer.release()


# ---------- People in shops, offices and warehouses (NVIDIA) ----------
# These videos are made with a 3D program. So the true place of every person in every picture is known.

def load_labels_2024(scene: str, seconds: int) -> dict[int, dict[int, list[dict]]]:
    """camera -> frame -> people with their number, box in pixels and place in metres. `scene` is like test/scene_071."""
    frames = defaultdict(lambda: defaultdict(list))
    with open(fetch(f"{NVIDIA}MTMC_Tracking_2024/{scene}/ground_truth.txt", f"{scene.replace('/', '-')}.txt")) as file:
        for line in file:
            camera, person, frame, x, y, wide, high, east, north = line.split()
            if int(frame) < 30 * seconds:
                x, y, wide, high = float(x), float(y), float(wide), float(high)
                frames[int(camera)][int(frame)].append({"id": int(person), "box": [x, y, x + wide, y + high], "place": (float(east), float(north))})
    return frames


def load_camera_2024(scene: str, camera: int, seconds: int) -> dict:
    """The first seconds of one camera, and its homography (from metres on the floor to pixels)."""
    folder = f"{NVIDIA}MTMC_Tracking_2024/{scene}/camera_{camera:04}/"
    video = fetch(folder + "video.mp4", f"{scene.replace('/', '-')}-{camera:04}.mp4")
    calibration = json.loads(ask(folder + "calibration.json")[0])
    return {"camera": camera, "video": first_part(video, seconds), "homography": np.array(calibration["homography matrix"])}


def load_warehouse(name: str, cameras: list[int], seconds: int) -> list[dict]:
    """`name` is like train/Warehouse_018. Every camera has labels per frame: kind, number, box and place in metres."""
    folder = f"{NVIDIA}MTMC_Tracking_2026/{name}/"
    labels = json.loads(fetch(folder + "ground_truth.json", f"{name.replace('/', '-')}.json").read_text(encoding="utf-8"))
    sensors = {sensor["id"]: sensor for sensor in json.loads(ask(folder + "calibration.json")[0])["sensors"]}
    kinds = {"Person": "person", "Forklift": "forklift", "PalletTruck": "pallet truck"}
    loaded = []
    for number in cameras:
        camera, frames = f"Camera_{number:04}", defaultdict(list)
        for frame, things in labels.items():
            if int(frame) >= 30 * seconds:
                continue
            for thing in things:
                box = thing["2d bounding box visible"].get(camera)
                if box and thing["object type"] in kinds:
                    frames[int(frame)].append({"id": thing["object id"], "label": kinds[thing["object type"]], "box": box, "place": tuple(thing["3d location"][:2])})
        video = fetch(f"{folder}videos/{camera}.mp4", f"{name.replace('/', '-')}-{number}.mp4")
        loaded.append({"camera": f"{PurePosixPath(name).name} {number}", "video": first_part(video, seconds), "frames": frames, "homography": np.array(sensors[camera]["homography"])})
    return loaded


def floor_points(homography: np.ndarray, wide: int = 1920, high: int = 1080) -> dict:
    """Four places in the lower part of the picture, in percent, and where they are on the floor in metres."""
    back = np.linalg.inv(homography)
    for top in (45, 55, 65, 75):                 # above the horizon there is no floor, so start lower if necessary
        points = [[10, 95], [90, 95], [80, top], [20, top]]
        places = np.array([back @ [x * wide / 100, y * high / 100, 1] for x, y in points])
        middle = back @ [wide / 2, 0.95 * high, 1]
        metres = places[:, :2] / places[:, 2:]
        near = np.linalg.norm(metres - middle[:2] / middle[2], axis=1).max() < 40
        if near and (np.sign(places[:, 2]) == np.sign(middle[2])).all():
            return {"points": points, "metres": metres.round(3).tolist()}
    raise ValueError("this camera sees no floor")


# ---------- A real crossing with a car that carries an exact GPS ----------

CAMERA = np.array([[883.66, 0, 640.93], [0, 884.485, 365.384], [0, 0, 1]])                 # from camera_parameters.json
BEND = np.array([-0.41512, 0.18768, 0, 0])                                                 # the lens bends straight lines
POSITION = np.array([458965.38, 4462546.63, 6.5])                                          # of the camera: east, north, height
TURN = np.array([[-0.50904, 0.40011, -0.76210], [0.86074, 0.23662, -0.45070], [0, -0.88539, -0.46484]])


def road_to_picture(east: float, north: float) -> tuple[float, float, float]:
    """Where a point on the road is in the straightened picture, and how far away it is. Metres are counted from the camera."""
    x, y, far = TURN.T @ [east, north, -POSITION[2]]
    return CAMERA[0, 0] * x / far + CAMERA[0, 2], CAMERA[1, 1] * y / far + CAMERA[1, 2], far


def picture_to_road(x: float, y: float) -> list[float]:
    ray = TURN @ [(x - CAMERA[0, 2]) / CAMERA[0, 0], (y - CAMERA[1, 2]) / CAMERA[1, 1], 1]
    if ray[2] >= 0:
        raise ValueError("this point is above the horizon")
    return [round(float(value * -POSITION[2] / ray[2]), 3) for value in ray[:2]]


def clock_seconds(text: str) -> float:
    """09254080 is 9:25:40.80."""
    return int(text[:2]) * 3600 + int(text[2:4]) * 60 + int(text[4:]) / 100


def load_crossing(every: int = 2) -> list[dict]:
    """The passes of the GPS car: straightened pictures with their time, and the true track (time, east, north, km/h).

    Only the pictures in which this car can be seen are downloaded: about 400 of 3704.
    """
    folder = DATA / "crossing"
    folder.mkdir(parents=True, exist_ok=True)
    remote = RemoteFile(CROSSING)
    members = {info.filename: info for info in ZipFile(io.BufferedReader(remote, 1 << 20)).infolist()}
    rows = list(csv.reader(io.StringIO(remote.member(members["test_1/vehicle.csv"]).decode("latin-1"))))[1:]
    track = [(clock_seconds(row[0]), float(row[1]) - POSITION[0], float(row[2]) - POSITION[1], 3.6 * float(row[4])) for row in rows]

    def in_view(east: float, north: float) -> bool:
        x, y, far = road_to_picture(east, north)
        return 2 < far < 47 and 60 < x < 1220 and 40 < y < 700

    passes = []
    for point in track:
        if not in_view(*point[1:3]):
            continue
        if not passes or point[0] - passes[-1][-1][0] > 1:
            passes.append([])
        passes[-1].append(point)
    pictures = [(re.search(r"(?<!\d)\d{8}(?!\d)", PurePosixPath(name).name), name) for name in members if name.startswith("test_1/img/")]
    names = {clock_seconds(found[0]): name for found, name in pictures if found}
    if not names:
        raise RuntimeError(f"no picture has a time in its name, for example {[name for _, name in pictures][:3]}")
    times = sorted(names)

    def load(time_: float):
        path = folder / PurePosixPath(names[time_]).name
        if not path.exists():
            started = time.time()
            data = remote.member(members[names[time_]])
            path.write_bytes(data)
            time.sleep(max(0, 1.6 - (time.time() - started)))      # 3 workers: about 110 requests per minute, the server allows 133
        return time_, path

    loaded = []
    with ThreadPoolExecutor(3) as pool:
        for points in passes:
            start, end = points[0][0] - 0.5, points[-1][0] + 0.5
            wanted = [value for value in times if start <= value <= end][::every]
            loaded.append({"pictures": list(pool.map(load, wanted)), "track": points})
    return loaded


def straight(path: Path) -> np.ndarray:
    return cv2.undistort(cv2.imread(str(path)), CAMERA, BEND)


# ---------- Factory photos ----------

def load_visa(objects: list[str], good: int, defect: int) -> dict[str, dict[str, list[tuple[str, bytes]]]]:
    """Photos of good and defect parts, evenly from all of them. Only the wanted photos are taken out of the archive."""
    path = fetch(VISA, "visa.tar")
    wanted = {"Normal": good, "Anomaly": defect}
    with tarfile.open(path) as archive:
        members = defaultdict(list)
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if member.isfile() and len(parts) >= 5 and parts[-3] == "Images" and parts[-5] in objects and parts[-2] in wanted and not parts[-1].startswith("."):
                members[parts[-5], parts[-2]].append(member)
        photos = {}
        for name in objects:
            photos[name] = {}
            for kind, count in wanted.items():
                files = sorted(members[name, kind], key=lambda member: member.name)
                chosen = [files[i * len(files) // count] for i in range(min(count, len(files)))]
                photos[name]["good" if kind == "Normal" else "defect"] = [(PurePosixPath(member.name).name, archive.extractfile(member).read()) for member in chosen]
    return photos


def compress(source: Path, target: Path, quality: int = 25):
    """Make a video smaller for the repository, without changing its size or speed. A lower number is better and larger."""
    ffmpeg("-i", str(source), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(quality), "-preset", "slow", "-an", str(target))
