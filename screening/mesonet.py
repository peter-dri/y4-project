"""Score a face with Meso4, the network by Afchar et al. (2018). No Django dependency.

The published weights are used unchanged. The arithmetic is written out here, so the
platform does not need a deep-learning library to run about 28,000 numbers.
"""

import base64

import cv2
import numpy as np

SIZE = 256
# The authors crop 2.2 times the eye-to-mouth distance, then widen it by 1.3.
# Faces are prepared the same way here, because the network was trained on such crops.
CROP = 2.2 * 1.3
MIN_FACE = 64
POOLS = (2, 2, 2, 4)
EPSILON = 1e-3  # The Keras default for batch normalisation.
LAYERS = {
    **{f"conv{n}": ("kernel", "bias") for n in range(1, 5)},
    **{f"norm{n}": ("gamma", "beta", "moving_mean", "moving_variance") for n in range(1, 5)},
    **{f"dense{n}": ("kernel", "bias") for n in range(1, 3)},
}


def pack(weights):
    return {
        name: {"shape": list(a.shape), "data": base64.b64encode(a.astype("<f4")).decode()}
        for name, a in weights.items()
    }


def unpack(packed):
    return {
        name: np.frombuffer(base64.b64decode(item["data"]), "<f4").reshape(item["shape"])
        for name, item in packed.items()
    }


def read_h5(path):
    """Read the authors' file. Layer names differ between versions, but their order does not."""
    import h5py

    found = {"conv": [], "norm": [], "dense": []}
    with h5py.File(path) as file:
        for name in file.attrs["layer_names"]:
            group = file[name]
            values = {
                key.split("/")[-1].split(":")[0]: group[key][()]
                for key in (
                    k.decode() if isinstance(k, bytes) else k for k in group.attrs["weight_names"]
                )
            }
            if "gamma" in values:
                found["norm"].append(values)
            elif values:
                found["conv" if values["kernel"].ndim == 4 else "dense"].append(values)
    weights = {}
    for layer, parts in LAYERS.items():
        values = found[layer[:-1]][int(layer[-1]) - 1]
        weights |= {f"{layer}.{part}": np.asarray(values[part], dtype="f4") for part in parts}
    return weights


def convolve(image, kernel, bias):
    """Same-size convolution, padded with zeros. Shapes: (h, w, in) and (k, k, in, out)."""
    planes = [
        sum(
            cv2.filter2D(
                image[:, :, i], cv2.CV_32F, kernel[:, :, i, out], borderType=cv2.BORDER_CONSTANT
            )
            for i in range(kernel.shape[2])
        )
        for out in range(kernel.shape[3])
    ]
    return np.stack(planes, axis=-1) + bias


def pool(image, size):
    height, width, channels = image.shape
    blocks = image.reshape(height // size, size, width // size, size, channels)
    return blocks.max(axis=(1, 3))


def score(face, weights):
    """From 0 to 1, higher meaning closer to the manipulated examples. Takes 256x256 RGB, 0-1."""
    x = face.astype("f4")
    for n, size in enumerate(POOLS, start=1):
        x = np.maximum(convolve(x, weights[f"conv{n}.kernel"], weights[f"conv{n}.bias"]), 0)
        spread = np.sqrt(weights[f"norm{n}.moving_variance"] + EPSILON)
        x = (x - weights[f"norm{n}.moving_mean"]) / spread
        x = pool(x * weights[f"norm{n}.gamma"] + weights[f"norm{n}.beta"], size)
    x = x.reshape(-1) @ weights["dense1.kernel"] + weights["dense1.bias"]
    x = np.where(x > 0, x, 0.1 * x)
    genuine = 1 / (1 + np.exp(-(x @ weights["dense2.kernel"] + weights["dense2.bias"])))
    return float(1 - genuine[0])  # The network itself outputs how genuine a face looks.


def align(image, points):
    """Cut out a face the way the authors did: upright and centred on the nose."""
    height, width = image.shape[:2]
    points = np.array(points, dtype="f4").reshape(5, 2) * (width, height)
    eyes, nose, mouth = points[:2].mean(axis=0), points[2], points[3:].mean(axis=0)
    side = CROP * max(np.linalg.norm(points[0] - points[1]), np.linalg.norm(mouth - eyes))
    if side <= 0:
        return None
    down = mouth - eyes
    angle = -float(np.degrees(np.arctan2(down[0], down[1])))
    move = cv2.getRotationMatrix2D((float(nose[0]), float(nose[1])), angle, SIZE / side)
    move[:, 2] += SIZE / 2 - nose
    face = cv2.warpAffine(image, move, (SIZE, SIZE), borderMode=cv2.BORDER_REFLECT)
    return face[:, :, ::-1].astype("f4") / 255


def score_faces(jpeg, faces, weights):
    """Add a score to each face that is large enough. Others get None."""
    image = cv2.imdecode(np.frombuffer(jpeg, "u1"), cv2.IMREAD_COLOR)
    scored = []
    for face in faces:
        pixels = min(face["box"][2] * image.shape[1], face["box"][3] * image.shape[0])
        aligned = align(image, face["points"]) if pixels >= MIN_FACE else None
        value = None if aligned is None else round(score(aligned, weights), 4)
        scored.append({**face, "score": value})
    return scored
