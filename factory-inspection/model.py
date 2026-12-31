"""DINOv2 (small, Apache-2.0) describes every small patch of a photo with 384 numbers. It is used as it is, without training."""
import threading

import numpy as np
from PIL import Image

from shared.models import MODEL_DIR
from shared.problem import Problem

NAME, VERSION = "facebook/dinov2-small", "ed25f3a31f01632728cabb09d1542f84ab7b0056"      # one fixed version, so results can be repeated
PATCH, SIDE = 14, 448                # the photo is resized to 448 x 448 pixels, so there are 32 x 32 patches
GRID = (SIDE // PATCH, SIDE // PATCH)
MEAN, SPREAD = np.array([0.485, 0.456, 0.406]), np.array([0.229, 0.224, 0.225])      # how the model was trained

loaded = {}
model_lock = threading.Lock()


def load_model():
    if "model" not in loaded:
        try:
            import torch
            from transformers import Dinov2Model
        except ImportError:
            raise Problem("The model library is not installed. Run: pip install -r requirements.txt", 503)
        try:
            model = Dinov2Model.from_pretrained(NAME, revision=VERSION, cache_dir=MODEL_DIR).eval()
        except Exception as error:
            print(f"Could not load {NAME}: {error}")
            raise Problem("Could not get the model files. Check your internet connection.", 503)
        loaded["device"] = "cuda" if torch.cuda.is_available() else "cpu"
        loaded["model"] = model.to(loaded["device"])
    return loaded["model"], loaded["device"]


def describe(photo: Image.Image) -> np.ndarray:
    """One row of numbers per patch, row by row from the top left. Every row has length 1, so a product gives the similarity."""
    import torch

    pixels = (np.asarray(photo.resize((SIDE, SIDE), Image.Resampling.BICUBIC), np.float32) / 255 - MEAN) / SPREAD
    with model_lock, torch.inference_mode():
        model, device = load_model()
        answer = model(torch.from_numpy(pixels.transpose(2, 0, 1)[None].astype(np.float32)).to(device))
        patches = answer.last_hidden_state[0, 1:].float().cpu().numpy()       # the first row describes the whole photo
    return (patches / np.linalg.norm(patches, axis=1, keepdims=True)).astype(np.float32)
