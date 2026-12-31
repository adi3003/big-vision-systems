# Shop analytics

Counts who comes in and goes out, measures how long people wait, and shows where they walk and where they stop.

## Run it

```
pip install -r ../requirements.txt
python main.py
```

Open http://127.0.0.1:9102 and press **Try it with a supermarket**.

![A finished video](screenshots/start.png)

## What it can do

- **Visitors** per hour and day, and the busiest hour.
- **Waiting times**: average and longest wait in a queue area that you draw.
- **Heat map** for any time you choose. You can show everybody, or only people who stand still. The second one shows which shelf gets attention.
- **Alerts** for a long queue, one long wait, and too many people inside.

![History and heat map](screenshots/history.png)

## How it works

1. YOLO26 finds people in 8 pictures per second, and ByteTrack gives each one a number.
2. The **feet** decide where a person is: the middle of the lower edge of the box. The head of a tall person can be over the line long before the person is.
3. **Door:** a person counts when the feet move from one side of the line to the other.
4. **Queue:** the clock starts when the feet enter the area. It stops when the person was not seen there for 2 seconds. Less than 3 seconds means that someone only walked through.
5. **Heat map:** the picture is divided into 32 × 18 parts. For each part, the system adds up the seconds that people spend there.

Two details that took some thought:

- **Seconds, not pictures.** If the heat map counted pictures, a video with 30 pictures per second would look three times busier than one with 10.
- **Standing still.** Boxes always shake a little. So the speed is measured over a whole second and compared with the height of the picture, not from one picture to the next.

## Files

| File | What it does |
|---|---|
| `main.py` | starts the system and answers the page |
| `shop.py` | the rules: door, queue and heat map |
| `pipeline.py` | the work for one video |
| `history.py` | tables, and numbers per hour and day |

## API

The [common addresses](../README.md#use-it-from-another-program), and: `GET /api/history` and `/api/history.csv` with `camera`, `start`, `end`, `group`, and `GET /api/heat` with `camera`, `start`, `end` or `video`.

## Results

Test data: six cameras in a supermarket from [PhysicalAI-SmartSpaces](https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces) by NVIDIA, 2.5 minutes each. A 3D program made these videos, so the true place of every person is known. The same rules run once with the boxes of the model and once with the true boxes. The difference is the mistake of the system.

The videos have no door and no queue. For every camera, the script takes the line that most people cross and the area where people stay longest.

| What | Result |
|---|---|
| People at the line found, in the right direction | 149 of 222 (67%) |
| Counted although nobody crossed | 15 |
| Waits found | 43 of 48 (90%), and 7 that were none |
| Middle error of a waiting time | 0.2 seconds |
| Agreement of the heat maps (1 is perfect) | 0.97 |

Waiting times and heat maps work well. **Counting at the line is the weak part.** One camera sees the people far away and small, and there most of them are missed. Put the camera close to the door.

No setting was changed after I saw these numbers. The sample in the app comes from the camera where the system agrees best with the truth, so it looks better than the average.

## Limits

- Two people who walk close together can be counted as one.
- When a person is hidden for more than a few seconds, they get a new number. In a queue, one long wait then becomes two short ones.
- "People inside" is people in minus people out. Every counting mistake stays in it until the next day.
- Staff are counted too.

## Data and licences

- Sample: PhysicalAI-SmartSpaces by NVIDIA, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cut to 40 seconds and made smaller.
- Model: YOLO26 by Ultralytics, AGPL-3.0.
