"""The trained model for helmets and vests. It comes from the project helmet-vest in the repository trained-yolo-models."""
import json
from pathlib import Path

from shared.models import load_yolo, model_lock

WEIGHTS = Path(__file__).parent / "weights" / "gear.pt"
RESULTS = Path(__file__).parent / "weights" / "gear.json"        # what the training wrote down: score limit and picture size


def gear_ready() -> bool:
    return WEIGHTS.exists()


class GearFinder:
    """Finds helmet, no helmet, vest and no vest."""

    def __init__(self):
        self.model = load_yolo(WEIGHTS)
        results = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}
        self.options = {"conf": results.get("confidence", 0.25), "imgsz": results.get("image_size", 960), "verbose": False}

    def find(self, frame) -> list[dict]:
        with model_lock:
            result = self.model.predict(frame, **self.options)[0]
        boxes = result.boxes
        return [
            {"label": result.names[int(label)], "score": score, "box": box}
            for label, score, box in zip(boxes.cls.tolist(), boxes.conf.tolist(), boxes.xyxy.tolist())
        ]
