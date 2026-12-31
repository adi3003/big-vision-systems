"""Settings that a person can change on the page. Every setting has a default, limits and a short help text."""
import json
from dataclasses import asdict, dataclass

from shared.database import Database
from shared.problem import Problem


@dataclass(frozen=True)
class Setting:
    name: str
    label: str
    default: bool | int | float | str
    low: float | None = None
    high: float | None = None
    choices: tuple = ()
    help: str = ""

    def check(self, value):
        """Return the value in the right type, or say clearly what is wrong with it."""
        wanted = type(self.default)
        if wanted is bool:
            if not isinstance(value, bool):
                raise Problem(f"{self.label}: choose yes or no.")
            return value
        if wanted in (int, float):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
                raise Problem(f"{self.label}: enter a number.")
            if (self.low is not None and value < self.low) or (self.high is not None and value > self.high):
                raise Problem(f"{self.label}: enter a number from {self.low} to {self.high}.")
            return wanted(value)
        if not isinstance(value, str) or len(value) > 5000:
            raise Problem(f"{self.label}: enter a text of at most 5000 letters.")
        if self.choices and value not in self.choices:
            raise Problem(f"{self.label}: choose one of {', '.join(self.choices)}.")
        return value.strip()


class Settings:
    def __init__(self, db: Database, fields: list[Setting]):
        self.db, self.fields = db, {field.name: field for field in fields}

    def values(self) -> dict:
        saved = {row["name"]: json.loads(row["value"]) for row in self.db.rows("SELECT * FROM settings")}
        return {name: saved.get(name, field.default) for name, field in self.fields.items()}

    def save(self, changes: dict) -> dict:
        """Check every change first. If one is wrong, nothing is saved."""
        unknown = set(changes) - set(self.fields)
        if unknown:
            raise Problem(f"Unknown setting: {', '.join(sorted(unknown))}.")
        checked = {name: self.fields[name].check(value) for name, value in changes.items()}
        with self.db.together():
            for name, value in checked.items():
                self.db.run("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, json.dumps(value)))
        return self.values()

    def describe(self) -> list[dict]:
        """Everything the page needs to draw the form."""
        values = self.values()
        kinds = {bool: "yes/no", int: "number", float: "number", str: "text"}
        return [{**asdict(field), "kind": kinds[type(field.default)], "value": values[name]} for name, field in self.fields.items()]


# Settings that several systems share.
SAVE_VIDEO = Setting("save_video", "Save a marked video", True, help="Without it a long video is ready a little sooner.")
KEEP_DAYS = Setting("keep_days", "Delete recordings and pictures after days", 30, 0, 3650, help="The counted numbers stay. 0 keeps everything.")
MODEL = Setting("model", "Model", "yolo26s.pt", choices=("yolo26s.pt", "yolo26n.pt"), help="s finds more. n is about twice as fast on a normal processor, but it misses more.")
CONFIDENCE = Setting("confidence", "Lowest score of a find", 0.3, 0.05, 0.95, help="Lower finds more, but also more that is not there.")
