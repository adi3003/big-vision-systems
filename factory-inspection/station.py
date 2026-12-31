"""The inspection station: products, photos, corrections and versions, saved in a database and in files."""
import json
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image

import model
from memory import FIRST_PHOTOS, Memory, area_to_patches, build, measure, photo_score
from shared.database import Database
from shared.jobs import TIME, remove
from shared.problem import Problem
from shared.settings import KEEP_DAYS, Setting, Settings

TABLES = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, version INTEGER NOT NULL DEFAULT 0     -- the version in use
);
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY, product INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    name TEXT NOT NULL, file TEXT NOT NULL,
    at TEXT NOT NULL, added_at TEXT NOT NULL,          -- when the photo was taken, and when it was put into the system
    used_for TEXT NOT NULL,                  -- first (the first good photos), check (never learned from) or line
    label TEXT NOT NULL DEFAULT '',          -- what a person said: good, defect or nothing yet
    area TEXT NOT NULL DEFAULT 'null',       -- where the defect is: left, top, right, bottom in percent
    verdict TEXT NOT NULL DEFAULT '',        -- what the system said when the photo came in, and with which version
    score REAL, score_limit REAL, version INTEGER
);
CREATE INDEX IF NOT EXISTS photos_by_time ON photos(product, used_for, at);
CREATE TABLE IF NOT EXISTS versions (
    product INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE, number INTEGER NOT NULL,
    at TEXT NOT NULL, score_limit REAL NOT NULL, good_patches INTEGER NOT NULL, defect_patches INTEGER NOT NULL,
    learned TEXT NOT NULL,                   -- the judged photos that it was built from
    result TEXT NOT NULL DEFAULT '{}',       -- how well it works on the check photos
    PRIMARY KEY (product, number)
);
CREATE TABLE IF NOT EXISTS alarms (
    id INTEGER PRIMARY KEY, product INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE, at TEXT NOT NULL, text TEXT NOT NULL
);
"""
SETTINGS = [
    Setting("alarm_parts", "Alarm: look at this many last parts", 20, 3, 1000),
    Setting("alarm_defects", "Alarm: at least this many of them have a defect", 5, 1, 1000, help="Many defects in a row mean that a machine needs help, not only one part."),
    KEEP_DAYS,
]
MOST_VERSIONS = 10                   # older versions are deleted, because each one can need up to 30 MB
PHOTO_SIDE = 1200                    # photos are saved this large at most


class Station:
    def __init__(self, folder: Path):
        self.folder = folder
        for name in ("files", "patches", "versions"):
            (folder / name).mkdir(parents=True, exist_ok=True)
        self.db = Database(folder / "system.db", TABLES)
        self.settings = Settings(self.db, SETTINGS)
        self.ready = {}              # product -> (version, memory), so the file is read only once
        self.learning = threading.Lock()

    # ---------- Products ----------

    def products(self) -> list[dict]:
        return self.db.rows("SELECT * FROM products ORDER BY name")

    def product(self, number: int) -> dict:
        row = self.db.row("SELECT * FROM products WHERE id = ?", (number,))
        if not row:
            raise Problem("There is no such product.", 404)
        return row

    def add_product(self, name: str, photos: list[tuple[str, Image.Image]]) -> int:
        """A new product starts with some good photos. They become version 1."""
        name = name.strip()
        if not 1 <= len(name) <= 60:
            raise Problem("Enter a product name with 1 to 60 letters.")
        if len(photos) < FIRST_PHOTOS:
            raise Problem(f"Add at least {FIRST_PHOTOS} photos of good parts. 10 or more are better.")
        if self.db.row("SELECT id FROM products WHERE name = ?", (name,)):
            raise Problem("There is already a product with this name.", 409)
        number = self.db.insert("products", name=name)
        try:
            for file_name, photo in photos:
                self.save_photo(number, file_name, photo, "first", "good")
            self.learn(number)
        except BaseException:
            self.delete_product(number)          # never leave a half-made product behind
            raise
        return number

    def delete_product(self, number: int):
        for photo in self.db.rows("SELECT id, file FROM photos WHERE product = ?", (number,)):
            self.delete_files(photo)
        for path in (self.folder / "versions").glob(f"{number}-*.npz"):
            remove(path)
        self.db.run("DELETE FROM products WHERE id = ?", (number,))
        self.ready.pop(number, None)

    # ---------- Photos ----------

    def save_photo(self, product: int, name: str, photo: Image.Image, used_for: str, label: str = "", at: str = "", **found) -> int:
        """Save a photo with the numbers of its patches, so the model runs only once per photo."""
        patches = found.pop("patches", None)
        patches = model.describe(photo) if patches is None else patches
        file = f"{uuid.uuid4().hex}.jpg"
        small = photo.copy()
        small.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
        small.save(self.folder / "files" / file, quality=90)
        now = datetime.now().strftime(TIME)
        number = self.db.insert("photos", product=product, name=name[:120], file=file, at=at or now, added_at=now, used_for=used_for, label=label, **found)
        np.save(self.patch_file(number), patches.astype(np.float16))
        return number

    def patch_file(self, photo: int) -> Path:
        return self.folder / "patches" / f"{photo}.npy"

    def patches(self, photo: int) -> np.ndarray:
        return np.load(self.patch_file(photo), allow_pickle=False).astype(np.float32)

    def photo(self, number: int) -> dict:
        row = self.db.row("SELECT * FROM photos WHERE id = ?", (number,))
        if not row:
            raise Problem("There is no such photo.", 404)
        return {**row, "area": json.loads(row["area"])}

    def look(self, number: int) -> dict:
        """A photo as the version in use sees it. What was learned from this photo itself is left out, or it would always look perfect."""
        photo = self.photo(number)
        if not photo["file"]:
            raise Problem("This photo was deleted because it was old.", 410)
        memory = self.memory(photo["product"])
        cells = memory.suspicion(self.patches(number), without=number)
        score = photo_score(cells)
        return {**photo, "now": {"score": round(score, 4), "limit": round(memory.limit, 4), "verdict": "defect" if score > memory.limit else "good"},
                "cells": (cells / memory.limit).round(2).reshape(model.GRID).tolist()}

    def inspect(self, product: int, name: str, photo: Image.Image, at: str = "") -> int:
        """A part comes along the line: say good or defect, and save it for the history."""
        version, memory = self.product(product)["version"], self.memory(product)
        patches = model.describe(photo)
        score = memory.score(patches)
        found = {"score": round(score, 4), "score_limit": round(memory.limit, 4), "version": version, "verdict": "defect" if score > memory.limit else "good"}
        number = self.save_photo(product, name, photo, "line", at=at, patches=patches, **found)
        self.watch_line(product)
        self.forget_old()
        return number

    def watch_line(self, product: int):
        """Raise an alarm when too many of the last parts have a defect. The next alarm waits until those parts have passed."""
        settings = self.settings.values()
        parts = self.db.rows("SELECT id, at, verdict FROM photos WHERE product = ? AND used_for = 'line' ORDER BY id DESC LIMIT ?", (product, settings["alarm_parts"]))
        defects = sum(part["verdict"] == "defect" for part in parts)
        if defects < settings["alarm_defects"]:
            return
        last = self.db.row("SELECT at FROM alarms WHERE product = ? ORDER BY id DESC LIMIT 1", (product,))
        if last and last["at"] >= parts[-1]["at"]:
            return
        self.db.insert("alarms", product=product, at=parts[0]["at"], text=f"{defects} of the last {len(parts)} parts have a defect")

    def judge(self, number: int, label: str, area: list[float] | None):
        """A person says what the photo really shows. It is learned later, together with the other corrections."""
        photo = self.photo(number)
        if photo["used_for"] != "line":
            raise Problem("Only photos from the line can be corrected.", 409)
        if label not in ("", "good", "defect"):
            raise Problem("Choose good or defect.")
        if area is not None:
            fine = isinstance(area, list) and len(area) == 4 and all(isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100 for value in area)
            if not fine or area[0] >= area[2] or area[1] >= area[3]:
                raise Problem("The marked box is not correct.")
            if label != "defect":
                raise Problem("Only a defect can be marked.")
        self.db.run("UPDATE photos SET label = ?, area = ? WHERE id = ?", (label, json.dumps(area), number))

    def delete_photo(self, number: int):
        photo = self.photo(number)
        first = self.db.row("SELECT COUNT(*) AS count FROM photos WHERE product = ? AND used_for = 'first'", (photo["product"],))["count"]
        if photo["used_for"] == "first" and first <= FIRST_PHOTOS:
            raise Problem(f"A product needs at least {FIRST_PHOTOS} first photos.", 409)
        self.delete_files(photo)
        self.db.run("DELETE FROM photos WHERE id = ?", (number,))
        if photo["used_for"] == "check":
            self.check_versions(photo["product"])

    def delete_files(self, photo: dict):
        remove(self.folder / "files" / photo["file"])
        remove(self.patch_file(photo["id"]))

    def forget_old(self):
        """Delete photos from the line after some days. Judged photos stay, because the next version is built from them."""
        days = self.settings.values()["keep_days"]
        limit = (datetime.now() - timedelta(days=days)).strftime(TIME)
        if days:
            for photo in self.db.rows("SELECT id, file FROM photos WHERE used_for = 'line' AND label = '' AND added_at < ? AND file != ''", (limit,)):
                self.delete_files(photo)
                self.db.run("UPDATE photos SET file = '' WHERE id = ?", (photo["id"],))

    # ---------- Versions ----------

    def memory(self, product: int) -> Memory:
        version = self.product(product)["version"]
        if self.ready.get(product, (0,))[0] != version:
            self.ready[product] = version, Memory.load(self.version_file(product, version))
        return self.ready[product][1]

    def version_file(self, product: int, number: int) -> Path:
        return self.folder / "versions" / f"{product}-{number}.npz"

    def versions(self, product: int) -> list[dict]:
        rows = self.db.rows("SELECT * FROM versions WHERE product = ? ORDER BY number", (product,))
        return [{**row, "learned": json.loads(row["learned"]), "result": json.loads(row["result"])} for row in rows]

    def judged(self, product: int) -> list[dict]:
        """Everything a version is built from."""
        rows = self.db.rows("SELECT id, used_for, label, area FROM photos WHERE product = ? AND used_for != 'check' AND label != '' ORDER BY id", (product,))
        return [{**row, "area": json.loads(row["area"])} for row in rows]

    def waiting(self, product: int) -> int:
        """How many judgements are new or changed since the version in use was built."""
        current = next((version["learned"] for version in self.versions(product) if version["number"] == self.product(product)["version"]), {})
        now = {str(photo["id"]): [photo["label"], photo["area"]] for photo in self.judged(product)}
        return sum(now.get(photo) != current.get(photo) for photo in {*now, *current})

    def learn(self, product: int) -> int:
        """Build a new version from all judged photos, measure it on the check photos and use it."""
        if not self.learning.acquire(blocking=False):
            raise Problem("Another version is being built. Please wait.", 409)
        try:
            if not self.waiting(product):
                raise Problem("There is nothing new to learn. Correct some photos first.", 409)
            judged = self.judged(product)
            memory = build([
                {"number": photo["id"], "patches": self.patches(photo["id"]), "label": photo["label"], "first": photo["used_for"] == "first", "area": area_to_patches(photo["area"], model.GRID)}
                for photo in judged
            ])
            number = max([version["number"] for version in self.versions(product)], default=0) + 1
            memory.save(self.version_file(product, number))
            learned = {photo["id"]: [photo["label"], photo["area"]] for photo in judged}
            self.db.insert(
                "versions", product=product, number=number, at=datetime.now().strftime(TIME), score_limit=round(memory.limit, 4), good_patches=len(memory.patches["good"]),
                defect_patches=len(memory.patches["defect"]), learned=json.dumps(learned), result=json.dumps(self.check(product, memory)),
            )
            self.use_version(product, number)
            for old in self.versions(product)[:-MOST_VERSIONS]:
                self.db.run("DELETE FROM versions WHERE product = ? AND number = ?", (product, old["number"]))
                remove(self.version_file(product, old["number"]))
            return number
        finally:
            self.learning.release()

    def use_version(self, product: int, number: int):
        """Also used to go back to an older version."""
        if not self.db.row("SELECT number FROM versions WHERE product = ? AND number = ?", (product, number)):
            raise Problem("There is no such version.", 404)
        self.db.run("UPDATE products SET version = ? WHERE id = ?", (number, product))

    def check(self, product: int, memory: Memory) -> dict:
        """Measure a version on the check photos."""
        scores = {"good": [], "defect": []}
        for photo in self.db.rows("SELECT id, label FROM photos WHERE product = ? AND used_for = 'check'", (product,)):
            scores[photo["label"]].append(memory.score(self.patches(photo["id"])))
        return measure(scores["good"], scores["defect"], memory.limit)

    def add_check(self, product: int, label: str, photos: list[tuple[str, Image.Image]]):
        """Add photos that are only for measuring. Then all versions are measured again, so they can be compared."""
        self.product(product)
        if label not in ("good", "defect"):
            raise Problem("Say if these photos show good parts or defects.")
        for name, photo in photos:
            self.save_photo(product, name, photo, "check", label)
        self.check_versions(product)

    def check_versions(self, product: int):
        for version in self.versions(product):
            memory = Memory.load(self.version_file(product, version["number"]))
            self.db.run("UPDATE versions SET result = ? WHERE product = ? AND number = ?", (json.dumps(self.check(product, memory)), product, version["number"]))
