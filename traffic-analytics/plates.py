"""The rules for number plates: cut out, clean, vote over many pictures, compare with a list, and hide. No model is needed here."""
from collections import defaultdict

LOOK_ALIKES = str.maketrans("OQDIZSBG", "00012586")     # letters that are often mixed up with a digit
MARGIN = 0.05                        # cut a little more than the box, so the first and last letter are complete
TWO_LINES = 2.2                      # a plate less wide than this (width / height) usually has two lines of text
SHORTEST, LONGEST = 4, 11            # letters on a plate
ENOUGH = 6                           # so many readings are enough if they agree


def clean(text: str) -> str:
    """Keep only what counts on a plate: letters A to Z and digits."""
    return "".join(letter for letter in text.upper() if letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


def cut_plate(frame, box) -> list:
    """Cut the plate out of the frame. A plate with two lines comes back as two pictures, top line first."""
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = box
    wide, high = (x2 - x1) * MARGIN, (y2 - y1) * MARGIN
    left, top = max(0, round(x1 - wide)), max(0, round(y1 - high))
    plate = frame[top:max(top + 2, min(height, round(y2 + high))), left:max(left + 2, min(width, round(x2 + wide)))]
    if plate.shape[1] >= plate.shape[0] * TWO_LINES:
        return [plate]
    return [plate[:round(plate.shape[0] * 0.55)], plate[round(plate.shape[0] * 0.45):]]


def vote(readings: list[tuple[str, float]]) -> tuple[str, float]:
    """Join many readings of one plate. Returns the text and how much the readings agree, from 0 to 1.

    First the length with the most votes wins. Then every place in the text is decided on its own:
    from AB12, A812 and AB72 comes AB12, although only one picture was read without a mistake.
    """
    readings = [(text, score) for text, score in readings if SHORTEST <= len(text) <= LONGEST and score > 0]
    if not readings:
        return "", 0.0
    by_length = defaultdict(float)
    for text, score in readings:
        by_length[len(text)] += score
    length = max(by_length, key=by_length.get)
    letters, sure = [], 1.0
    for number in range(length):
        votes = defaultdict(float)
        for text, score in readings:
            if len(text) == length:
                votes[text[number]] += score
        best = max(votes, key=votes.get)
        letters.append(best)
        sure = min(sure, votes[best] / sum(votes.values()))
    return "".join(letters), round(sure * by_length[length] / sum(by_length.values()), 2)


def is_enough(readings: list[tuple[str, float]]) -> bool:
    """Stop reading a plate when enough pictures agree. This saves most of the time."""
    return len(readings) >= ENOUGH and vote(readings)[1] >= 0.8


def owner(vehicles: list[dict], plate_box) -> dict | None:
    """The vehicle that carries this plate: the smallest box around the middle of the plate."""
    x, y = (plate_box[0] + plate_box[2]) / 2, (plate_box[1] + plate_box[3]) / 2
    around = [vehicle for vehicle in vehicles if vehicle["box"][0] <= x <= vehicle["box"][2] and vehicle["box"][1] <= y <= vehicle["box"][3]]
    return min(around, key=lambda vehicle: (vehicle["box"][2] - vehicle["box"][0]) * (vehicle["box"][3] - vehicle["box"][1]), default=None)


def edits(a: str, b: str) -> int:
    """How many letters must be changed, added or removed to turn a into b (Levenshtein distance)."""
    row = list(range(len(b) + 1))
    for i, letter in enumerate(a, 1):
        above_left, row[0] = row[0], i
        for j, other in enumerate(b, 1):
            above_left, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, above_left + (letter != other))
    return row[-1]


def look_up(plate: str, watch_list: str) -> str:
    """Compare a plate with the list, one plate per line. An almost equal plate is only a reason to check."""
    wanted = [clean(line) for line in watch_list.splitlines()]
    if not plate:
        return ""
    if plate in wanted:
        return f"Plate {plate} is on the list"
    for other in wanted:
        if other and (plate.translate(LOOK_ALIKES) == other.translate(LOOK_ALIKES) or edits(plate, other) == 1):
            return f"Plate {plate} looks like {other} from the list, please check"
    return ""


def to_keep(plate: str, choice: str) -> str:
    """What is written into the database: the full plate, only its last three letters, or nothing."""
    if choice == "full":
        return plate
    return "*" * (len(plate) - 3) + plate[-3:] if plate and choice == "masked" else ""
