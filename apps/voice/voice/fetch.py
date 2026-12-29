"""fetch — the engine's code, models and voices into the image, at build time only, each at a pinned revision and held to
its sha256. A file that differs stops the build.  python fetch.py <engine dir> <models dir>"""
import hashlib
import os
import sys
import time
import urllib.request

BLUE = "https://raw.githubusercontent.com/maxmelichov/BlueTTS/712f7c9491ad7875fc985e24e166afe43ae649b0/"               # MIT
ONNX = "https://huggingface.co/notmax123/BlueTTS2.5-onnx/resolve/95feb5d0cbfc8e5a95bffb067d03537cbf35be3e/"             # MIT
G2P = "https://huggingface.co/notmax123/RenikudPlus/resolve/679c56ca449d41873fb8ff7711ddf7563d28198f/"                  # Apache-2.0

ENGINE = [
    ("blue_onnx/__init__.py", BLUE + "src/blue_onnx/__init__.py", "f07af58b0b5046398ea25e0b9de5242a63b05dc8e62bd298ce10f9c5b27d9dde"),
    ("blue_onnx/text_norm.py", BLUE + "src/blue_onnx/text_norm.py", "ecd2a67075cf6cbacc02367f894c2dfeb31f69944dd77946e8ae870dcf270de1"),
    ("blue_onnx/vocab.json", BLUE + "src/blue_onnx/vocab.json", "9c5ce360977b8b70423a782519bc067681863aae54768105e5aa0fed9f02520d"),
    ("blue_onnx/LICENSE", BLUE + "LICENSE", "54ae7867925aa3b6d2d9c6309a7a0aef5c78647490ae699466cc0bffa00cd917"),
]
MODELS = [
    ("tts.json", ONNX + "tts.json", "862d44194197de4873eccc8bfdab1835d15f98e469a90489df6da8f92a48c7ea"),
    ("vocab.json", ONNX + "vocab.json", "13fba5e735222fcf30d9c062d898982a1ba86d481f11560fbbdf6e0af79417b3"),
    ("uncond.npz", ONNX + "uncond.npz", "1c71c2b2836fd97f4c56eb21e258227650bbe0dcd906f64e2bba58e6ac09e76b"),
    ("stats.npz", ONNX + "stats.npz", "20d44fae010d46b859ee6238609780eb7bd5bf82320bad17b826a5dcfa4ed658"),
    ("duration_predictor_style.onnx", ONNX + "duration_predictor_style.onnx", "3d0347cfc09234b78a20d5fa50b5c402d338fb99825f40ada8c70301edbb60ea"),
    ("text_encoder.onnx", ONNX + "text_encoder.onnx", "f971aa25315b93efff1850b39fe293aa93ae85df69fabf5e5022318cc632973c"),
    ("vector_estimator.onnx", ONNX + "vector_estimator.onnx", "50557b34acfafa4b34f21dae263faa74d3f3169f114ff927599a1eff110d0b6e"),
    ("vocoder.onnx", ONNX + "vocoder.onnx", "b0709df316ff44cc263c04fbf9d17371b16897071a48b79d3634d5f379fb3067"),
    ("model_int8.onnx", G2P + "model_int8.onnx", "0337468fad56eadf5ecc7becfdf21648a4d668de41de5bc27e860141b5afcadd"),
    ("voices/adam.json", BLUE + "voices/adam.json", "c2c7b7daf9d77aad0f76e91ad9ae634a17158a291d6920eb4eb705e522dcc0b2"),
    ("voices/daniel.json", BLUE + "voices/daniel.json", "9f5364c856383de27f5f276557b6160343125dcf80a6019e882cc90d7cbf2d84"),
    ("voices/lily.json", BLUE + "voices/lily.json", "b96c1b0255334e83f1a23a9fe9e599b8af44058308c64775e216fbcb8415f916"),
    ("voices/noa.json", BLUE + "voices/noa.json", "c233f066a7d505306892509649bc80abeb7d0a565687f143e277ec93874a47c8"),
]


def fetch(path: str, url: str, sha256: str) -> int:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for attempt in (1, 2, 3):
        try:
            digest, size = hashlib.sha256(), 0
            with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as f:
                while block := r.read(1 << 20):
                    digest.update(block)
                    f.write(block)
                    size += len(block)
            break
        except OSError as exc:
            if attempt == 3:
                sys.exit(f"{url}: {exc}")
            time.sleep(5 * attempt)
    if digest.hexdigest() != sha256:
        sys.exit(f"{url}: sha256 {digest.hexdigest()}, expected {sha256}")
    return size


if __name__ == "__main__":
    for folder, files in zip(sys.argv[1:3], (ENGINE, MODELS)):
        for name, url, sha256 in files:
            print(f"{name}  {fetch(os.path.join(folder, name), url, sha256):,} bytes", flush=True)
