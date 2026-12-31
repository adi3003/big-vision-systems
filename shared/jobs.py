"""The video queue. Videos are processed one after the other in the background, also after a restart."""
import json
import os
import queue
import threading
import time
import traceback
import urllib.request
import uuid
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path

from shared.database import Database
from shared.problem import Problem
from shared.settings import Settings
from shared.video import VideoWriter, save_picture

TIME = "%Y-%m-%d %H:%M:%S"


class Stopped(Exception):
    """A person pressed Stop."""


class Run:
    """Everything a system needs while it works on one video."""

    def __init__(self, jobs: "Jobs", video: dict):
        self.jobs, self.db, self.video = jobs, jobs.db, video["id"]
        self.camera, self.path = video["camera"], jobs.folder / "videos" / video["file"]
        self.start = datetime.strptime(video["recorded_at"], TIME)
        self.settings = jobs.settings.values()
        self.setup = json.loads(jobs.db.row("SELECT setup FROM cameras WHERE name = ?", (self.camera,))["setup"])
        self.files = jobs.folder / "files"
        self.last_saved = 0.0

    def time_at(self, seconds: float) -> str:
        """The real time of a moment in the video."""
        return (self.start + timedelta(seconds=seconds)).strftime(TIME)

    def new_file(self, ending: str) -> Path:
        return self.files / f"{self.video}-{uuid.uuid4().hex}{ending}"

    def marked_video(self, fps: float) -> VideoWriter:
        """Where the video with the drawings goes. It writes nothing when the owner switched this off."""
        return VideoWriter(self.new_file(".webm") if self.settings["save_video"] else None, fps)

    def progress(self, share: float):
        """Tell the page how far we are, at most twice per second. Also the place where Stop takes effect."""
        if self.video in self.jobs.stopping:
            raise Stopped
        if time.monotonic() - self.last_saved > 0.5:
            self.last_saved = time.monotonic()
            self.db.run("UPDATE videos SET progress = ? WHERE id = ?", (round(min(share, 0.99), 3), self.video))

    def event(self, kind: str, seconds: float, text: str, picture=None, **details) -> int:
        """Save an alert with a picture, and send it on if the owner has set ALERT_WEBHOOK."""
        name = ""
        if picture is not None:
            path = self.new_file(".jpg")
            save_picture(path, picture)
            name = path.name
        row = {"camera": self.camera, "kind": kind, "at": self.time_at(seconds), "seconds": round(seconds, 2), "text": text}
        number = self.db.insert("events", video=self.video, **row, picture=name, details=json.dumps(details))
        if address := os.environ.get("ALERT_WEBHOOK"):
            threading.Thread(target=send, args=(address, {"id": number, **row, **details}), daemon=True).start()
        return number


def remove(path: Path):
    """Delete a file. On Windows a video that is being played cannot be deleted; that must not stop our work."""
    with suppress(OSError):
        path.unlink()


def send(address: str, message: dict):
    """Send an alert to another program, for example a chat. A failure must never stop the video."""
    try:
        request = urllib.request.Request(address, json.dumps(message).encode(), {"Content-Type": "application/json"})
        urllib.request.urlopen(request, timeout=10).close()
    except (OSError, ValueError) as error:
        print(f"The alert could not be sent: {error}")


class Jobs:
    def __init__(self, db: Database, folder: Path, settings: Settings, process: Callable[[Run], dict], tables: tuple[str, ...], forget=None):
        self.db, self.folder, self.settings, self.process = db, folder, settings, process
        self.forget = forget                   # called for a video whose recordings are deleted because they are old
        self.tables = ("events", *tables)      # rows of a video are removed from these before it runs again
        self.waiting = queue.Queue()
        self.stopping = set()
        self.thread = None
        for name in ("videos", "files"):
            (folder / name).mkdir(parents=True, exist_ok=True)

    def start(self):
        """Start the worker once. Videos that were waiting or half done before a power cut are done again."""
        if self.thread:
            return
        self.forget_old()
        self.db.run("UPDATE videos SET status = 'waiting', progress = 0 WHERE status = 'running'")
        for row in self.db.rows("SELECT id FROM videos WHERE status = 'waiting' ORDER BY id"):
            self.waiting.put(row["id"])
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def add(self, video: int):
        self.stopping.discard(video)
        self.db.run("UPDATE videos SET status = 'waiting', progress = 0, message = '' WHERE id = ?", (video,))
        if self.thread:
            self.waiting.put(video)
        else:
            self.start()                       # it finds the waiting video by itself

    def work(self):
        while True:
            video = self.waiting.get()
            try:
                self.handle(video)
            except Exception:                  # the worker must stay alive for the next video
                traceback.print_exc()
            finally:
                self.waiting.task_done()

    def handle(self, video: int):
        """Process one video and write down how it ended."""
        row = self.db.row("SELECT * FROM videos WHERE id = ? AND status = 'waiting'", (video,))
        if not row:
            return                             # deleted or stopped while it was waiting
        self.forget_old()
        self.clean(video)
        self.db.run("UPDATE videos SET status = 'running', result = '{}' WHERE id = ?", (video,))
        status, message, result, started = "done", "", {}, time.perf_counter()
        try:
            result = self.process(Run(self, row))
            result["seconds_needed"] = round(time.perf_counter() - started, 1)
        except Stopped:
            status, message = "stopped", "You stopped this video."
        except Problem as problem:
            status, message = "failed", str(problem)
        except Exception:
            traceback.print_exc()
            status, message = "failed", "Something went wrong with this video. The terminal window shows the details."
        self.db.run(
            "UPDATE videos SET status = ?, message = ?, result = ?, progress = ? WHERE id = ?",
            (status, message, json.dumps(result), 1 if status == "done" else 0, video),
        )

    def clean(self, video: int):
        """Remove the results of an earlier run, so nothing is counted twice."""
        with self.db.together():
            for table in self.tables:
                self.db.run(f"DELETE FROM {table} WHERE video = ?", (video,))
        for path in (self.folder / "files").glob(f"{video}-*"):
            remove(path)

    def forget_old(self):
        """Delete recordings and pictures after the number of days in the settings. The counted numbers stay."""
        days = self.settings.values()["keep_days"]
        if not days:
            return
        limit = (datetime.now() - timedelta(days=days)).strftime(TIME)
        for row in self.db.rows("SELECT id, file FROM videos WHERE added_at < ? AND file != '' AND status NOT IN ('waiting', 'running')", (limit,)):
            for path in [self.folder / "videos" / row["file"], *(self.folder / "files").glob(f"{row['id']}-*")]:
                remove(path)
            self.db.run("UPDATE videos SET file = '', result = json_remove(result, '$.video') WHERE id = ?", (row["id"],))
            self.db.run("UPDATE events SET picture = '' WHERE video = ?", (row["id"],))
            if self.forget:
                self.forget(self.db, row["id"])

    def stop(self, video: int):
        self.stopping.add(video)
        self.db.run("UPDATE videos SET status = 'stopped', message = 'You stopped this video.' WHERE id = ? AND status = 'waiting'", (video,))

    def wait(self):
        """Wait until every video is done. For tests and scripts."""
        self.waiting.join()
