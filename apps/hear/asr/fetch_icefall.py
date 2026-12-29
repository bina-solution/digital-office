"""The streaming zipformer's own code, for asr/learn_model.py (DGO-4187): icefall's files at a pinned commit, each one's
bytes checked. Run once, by the Dockerfile: python fetch_icefall.py <folder>."""
import hashlib
import os
import sys
import urllib.request

AT = ("https://raw.githubusercontent.com/k2-fsa/icefall/bd32d395254517c309a018aab07fcef529167980/"
      "egs/librispeech/ASR/zipformer/")
FILES = {
    "decoder.py": "b6f3f1b05c84cd1eeccdc5fd391c7971417a7dfcf71e0ff4fa65bbfef8fc153a",
    "export-onnx-streaming.py": "50ac9d518211bc8b14e6907859f11059876da9a19577b9476f7877f8765efcbd",
    "joiner.py": "2d924a5a00f7a2bb2340c1a991f8a71037bcfbc7e98cbabe26527ffa7d4030d4",
    "scaling.py": "ec2318efaf9497e993c1701592493704fcdfd41332d204a151e4c915273bf5cc",
    "scaling_converter.py": "579bff775ef5162f8340fa0be4b886b4ac34e3b1670d773914e1c25b1c9ed7b6",
    "subsampling.py": "9ecb5c2f495cc5b50908ab3324509ee3724be9ce2fe10b090f8695bb68dec4d0",
    "zipformer.py": "4d5365ed19dee07f5a51fcaaa26e18310f7fafbdf2a391e24a7cc01d1b2e8cfe",
}

if __name__ == "__main__":
    os.makedirs(sys.argv[1], exist_ok=True)
    for name, sha in FILES.items():
        data = urllib.request.urlopen(AT + name, timeout=60).read()
        if hashlib.sha256(data).hexdigest() != sha:
            raise SystemExit(f"{name}: not the pinned bytes")
        with open(os.path.join(sys.argv[1], name), "wb") as f:
            f.write(data)
