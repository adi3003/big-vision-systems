"""Watch one road video: follow the vehicles, count them, measure their speed, read the plates and raise alerts."""
from collections import Counter
from dataclasses import dataclass, field

import model
from plates import is_enough, look_up, owner, to_keep, vote
from road import SpeedMeter, is_jam, place_on_road, read_setup
from shared.alerts import Watch
from shared.geometry import CountingLine, feet, make_ground, to_pixels
from shared.jobs import Run
from shared.models import VEHICLES, Tracker
from shared.settings import CONFIDENCE, MODEL, Setting
from shared.video import draw_box, draw_shape, draw_title, read_frames, save_picture, video_info

SETTINGS = [
    Setting("limit_kmh", "Speed limit in km/h", 50, 5, 200),
    Setting("tolerance_kmh", "Tolerance in km/h", 5, 0, 50, help="An alert is raised above the limit plus this tolerance, because every measurement has an error."),
    Setting("read_plates", "Read number plates", True, help="Needs the trained weights in the folder weights."),
    Setting("keep_plates", "Keep plates", "masked", choices=("masked", "full", "no"), help="masked keeps only the last three letters. The watch list works with every choice."),
    Setting("watch_list", "Watch list", "", help="One plate per line. An alert is raised when one of them passes."),
    Setting("jam_vehicles", "Traffic jam: at least this many vehicles", 6, 2, 100),
    Setting("jam_kmh", "Traffic jam: slower than km/h", 10, 1, 60),
    Setting("jam_seconds", "Traffic jam: for at least this many seconds", 10, 1, 600),
    Setting("looks", "Pictures per second", 12, 5, 30, help="More is more exact for fast vehicles, and slower."),
    Setting("size", "Picture size for the model", 960, 320, 1920, help="Larger finds vehicles that are further away, and is slower."),
    MODEL, CONFIDENCE,
]
GONE = 2.0                           # seconds. A vehicle that was not seen for this long has left
PLATE_LOOKS = 4                      # look for plates this many times per second


@dataclass
class Vehicle:
    """Everything that is known about one vehicle while it is in the picture."""
    number: int
    last: float = 0.0
    labels: Counter = field(default_factory=Counter)
    meter: SpeedMeter = field(default_factory=SpeedMeter)
    readings: list = field(default_factory=list)       # (text, score) of the number plate
    direction: str = ""
    crossed_at: float = 0.0
    picture: object = None
    picture_score: float = 0.0

    def label(self) -> str:
        """The type that was seen most often. A model can take a van for a car in one picture and for a truck in the next."""
        return self.labels.most_common(1)[0][0]


class RoadWatcher:
    """Turns the boxes of the tracker into passages with direction, speed and plate."""

    def __init__(self, setup: dict, width: int, height: int, tracker, plate_reader=None):
        self.width, self.height, self.tracker, self.plate_reader = width, height, tracker, plate_reader
        self.line = CountingLine(*to_pixels(setup["line"], width, height), margin=0.01 * height)
        self.ground = make_ground(setup, "road", width, height)
        self.vehicles: dict[int, Vehicle] = {}
        self.next_plates = 0.0

    def next(self, seconds: float, frame) -> list[dict]:
        """Work on one picture. Returns the vehicles in it, each with its place in metres and its speed now."""
        seen = self.tracker.next(frame)
        for item in seen:
            vehicle = self.vehicles.setdefault(item["id"], Vehicle(item["id"]))
            vehicle.last = seconds
            vehicle.labels[item["label"]] += 1
            place = place_on_road(self.ground, item["box"], self.width, self.height) if self.ground else None
            item["place"], item["kmh"] = place, vehicle.meter.update(seconds, place) if place else None
            direction = self.line.update(item["id"], feet(item["box"]))
            if direction and not vehicle.direction:
                vehicle.direction, vehicle.crossed_at = direction, seconds
            self.keep_picture(vehicle, item["box"], frame)
        if self.plate_reader and seen and seconds >= self.next_plates:
            self.next_plates = seconds + 1 / PLATE_LOOKS
            self.read_plates(seen, frame)
        return seen

    def read_plates(self, seen: list[dict], frame):
        if all(is_enough(self.vehicles[item["id"]].readings) for item in seen):
            return
        for box in self.plate_reader.find(frame):
            item = owner(seen, box)
            if item and not is_enough(self.vehicles[item["id"]].readings):
                self.vehicles[item["id"]].readings.append(self.plate_reader.read(frame, box))

    def keep_picture(self, vehicle: Vehicle, box, frame):
        """Keep the largest picture of the vehicle that is not cut off at the border."""
        x1, y1, x2, y2 = (max(0, round(value)) for value in box)
        whole = x1 > 2 and y1 > 2 and x2 < self.width - 2 and y2 < self.height - 2
        score = (x2 - x1) * (y2 - y1) * (1 if whole else 0.2)
        if score > vehicle.picture_score * 1.1:        # copying costs time, so only for a clearly better one
            vehicle.picture, vehicle.picture_score = frame[y1:y2, x1:x2].copy(), score

    def gone(self, seconds: float = float("inf")) -> list[Vehicle]:
        """The vehicles that have left since the last question and that crossed the line. Without a time: all that are left."""
        left = [number for number, vehicle in self.vehicles.items() if seconds - vehicle.last > GONE]
        return [vehicle for vehicle in map(self.vehicles.pop, left) if vehicle.direction]


