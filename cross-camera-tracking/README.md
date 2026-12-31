# Cross-camera tracking

Finds the same person again in the videos of several cameras, and shows the way they took through the building. It compares clothes and body shape, not faces, and nobody gets a name.

## Run it

```
pip install -r ../requirements.txt
python main.py
```

Open http://127.0.0.1:9105, press **Try it with two cameras**, wait until both videos are done, and open the tab **People**.

![The way of one person](screenshots/start.png)

## What it can do

- **The way of every person**: which camera, when and how long. With a floor plan, also as a line on the plan.
- **From camera to camera**: how many people go from A to B, and how long that usually takes.
- **Search with a photo**, for example to find a lost child in a shopping centre. The result is a list of possible matches. A person must decide.
- **Corrections**: "not this person" and "same person". What a person decided is never changed by the computer.
- **Alerts** for a very long stay, and for people in a closed building.

## How it works

1. **Follow** every person inside one video (YOLO26 and ByteTrack). One person in one video is called a *walk*.
2. **Choose good pictures.** People who are cut off, hidden or too small give wrong descriptions. Up to 8 pictures from different seconds are kept.
3. **Describe.** A small model from Intel turns each picture into 256 numbers. The average of them describes the walk.
4. **Join.** The two most similar groups of walks are joined again and again, until no two groups are similar enough.
5. **Check what is possible:**
   - Nobody can be twice in the same picture.
   - With a floor plan: nobody walks 100 metres in 4 seconds. And two cameras that see someone at the same place at the same time see the same person.
   - Walks from different days are never joined, because people change their clothes.

Three details that took some thought:

- **The average decides.** Two groups are compared over all their pairs, not by their best pair. One lucky pair cannot join two strangers.
- **The order does not matter.** After every video, the whole day is joined again. The result is the same if camera 2 is added before camera 1. People still keep their numbers.
- **The limit was chosen on other videos.** The question "how similar is similar enough?" was answered on one scene, and the results below come from other scenes. The chosen number is in `limit.json`.

## Files

| File | What it does |
|---|---|
| `main.py` | starts the system and answers the page |
| `crops.py` | chooses good pictures |
| `linking.py` | decides which walks are one person. No model, only numbers |
| `floor.py` | one floor plan for all cameras |
| `model.py` | loads the model from Intel and checks that the file is the right one |
| `pipeline.py` | the work for one video |
| `history.py` | ways, moves and the report |

## API

The [common addresses](../README.md#use-it-from-another-program), and:

| Request | What it does |
|---|---|
| `GET /api/people`, `/api/people/{n}`, `/api/people/{n}/path` | people and their ways |
| `POST /api/people/{n}/join` | `{"with": 7}`: these two are the same person |
| `POST /api/walks/{id}/split` | this walk was somebody else |
| `DELETE /api/people/{n}` | delete everything about a person |
| `POST /api/search` | the most similar walks for a photo |
| `GET /api/history`, `/api/history.csv` | the report and all walks |

## Results

Test data: [PhysicalAI-SmartSpaces](https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces) by NVIDIA, four cameras per scene, 100 seconds each. A 3D program made these videos, so the true person behind every box is known. The limit comes from scene 041. It was not changed after I saw scenes 061 and 071.

| Scene | Walks | Most similar walk is the right person | Joined pairs that are right | True pairs that were found |
|---|---|---|---|---|
| 061, looks only | 127 | 126 of 127 (99%) | 98% | 95% |
| 061, with floor plan | 127 | the same | 98% | 95% |
| 071, looks only | 179 | 151 of 172 (88%) | 90% | 64% |
| 071, with floor plan | 179 | the same | 92% | 45% |

A *pair* is two walks from different cameras.

In scene 061 the system finds exactly the 19 people who are there. Scene 071 is harder: it makes 39 people out of 25, because it would rather split one person than mix two. The floor plan was meant to help, but here it did not: it removes a few wrong pairs and many right ones. So it is off unless you add the plan yourself.

## Limits

- **People in the same clothes look the same.** With uniforms it needs the floor plan, and even then it makes mistakes.
- Changing a jacket makes a new person.
- The people in the test videos are made by a computer. Real people were not tested, because I found no public dataset with real people that allows this use.
- Never decide anything important about a person from this result alone.

## Privacy

Pictures and descriptions of people are personal data. They are deleted after 7 days by default. "Delete this person" removes everything about one person at once. Following people through a building needs a legal reason and a sign in most countries.

## Data and licences

- Sample: PhysicalAI-SmartSpaces by NVIDIA, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cut to 40 seconds and made smaller.
- Models: YOLO26 by Ultralytics, AGPL-3.0. [person-reidentification-retail-0277](https://github.com/openvinotoolkit/open_model_zoo/tree/2023.0.0/models/intel/person-reidentification-retail-0277) by Intel, Apache-2.0.
- Other well-known models for this task were trained on data that is for research only, so I did not use them.
