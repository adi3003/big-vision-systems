"""Numbers per hour or per day: how many parts passed, how many had a defect, and how often a person disagreed."""


def numbers(photos: list[dict]) -> dict:
    defects = sum(photo["verdict"] == "defect" for photo in photos)
    judged = [photo for photo in photos if photo["label"]]
    return {
        "parts": len(photos), "good": len(photos) - defects, "defects": defects, "share": round(100 * defects / len(photos), 1) if photos else None,
        "judged": len(judged), "wrong": sum(photo["label"] != photo["verdict"] for photo in judged),
    }


def report(photos: list[dict], group: str) -> dict:
    """Times look like 2026-12-01 10:15:00, so the first letters give the hour or the day."""
    length = 10 if group == "day" else 13
    slots: dict[str, list] = {}
    for photo in photos:
        slots.setdefault(photo["at"][:length], []).append(photo)
    rows = [{"label": start if group == "day" else f"{start}:00", **numbers(found)} for start, found in sorted(slots.items())]
    return {"total": numbers(photos), "rows": rows}
