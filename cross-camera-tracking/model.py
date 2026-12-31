"""The model that describes how a person looks: person-reidentification-retail-0277 of Intel's Open Model Zoo (Apache-2.0, 5 MB).

It was trained to give similar numbers for two pictures of the same person. It mostly sees clothes, not faces.
"""
import hashlib
import threading
import urllib.request

import cv2
import numpy as np

from shared.models import MODEL_DIR, load_yolo
from shared.problem import Problem

NAME = "person-reidentification-retail-0277"
ADDRESS = f"https://storage.openvinotoolkit.org/repositories/open_model_zoo/2023.0/models_bin/1/{NAME}/FP16/{NAME}"
CHECKSUMS = {       # SHA-384, published by Intel in the file model.yml. A changed or broken file is refused.
    ".xml": "554b403108fea776cb54c971c4c8acfaaeaae3884b5945eefbcbad8b9ed3c84f0382cb72c666c02c07129826a668d79e",
    ".bin": "0466aa71c44a14aa902a609c6500f4bc087cabbfa09c1e5bfb309f0a7e89fcdd9971e0359663e31803e3611bfa4d2353",
}
WIDTH, HEIGHT = 128, 256

loaded = {}
model_lock = threading.Lock()


def get_file(ending: str):
    path = MODEL_DIR / (NAME + ending)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(ADDRESS + ending, timeout=60) as reply:
            data = reply.read()
        if hashlib.sha384(data).hexdigest() != CHECKSUMS[ending]:
            raise ValueError(f"{NAME}{ending} is not the file that we expect")
        path.write_bytes(data)
    return path


def load_model():
    if "model" not in loaded:
        try:
            import openvino
        except ImportError:
            raise Problem("OpenVINO is not installed. Run: pip install -r requirements.txt", 503)
        try:
            files = {ending: get_file(ending) for ending in CHECKSUMS}
            loaded["model"] = openvino.Core().compile_model(str(files[".xml"]), "CPU")
        except Exception as error:
            print(f"Could not load {NAME}: {error}")
            raise Problem("Could not get the model files. Check your internet connection.", 503)
    return loaded["model"]


def describe(pictures: list) -> np.ndarray:
    """One vector of 256 numbers for all pictures of a person: the average, with length 1. Pictures are blue, green, red."""
    vectors = []
    with model_lock:
        model = load_model()
        for picture in pictures:
            data = cv2.resize(picture, (WIDTH, HEIGHT)).transpose(2, 0, 1)[None].astype(np.float32)
            vector = next(iter(model(data).values())).ravel()
            vectors.append(vector / np.linalg.norm(vector))
    average = np.mean(vectors, axis=0)
    return (average / np.linalg.norm(average)).astype(np.float32)


def cut_person(photo):
    """Cut the largest person out of a photo. A photo without a clear person is used as it is."""
    with model_lock:
        if "finder" not in loaded:
            loaded["finder"] = load_yolo("yolo26s.pt")
        boxes = loaded["finder"].predict(photo, classes=[0], conf=0.4, verbose=False)[0].boxes.xyxy.tolist()
    if not boxes:
        return photo
    x1, y1, x2, y2 = (max(0, round(value)) for value in max(boxes, key=lambda box: (box[2] - box[0]) * (box[3] - box[1])))
    return photo[y1:y2, x1:x2]
