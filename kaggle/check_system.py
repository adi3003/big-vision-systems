"""Check one system with real or made data and write its numbers. run_on_kaggle.py starts this once per system.

    python kaggle/check_system.py shop-analytics

It makes the samples, starts the app, sends it videos or photos like a visitor would, compares the answers with the
true ones, and takes pictures of the page. Every wrong answer is printed as: input, expected, got.
"""
import argparse
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

import made_road
import public_data

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "kaggle_output"
PORTS = {"traffic-analytics": 9101, "shop-analytics": 9102, "worksite-safety": 9103, "factory-inspection": 9104, "cross-camera-tracking": 9105}
START = datetime(2026, 12, 1, 10, 0)           # the made-up recording time of all test videos
MISSES_TO_PRINT = 15
misses, problems = [], []


# ---------- Small helpers ----------

def say(text: str):
    print(text, flush=True)


def miss(source: str, expected, got):
    """Write down a wrong answer, and print the first ones."""
    misses.append({"input": source, "expected": expected, "got": got})
    if len(misses) <= MISSES_TO_PRINT:
        say(f"MISS | input: {source} | expected: {expected} | got: {got}")
    elif len(misses) == MISSES_TO_PRINT + 1:
        say("more misses are saved in misses.json")


def share(part: int, whole: int) -> dict:
    return {"right": part, "of": whole, "percent": round(100 * part / whole, 1) if whole else None}


def middle(values) -> float | None:
    return round(float(np.median(values)), 2) if len(values) else None


def seconds_of(at: str) -> float:
    """A time from the database as seconds since the start of the test video."""
    return (datetime.strptime(at, "%Y-%m-%d %H:%M:%S") - START).total_seconds()


def overlap(a, b) -> float:
    """How much two boxes cover each other, from 0 to 1 (IoU)."""
    wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    both = max(0, wide) * max(0, high)
    return both / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both) if both else 0.0


