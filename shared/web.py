"""The web part that all systems share. A system adds its own routes and its own page."""
import argparse
import json
import os
import re
import shutil
import threading
import uuid
import webbrowser
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import Body, FastAPI, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from shared.database import Database, where
from shared.jobs import TIME, Jobs, Run, remove
from shared.problem import Problem
from shared.reports import csv_reply, read_time
from shared.settings import KEEP_DAYS, SAVE_VIDEO, Setting, Settings
from shared.uploads import save_video
from shared.video import first_picture, save_picture

SHARED = Path(__file__).parent
EVENT_STATES = ("new", "confirmed", "false alarm")


def make_app(title: str) -> FastAPI:
    """An app with clear errors, that only answers pages of this computer."""
    # The usual /docs page loads its scripts from the internet, so it is off. The API is described in the README.
    app = FastAPI(title=title, docs_url=None, redoc_url=None)

    @app.exception_handler(Problem)
    def show_problem(request: Request, problem: Problem):
        return JSONResponse({"detail": str(problem)}, problem.status)

    @app.middleware("http")
    async def only_our_page(request: Request, call_next):
        """Another website that is open in the same browser must not be able to change anything here."""
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin and origin.split("://")[-1] != request.headers.get("host"):
            return JSONResponse({"detail": "This request comes from another website."}, 403)
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    return app


def add_page(app: FastAPI, folder: Path):
    """The page, its files and the samples of one system."""
    (folder / "samples").mkdir(exist_ok=True)
    app.mount("/static", StaticFiles(directory=folder / "static"), name="static")
    app.mount("/shared", StaticFiles(directory=SHARED / "static"), name="shared")
    app.mount("/samples", StaticFiles(directory=folder / "samples"), name="samples")

    @app.get("/")
    def home():
        return FileResponse(folder / "static" / "index.html")


def data_folder(folder: Path) -> Path:
    """Where the database and the videos are kept. DATA_DIR moves them to another place, for example another disk."""
    return Path(os.environ.get("DATA_DIR") or folder / "data")


def serve(app: FastAPI, port: int, about: str):
    """Start the server and open the browser."""
    parser = argparse.ArgumentParser(description=about)
    parser.add_argument("--port", type=int, default=port)
    parser.add_argument("--no-browser", action="store_true")
    arguments = parser.parse_args()
    url = f"http://127.0.0.1:{arguments.port}"
    if not arguments.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    print(f"Open {url}  (press Ctrl+C to stop)")
    uvicorn.run(app, host="127.0.0.1", port=arguments.port, log_level="warning")


def check_name(name: str):
    if not re.fullmatch(r"\w[\w .\-]{0,39}", name):
        raise Problem("A camera name has 1 to 40 letters, digits, spaces, dots or dashes.")


