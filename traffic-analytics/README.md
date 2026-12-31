# Traffic analytics

Counts vehicles by type and direction, measures their speed, reads number plates, and keeps the history of every camera.

## Run it

```
pip install -r ../requirements.txt
python main.py
```

Open http://127.0.0.1:9101 and press one of the samples.

![A finished video](screenshots/start.png)

## What it can do

- **Count** every vehicle that crosses a line, by type and direction.
- **Measure the speed** in km/h, after you marked a rectangle on the road and entered its real size.
- **Read number plates** and compare them with a watch list. By default only the last three letters are saved.
- **Alerts** for too fast, wrong way, watch list and traffic jam.
- **History** per hour and day, with the usual speed and the v85 (85 of 100 vehicles drive this speed or slower). Traffic planners use that number.

## How it works

1. **Follow.** YOLO26 finds vehicles in 12 pictures per second, and ByteTrack gives each one a number.
2. **Count.** A vehicle counts when its lower edge moves from one side of the line to the other. Close to the line the side is not sure, so a shaking box is not counted twice.
3. **From pixels to metres.** Four points on the road with known places give a homography. It turns every point on the road into metres.
4. **Speed.** The system fits a straight line through the places of the last second. One wrong box then changes little. The speed of a vehicle is the middle value of all its measurements.
5. **Plates.** My own model finds the plate, RapidOCR reads it in up to 6 pictures, and every letter is decided by a vote.

Three details that took some thought:

- **No speed is better than a wrong one.** A vehicle that is far away moves only a few pixels. When one pixel is more than 25 cm of road, nothing is measured. The same holds for a vehicle that is cut off by the border of the picture.
- **The tolerance.** An alert for speed is only raised above the limit *plus* 5 km/h, because every measurement has an error.
- **Letters that look the same.** O and 0 or 8 and B are often mixed up. A plate that is almost on the watch list is reported as "please check", never as a match.

## Files

| File | What it does |
|---|---|
| `main.py` | starts the system and answers the page |
| `road.py` | camera set-up, speed and traffic jams |
| `plates.py` | cut, vote, compare and hide plates |
| `model.py` | finds and reads plates |
| `pipeline.py` | the work for one video |
| `history.py` | tables, and numbers per hour and day |
| `weights/` | my number plate model and its test numbers |

## API

The [common addresses](../README.md#use-it-from-another-program), and: `GET /api/history` and `GET /api/vehicles` with `camera`, `start`, `end`, `group`, `type`, `plate`, and `GET /api/vehicles.csv`.

## Results

**Speed on a real road.** [Intersection Monitoring](https://zenodo.org/records/7727882) shows a crossing in Spain. One car drives through it six times and carries a high-precision GPS. Its clock was matched to the camera. I compare the speed of the system with the GPS in every picture. The places of the four road points come from the published position of the camera.

| Passes | Moments compared | Middle error | 90 of 100 errors are below | Within 5 km/h |
|---|---|---|---|---|
| 6 | 276 of 519 with GPS | 1.4 km/h | 3.2 km/h | 267 of 276 (97%) |

**Counting, speed and plates on a made road.** No public road video says which plate and speed every car has. So a script made one: real cars, cut out and moved over a real road with known speeds and invented plates.

| Cars | Counted | Middle speed error | Plates read without a mistake |
|---|---|---|---|
| 42 | 42 of 42, none twice | 0.4 km/h | 30 of 42 (71%) |

In the other 243 moments of the real passes the system gave no speed. On the made road one car had a speed error of 21 km/h, so do not trust a single value.

The made road is easier than a real one: good light, no car hides another one, and the plates are larger than normal.

## Limits

- The speed is only as good as the size that you enter for the rectangle. 10% wrong there gives a speed that is 10% wrong.
- The road must be flat, and the camera must not move.
- **It is not a speed camera.** The numbers are for planning. They are not proof against a driver.
- At night and in rain, plates are often not readable.

## Data and licences

- Sample *crossing*: Intersection Monitoring by J. Godoy and others, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Straightened, every second picture, compressed.
- Sample *made road*: cars from [sample-videos](https://github.com/intel-iot-devkit/sample-videos) by Intel, CC BY 4.0. Cut out, moved, enlarged, with invented plates.
- Models: YOLO26 and my plate model AGPL-3.0, RapidOCR Apache-2.0.
