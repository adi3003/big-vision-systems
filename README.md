# Big vision systems

Five complete camera systems. Each one works through videos or photos in the background, writes everything into a database, raises alerts that a person can check, and shows the history on a page. They run on your own computer, and no picture leaves it.

| System | What it does | What is interesting about it |
|---|---|---|
| [traffic-analytics](traffic-analytics) | Counts vehicles, measures their speed, reads number plates | The speed is checked against the GPS of a real car |
| [shop-analytics](shop-analytics) | Counts visitors, measures waiting times, draws a heat map | Tells people who stand from people who only walk through |
| [worksite-safety](worksite-safety) | Finds missing helmets and vests, danger zones, and people near machines | Distances in metres, and a list of alerts that a person confirms |
| [factory-inspection](factory-inspection) | Finds defects after seeing some good parts | Learns from corrections, and measures if it really got better |
| [cross-camera-tracking](cross-camera-tracking) | Finds the same person again in another camera | Joins people by their clothes, the time and a floor plan |

## Run a system

You need Python 3.10 or newer. A GPU is not needed, but it is much faster with one.

```
git clone https://github.com/adi3003/big-vision-systems.git
cd big-vision-systems
pip install -r requirements.txt
cd traffic-analytics
python main.py
```

Your browser opens by itself. Every system has a sample, so you can try it at once. The first run downloads the public models. After that it works without the internet.

| System | Address | Models | Licence of the models |
|---|---|---|---|
| traffic-analytics | http://127.0.0.1:9101 | YOLO26, my own number plate model, RapidOCR | AGPL-3.0, AGPL-3.0, Apache-2.0 |
| shop-analytics | http://127.0.0.1:9102 | YOLO26 | AGPL-3.0 |
| worksite-safety | http://127.0.0.1:9103 | YOLOE-26, my own helmet and vest model | AGPL-3.0 |
| factory-inspection | http://127.0.0.1:9104 | DINOv2 small | Apache-2.0 |
| cross-camera-tracking | http://127.0.0.1:9105 | YOLO26, person-reidentification-retail-0277 | AGPL-3.0, Apache-2.0 |

Every system accepts `--port 9000` to use another port and `--no-browser` to not open the browser.

I trained the number plate model and the helmet model myself, on public data. The training is in [trained-yolo-models](https://github.com/adi3003/trained-yolo-models).

## How it is built

```
shared/                    what all systems need, written and tested once
  database.py              SQLite: cameras, videos, alerts, settings
  jobs.py                  the video queue. It goes on after a restart
  alerts.py                when has something lasted long enough for an alert?
  geometry.py              lines, areas, and from the picture to metres
  models.py                loads YOLO and follows objects (ByteTrack)
  settings.py web.py uploads.py video.py reports.py
  static/                  the page parts: tabs, charts, drawing on the camera picture
  tests/

traffic-analytics/         every system has the same structure
  main.py                  starts the system and answers the page
  road.py plates.py        the rules, without any model
  model.py                 loads its own models and asks them
  pipeline.py              the work for one video, step by step
  history.py               its tables, and the numbers per hour and day
  static/ tests/ samples/ screenshots/ weights/
```

The most important decision: **the rules never touch a model.** A counting line, a danger zone or a waiting time gets boxes and gives an answer. So every rule has exact tests with a few numbers, and they run in a second.

Other decisions, and why:

- **One video at a time, in the background.** The page stays quick, and a small computer is not overloaded. Videos wait in the database, so nothing is lost when the power fails.
- **SQLite.** It is part of Python. One writer is enough here. For many cameras at once I would take PostgreSQL.
- **Settings and camera lines are in the database**, not in the code. A person can draw a line on the picture and press *Process again*. Old results of that video are removed first, so nothing is counted twice.
- **Every alert has a picture and a state**: new, confirmed or false alarm. The report shows how many alerts were right. This is the only honest way to choose the limits.

## Results

| System | Test data | Main result |
|---|---|---|
| traffic-analytics | real: a car with GPS on a crossing. Made: 42 cars with known speed and plate | real: middle speed error 1.4 km/h, 97% within 5 km/h. Made: 42 of 42 counted, 30 plates read |
| shop-analytics | 6 cameras of a supermarket, 15 minutes | 67% of the people at the line counted, 43 of 48 waits found |
| worksite-safety | 7 warehouse cameras, 21 minutes | 75 of 98 entries into the danger zone gave an alert, 16 alerts too many |
| factory-inspection | 5 products, 300 photos that were never learned | 75% of the defects found with 19% false alarms after 40 corrections. Very different per product |
| cross-camera-tracking | 2 scenes with 4 cameras each | easy scene: 19 of 19 people. Hard scene: 39 people found where 25 are |

The videos of the supermarket and of the warehouses are made with a 3D program by NVIDIA. That is the reason why the true place of every person is known. Real cameras have dirt, bad light and blur, so expect lower numbers there. Each README says how its number was measured and what it does not show.

## Test it yourself

The fast tests need no GPU and download nothing. A stand-in takes the place of the models.

```
pip install -r requirements-test.txt
python run_tests.py
```

To repeat all numbers in a free Kaggle notebook (GPU T4 x2, internet on):

```
python kaggle/run_on_kaggle.py --weights /kaggle/input/trained-weights
```

It sends public data through all systems, prints every wrong answer, saves the numbers in `kaggle_output/`, and puts samples and pictures of the pages into the folder of each system. No login or key is needed.

## Use it from another program

Everything that the page does goes through a small HTTP API. These addresses are the same in all video systems. Each README lists the others.

| Request | What it does |
|---|---|
| `POST /api/videos` | add a video: `file`, `camera`, `recorded_at` |
| `GET /api/videos/{id}` | status, progress and result |
| `POST /api/videos/{id}/again`, `/stop` | process again, stop |
| `DELETE /api/videos/{id}` | delete a video with everything that was found in it |
| `PUT /api/cameras/{name}` | save the lines and areas of a camera, in percent of the picture |
| `GET /api/events` | alerts. Filters: `kind`, `state`, `camera`, `start`, `end` |
| `PATCH /api/events/{id}` | `{"state": "confirmed"}` or `"false alarm"`, and a `note` |
| `GET /api/events.csv` | all alerts as a table |
| `GET` and `PUT /api/settings` | read and change the settings |

Set `ALERT_WEBHOOK` to an address, and every new alert is also sent there as JSON. Set `DATA_DIR` to keep the database and the videos in another place.

## Privacy and safety

- The systems listen only on your own computer (127.0.0.1), and they refuse requests that come from other websites. There is no login. Do not open them to a network without adding one.
- Recordings, pictures and number plates are deleted after some days. You choose how many in the settings. The counted numbers stay.
- No system recognises faces or gives anybody a name.
- In many countries, filming people or number plates needs a good reason, a sign at the door and a data protection check. This software does not replace that.

## Limits

- The systems work on video files, not on a live camera.
- An upload can have 200 MB, because a camera needs some minutes to show something useful. Photos can have 15 MB.
- The Ultralytics library collects anonymous usage statistics by default. To turn that off, run `yolo settings sync=False` once.

## Licence

[AGPL-3.0](LICENSE), because the systems build on [Ultralytics YOLO](https://github.com/ultralytics/ultralytics), which has this licence. If you put a changed version online for others to use, you must share its source code too. The samples have their own licences, see the README of each system. Every sample also names its source in its `.json` file.
