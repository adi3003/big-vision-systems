# Worksite safety monitor

Watches videos of a warehouse or a building site, checks four safety rules, and keeps a list of alerts with pictures. A person decides which alerts were right.

## Run it

```
pip install -r ../requirements.txt
python main.py
```

Open http://127.0.0.1:9103 and press **Try it with a warehouse**.

![A finished video](screenshots/start.png)

## The four rules

| Rule | How it is checked |
|---|---|
| Danger zone | The feet of a person are in an area that you draw |
| Close to a machine | A person is closer than 2 metres to a machine **that moves** |
| No helmet | The model sees a head without a helmet |
| No vest | The model sees a body without a vest |

Every limit is in the settings, also the words for the machines. "Forklift, pallet truck" can become "excavator, crane" without any training.

![Alerts](screenshots/alerts.png)

## How it works

1. **YOLOE** finds people and machines. This model searches for *words*, so no training is needed.
2. **My own model** finds helmets, vests, and heads and bodies without them, twice per second.
3. **From pixels to metres:** four points on the floor with known places give a homography. It turns the place of every person and machine into metres.
4. **An alert needs time.** A rule must be broken for one or two seconds, so one wrong picture is not an alarm. And one person who stays in the zone for a minute gives one alert, not 360.
5. **A person checks.** "Right" or "False alarm" is saved. The report then shows for each rule how many alerts were right.

Three details that took some thought:

- **Nobody is blamed without proof.** The model learned both sides, "helmet" and "no helmet". If it sees neither, for example because someone stands behind a shelf, there is no alert.
- **Parked machines.** Someone beside a parked forklift is in no danger. A machine counts only when it moved half a metre in the last two seconds.
- **Heads are hidden.** In every saved picture, heads become large squares. The colour of a helmet stays visible, the face does not.

## Files

| File | What it does |
|---|---|
| `main.py` | starts the system and answers the page |
| `rules.py` | the safety rules |
| `model.py` | my helmet and vest model |
| `pipeline.py` | the work for one video |
| `history.py` | the safety report |
| `weights/` | the trained model and its test numbers |

## API

The [common addresses](../README.md#use-it-from-another-program), and `GET /api/history` with `camera`, `start`, `end`, `group` for the report.

## Results

Test data: seven cameras in two warehouses from [PhysicalAI-SmartSpaces](https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces) by NVIDIA, 3 minutes each. A 3D program made these videos, so the true place of every person and machine is known. For every camera, the script takes the area that people enter most often as the danger zone.

| What | Result |
|---|---|
| Entries into the danger zone that gave an alert | 75 of 98 (77%) |
| Alerts without an entry | 16 in 21 minutes |
| Middle error of a distance between person and machine | 0.86 m, measured 168 times |
| The same, when they are closer than 6 metres | 0.58 m, measured 78 times |

Helmets and vests are measured on real photos in [trained-yolo-models](https://github.com/adi3003/trained-yolo-models/tree/main/helmet-vest), with test photos that the model never saw.

## Limits

- **It cannot replace safety rules, training or a person who looks.** It finds some dangers, not all.
- The distance is measured from the near edge of a machine, because the camera only sees that side.
- A person behind a shelf or a machine is not seen.
- A new number for the same person can give a second alert.
- Watching workers with cameras is regulated in many countries. Ask the workers and a data protection expert first.

## Data and licences

- Sample: PhysicalAI-SmartSpaces by NVIDIA, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cut to 40 seconds and made smaller.
- Models: YOLOE-26 by Ultralytics and my own model, AGPL-3.0.
