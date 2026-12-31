"""Decide when something has lasted long enough to report it, and report it only once."""


class Watch:
    """Follows cases such as "person 7 is in the danger zone".

    hold: a case is reported when it has lasted this many seconds. One wrong picture is not an alarm.
    gap:  the case goes on when it is missing for up to this many seconds, because a model misses some pictures.
    """

    def __init__(self, hold: float, gap: float):
        self.hold, self.gap = hold, gap
        self.running = {}            # key -> the case that is going on now
        self.finished = []           # reported cases that are over

    def update(self, seconds: float, active) -> list[dict]:
        """Say which cases are true now. Returns the cases that have just become worth a report."""
        self.end(before=seconds - self.gap)
        new = []
        for key in active:
            case = self.running.setdefault(key, {"key": key, "start": seconds, "last": seconds, "reported": False})
            case["last"] = seconds
            if not case["reported"] and case["last"] - case["start"] >= self.hold:
                case["reported"] = True
                new.append(case)
        return new

    def end(self, before: float = float("inf")):
        """Finish the cases that were last seen before this time. Without a time: all of them, at the end of the video."""
        for key in [key for key, case in self.running.items() if case["last"] < before]:
            case = self.running.pop(key)
            if case["reported"]:
                self.finished.append(case)