def save_vehicle(run: Run, vehicle: Vehicle, setup: dict) -> dict:
    """Write one passage into the database, and raise the alerts that belong to it."""
    settings, kmh, label = run.settings, vehicle.meter.typical(), vehicle.label()
    plate, agree = vote(vehicle.readings)
    path = run.new_file(".jpg")
    save_picture(path, vehicle.picture, 480)
    row = {"at": run.time_at(vehicle.crossed_at), "camera": run.camera, "type": label, "direction": vehicle.direction, "kmh": kmh,
           "plate": to_keep(plate, settings["keep_plates"]), "plate_agree": agree, "picture": path.name}
    run.db.insert("vehicles", video=run.video, seconds=round(vehicle.crossed_at, 2), **row)
    if kmh and kmh > settings["limit_kmh"] + settings["tolerance_kmh"]:
        run.event("too fast", vehicle.crossed_at, f"{label} with {kmh:.0f} km/h, the limit is {settings['limit_kmh']}", vehicle.picture, kmh=kmh)
    if setup["allowed"] not in ("both", vehicle.direction):
        run.event("wrong way", vehicle.crossed_at, f"{label} drove the wrong way, from {vehicle.direction}", vehicle.picture)
    if found := look_up(plate, settings["watch_list"]):
        run.event("watch list", vehicle.crossed_at, found, vehicle.picture)
    return row


def draw(frame, seen: list[dict], setup: dict, count: int):
    height, width = frame.shape[:2]
    draw_shape(frame, to_pixels(setup["line"], width, height), closed=False)
    for item in seen:
        draw_box(frame, item["box"], item["label"] + (f" {item['kmh']:.0f} km/h" if item["kmh"] else ""))
    draw_title(frame, f"Counted: {count}")
    return frame


def process(run: Run) -> dict:
    """The work for one video. The queue calls this."""
    setup, settings = read_setup(run.setup), run.settings
    info = video_info(run.path, settings["looks"])
    tracker = Tracker(settings["model"], VEHICLES, confidence=settings["confidence"], size=settings["size"])
    reader = model.PlateReader() if settings["read_plates"] and model.plates_ready() else None
    watcher = RoadWatcher(setup, info["width"], info["height"], tracker, reader)
    jam = Watch(settings["jam_seconds"], gap=3)
    saved, count, looks = [], 0, 0
    with run.marked_video(info["looks_per_second"]) as video:
        for seconds, frame in read_frames(run.path, info):
            seen = watcher.next(seconds, frame)
            saved += [save_vehicle(run, vehicle, setup) for vehicle in watcher.gone(seconds)]
            speeds = [item["kmh"] for item in seen if item["kmh"] is not None]
            for case in jam.update(seconds, ["jam"] if is_jam(speeds, settings["jam_vehicles"], settings["jam_kmh"]) else []):
                run.event("traffic jam", case["start"], f"{len(speeds)} vehicles hardly move", frame)
            count = len(saved) + sum(bool(vehicle.direction) for vehicle in watcher.vehicles.values())
            video.write(draw(frame, seen, setup, count))
            looks += 1
            run.progress(looks / max(1, info["looks"]))
    saved += [save_vehicle(run, vehicle, setup) for vehicle in watcher.gone()]
    return {"vehicles": len(saved), "plates_on": reader is not None, "speed_on": bool(setup["road"]), "video": video.name}
