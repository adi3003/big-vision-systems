"""Watch one shop video: count the door, measure the queue, fill the heat map and raise alerts."""
import json

from shared.alerts import Watch
from shared.geometry import CountingLine, feet, to_pixels
from shared.jobs import Run
from shared.models import PEOPLE, Tracker
from shared.settings import CONFIDENCE, MODEL, Setting
from shared.video import RED, draw_box, draw_shape, draw_title, read_frames, video_info
from shop import FloorMap, Queue, read_setup

SETTINGS = [
    Setting("queue_people", "Long queue: at least this many people", 4, 1, 100),
    Setting("queue_seconds", "Long queue: for at least this many seconds", 10, 0, 3600),
    Setting("wait_seconds", "Long wait: one person waits longer than seconds", 120, 5, 3600),
    Setting("most_inside", "Shop is full: more people inside than", 50, 1, 10000, help="People who came in minus people who went out, since the start of the day."),
    Setting("looks", "Pictures per second", 8, 4, 30, help="More is more exact for people who walk fast, and slower."),
    Setting("size", "Picture size for the model", 960, 320, 1920, help="Larger finds people who are further away, and is slower."),
    MODEL, CONFIDENCE,
]


class ShopWatcher:
    """Turns the boxes of the tracker into door events, waits and a heat map. It knows nothing about the database."""

    def __init__(self, setup: dict, width: int, height: int):
        self.door = CountingLine(*to_pixels(setup["door"], width, height), margin=0.01 * height)
        self.way_in = "A to B" if setup["inside"] == "B" else "B to A"
        self.queue = Queue(to_pixels(setup["queue"], width, height))
        self.floor = FloorMap(width, height)

    def next(self, seconds: float, people: list[dict]) -> dict:
        places = {person["id"]: feet(person["box"]) for person in people}
        crossed = [self.door.update(person, place) for person, place in places.items()]
        ended = self.queue.update(seconds, places)
        self.floor.update(seconds, places)
        return {"door": ["in" if way == self.way_in else "out" for way in crossed if way], "waits": ended, "waiting": self.queue.now(seconds)}


def inside_before(run: Run) -> int:
    """How many people are already inside when this video starts: came in minus went out, since the start of the day."""
    day = run.start.strftime("%Y-%m-%d")
    row = run.db.row(
        "SELECT SUM(CASE direction WHEN 'in' THEN 1 ELSE -1 END) AS people FROM visits WHERE camera = ? AND at >= ? AND at < ?",
        (run.camera, day, run.time_at(0)),
    )
    return max(0, row["people"] or 0)


def draw(frame, people: list[dict], setup: dict, waiting: dict, came: int, left: int):
    height, width = frame.shape[:2]
    draw_shape(frame, to_pixels(setup["door"], width, height), closed=False)
    if setup["queue"]:
        draw_shape(frame, to_pixels(setup["queue"], width, height), (255, 190, 80))
    for person in people:
        seconds = waiting.get(person["id"])
        draw_box(frame, person["box"], f"waits {seconds:.0f} s" if seconds else str(person["id"]), RED if seconds else (79, 158, 34))
    draw_title(frame, f"In {came}  Out {left}" + (f"  Queue {len(waiting)}" if setup["queue"] else ""))
    return frame


def process(run: Run) -> dict:
    """The work for one video. The queue of videos calls this."""
    setup, settings = read_setup(run.setup), run.settings
    info = video_info(run.path, settings["looks"])
    tracker = Tracker(settings["model"], PEOPLE, confidence=settings["confidence"], size=settings["size"])
    watcher = ShopWatcher(setup, info["width"], info["height"])
    long_queue, long_wait, full = Watch(settings["queue_seconds"], gap=3), Watch(0, gap=5), Watch(0, gap=60)
    before, came, left, longest_queue, waits, looks = inside_before(run), 0, 0, 0, [], 0

    def save_waits(ended: list[dict]):
        for wait in ended:
            waits.append(wait["seconds"])
            run.db.insert("waits", video=run.video, camera=run.camera, at=run.time_at(wait["start"]), seconds=wait["seconds"])

    with run.marked_video(info["looks_per_second"]) as video:
        for seconds, frame in read_frames(run.path, info):
            people = tracker.next(frame)
            news = watcher.next(seconds, people)
            for direction in news["door"]:
                came, left = came + (direction == "in"), left + (direction == "out")
                run.db.insert("visits", video=run.video, camera=run.camera, at=run.time_at(seconds), direction=direction)
            save_waits(news["waits"])
            waiting, now_inside = news["waiting"], before + came - left
            longest_queue = max(longest_queue, len(waiting))
            picture = draw(frame, people, setup, waiting, came, left)
            if long_queue.update(seconds, ["queue"] if len(waiting) >= settings["queue_people"] else []):
                run.event("long queue", seconds, f"{len(waiting)} people are waiting", picture)
            for case in long_wait.update(seconds, [person for person, time in waiting.items() if time >= settings["wait_seconds"]]):
                run.event("long wait", seconds, f"A person has waited for {waiting[case['key']]:.0f} seconds", picture)
            if full.update(seconds, ["full"] if now_inside > settings["most_inside"] else []):
                run.event("shop is full", seconds, f"{now_inside} people are inside, the limit is {settings['most_inside']}", picture)
            video.write(picture)
            looks += 1
            run.progress(looks / max(1, info["looks"]))
    save_waits(watcher.queue.end())
    run.db.insert("floors", video=run.video, camera=run.camera, at=run.time_at(0), cells=json.dumps(watcher.floor.cells()))
    return {
        "in": came, "out": left, "waits": len(waits), "average_wait": round(sum(waits) / len(waits), 1) if waits else None,
        "longest_queue": longest_queue, "queue_on": bool(setup["queue"]), "video": video.name,
    }
