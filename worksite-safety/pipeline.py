"""Watch one worksite video, check the safety rules and save an alert with a picture for every case."""
import json

import model
from rules import Distances, hide_heads, in_zone, missing_gear, read_setup, too_close
from shared.alerts import Watch
from shared.geometry import make_ground, to_pixels
from shared.jobs import Run
from shared.models import Tracker
from shared.settings import CONFIDENCE, Setting
from shared.video import RED, draw_box, draw_shape, draw_title, read_frames, video_info

FINDER = "yoloe-26s-seg.pt"          # finds things from words, so machines need no training
SETTINGS = [
    Setting("need_helmet", "Report people without a helmet", True, help="Helmets and vests need the trained weights in the folder weights."),
    Setting("need_vest", "Report people without a vest", True),
    Setting("gear_seconds", "Helmet and vest: missing for at least seconds", 2.0, 0, 60),
    Setting("zone_seconds", "Danger zone: inside for at least seconds", 1.0, 0, 60),
    Setting("machine_metres", "Machine: closer than metres", 2.0, 0.5, 20, help="Needs the ground rectangle of the camera."),
    Setting("machine_moving", "Machine: only while it moves", True),
    Setting("machine_seconds", "Machine: close for at least seconds", 0.5, 0, 60),
    Setting("machine_words", "Machines, in simple English words", "forklift, pallet truck", help="The model looks for these things. Separate them with commas."),
    Setting("again_seconds", "Same person and same rule: new alert after seconds", 10, 1, 3600),
    Setting("hide_heads", "Hide heads in alert pictures and videos", True, help="Heads are turned into large squares. The colour of a helmet stays visible."),
    Setting("looks", "Pictures per second", 6, 2, 30),
    Setting("size", "Picture size for the model", 960, 320, 1920),
    CONFIDENCE,
]
GEAR_LOOKS = 2                       # check helmets and vests this many times per second
TEXTS = {
    "danger zone": "A person is in the danger zone", "close to a machine": "A person is close to a machine",
    "no helmet": "A person wears no helmet", "no vest": "A person wears no vest",
}


def machine_words(text: str) -> list[str]:
    return [word.strip().lower() for word in text.split(",") if word.strip()][:10] or ["forklift"]


class SiteWatcher:
    """Turns the boxes of the models into the list of broken rules. It knows nothing about the database."""

    def __init__(self, setup: dict, settings: dict, width: int, height: int, tracker, gear=None):
        self.settings, self.tracker, self.gear = settings, tracker, gear
        self.zone = to_pixels(setup["zone"], width, height)
        ground = make_ground(setup, "ground", width, height)
        self.distances = Distances(ground) if ground else None
        self.next_gear, self.missing = 0.0, {"helmet": [], "vest": []}

    def next(self, seconds: float, frame) -> dict:
        found = self.tracker.next(frame)
        people, machines = [item for item in found if item["label"] == "person"], [item for item in found if item["label"] != "person"]
        pairs = self.distances.update(seconds, people, machines) if self.distances else []
        if self.gear and people and seconds >= self.next_gear:
            self.next_gear = seconds + 1 / GEAR_LOOKS
            self.missing = missing_gear(people, self.gear.find(frame))
        here, settings = {person["id"] for person in people}, self.settings
        broken = {
            "danger zone": in_zone(people, self.zone),
            "close to a machine": too_close(pairs, settings["machine_metres"], settings["machine_moving"]),
            "no helmet": [person for person in self.missing["helmet"] if person in here] if settings["need_helmet"] else [],
            "no vest": [person for person in self.missing["vest"] if person in here] if settings["need_vest"] else [],
        }
        return {"people": people, "machines": machines, "pairs": pairs, "broken": broken}


def draw(frame, now: dict, setup: dict, alerts: int, heads_hidden: bool):
    height, width = frame.shape[:2]
    if heads_hidden:
        hide_heads(frame, now["people"])
    if setup["zone"]:
        draw_shape(frame, to_pixels(setup["zone"], width, height), RED)
    for machine in now["machines"]:
        draw_box(frame, machine["box"], machine["label"], (200, 120, 20))
    for person in now["people"]:
        broken = [rule for rule, people in now["broken"].items() if person["id"] in people]
        draw_box(frame, person["box"], ", ".join(broken) or "ok", RED if broken else (79, 158, 34))
    draw_title(frame, f"Alerts: {alerts}")
    return frame


def process(run: Run) -> dict:
    """The work for one video. The queue calls this."""
    setup, settings = read_setup(run.setup), run.settings
    info = video_info(run.path, settings["looks"])
    tracker = Tracker(FINDER, words=["person", *machine_words(settings["machine_words"])], confidence=settings["confidence"], size=settings["size"])
    gear = model.GearFinder() if model.gear_ready() and (settings["need_helmet"] or settings["need_vest"]) else None
    watcher = SiteWatcher(setup, settings, info["width"], info["height"], tracker, gear)
    holds = {"danger zone": settings["zone_seconds"], "close to a machine": settings["machine_seconds"], "no helmet": settings["gear_seconds"], "no vest": settings["gear_seconds"]}
    watches = {rule: Watch(hold, gap=settings["again_seconds"]) for rule, hold in holds.items()}
    counts, most_people, looks = dict.fromkeys(watches, 0), 0, 0

    def finish(watch: Watch):
        """Write down how long the finished cases lasted."""
        for case in watch.finished:
            run.db.run("UPDATE events SET details = ? WHERE id = ?", (json.dumps({"person": case["key"], "lasted": round(case["last"] - case["start"], 1)}), case["event"]))
        watch.finished.clear()

    with run.marked_video(info["looks_per_second"]) as video:
        for seconds, frame in read_frames(run.path, info):
            now = watcher.next(seconds, frame)
            most_people = max(most_people, len(now["people"]))
            picture = draw(frame, now, setup, sum(counts.values()), settings["hide_heads"])
            for rule, watch in watches.items():
                for case in watch.update(seconds, now["broken"][rule]):
                    counts[rule] += 1
                    case["event"] = run.event(rule, case["start"], TEXTS[rule], picture, person=case["key"])
                finish(watch)
            video.write(picture)
            looks += 1
            run.progress(looks / max(1, info["looks"]))
    for watch in watches.values():
        watch.end()
        finish(watch)
    return {
        "alerts": counts, "most_people": most_people, "gear_on": gear is not None, "zone_on": bool(setup["zone"]), "metres_on": bool(setup["ground"]),
        "video": video.name,
    }