class VideoSystem:
    """A system that works on videos of cameras: cameras, video queue, alerts and settings."""

    def __init__(self, title: str, folder: Path, process: Callable[[Run], dict], read_setup: Callable[[dict], dict],
                 settings: list[Setting], tables: str, table_names: tuple[str, ...], forget=None):
        self.folder, self.data, self.read_setup = folder, data_folder(folder), read_setup
        self.db = Database(self.data / "system.db", tables)
        own = {setting.name for setting in settings}           # a system can have its own version of a common setting
        self.settings = Settings(self.db, [*settings, *(setting for setting in (SAVE_VIDEO, KEEP_DAYS) if setting.name not in own)])
        self.jobs = Jobs(self.db, self.data, self.settings, process, table_names, forget)
        self.app = make_app(title)
        self.add_camera_routes()
        self.add_video_routes()
        self.add_event_routes()
        add_page(self.app, folder)
        self.app.mount("/files", StaticFiles(directory=self.data / "files"), name="files")

    def run(self, port: int, about: str):
        self.jobs.start()            # first finish what was left over from the last time
        serve(self.app, port, about)

    # ---------- Cameras and settings ----------

    def camera(self, name: str) -> dict | None:
        row = self.db.row("SELECT * FROM cameras WHERE name = ?", (name,))
        return row and {**row, "setup": json.loads(row["setup"])}

    def save_camera(self, name: str, setup: dict | None = None, picture: str | None = None):
        """Add a camera or change it. What is not given stays as it is."""
        check_name(name)
        with self.db.together():
            self.db.run("INSERT OR IGNORE INTO cameras (name) VALUES (?)", (name,))
            if setup is not None:
                self.db.run("UPDATE cameras SET setup = ? WHERE name = ?", (json.dumps(self.read_setup(setup)), name))
            if picture is not None:
                self.db.run("UPDATE cameras SET picture = ? WHERE name = ?", (picture, name))

    def add_camera_routes(self):
        app = self.app

        @app.get("/api/start")
        def start():
            """What the page needs first."""
            names = [row["name"] for row in self.db.rows("SELECT name FROM cameras ORDER BY name")]
            samples = [{"name": path.stem, "title": json.loads(path.read_text(encoding="utf-8"))["title"]} for path in sorted((self.folder / "samples").glob("*.json"))]
            return {"cameras": [self.camera(name) for name in names], "samples": samples}

        @app.put("/api/cameras/{name}")
        def change_camera(name: str, setup: dict = Body()):
            self.save_camera(name, setup)
            return self.camera(name)

        @app.get("/api/settings")
        def show_settings():
            return self.settings.describe()

        @app.put("/api/settings")
        def change_settings(changes: dict = Body()):
            self.settings.save(changes)
            return self.settings.describe()

    # ---------- Videos ----------

    def add_video(self, camera: str, name: str, path: Path, recorded_at: str) -> int:
        """Put a video into the queue. Its first picture becomes the picture of the camera."""
        picture = f"camera-{uuid.uuid4().hex}.jpg"
        save_picture(self.data / "files" / picture, first_picture(path))
        old = self.camera(camera)
        self.save_camera(camera, picture=picture)
        if old and old["picture"]:
            remove(self.data / "files" / old["picture"])
        number = self.db.insert("videos", camera=camera, name=name[:120], file=path.name, recorded_at=recorded_at, added_at=datetime.now().strftime(TIME))
        self.jobs.add(number)
        return number

    def video(self, number: int) -> dict:
        row = self.db.row("SELECT id, camera, name, recorded_at, status, progress, message, result FROM videos WHERE id = ?", (number,))
        if not row:
            raise Problem("There is no such video.", 404)
        return {**row, "result": json.loads(row["result"])}

    def add_video_routes(self):
        app = self.app

        @app.post("/api/videos")
        async def upload_video(file: UploadFile = File(...), camera: str = Form(...), recorded_at: str = Form("")):
            recorded_at = read_time(recorded_at, "recording time") or datetime.now().strftime(TIME)
            check_name(camera.strip())             # refuses a bad name before the video is saved
            path = await save_video(file, self.data / "videos")
            try:
                number = await run_in_threadpool(self.add_video, camera.strip(), file.filename or "video", path, recorded_at)
            except Problem:
                remove(path)
                raise
            return self.video(number)

        @app.post("/api/samples/{name}")
        def use_sample(name: str):
            """Load a sample with its camera set-up. The videos go through the same queue as an upload."""
            path = next((path for path in (self.folder / "samples").glob("*.json") if path.stem == name), None)
            if not path:
                raise Problem("There is no such sample.", 404)
            numbers = []
            for item in json.loads(path.read_text(encoding="utf-8"))["videos"]:
                copy = self.data / "videos" / f"{uuid.uuid4().hex}.mp4"
                shutil.copyfile(self.folder / "samples" / item["video"], copy)
                self.save_camera(item["camera"], item["setup"])
                numbers.append(self.add_video(item["camera"], item["video"], copy, read_time(item["recorded_at"])))
            return {"videos": numbers}

        @app.get("/api/videos")
        def list_videos():
            return self.db.rows("SELECT id, camera, name, recorded_at, status, progress, message FROM videos ORDER BY id DESC LIMIT 100")

        @app.get("/api/videos/{number}")
        def show_video(number: int):
            return self.video(number)

        @app.post("/api/videos/{number}/again")
        def run_again(number: int):
            """Process a video once more, for example after the camera was set up in another way."""
            if self.video(number)["status"] in ("waiting", "running"):
                raise Problem("This video is already in the queue.", 409)
            if not self.db.row("SELECT file FROM videos WHERE id = ?", (number,))["file"]:
                raise Problem("The recording was deleted because it was old. Please add the video again.", 410)
            self.jobs.add(number)
            return self.video(number)

        @app.post("/api/videos/{number}/stop")
        def stop_video(number: int):
            self.video(number)
            self.jobs.stop(number)
            return self.video(number)

        @app.delete("/api/videos/{number}")
        def delete_video(number: int):
            """Delete a video with everything that was found in it."""
            if self.video(number)["status"] == "running":
                raise Problem("This video is being processed. Stop it first.", 409)
            file = self.db.row("SELECT file FROM videos WHERE id = ?", (number,))["file"]
            self.jobs.clean(number)
            self.db.run("DELETE FROM videos WHERE id = ?", (number,))
            if file:
                remove(self.data / "videos" / file)
            return {"deleted": number}

    # ---------- Alerts ----------

    def events(self, limit: int = 200, **limits) -> list[dict]:
        text, values = where(**limits)
        rows = self.db.rows(f"SELECT * FROM events {text} ORDER BY at DESC, id DESC LIMIT ?", [*values, limit])
        return [{**row, "details": json.loads(row["details"])} for row in rows]

    def add_event_routes(self):
        app = self.app

        @app.get("/api/events")
        def list_events(kind: str = "", state: str = "", camera: str = "", start: str = "", end: str = ""):
            limits = {"kind": kind, "state": state, "camera": camera, "at_from": read_time(start), "at_to": read_time(end)}
            text, values = where(**limits)
            counts = self.db.rows(f"SELECT kind, state, COUNT(*) AS count FROM events {text} GROUP BY kind, state ORDER BY kind, state", values)
            kinds = [row["kind"] for row in self.db.rows("SELECT DISTINCT kind FROM events ORDER BY kind")]
            return {"events": self.events(**limits), "counts": counts, "kinds": kinds}

        @app.patch("/api/events/{number}")
        def change_event(number: int, change: dict = Body()):
            """A person looked at the alert and says if it was right."""
            state, note = change.get("state"), change.get("note")
            if state is not None and state not in EVENT_STATES:
                raise Problem(f"The state must be one of: {', '.join(EVENT_STATES)}.")
            if note is not None and (not isinstance(note, str) or len(note) > 500):
                raise Problem("The note can have at most 500 letters.")
            changed = self.db.run("UPDATE events SET state = COALESCE(?, state), note = COALESCE(?, note) WHERE id = ?", (state, note, number))
            if not changed:
                raise Problem("There is no such alert.", 404)
            return self.db.row("SELECT id, state, note FROM events WHERE id = ?", (number,))

        @app.get("/api/events.csv")
        def download_events():
            return csv_reply("alerts.csv", self.events(limit=100_000), ["id", "at", "camera", "kind", "text", "state", "note"])