def match_by_time(expected: list[dict], got: list[dict], seconds: float, same=lambda a, b: True) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Pair every true event with the closest found one. Every event is used once. Returns pairs, missed and extra events."""
    choices = sorted((abs(a["at"] - b["at"]), i, j) for i, a in enumerate(expected) for j, b in enumerate(got) if abs(a["at"] - b["at"]) <= seconds and same(a, b))
    pairs, used_a, used_b = [], set(), set()
    for _, i, j in choices:
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            pairs.append((expected[i], got[j]))
    return pairs, [a for i, a in enumerate(expected) if i not in used_a], [b for j, b in enumerate(got) if j not in used_b]


class App:
    """One running system. Its data goes into a temporary folder, so the repository stays clean."""

    def __init__(self, project: str):
        import httpx

        self.httpx, self.project, self.address = httpx, project, f"http://127.0.0.1:{PORTS[project]}"
        self.data = Path(tempfile.mkdtemp(prefix=f"{project}-"))

    def __enter__(self):
        self.server = subprocess.Popen([sys.executable, "main.py", "--no-browser"], cwd=ROOT / self.project, env={**os.environ, "DATA_DIR": str(self.data)})
        for _ in range(90):
            if self.server.poll() is not None:
                raise RuntimeError("the app stopped while starting. Its error is printed above.")
            try:
                self.httpx.get(f"{self.address}/api/health", timeout=2).raise_for_status()
                return self
            except self.httpx.HTTPError:
                time.sleep(1)
        raise RuntimeError("the app did not answer within 90 seconds")

    def __exit__(self, *error):
        self.server.terminate()
        try:
            self.server.wait(20)
        except subprocess.TimeoutExpired:
            self.server.kill()
        shutil.rmtree(self.data, ignore_errors=True)

    def ask(self, method: str, path: str, **options):
        reply = self.httpx.request(method, f"{self.address}/api/{path}", timeout=900, **options)
        if reply.status_code != 200:
            raise RuntimeError(f"{method} {path}: {reply.status_code}: {reply.text[:300]}")
        return reply.json()

    def rows(self, sql: str, values=()) -> list[dict]:
        """Read the database of the system directly, for details that the page does not need."""
        with sqlite3.connect(self.data / "system.db") as database:
            database.row_factory = sqlite3.Row
            return [dict(row) for row in database.execute(sql, values)]

    def add(self, camera: str, path: Path, start: datetime = START) -> int:
        with open(path, "rb") as file:
            return self.ask("POST", "videos", files={"file": (path.name, file)}, data={"camera": camera, "recorded_at": start.isoformat()})["id"]

    def wait(self, numbers: list[int]) -> list[dict]:
        """Wait until these videos are done, and show how far they are."""
        shown = time.time()
        while True:
            videos = [self.ask("GET", f"videos/{number}") for number in numbers]
            if all(video["status"] not in ("waiting", "running") for video in videos):
                break
            if time.time() - shown > 20:
                shown = time.time()
                say(", ".join(f"{video['camera']} {video['progress']:.0%}" for video in videos if video["status"] == "running"))
            time.sleep(0.5)
        for video in videos:
            if video["status"] != "done":
                raise RuntimeError(f"{video['camera']}: {video['status']}: {video['message']}")
        return videos

    def sample(self, name: str) -> list[dict]:
        return self.wait(self.ask("POST", f"samples/{name}")["videos"])


def take_pictures(app: App, steps: list[tuple]):
    """Save pictures of the page in <project>/screenshots. Every step has a name, a width and a function that uses the page."""
    if arguments.skip_screenshots:
        return
    from playwright.sync_api import sync_playwright

    folder = ROOT / app.project / "screenshots"
    folder.mkdir(exist_ok=True)
    with sync_playwright() as player:
        browser = player.chromium.launch()
        for name, width, action in steps:
            page, errors = browser.new_page(viewport={"width": width, "height": 860}), []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" and "favicon" not in str(message.location) else None)
            try:
                page.goto(app.address)
                page.wait_for_selector("#tabs button")
                action(page)
                page.wait_for_timeout(1500)
                page.screenshot(path=str(folder / f"{name}.png"), full_page=True)
                wide = page.evaluate("document.documentElement.scrollWidth")
                if wide > width + 1:
                    problems.append(f"page {name}: it is {wide} pixels wide on a screen of {width}")
                if "error" in (page.locator("#status").get_attribute("class") or ""):
                    problems.append(f"page {name}: it shows the message: {page.locator('#status').inner_text()}")
            except Exception as error:
                problems.append(f"page {name}: {type(error).__name__}: {str(error)[:300]}")
                page.screenshot(path=str(OUTPUT / f"failed-{app.project}-{name}.png"))
            if errors:
                problems.append(f"page {name}: errors in the browser: {errors[:3]}")
            page.close()
        browser.close()


def open_tab(name: str, wait_for: str = ""):
    def action(page):
        page.click(f"#tab-{name}")
        if wait_for:
            page.wait_for_selector(wait_for, timeout=20_000)
    return action


def open_video(page):
    """Open the newest finished video and jump into its middle, so the picture shows something."""
    page.click("#videos-list .item")
    page.wait_for_selector("#video-result video", timeout=20_000)
    page.evaluate("""async () => {
        const v = document.querySelector('#video-result video');
        const wait = (name) => new Promise((good, bad) => { v.addEventListener(name, good, { once: true }); setTimeout(() => bad(new Error('the video does not load')), 15000); });
        if (v.readyState < 1) await wait('loadedmetadata');
        v.currentTime = Number.isFinite(v.duration) ? v.duration / 2 : 5;
        await wait('seeked');
    }""")


def sample_folder(project: str) -> Path:
    folder = ROOT / project / "samples"
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():
        old.unlink()
    return folder


def write_sample(folder: Path, name: str, title: str, videos: list[dict], expected: dict, source: str):
    """`source` says where the pictures come from and what was changed, as the licence asks."""
    for video in videos:
        video["recorded_at"] = START.isoformat()
    (folder / f"{name}.json").write_text(json.dumps({"title": title, "videos": videos, "expected": expected, "source": source}, indent=1), encoding="utf-8")


# ---------- Traffic analytics ----------

ROAD_SOURCE = "Made from cars of person-bicycle-car-detection.mp4, https://github.com/intel-iot-devkit/sample-videos (CC BY 4.0). Changed: cars cut out, moved, enlarged, with invented plates."
CROSSING_SOURCE = "Intersection Monitoring, J. Godoy et al., https://zenodo.org/records/7727882 (CC BY 4.0). Changed: straightened, every second picture, compressed."


def check_made_road(app: App, truth: list[dict]) -> dict:
    app.ask("PUT", "settings", json={"keep_plates": "full"})
    video = app.sample("made-road")[0]
    say(f"made road: {video['result']}")
    got = [{**row, "at": row["seconds"]} for row in app.rows("SELECT * FROM vehicles WHERE video = ? ORDER BY seconds", (video["id"],))]
    pairs, missed, extra = match_by_time(truth, got, 1.5, lambda a, b: a["direction"] == b["direction"])
    for car in missed:
        miss(f"made road, car at {car['at']} s", f"{car['direction']}, {car['kmh']} km/h", "not counted")
    for car in extra:
        miss(f"made road, {car['at']} s", "no car", f"{car['type']} {car['direction']}")
    errors = [abs(b["kmh"] - a["kmh"]) for a, b in pairs if b["kmh"]]
    right = 0
    for a, b in pairs:
        right += a["plate"] == b["plate"]
        if a["plate"] != b["plate"]:
            miss(f"plate of the car at {a['at']} s", a["plate"], b["plate"] or "nothing")
        if b["kmh"] and abs(b["kmh"] - a["kmh"]) > 5:
            miss(f"speed of the car at {a['at']} s", a["kmh"], round(b["kmh"], 1))
    return {
        "counted": share(len(pairs), len(truth)), "counted_too_often": len(extra), "seconds_needed": video["result"]["seconds_needed"],
        "speed": {"cars": len(errors), "median_error_kmh": middle(errors), "largest_error_kmh": round(max(errors, default=0), 1)},
        "plates": share(right, len(truth)), "plates_on": video["result"]["plates_on"],
    }


def check_crossing(passes: list[dict], setup: dict) -> dict:
    """Compare the speed with the GPS of the car, picture by picture. The code of the system is used without the web part."""
    from pipeline import SETTINGS, RoadWatcher
    from shared.models import VEHICLES, Tracker

    defaults = {setting.name: setting.default for setting in SETTINGS}
    errors, moments, by_pass = [], 0, []
    for number, one in enumerate(passes, 1):
        watcher = RoadWatcher(setup, 1280, 720, Tracker(defaults["model"], VEHICLES, confidence=defaults["confidence"], size=defaults["size"]))
        times = [point[0] for point in one["track"]]
        first, here = one["pictures"][0][0], []
        for clock, path in one["pictures"]:
            seen = watcher.next(clock - first, public_data.straight(path))
            if not times[0] <= clock <= times[-1]:
                continue
            east, north, kmh = (float(np.interp(clock, times, [point[column] for point in one["track"]])) for column in (1, 2, 3))
            x, y, _ = public_data.road_to_picture(east, north)
            around = [item for item in seen if item["box"][0] - 15 <= x <= item["box"][2] + 15 and item["box"][1] - 15 <= y <= item["box"][3] + 15]
            car = min(around, key=lambda item: abs((item["box"][0] + item["box"][2]) / 2 - x), default=None)
            moments += 1
            if car and car["kmh"] is not None:
                last_second = [point[3] for point in one["track"] if clock - 1 <= point[0] <= clock]
                here.append((car["kmh"], statistics.fmean(last_second)))
        errors += [abs(measured - true) for measured, true in here]
        if here:
            measured, true = (statistics.median(values) for values in zip(*here))
            by_pass.append({"measured": round(measured, 1), "gps": round(true, 1), "moments": len(here)})
            if abs(measured - true) > 5:
                miss(f"real crossing, pass {number}", f"{true:.1f} km/h (GPS)", f"{measured:.1f} km/h")
        say(f"real crossing: pass {number} of {len(passes)}: {by_pass[-1] if here else 'the car was not measured'}")
    return {
        "passes": len(passes), "moments_with_gps": moments, "moments_measured": len(errors), "median_error_kmh": middle(errors),
        "90_percent_below_kmh": round(float(np.percentile(errors, 90)), 1) if errors else None, "within_5_kmh": share(sum(error <= 5 for error in errors), len(errors)), "by_pass": by_pass,
    }


def check_traffic() -> dict:
    folder = sample_folder("traffic-analytics")
    draft = public_data.DATA / "draft.webm"
    truth = made_road.make_road(public_data.fetch(public_data.CARS, "cars.mp4"), draft, cars_per_lane=5 if arguments.quick else 14)
    public_data.compress(draft, folder / "made-road.mp4", 22)
    write_sample(folder, "made-road", "Try it with a made road (plates and speed)", [{"camera": "Made road", "video": "made-road.mp4", "setup": made_road.SETUP}],
                 {"vehicles": len(truth), "plates": [car["plate"] for car in truth], "cars": truth}, ROAD_SOURCE)
    points = [[5, 92], [95, 92], [85, 42], [15, 42]]
    setup = {"line": [[2, 60], [98, 60]], "road": points, "metres": [public_data.picture_to_road(x * 12.8, y * 7.2) for x, y in points]}
    say(f"made road is ready: {len(truth)} cars. Loading the real crossing")
    passes = public_data.load_crossing()
    crosses = [one for one in passes if (lambda ys: min(ys) < 390 and max(ys) > 475)([public_data.road_to_picture(*point[1:3])[1] for point in one["track"]])]      # its line is at 432
    longest = max(crosses or passes, key=lambda one: len(one["pictures"]))
    public_data.write_webm(draft, (public_data.straight(path) for _, path in longest["pictures"]), 12.5)
    public_data.compress(draft, folder / "crossing.mp4")
    write_sample(folder, "crossing", "Try it with a real crossing", [{"camera": "Crossing", "video": "crossing.mp4", "setup": setup}], {"vehicles": 1}, CROSSING_SOURCE)
    result = {"real_crossing": check_crossing(passes[:2] if arguments.quick else passes, setup)}
    with App("traffic-analytics") as app:
        result["made_road"] = check_made_road(app, truth)
        app.ask("PUT", "settings", json={"limit_kmh": 40, "tolerance_kmh": 3, "watch_list": truth[2]["plate"]})
        crossing = app.sample("crossing")[0]
        app.sample("made-road")
        # The number of vehicles that really cross the line is not written anywhere, so the test only checks that it stays the same.
        write_sample(folder, "crossing", "Try it with a real crossing", [{"camera": "Crossing", "video": "crossing.mp4", "setup": setup}], {"vehicles": crossing["result"]["vehicles"]}, CROSSING_SOURCE)
        take_pictures(app, [
            ("start", 1180, open_video), ("history", 1180, open_tab("history", "#history svg")), ("alerts", 1180, open_tab("alerts", "#event-count")),
            ("camera", 1180, open_tab("cameras", "#camera-form:not([hidden])")), ("settings", 1180, open_tab("settings", ".setting")), ("phone", 390, open_video),
        ])
    return result


# ---------- Shop analytics ----------

SHOP_CAMERAS = [635, 637, 639, 641, 643, 645]
NVIDIA_2024 = "NVIDIA PhysicalAI-SmartSpaces, MTMC_Tracking_2024, https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces (CC BY 4.0). Made with a 3D program. Changed: cut, made smaller."
NVIDIA_2026 = NVIDIA_2024.replace("MTMC_Tracking_2024", "MTMC_Tracking_2026")


def true_shop(frames: dict[int, list[dict]], setup: dict, seconds: int, step: int = 3):
    """What the rules of the system say when they get the true boxes instead of the boxes of the model."""
    from pipeline import ShopWatcher

    watcher, door, waits = ShopWatcher(setup, 1920, 1080), [], []
    for frame in range(0, 30 * seconds, step):
        news = watcher.next(frame / 30, frames.get(frame, []))
        door += [{"at": frame / 30, "direction": direction} for direction in news["door"]]
        waits += news["waits"]
    return door, waits + watcher.queue.end(), watcher.floor.cells()


def choose_setup(frames: dict[int, list[dict]], seconds: int) -> dict:
    """The videos have no door and no queue. So take the line that most people cross, and the area where most people stand."""
    large = {frame: [person for person in people if person["box"][3] - person["box"][1] >= 120] for frame, people in frames.items()}
    lines = [[[0, y], [100, y]] for y in range(45, 90, 5)] + [[[x, 0], [x, 100]] for x in range(15, 90, 5)]
    areas = [[[x, y], [x + 25, y], [x + 25, y + 25], [x, y + 25]] for x in range(0, 80, 15) for y in (30, 45, 60, 75)]
    door = max(lines, key=lambda line: len(true_shop(large, {"door": line, "inside": "B", "queue": []}, seconds, 10)[0]))
    # A person who only walks through is in the area for 3 seconds. Look for the area with the most time.
    queue = max(areas, key=lambda area: sum(wait["seconds"] for wait in true_shop(large, {"door": [[0, 0], [100, 0]], "inside": "B", "queue": area}, seconds, 10)[1]))
    return {"door": door, "inside": "B", "queue": queue}


def check_shop() -> dict:
    seconds = 60 if arguments.quick else 150
    labels = public_data.load_labels_2024("test/scene_071", seconds)
    cameras = []
    for number in SHOP_CAMERAS[:2] if arguments.quick else SHOP_CAMERAS:
        one = public_data.load_camera_2024("test/scene_071", number, seconds)
        one["setup"] = choose_setup(labels[number], seconds)
        one["door"], one["waits"], one["floor"] = true_shop(labels[number], one["setup"], seconds)
        cameras.append(one)
        say(f"camera {number}: {len(one['door'])} people cross the line, {len(one['waits'])} people stay in the area")
    folder = sample_folder("shop-analytics")
    found, all_doors, extra_doors, waits_found, all_waits, extra_waits, wait_errors, heat = 0, 0, 0, 0, 0, 0, [], []
    with App("shop-analytics") as app:
        app.ask("PUT", "settings", json={"save_video": False})
        for one in cameras:
            name = f"Camera {one['camera']}"
            app.ask("PUT", f"cameras/{name}", json=one["setup"])
            number = app.add(name, one["video"])
            app.wait([number])
            door = [{"at": seconds_of(row["at"]), "direction": row["direction"]} for row in app.rows("SELECT * FROM visits WHERE video = ?", (number,))]
            pairs, missed, extra = match_by_time(one["door"], door, 2, lambda a, b: a["direction"] == b["direction"])
            found, all_doors, extra_doors = found + len(pairs), all_doors + len(one["door"]), extra_doors + len(extra)
            one["agree"] = len(pairs) / max(1, len(one["door"]) + len(extra))
            for event in missed:
                miss(f"{name}, {event['at']:.1f} s", f"one person goes {event['direction']}", "nothing")
            for event in extra:
                miss(f"{name}, {event['at']:.1f} s", "nothing", f"one person goes {event['direction']}")
            true_waits = [{"at": wait["start"] + wait["seconds"] / 2, **wait} for wait in one["waits"]]
            got_waits = [{"at": seconds_of(row["at"]) + row["seconds"] / 2, "start": seconds_of(row["at"]), "seconds": row["seconds"]} for row in app.rows("SELECT * FROM waits WHERE video = ?", (number,))]
            together = lambda a, b: min(a["start"] + a["seconds"], b["start"] + b["seconds"]) - max(a["start"], b["start"]) > 0.5 * max(a["seconds"], b["seconds"])
            pairs, missed, extra = match_by_time(true_waits, got_waits, seconds, together)
            waits_found, all_waits, extra_waits = waits_found + len(pairs), all_waits + len(true_waits), extra_waits + len(extra)
            wait_errors += [abs(a["seconds"] - b["seconds"]) for a, b in pairs]
            for wait in missed:
                miss(f"{name}, wait from {wait['start']:.1f} s", f"{wait['seconds']} s", "nothing similar")
            cells = json.loads(app.rows("SELECT cells FROM floors WHERE video = ?", (number,))[0]["cells"])
            heat.append(float(np.nan_to_num(np.corrcoef(np.ravel(cells["all"]), np.ravel(one["floor"]["all"]))[0, 1])))
            say(f"{name}: door {len(door)} of {len(one['door'])}, waits {len(got_waits)} of {len(true_waits)}, heat map agrees {heat[-1]:.2f}")
        # The sample comes from the camera that works best, among those with enough people at the line. The README says so.
        best = max([one for one in cameras if len(one["door"]) >= 20] or cameras, key=lambda one: one["agree"])
        start = max(range(0, seconds - 40, 5), key=lambda second: sum(second <= event["at"] < second + 40 for event in best["door"]))
        public_data.small_clip(best["video"], folder / "shop.mp4", start, 40)
        write_sample(folder, "shop", "Try it with a supermarket", [{"camera": "Supermarket", "video": "shop.mp4", "setup": best["setup"]}],
                     {"crossings": sum(start <= event["at"] < start + 40 for event in best["door"])}, NVIDIA_2024)
        app.ask("PUT", "settings", json={"save_video": True, "queue_people": 2, "queue_seconds": 3, "wait_seconds": 15})
        app.sample("shop")
        take_pictures(app, [
            ("start", 1180, open_video), ("history", 1180, show_heat), ("alerts", 1180, open_tab("alerts", "#event-count")),
            ("camera", 1180, open_tab("cameras", "#camera-form:not([hidden])")), ("phone", 390, open_video),
        ])
    return {
        "cameras": len(cameras), "minutes": round(len(cameras) * seconds / 60, 1), "door": share(found, all_doors), "door_too_often": extra_doors,
        "waits": share(waits_found, all_waits), "waits_too_often": extra_waits, "median_wait_error_seconds": middle(wait_errors), "heat_map_agreement": middle(heat),
    }


def show_heat(page):
    open_tab("history", "#history svg")(page)
    page.select_option("#filters select", "Supermarket")
    page.wait_for_selector("#heat-map canvas", timeout=20_000)


# ---------- Worksite safety ----------

def true_zone(frames: dict[int, list[dict]], zone, seconds: int, settings: dict) -> list[dict]:
    """The alerts that the rules give for the true boxes."""
    from rules import in_zone
    from shared.alerts import Watch
    from shared.geometry import to_pixels

    watch, alerts, area = Watch(settings["zone_seconds"], gap=settings["again_seconds"]), [], to_pixels(zone, 1920, 1080)
    for frame in range(0, 30 * seconds, 5):
        people = [thing for thing in frames.get(frame, []) if thing["label"] == "person"]
        alerts += [{"at": case["start"], "person": case["key"]} for case in watch.update(frame / 30, in_zone(people, area))]
    return alerts


def true_people(camera: dict, frame: int) -> list[int]:
    """Who is in the danger zone in this frame."""
    from rules import in_zone
    from shared.geometry import to_pixels

    return in_zone([thing for thing in camera["frames"].get(frame, []) if thing["label"] == "person"], to_pixels(camera["setup"]["zone"], 1920, 1080))


def check_distances(camera: dict, setup: dict, seconds: int, settings: dict) -> list[tuple[float, float]]:
    """Measured and true distance in metres between people and machines, twice per second."""
    from pipeline import FINDER, SiteWatcher, machine_words
    from shared.models import Tracker

    tracker = Tracker(FINDER, words=["person", *machine_words(settings["machine_words"])], confidence=settings["confidence"], size=settings["size"])
    watcher, pairs = SiteWatcher(setup, settings, 1920, 1080, tracker), []
    video = cv2.VideoCapture(str(camera["video"]))
    for frame in range(30 * seconds):
        if not video.grab():
            break
        if frame % 5:
            continue
        now, true = watcher.next(frame / 30, video.retrieve()[1]), camera["frames"].get(frame, [])
        if frame % 15:                         # the tracker needs more pictures than we compare
            continue

        def owner(box, people: bool):
            fitting = [(overlap(box, thing["box"]), number) for number, thing in enumerate(true) if (thing["label"] == "person") == people]
            best = max(fitting, default=(0, 0))
            return true[best[1]] if best[0] >= 0.5 else None

        people = {person["id"]: owner(person["box"], True) for person in now["people"]}
        machines = {machine["id"]: owner(machine["box"], False) for machine in now["machines"]}
        for pair in now["pairs"]:
            person, machine = people[pair["person"]], machines[pair["machine"]]
            if person and machine:
                pairs.append((pair["metres"], float(np.hypot(person["place"][0] - machine["place"][0], person["place"][1] - machine["place"][1]))))
    video.release()
    return pairs


def check_worksite() -> dict:
    from pipeline import SETTINGS

    seconds = 60 if arguments.quick else 180
    settings = {setting.name: setting.default for setting in SETTINGS}
    cameras = public_data.load_warehouse("train/Warehouse_018", [0, 1, 2], seconds)
    machines = len(cameras)
    if not arguments.quick:
        cameras += public_data.load_warehouse("val/Warehouse_022", [0, 1, 2, 3], seconds)
    zones = [[[x, y], [x + 30, y], [x + 30, y + 25], [x, y + 25]] for x in range(0, 75, 10) for y in (35, 45, 55, 65, 75)]
    for one in cameras:
        zone = max(zones, key=lambda area: len(true_zone(one["frames"], area, seconds, settings)))
        floor = public_data.floor_points(one["homography"])
        one["setup"] = {"zone": zone, "ground": floor["points"], "metres": floor["metres"]}
        one["alerts"] = true_zone(one["frames"], zone, seconds, settings)
        say(f"{one['camera']}: people enter the area {len(one['alerts'])} times")
    folder = sample_folder("worksite-safety")
    best = max(cameras[:machines], key=lambda one: len(one["alerts"]))
    start = max(0, min(seconds - 40, best["alerts"][0]["at"] - 6)) if best["alerts"] else 0
    public_data.small_clip(best["video"], folder / "warehouse.mp4", start, 40)
    inside = sum(bool(true_people(best, int(30 * second))) for second in range(int(start), int(start) + 40))
    write_sample(folder, "warehouse", "Try it with a warehouse", [{"camera": "Loading area", "video": "warehouse.mp4", "setup": best["setup"]}], {"in_zone_seconds": inside}, NVIDIA_2026)

    distances = []
    for one in cameras[:machines]:
        found = check_distances(one, one["setup"], seconds, settings)
        distances += found
        say(f"{one['camera']}: {len(found)} distances measured, median error {middle([abs(a - b) for a, b in found])} m")
    right, everything, too_many, kinds = 0, 0, 0, {}
    with App("worksite-safety") as app:
        app.ask("PUT", "settings", json={"save_video": False})
        for one in cameras:
            app.ask("PUT", f"cameras/{one['camera']}", json=one["setup"])
            number = app.add(one["camera"], one["video"])
            video = app.wait([number])[0]
            got = [{"at": row["seconds"]} for row in app.rows("SELECT seconds FROM events WHERE video = ? AND kind = 'danger zone'", (number,))]
            pairs, missed, extra = match_by_time(one["alerts"], got, 3)
            right, everything, too_many = right + len(pairs), everything + len(one["alerts"]), too_many + len(extra)
            for alert in missed:
                miss(f"{one['camera']}, {alert['at']:.1f} s", "alert: person in the danger zone", "nothing")
            for alert in extra:
                miss(f"{one['camera']}, {alert['at']:.1f} s", "no alert", "alert: person in the danger zone")
            for kind, count in video["result"]["alerts"].items():
                kinds[kind] = kinds.get(kind, 0) + count
            say(f"{one['camera']}: {len(got)} alerts for {len(one['alerts'])} entries")
        app.ask("PUT", "settings", json={"save_video": True, "machine_moving": False, "machine_metres": 4})
        gear_on = app.sample("warehouse")[0]["result"]["gear_on"]
        for event in app.rows("SELECT id FROM events ORDER BY id DESC LIMIT 3"):
            app.ask("PATCH", f"events/{event['id']}", json={"state": "confirmed"})
        take_pictures(app, [
            ("start", 1180, open_video), ("alerts", 1180, open_tab("alerts", "#event-count")), ("report", 1180, open_tab("history", "#history svg")),
            ("camera", 1180, open_tab("cameras", "#camera-form:not([hidden])")), ("phone", 390, open_video),
        ])
    errors, near = [abs(a - b) for a, b in distances], [abs(a - b) for a, b in distances if b < 6]
    return {
        "cameras": len(cameras), "minutes": round(len(cameras) * seconds / 60, 1), "zone_alerts": share(right, everything), "zone_alerts_too_many": too_many, "all_alerts": kinds, "gear_on": gear_on,
        "distance": {"measured": len(errors), "median_error_metres": middle(errors), "closer_than_6_metres": len(near), "median_error_there": middle(near)},
    }


# ---------- Factory inspection ----------

PRODUCTS = {"pcb1": "Circuit board", "cashew": "Cashew nut", "macaroni2": "Macaroni", "capsules": "Capsules", "candle": "Candles"}
VISA_SOURCE = "VisA, Amazon, https://github.com/amazon-science/spot-diff (CC BY 4.0). Changed: made smaller."


def photo_files(photos: list[tuple[str, bytes]]) -> list[tuple]:
    return [("files", photo) for photo in photos]


def make_factory_sample(photos: dict):
    folder = sample_folder("factory-inspection")

    def save(name: str, photo: tuple[str, bytes]) -> str:
        picture = cv2.imdecode(np.frombuffer(photo[1], np.uint8), cv2.IMREAD_COLOR)
        scale = 640 / picture.shape[1]
        cv2.imwrite(str(folder / name), cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 88])
        return name

    good, defect = photos["good"], photos["defect"]
    sample = {
        "title": "Try it with circuit boards", "product": "Circuit board (sample)", "source": VISA_SOURCE,
        "first": [save(f"first-{number}.jpg", photo) for number, photo in enumerate(good[:8], 1)],
        "check": {"good": [save(f"check-good-{number}.jpg", photo) for number, photo in enumerate(good[8:16], 1)], "defect": [save(f"check-defect-{number}.jpg", photo) for number, photo in enumerate(defect[:8], 1)]},
        "line": [save(f"line-{number}-{label}.jpg", photo) for number, (label, photo) in enumerate([("good", good[16]), ("defect", defect[8]), ("defect", defect[9]), ("good", good[17]), ("defect", defect[10]), ("good", good[18])], 1)],
    }
    (folder / "circuit-board.json").write_text(json.dumps(sample, indent=1), encoding="utf-8")


def check_product(app: App, name: str, photos: dict) -> list[dict]:
    """10 good photos to start. Then two rounds: 20 parts come along the line, a person corrects them, the system learns."""
    good, defect = photos["good"], photos["defect"]
    product = app.ask("POST", "products", data={"name": name}, files=photo_files(good[:10]))["id"]
    for label, group in (("good", good[30:]), ("defect", defect[20:])):
        app.ask("POST", f"products/{product}/check", data={"label": label}, files=photo_files(group))
    for start in (0, 10):
        for label, group in (("good", good[10 + start:20 + start]), ("defect", defect[start:10 + start])):
            for photo in group:
                part = app.ask("POST", f"products/{product}/inspect", files={"file": photo})
                app.ask("PATCH", f"photos/{part['id']}", json={"label": label})
        app.ask("POST", f"products/{product}/learn")
    versions = app.ask("GET", f"products/{product}")["versions"]
    for version in versions:
        result = version["result"]
        say(f"{name}, version {version['number']}: missed {result['missed']} of {result['defect']}, false alarms {result['false_alarms']} of {result['good']}, ranking {result['ranking']}")
    for photo in app.ask("GET", f"products/{product}/photos?used_for=check&limit=1000"):
        now = app.ask("GET", f"photos/{photo['id']}")["now"]["verdict"]
        if now != photo["label"]:
            miss(f"{name}: {photo['name']}", photo["label"], now)
    return [version["result"] for version in versions]


def check_factory() -> dict:
    names = list(PRODUCTS)[:1] if arguments.quick else list(PRODUCTS)
    photos = public_data.load_visa(names, good=60, defect=50)
    make_factory_sample(photos["pcb1"])
    rounds = []
    with App("factory-inspection") as app:
        for name in names:
            rounds.append(check_product(app, PRODUCTS[name], photos[name]))
        clock = time.time()
        part = photos["pcb1"]["good"][0]
        number = app.ask("GET", "start")["products"][0]["id"]
        for _ in range(5):
            app.ask("POST", f"products/{number}/inspect", files={"file": part})
        per_photo = round((time.time() - clock) / 5, 2)
        app.ask("POST", "samples/circuit-board")

        def open_part(page):
            page.select_option("#product", label="Circuit board (sample)")
            page.wait_for_timeout(1500)
            page.select_option("#show", "verdict=defect")
            page.wait_for_timeout(800)
            if not page.locator(".part").count():          # no part was judged as a defect: show any part
                page.select_option("#show", "")
                page.wait_for_timeout(800)
            page.click(".part")
            page.wait_for_selector("#part:not([hidden])")

        def open_versions(page):
            page.select_option("#product", label="Circuit board")
            page.wait_for_timeout(1500)
            open_tab("versions", "#versions svg")(page)

        take_pictures(app, [
            ("start", 1180, open_part), ("versions", 1180, open_versions), ("history", 1180, open_tab("history", "#history svg")), ("products", 1180, open_tab("products", "#product-table table")), ("phone", 390, open_part),
        ])
    steps = []
    for number, name in enumerate(["10 good photos", "after 20 corrections", "after 40 corrections"]):
        results = [one[number] for one in rounds]
        steps.append({
            "learned_from": name, "defects_found": share(sum(result["defect"] - result["missed"] for result in results), sum(result["defect"] for result in results)),
            "false_alarms": share(sum(result["false_alarms"] for result in results), sum(result["good"] for result in results)), "ranking": round(statistics.fmean(result["ranking"] for result in results), 3),
        })
    return {"products": len(rounds), "check_photos": steps[0]["defects_found"]["of"] + steps[0]["false_alarms"]["of"], "steps": steps, "seconds_per_photo": per_photo,
            "by_product": {PRODUCTS[name]: one for name, one in zip(names, rounds)}}


# ---------- Cross-camera tracking ----------

CHOOSE_ON, TEST_ON = "val/scene_041", ["test/scene_061", "test/scene_071"]


def choose_cameras(labels: dict, count: int, seconds: int) -> list[int]:
    """The cameras that see many of the same people."""
    seen = {}
    for camera, frames in labels.items():
        times = {}
        for frame in range(0, 30 * seconds, 15):
            for person in frames.get(frame, []):
                if person["box"][3] - person["box"][1] >= 150:
                    times[person["id"]] = times.get(person["id"], 0) + 1
        seen[camera] = {person for person, number in times.items() if number >= 4}
    chosen = [max(seen, key=lambda camera: len(seen[camera]))]
    while len(chosen) < min(count, len(seen)):
        known = set().union(*(seen[camera] for camera in chosen))
        chosen.append(max((camera for camera in seen if camera not in chosen), key=lambda camera: (len(seen[camera] & known), len(seen[camera]))))
    return sorted(chosen)


def true_person(looks: list, frames: dict, step: int) -> dict[int, int]:
    """Which true person every number of the tracker is: the one that it covered most often."""
    votes = {}
    for place, people in enumerate(looks):
        true = frames.get(place * step, [])
        for person in people:
            best = max(((overlap(person["box"], other["box"]), other["id"]) for other in true), default=(0, None))
            if best[0] >= 0.5:
                mine = votes.setdefault(person["id"], {})
                mine[best[1]] = mine.get(best[1], 0) + 1
    return {number: max(mine, key=mine.get) for number, mine in votes.items() if max(mine.values()) >= 3}


def follow_scene(scene: str, count: int, seconds: int, settings: dict) -> tuple[list[dict], list[dict]]:
    """Follow the people in some cameras of one scene with the code of the system. Every walk also gets its true person."""
    import model
    import pipeline
    from floor import read_setup
    from shared.geometry import make_ground
    from shared.models import PEOPLE, Tracker
    from shared.video import video_info

    labels = public_data.load_labels_2024(scene, seconds)
    labels.pop(649, None)                      # this video cannot be read
    cameras, walks = [], []
    for camera in choose_cameras(labels, count, seconds):
        one = public_data.load_camera_2024(scene, camera, seconds)
        floor = public_data.floor_points(one["homography"])
        one["setup"] = {"floor": floor["points"], "metres": floor["metres"]}
        cameras.append(one)
        info = video_info(one["video"], settings["looks"])
        run = SimpleNamespace(start=START, path=one["video"], progress=lambda part: None)
        tracker = Tracker(settings["model"], PEOPLE, confidence=settings["confidence"], size=settings["size"])
        found, looks, pictures = pipeline.follow(run, info, tracker, make_ground(read_setup(one["setup"]), "floor", 1920, 1080))
        truth = true_person(looks, labels[camera], info["step"])
        before = len(walks)
        for number, walk in found.items():
            best = pictures.best(number)
            if best and number in truth and walk["end"] - walk["start"] >= settings["shortest"]:
                walks.append({"id": len(walks) + 1, "camera": str(camera), **walk, "vector": model.describe(best), "true": truth[number]})
        say(f"{scene}, camera {camera}: {len(walks) - before} walks")
    return cameras, walks


def judge_groups(walks: list[dict], groups: list[list[int]]) -> dict:
    """Look at all pairs of walks from different cameras: is it said that they are one person, and are they?"""
    said, true = set(), set()
    for members in groups:
        said |= {(a, b) for a in members for b in members if a < b and walks[a]["camera"] != walks[b]["camera"]}
    for a in range(len(walks)):
        true |= {(a, b) for b in range(a + 1, len(walks)) if walks[a]["true"] == walks[b]["true"] and walks[a]["camera"] != walks[b]["camera"]}
    both = len(said & true)
    precision, recall = both / len(said) if said else 0.0, both / len(true) if true else 0.0
    return {
        "pairs": len(true), "joined_pairs_right": round(precision, 3), "true_pairs_found": round(recall, 3), "f1": round(2 * precision * recall / (precision + recall), 3) if both else 0.0,
        "people_found": len(groups), "people_true": len({walk["true"] for walk in walks}),
    }


def first_match(walks: list[dict]) -> dict:
    """For every walk: does the most similar walk of another camera belong to the same person?"""
    right = asked = 0
    for walk in walks:
        others = [other for other in walks if other["camera"] != walk["camera"]]
        if any(other["true"] == walk["true"] for other in others):
            asked += 1
            right += max(others, key=lambda other: float(np.dot(walk["vector"], other["vector"])))["true"] == walk["true"]
    return share(right, asked)


def check_cross_camera() -> dict:
    import linking
    from pipeline import SETTINGS

    seconds, count = (45, 2) if arguments.quick else (100, 4)
    settings = {setting.name: setting.default for setting in SETTINGS}
    _, walks = follow_scene(CHOOSE_ON, count, seconds, settings)
    flat = [{**walk, "path": {}} for walk in walks]                                          # most users have no floor plan
    limits = [round(0.40 + 0.02 * step, 2) for step in range(28)]
    tried = {limit: judge_groups(flat, linking.group(flat, limit)) for limit in limits}
    limit = max(limits, key=lambda one: tried[one]["f1"])
    say(f"{CHOOSE_ON}: the best limit is {limit}: {tried[limit]}")
    (ROOT / "cross-camera-tracking/limit.json").write_text(json.dumps({"limit": limit, "chosen_on": f"NVIDIA PhysicalAI-SmartSpaces, MTMC_Tracking_2024/{CHOOSE_ON}"}), encoding="utf-8")
    result, clips = {"limit": limit, "chosen_on": CHOOSE_ON, "on_that_scene": tried[limit], "test": {}}, None
    for scene in TEST_ON[:1] if arguments.quick else TEST_ON:
        cameras, walks = follow_scene(scene, count, seconds, settings)
        flat = [{**walk, "path": {}} for walk in walks]
        groups = linking.group(flat, limit)
        with_plan = linking.group(walks, limit)
        result["test"][scene] = {"cameras": len(cameras), "walks": len(walks), "most_similar_is_right": first_match(walks), "without_floor_plan": judge_groups(flat, groups), "with_floor_plan": judge_groups(walks, with_plan)}
        for members in with_plan:
            people = {walks[member]["true"] for member in members}
            if len(people) > 1:
                miss(f"{scene}: walks {[(walks[member]['camera'], round(walks[member]['start'] % 1000)) for member in members]}", "one person", f"{len(people)} people joined")
        say(f"{scene}: {json.dumps(result['test'][scene])}")
        clips = clips or (cameras, walks)

    cameras, walks = clips
    shared_people = lambda pair: len({walk["true"] for walk in walks if walk["camera"] == str(pair[0]["camera"])} & {walk["true"] for walk in walks if walk["camera"] == str(pair[1]["camera"])})
    pair = max(((a, b) for i, a in enumerate(cameras) for b in cameras[i + 1:]), key=shared_people)
    folder = sample_folder("cross-camera-tracking")
    for number, one in enumerate(pair, 1):
        public_data.small_clip(one["video"], folder / f"camera-{number}.mp4", 0, 40)
    clock = (START - datetime(1970, 1, 1)).total_seconds()
    here = {walk["true"] for walk in walks if walk["camera"] in {str(one["camera"]) for one in pair} and walk["start"] < clock + 39}
    write_sample(folder, "two-cameras", "Try it with two cameras", [{"camera": f"Camera {number}", "video": f"camera-{number}.mp4", "setup": one["setup"]} for number, one in enumerate(pair, 1)],
                 {"people": len(here)}, NVIDIA_2024)
    with App("cross-camera-tracking") as app:
        videos = app.sample("two-cameras")
        people = app.ask("GET", "people")
        result["sample"] = {"people_true": len(here), "people_found": len(people), "seconds_needed": [video["result"]["seconds_needed"] for video in videos]}

        def open_first_person(page):
            open_tab("history", "#people .item")(page)
            page.click("#people .item")
            page.wait_for_selector("#person:not([hidden]) .walk", timeout=20_000)

        take_pictures(app, [
            ("start", 1180, open_first_person), ("video", 1180, open_video), ("report", 1180, open_tab("report", "#report svg")), ("camera", 1180, open_tab("cameras", "#camera-form:not([hidden])")), ("phone", 390, open_first_person),
        ])
    return result


CHECKS = {"traffic-analytics": check_traffic, "shop-analytics": check_shop, "worksite-safety": check_worksite, "factory-inspection": check_factory, "cross-camera-tracking": check_cross_camera}


def main():
    project, started, result = arguments.project, time.time(), {}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="check-")
    sys.path[:0] = [str(ROOT / project), str(ROOT)]                  # the modules of this system and the shared part
    try:
        result = CHECKS[project]()
    except Exception as error:
        traceback.print_exc()
        problems.append(f"{type(error).__name__}: {error}")
    result["minutes_needed"] = round((time.time() - started) / 60, 1)
    (OUTPUT / f"{project}.json").write_text(json.dumps({"result": result, "misses": misses, "problems": problems}, indent=1), encoding="utf-8")
    say(f"finished with {len(misses)} misses and {len(problems)} problems after {result['minutes_needed']} minutes")
    for problem in problems:
        say(f"PROBLEM: {problem}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", choices=list(CHECKS))
    parser.add_argument("--quick", action="store_true", help="a short trial with less data. Do not publish its numbers")
    parser.add_argument("--skip-screenshots", action="store_true")
    arguments = parser.parse_args()
    main()
