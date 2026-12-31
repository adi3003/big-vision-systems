"""The safety report: alerts per day and rule, and how many of them were right."""
from collections import Counter

RULES = ("danger zone", "close to a machine", "no helmet", "no vest")


def report(events: list[dict], group: str) -> dict:
    """`events` are alerts with kind, state, camera and at. Times look like 2026-12-01 10:15:00."""
    length = 10 if group == "day" else 13
    slots, rules = {}, []
    for event in events:
        slots.setdefault(event["at"][:length], []).append(event)
    rows = [{"label": start if group == "day" else f"{start}:00", "alerts": len(found)} for start, found in sorted(slots.items())]
    for rule in RULES:
        states = Counter(event["state"] for event in events if event["kind"] == rule)
        checked = states["confirmed"] + states["false alarm"]
        rules.append({"rule": rule, "alerts": sum(states.values()), "checked": checked, "right": round(states["confirmed"] / checked, 3) if checked else None})
    cameras = Counter(event["camera"] for event in events)
    hours = Counter(event["at"][11:13] for event in events)
    return {
        "total": len(events), "open": sum(event["state"] == "new" for event in events), "rows": rows, "rules": rules,
        "cameras": [{"camera": name, "alerts": count} for name, count in cameras.most_common()],
        "worst_hour": f"{hours.most_common(1)[0][0]}:00" if hours else None,
    }
