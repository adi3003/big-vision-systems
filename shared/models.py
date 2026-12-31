"""Load the YOLO models once per video, and follow objects from frame to frame."""
import threading
from pathlib import Path

from shared.problem import Problem

MODEL_DIR = Path(__file__).parent.parent / "models"      # filled on first use, not part of the repository
VEHICLES = {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}      # class numbers of COCO
PEOPLE = {0: "person"}
model_lock = threading.Lock()        # one picture at a time, also when the page and the video queue both need a model


def load_yolo(name: str | Path, words: list[str] | None = None):
    """Load a model. Ultralytics downloads the public ones. With `words` the model looks for these words (YOLOE)."""
    try:
        from ultralytics import YOLO, YOLOE
    except ImportError:
        raise Problem("The YOLO library is not installed. Run: pip install -r requirements.txt", 503)
    path = Path(name) if Path(name).is_absolute() else MODEL_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if words:
            model = YOLOE(str(path))
            model.set_classes(words)
            return model
        return YOLO(str(path))
    except Exception as error:
        print(f"Could not load {name}: {error}")
        raise Problem("Could not get the model files. Check your internet connection.", 503)


class Tracker:
    """Finds objects and gives each one a number that stays the same (ByteTrack).

    Make a new Tracker for every video, so the numbers of the last video are forgotten.
    """

    def __init__(self, name: str, classes: dict[int, str] | None = None, words: list[str] | None = None, confidence: float = 0.25, size: int = 640):
        self.model = load_yolo(name, words)
        self.names = classes or dict(enumerate(words or []))
        self.options = {"conf": confidence, "imgsz": size, "classes": list(self.names)}

    def next(self, frame) -> list[dict]:
        """The objects in the next frame: number, label, score and box in pixels. Objects without a number yet are left out."""
        with model_lock:
            result = self.model.track(frame, persist=True, tracker="bytetrack.yaml", verbose=False, **self.options)[0]
        boxes = result.boxes
        if boxes.id is None:
            return []
        return [
            {"id": int(number), "label": self.names[int(label)], "score": round(score, 3), "box": [round(value, 1) for value in box]}
            for number, label, score, box in zip(boxes.id.tolist(), boxes.cls.tolist(), boxes.conf.tolist(), boxes.xyxy.tolist())
        ]
