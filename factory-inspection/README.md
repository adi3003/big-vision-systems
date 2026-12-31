# Factory inspection

Finds defects after seeing about 10 photos of good parts. When it is wrong, a person corrects it. It learns at once, and the page shows if it really got better.

## Run it

```
pip install -r ../requirements.txt
python main.py
```

Open http://127.0.0.1:9104, open the tab **Products** and press the sample. The first run downloads the model (about 90 MB).

![A part with a defect](screenshots/start.png)

## Try the main idea

1. Open a part that was judged wrong and press **It is good** or **It has a defect**. For a defect you can draw a box around it.
2. Press **Learn from the corrections**. That takes some seconds. No GPU and no training are needed.
3. Look at the table: missed defects and false alarms, before and after. They are measured on *check photos*, and no version ever learns from those.

![Versions](screenshots/versions.png)

## How it works

1. **Describe.** DINOv2 cuts a photo into 32 × 32 patches and gives 384 numbers for each one. The model is used as it is.
2. **Remember.** All patches of the good photos go into a memory. The idea comes from [PatchCore](https://arxiv.org/abs/2106.08265).
3. **Compare.** A patch of a new photo is suspicious when nothing similar is in the memory. The score of a photo is the average of its 5 most suspicious patches.
4. **Learn from a false alarm.** Only the patches that surprised the system are added to the good memory.
5. **Learn from a defect.** Its patches go into a second memory. From now on, a patch that is closer to a known defect than to anything good gets extra points. So a scratch that looks nearly normal is found, once a person has shown one.
6. **Choose the limit again**, so that it makes the fewest mistakes on all judged photos.

Three details that took some thought:

- **A photo must not judge itself.** Once a photo is in the memory, it fits perfectly. So when the limit is chosen, every photo is scored with a memory that leaves out its own patches.
- **Mistakes can be taken back.** Every version is built from the beginning, from all judged photos. A wrong correction that you remove leaves no trace. You can also go back to an older version.
- **The gain is not always positive.** The page shows it when a new version is worse. That is the purpose of the check photos.

## Files

| File | What it does |
|---|---|
| `main.py` | answers the page |
| `memory.py` | the two memories, the score and the limit. No model, only numbers |
| `station.py` | products, photos, corrections and versions in the database |
| `model.py` | DINOv2 |
| `history.py` | numbers per hour and day |

## API

| Request | What it does |
|---|---|
| `POST /api/products` | new product: `name` and 5 to 100 `files` with good parts |
| `POST /api/products/{id}/inspect` | check one part: `file`, `taken_at`. A camera program can call this |
| `PATCH /api/photos/{id}` | correct it: `{"label": "defect", "area": [10, 20, 30, 40]}` |
| `POST /api/products/{id}/learn` | build a new version |
| `POST /api/products/{id}/check` | add check photos: `label` and `files` |
| `POST /api/products/{id}/versions/{n}/use` | go back to a version |
| `GET /api/products/{id}/history`, `/photos`, `/photos.csv` | history and lists |

## Results

Test data: five products from [VisA](https://github.com/amazon-science/spot-diff) by Amazon: circuit boards, cashew nuts, macaroni, capsules and candles. Each one starts with 10 good photos. Then 40 parts come along the line (20 good, 20 with a defect), and the script gives the right answer for each, like a person would. The table shows the result on 60 other photos per product, which no version ever saw.

| Learned from | Defects found | False alarms | Defect ranked above good (AUROC) |
|---|---|---|---|
| 10 good photos | 92 of 150 (61%) | 21 of 150 (14%) | 0.873 |
| after 20 corrections | 115 of 150 (77%) | 41 of 150 (27%) | 0.843 |
| after 40 corrections | 113 of 150 (75%) | 29 of 150 (19%) | 0.868 |

The corrections help to find more defects, but they also bring more false alarms. The ranking itself does not get better: the corrections mostly move the limit. One photo takes 0.36 seconds.

The products are very different. 30 good and 30 bad photos each, before and after the 40 corrections:

| Product | Missed before → after | False alarms before → after |
|---|---|---|
| Circuit board | 0 → 1 | 8 → 14 |
| Candles | 3 → 1 | 13 → 10 |
| Capsules | 15 → 4 | 0 → 2 |
| Cashew nut | 11 → 10 | 0 → 0 |
| Macaroni | 29 → 21 | 0 → 3 |

Macaroni does not work: the defects are tiny chips and scratches, and most of them are missed. Test such a product with your own photos before you trust the system.

## Limits

- All photos of a product need the same camera, the same light and the part in the same place.
- The photo becomes 448 × 448 pixels. A defect that is smaller than about 1% of the width can get lost. Cut the photo closer to the part.
- It says *that* something looks different, not what kind of defect it is.
- VisA photos come from a table with good light. A real line has motion blur and dust.

## Data and licences

- Sample: 30 photos of *pcb1* from VisA by Y. Zou and others (Amazon), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Made smaller.
- Model: [DINOv2 small](https://huggingface.co/facebook/dinov2-small) by Meta, Apache-2.0.
- MVTec AD, the best known dataset of this kind, does not allow commercial use, so I did not use it.
