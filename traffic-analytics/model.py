"""Two models for number plates: a YOLO model that was trained to find them, and RapidOCR to read them.

The weights come from the project number-plates in the repository trained-yolo-models.
"""
import json
from pathlib import Path

from plates import clean, cut_plate
from shared.models import load_yolo, model_lock
from shared.problem import Problem

WEIGHTS = Path(__file__).parent / "weights" / "plates.pt"
RESULTS = Path(__file__).parent / "weights" / "plates.json"      # what the training wrote down: score limit and picture size
SMALLEST = 50                        # a plate less wide than this many pixels cannot be read


def plates_ready() -> bool:
    return WEIGHTS.exists()


class PlateReader:
    def __init__(self):
        try:
            from rapidocr import RapidOCR
        except ImportError:
            raise Problem("The text reader is not installed. Run: pip install -r requirements.txt", 503)
        self.finder = load_yolo(WEIGHTS)
        self.reader = RapidOCR(params={"Global.log_level": "warning"})
        results = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}
        self.options = {"conf": results.get("confidence", 0.25), "imgsz": results.get("image_size", 960), "verbose": False}

    def find(self, frame) -> list[list[float]]:
        """The boxes of all plates that are large enough to read."""
        with model_lock:
            boxes = self.finder.predict(frame, **self.options)[0].boxes.xyxy.tolist()
        return [box for box in boxes if box[2] - box[0] >= SMALLEST]

    def read(self, frame, box) -> tuple[str, float]:
        """The text on one plate and how sure the reader is."""
        texts, scores = [], []
        for line in cut_plate(frame, box):
            # The plate is already cut out, so the reader does not need to search for text (det) or turn it (cls).
            result = self.reader(line, use_det=False, use_cls=False, use_rec=True)
            if getattr(result, "txts", None):
                texts.append(clean(result.txts[0]))
                scores.append(float(result.scores[0]))
        return "".join(texts), min(scores, default=0.0)
