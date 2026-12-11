"""
Object detection for SiteMind AI.

Two YOLO models run side by side, both exported to ONNX and executed through
onnxruntime on the CPU. No torch at runtime, so the app installs in seconds.

  1. models/yolov8n.onnx     YOLOv8n, COCO weights. Finds people and road
                             vehicles: the "who and what is on site" model.
  2. models/safety_gear.onnx YOLO11n, PPE weights (Apache-2.0, see README).
                             Finds hard hats, hi-vis vests, and the two
                             violations: a bare head, and no vest.

The two are kept separate on purpose. The COCO model is good at general
objects; the PPE model is good at the small, specific classes that matter for
safety, and it is the one whose classes change if you retrain it. A detection
records which model found it (`source`), so the evidence stays honest.

Class maps below are the plug-in point: point SITEMIND_MODEL or
SITEMIND_SAFETY_MODEL at another ONNX file, adjust the map, and the rest of the
app (storage, alerts, evidence, reports) follows.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from typing import Iterable

import numpy as np
from PIL import Image

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_PATH = os.environ.get("SITEMIND_MODEL", os.path.join(BASE_DIR, "models", "yolov8n.onnx"))
SAFETY_MODEL_PATH = os.environ.get("SITEMIND_SAFETY_MODEL", os.path.join(BASE_DIR, "models", "safety_gear.onnx"))

CONF_THRESHOLD = float(os.environ.get("SITEMIND_CONF", "0.25"))
SAFETY_CONF_THRESHOLD = float(os.environ.get("SITEMIND_SAFETY_CONF", "0.30"))
IOU_THRESHOLD = 0.45
INPUT_SIZE = 640

# COCO class names in YOLOv8 index order.
COCO_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat",
    "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack",
    "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball",
    "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
    "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
]

# App-level categories. A class mapped to None is ignored by the demo (a site
# photo full of parked cars should not become site activity).
#   category: personnel | equipment | vehicle | safety_gear | safety_risk | other
COCO_MAP = {
    "person": {"category": "personnel", "label": "Worker"},
    "truck": {"category": "equipment", "label": "Truck"},
    "bus": {"category": "equipment", "label": "Bus"},
    "car": {"category": "vehicle", "label": "Car"},
    "motorcycle": {"category": "vehicle", "label": "Motorcycle"},
    "bicycle": {"category": "vehicle", "label": "Bicycle"},
    "train": {"category": "equipment", "label": "Train"},
}

# PPE model class order: ['hat', 'nohat', 'novest', 'person', 'vest']
SAFETY_NAMES = ["hat", "nohat", "novest", "person", "vest"]
SAFETY_MAP = {
    "hat": {"category": "safety_gear", "label": "Hard hat"},
    "vest": {"category": "safety_gear", "label": "Hi-vis vest"},
    "nohat": {"category": "safety_risk", "label": "No hard hat"},
    "novest": {"category": "safety_risk", "label": "No hi-vis vest"},
    "person": None,  # the COCO model already counts people
}

ACTIVITY_CATEGORIES = {"personnel", "equipment"}
SAFETY_CATEGORIES = {"safety_gear", "safety_risk"}


@dataclass
class Detection:
    class_name: str
    label: str
    category: str
    confidence: float
    x1: float
    y1: float
    x2: float
    y2: float
    source: str = "coco"

    def as_dict(self) -> dict:
        return asdict(self)


def _letterbox(img: np.ndarray, size: int = INPUT_SIZE, color: int = 114):
    """Resize keeping aspect ratio, pad to a square. Returns image, ratio, (pad_x, pad_y)."""
    h, w = img.shape[:2]
    r = min(size / h, size / w)
    nw, nh = int(round(w * r)), int(round(h * r))
    resized = np.array(Image.fromarray(img).resize((nw, nh), Image.BILINEAR))
    canvas = np.full((size, size, 3), color, dtype=np.uint8)
    px, py = (size - nw) // 2, (size - nh) // 2
    canvas[py:py + nh, px:px + nw] = resized
    return canvas, r, (px, py)


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float = IOU_THRESHOLD) -> list[int]:
    """Plain numpy NMS. boxes are xyxy."""
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        i = order[0]
        keep.append(int(i))
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        w = np.clip(xx2 - xx1, 0, None)
        h = np.clip(yy2 - yy1, 0, None)
        inter = w * h
        area_i = (boxes[i, 2] - boxes[i, 0]) * (boxes[i, 3] - boxes[i, 1])
        area_r = (boxes[rest, 2] - boxes[rest, 0]) * (boxes[rest, 3] - boxes[rest, 1])
        iou = inter / np.maximum(area_i + area_r - inter, 1e-9)
        order = rest[iou <= iou_thr]
    return keep


class YoloOnnx:
    """One YOLOv8/YOLO11 detect model, exported to ONNX, running on CPU."""

    def __init__(self, model_path: str, names: list[str], class_map: dict,
                 conf: float, source: str):
        import onnxruntime as ort

        if not os.path.exists(model_path):
            raise FileNotFoundError(
                f"Detection model not found at {model_path}. "
                "The models ship with this project - restore the file, or export your own "
                "YOLOv8/YOLO11 model to ONNX and point the matching env var at it (see README)."
            )
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = int(os.environ.get("SITEMIND_THREADS", "2"))
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.model_path = model_path
        self.names = names
        self.class_map = class_map
        self.conf = conf
        self.source = source
        self.model_version = os.path.basename(model_path)

    def predict(self, img: np.ndarray) -> list[Detection]:
        h0, w0 = img.shape[:2]
        lb, ratio, (px, py) = _letterbox(img)
        x = lb[:, :, ::-1].transpose(2, 0, 1).astype(np.float32) / 255.0
        out = self.session.run(None, {self.input_name: x[None, ...]})[0]
        preds = np.squeeze(out, axis=0).T  # (8400, 4 + n_classes)

        boxes_cxcywh = preds[:, :4]
        class_scores = preds[:, 4:]
        class_ids = class_scores.argmax(axis=1)
        scores = class_scores[np.arange(class_scores.shape[0]), class_ids]

        keep_mask = scores >= self.conf
        if not np.any(keep_mask):
            return []
        boxes_cxcywh, class_ids, scores = boxes_cxcywh[keep_mask], class_ids[keep_mask], scores[keep_mask]

        wanted = np.array([
            (0 <= c < len(self.names)) and self.class_map.get(self.names[c]) is not None
            for c in class_ids
        ])
        if not np.any(wanted):
            return []
        boxes_cxcywh, class_ids, scores = boxes_cxcywh[wanted], class_ids[wanted], scores[wanted]

        cx, cy, w, h = boxes_cxcywh.T
        boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)

        offset = class_ids.astype(np.float32).reshape(-1, 1) * 8192.0
        keep = _nms(boxes + offset, scores)

        results: list[Detection] = []
        for i in keep:
            b = boxes[i]
            x1 = float(np.clip((b[0] - px) / ratio, 0, w0))
            y1 = float(np.clip((b[1] - py) / ratio, 0, h0))
            x2 = float(np.clip((b[2] - px) / ratio, 0, w0))
            y2 = float(np.clip((b[3] - py) / ratio, 0, h0))
            if x2 - x1 < 4 or y2 - y1 < 4:
                continue
            cname = self.names[int(class_ids[i])]
            meta = self.class_map[cname]
            results.append(Detection(
                class_name=cname, label=meta["label"], category=meta["category"],
                confidence=round(float(scores[i]), 4),
                x1=round(x1, 1), y1=round(y1, 1), x2=round(x2, 1), y2=round(y2, 1),
                source=self.source,
            ))
        return results


class Detector:
    """Both models behind one call. Lazy singleton."""

    _instance: "Detector | None" = None

    def __init__(self, coco_path: str = MODEL_PATH, safety_path: str = SAFETY_MODEL_PATH):
        self.site = YoloOnnx(coco_path, COCO_NAMES, COCO_MAP, CONF_THRESHOLD, "coco")
        self.safety = YoloOnnx(safety_path, SAFETY_NAMES, SAFETY_MAP, SAFETY_CONF_THRESHOLD, "safety_gear")
        self.model_version = f"{self.site.model_version}+{self.safety.model_version}"

    @classmethod
    def get(cls) -> "Detector":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def predict(self, image: Image.Image | np.ndarray, conf: float | None = None) -> list[Detection]:
        if isinstance(image, Image.Image):
            img = np.array(image.convert("RGB"))
        else:
            img = image
        if conf is not None:
            self.site.conf = conf
            self.safety.conf = conf
        dets = self.site.predict(img) + self.safety.predict(img)
        dets.sort(key=lambda d: d.confidence, reverse=True)
        return dets


def count_by_category(dets: Iterable[Detection]) -> dict:
    counts = {"personnel": 0, "equipment": 0, "vehicle": 0, "safety_gear": 0, "safety_risk": 0, "other": 0}
    for d in dets:
        counts[d.category] = counts.get(d.category, 0) + 1
    return counts
