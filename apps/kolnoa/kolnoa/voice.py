"""kolnoa/voice.py — Hebrew lines -> speech, INSIDE the kolnoa-audio image (Chatterbox Multilingual on CPU torch).

    python3 voice.py line <job.json> <out_dir>      ONE line per container run (job = {"line": {...}})
    python3 voice.py convert <derived_dir>          once: T3 -> bfloat16, s3gen.pt -> safetensors (streamed, no mmap)

A line, in three stages, each model freed before the next loads (the machine has ≈ 2–3 GB free, msg 4507 follow-up):
  1. niqqud: phonikud-onnx (its phonetic marks and «|» removed, so Chatterbox reads plain niqqud), then released;
  2. text -> speech tokens: Chatterbox's T3 in bfloat16 (from the converted file), then released;
  3. tokens -> waveform: S3Gen (flow in KOLNOA_S3GEN_DTYPE, float32 by default; the HiFi-GAN vocoder always float32),
     then Resemble's inaudible Perth watermark, as ChatterboxMultilingualTTS.generate does.
Chatterbox's BUILT-IN voice only (conds.pt). No audio prompt is ever passed: no voice is cloned (brief x4504).
Out: <out_dir>/line-<id>.wav (24 kHz mono). The last stdout line is a JSON report with the cgroup's peak memory.
"""
import gc
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

MODELS = Path(os.environ.get("KOLNOA_MODELS", "/models"))
T3_FILE = "t3_mtl23ls_v2.safetensors"
T3_BF16 = "t3_mtl23ls_v2.bf16.safetensors"
S3_F32 = "s3gen.f32.safetensors"
# standard Hebrew points (U+05B0–U+05BC, U+05C1–U+05C2, U+05C7) are kept; phonikud's phonetic marks are not:
# U+05AB (ole, its stress mark), U+05BD (meteg, its vocal shva), U+05BF (rafe), and the cantillation range.
KEEP = set(range(0x05B0, 0x05BD)) | {0x05C1, 0x05C2, 0x05C7}


def plain_niqqud(text):
    out = []
    for ch in unicodedata.normalize("NFD", text):
        o = ord(ch)
        if 0x0591 <= o <= 0x05C7 and o not in KEEP:
            continue
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out)).replace("|", "")   # «|» is phonikud's prefix boundary


def speakable(text):
    """the script's typography -> what a reader says: guillemets and quote marks go, dashes become a pause"""
    t = re.sub(r"[«»\"“”„]", "", text)
    t = re.sub(r"\s*[—–]\s*", ", ", t)
    t = t.replace("…", ".").replace("׳", "'")
    return re.sub(r"\s+", " ", t).strip()

# ── safetensors, streamed: no mmap (a mapped 2 GB file counts against a 2 GB container and got it killed) ─────────
ST_DT = {"F32": ("float32", 4), "BF16": ("bfloat16", 2), "F16": ("float16", 2), "I64": ("int64", 8), "I32": ("int32", 4),
         "I16": ("int16", 2), "I8": ("int8", 1), "U8": ("uint8", 1), "BOOL": ("bool", 1), "F64": ("float64", 8)}
ST_NAME = {v[0]: k for k, v in ST_DT.items()}


def st_header(path):
    with open(path, "rb") as f:
        n = int.from_bytes(f.read(8), "little")
        head = json.loads(f.read(n))
    head.pop("__metadata__", None)
    return head, 8 + n


def st_iter(path, names=None):
    """(name, tensor) one at a time, read with plain reads; the page cache of each piece is dropped after it"""
    import torch
    head, base = st_header(path)
    items = sorted(head.items(), key=lambda kv: kv[1]["data_offsets"][0])
    with open(path, "rb", buffering=0) as f:
        fd = f.fileno()
        for name, h in items:
            if names is not None and name not in names:
                continue
            a, b = h["data_offsets"]
            f.seek(base + a)
            buf = bytearray(b - a)
            f.readinto(buf)
            try:
                os.posix_fadvise(fd, base + a, b - a, os.POSIX_FADV_DONTNEED)
            except (AttributeError, OSError):
                pass
            dt = getattr(torch, ST_DT[h["dtype"]][0])
            t = torch.frombuffer(buf, dtype=dt) if buf else torch.empty(0, dtype=dt)
            yield name, t.reshape(h["shape"])


def st_write(path, specs, tensors, meta=None):
    """write a safetensors file from (name, dtype_name, shape) specs and an iterator of tensors in the same order"""
    import numpy as np
    head, off = {}, 0
    for name, dt, shape in specs:
        n = int(np.prod(shape)) * ST_DT[ST_NAME[dt]][1] if shape else ST_DT[ST_NAME[dt]][1]
        head[name] = {"dtype": ST_NAME[dt], "shape": list(shape), "data_offsets": [off, off + n]}
        off += n
    if meta:
        head["__metadata__"] = meta
    hb = json.dumps(head, separators=(",", ":")).encode()
    hb += b" " * (-len(hb) % 8)
    tmp = Path(str(path) + ".part")
    with open(tmp, "wb") as f:
        f.write(len(hb).to_bytes(8, "little") + hb)
        for (name, dt, shape), t in zip(specs, tensors):
            f.write(t.contiguous().view(-1).view(__import__("torch").uint8).numpy().tobytes() if t.numel() else b"")
    tmp.rename(path)


def stream_into(model, path):
    """copy a streamed safetensors file into a model's own tensors (cast to their dtype); every key must be there"""
    import torch
    own = model.state_dict()
    head, _ = st_header(path)
    missing = [k for k in own if k not in head]
    if missing:
        raise RuntimeError(f"{Path(path).name} lacks {missing[:5]}")
    with torch.no_grad():
        for k, t in st_iter(path, set(own)):
            own[k].copy_(t)
            del t
    del own
    gc.collect()



def cgroup_mb(name):
    try:
        return round(int(Path(f"/sys/fs/cgroup/{name}").read_text().split()[0]) / 2**20)
    except (OSError, ValueError):
        return None


def stage_mb():
    import resource
    return {"rss_peak_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024), "cgroup_now_mb": cgroup_mb("memory.current")}


def bare(word):
    """a word without its points: the key of the lexicon"""
    return re.sub(r"[\u0591-\u05C7]", "", word or "")


def apply_lexicon(pointed, lexicon):
    """voice/say.json's lexicon: a word the model mis-says gets the pointing written for it. Keys are bare words
    (no niqqud); the value is the pointed form that replaces the word, its punctuation kept."""
    if not lexicon:
        return pointed, []
    table = {bare(k): v for k, v in lexicon.items()}
    used, out = [], []
    for tok in re.split(r"(\s+)", pointed):
        m = re.match(r"^([^א-ת]*)(.*?)([^א-תְ-ׇ]*)$", tok)
        if tok.strip() and m:
            pre, core, post = m.groups()
            key = re.sub(r"[֑-ׇ]", "", core)
            if key in table:
                used.append(key)
                tok = pre + table[key] + post
        out.append(tok)
    return "".join(out), used


def niqqud(text):
    """phonikud-onnx, its tokenizer read from the weights folder (no hub, no cache writes)"""
    import phonikud_onnx.model as pm
    from tokenizers import Tokenizer
    tok = next((MODELS / "hf").rglob("tokenizer.json"))
    pm.Tokenizer = type("LocalTokenizer", (), {"from_pretrained": staticmethod(lambda name: Tokenizer.from_file(str(tok)))})
    from phonikud_onnx import Phonikud
    nik = Phonikud(str(MODELS / "phonikud/phonikud-1.0.int8.onnx"))
    said = speakable(text)
    pointed = plain_niqqud(nik.add_diacritics(said))
    del nik
    gc.collect()
    return said, pointed


def convert(derived):
    """once: T3 float32 -> bfloat16 and s3gen.pt -> float32 safetensors, both streamed (peak ≈ the 1 GB s3gen dict)"""
    import torch
    derived.mkdir(parents=True, exist_ok=True)
    src = MODELS / "chatterbox" / T3_FILE
    head, _ = st_header(src)
    names = sorted(head, key=lambda k: head[k]["data_offsets"][0])
    specs = [(k, "bfloat16" if head[k]["dtype"] in ("F32", "F16", "BF16") else ST_DT[head[k]["dtype"]][0], head[k]["shape"]) for k in names]
    st_write(derived / T3_BF16, specs, (t.to(torch.bfloat16) if t.is_floating_point() else t for _, t in st_iter(src)),
             {"source": T3_FILE, "dtype": "bfloat16"})
    gc.collect()
    sd = torch.load(MODELS / "chatterbox" / "s3gen.pt", map_location="cpu", weights_only=True)
    keys = list(sd)
    st_write(derived / S3_F32, [(k, str(sd[k].dtype).replace("torch.", ""), tuple(sd[k].shape)) for k in keys],
             (sd[k] for k in keys), {"source": "s3gen.pt"})
    del sd
    gc.collect()
    return {"ok": True, "files": {n: (derived / n).stat().st_size for n in (T3_BF16, S3_F32)}, **stage_mb(),
            "cgroup_peak_mb": cgroup_mb("memory.peak")}


def speech_tokens(pointed, ln, ckpt, derived, conds):
    """stage 2: T3 (bfloat16) -> speech tokens; T3 is freed before returning"""
    import torch
    import torch.nn.functional as F
    from chatterbox.mtl_tts import punc_norm
    from chatterbox.models.s3tokenizer import drop_invalid_tokens
    from chatterbox.models.t3 import T3
    from chatterbox.models.t3.modules.cond_enc import T3Cond
    from chatterbox.models.t3.modules.t3_config import T3Config
    from chatterbox.models.tokenizers import MTLTokenizer
    torch.set_default_dtype(torch.bfloat16)          # built straight in bfloat16: no float32 copy ever exists
    try:
        t3 = T3(T3Config.multilingual())
    finally:
        torch.set_default_dtype(torch.float32)
    stream_into(t3, derived / T3_BF16)
    t3 = t3.to(torch.bfloat16).eval()
    tok = MTLTokenizer(str(ckpt / "grapheme_mtl_merged_expanded_v1.json"))
    c = conds.t3
    cond = T3Cond(speaker_emb=c.speaker_emb, cond_prompt_speech_tokens=c.cond_prompt_speech_tokens,
                  emotion_adv=float(ln.get("exaggeration", 0.5)) * torch.ones(1, 1, 1)).to(dtype=torch.bfloat16)
    text_tokens = tok.text_to_tokens(punc_norm(pointed), language_id="he")
    text_tokens = torch.cat([text_tokens, text_tokens], dim=0)          # two rows for classifier-free guidance
    text_tokens = F.pad(text_tokens, (1, 0), value=t3.hp.start_text_token)
    text_tokens = F.pad(text_tokens, (0, 1), value=t3.hp.stop_text_token)
    torch.manual_seed(int(ln.get("seed", 7)))
    with torch.inference_mode():
        out = t3.inference(t3_cond=cond, text_tokens=text_tokens, max_new_tokens=1000,
                           temperature=float(ln.get("temperature", 0.8)), cfg_weight=float(ln.get("cfg_weight", 0.5)),
                           repetition_penalty=2.0, min_p=0.05, top_p=1.0)
        toks = drop_invalid_tokens(out[0]).clone()
    del t3, out, tok
    gc.collect()
    return toks


def waveform(toks, derived, conds, flow_dtype):
    """stage 3: S3Gen flow (float32 or bfloat16) -> mel -> HiFi-GAN (float32) -> watermark"""
    import numpy as np
    import perth
    import torch
    from chatterbox.models.s3gen import S3Gen
    s3 = S3Gen()
    stream_into(s3, derived / S3_F32)
    s3.eval()
    ref = dict(conds.gen)
    if flow_dtype == "bfloat16":
        s3.flow.to(torch.bfloat16)
        ref = {k: (v.to(torch.bfloat16) if torch.is_tensor(v) and v.is_floating_point() else v) for k, v in ref.items()}
    with torch.inference_mode():
        mels = s3.flow_inference(toks, ref_dict=ref, finalize=True).float()
        wav, _ = s3.mel2wav.inference(speech_feat=mels, cache_source=torch.zeros(1, 1, 0))
        wav[:, :len(s3.trim_fade)] *= s3.trim_fade
    a = wav.squeeze(0).cpu().numpy().astype(np.float32)
    del s3, mels, wav
    gc.collect()
    return perth.PerthImplicitWatermarker().apply_watermark(a, sample_rate=24000).astype(np.float32)


def line(job_f, out):
    job = json.loads(Path(job_f).read_text(encoding="utf-8"))
    ln = job["line"]
    out.mkdir(parents=True, exist_ok=True)
    import soundfile as sf
    import torch
    torch.set_num_threads(int(os.environ.get("OMP_NUM_THREADS", "2")))
    ckpt, derived = MODELS / "chatterbox", MODELS / "derived"
    from chatterbox.mtl_tts import Conditionals
    mem, t0 = {}, time.time()
    # voice/say.json (sound.voice): «say» = the words as they are SAID when the script's spelling misleads the model,
    # «lexicon» = word -> its pointed form, «niqqud» = the whole pointed line written by hand
    said, pointed = niqqud(ln.get("say") or ln["text"])
    fixed = []
    if ln.get("niqqud"):
        pointed, fixed = ln["niqqud"], ["(line)"]
    else:
        pointed, fixed = apply_lexicon(pointed, ln.get("lexicon"))
    mem["after_niqqud"] = stage_mb()
    print("stage after_niqqud", json.dumps(mem["after_niqqud"]), file=sys.stderr, flush=True)
    conds = Conditionals.load(ckpt / "conds.pt", map_location="cpu")
    t1 = time.time()
    toks = speech_tokens(pointed, ln, ckpt, derived, conds)
    mem["after_t3"] = stage_mb()
    print("stage after_t3", json.dumps(mem["after_t3"]), file=sys.stderr, flush=True)
    t2 = time.time()
    flow_dtype = os.environ.get("KOLNOA_S3GEN_DTYPE", "float32")
    a = waveform(toks, derived, conds, flow_dtype)
    mem["after_s3gen"] = stage_mb()
    print("stage after_s3gen", json.dumps(mem["after_s3gen"]), file=sys.stderr, flush=True)
    f = out / f"line-{ln['id']}.wav"
    sf.write(str(f), a, 24000, subtype="PCM_16")
    return {"ok": True, "id": ln["id"], "speaker": ln.get("speaker", ""), "text": ln["text"], "said": said,
            "niqqud": pointed, "lexicon_used": fixed, "wav": str(f), "sr": 24000, "seconds": round(len(a) / 24000, 2), "speech_tokens": int(toks.numel()),
            "t3_dtype": "bfloat16", "s3gen_flow_dtype": flow_dtype, "vocoder_dtype": "float32",
            "took_s": {"niqqud": round(t1 - t0, 1), "t3": round(t2 - t1, 1), "s3gen": round(time.time() - t2, 1)},
            "memory": mem, "cgroup_peak_mb": cgroup_mb("memory.peak"), "cgroup_max_mb": cgroup_mb("memory.max")}


def main(argv):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    if argv and argv[0] == "convert":
        doc = convert(Path(argv[1]))
    elif argv and argv[0] == "line":
        doc = line(argv[1], Path(argv[2]))
    else:
        print("usage: voice.py line <job.json> <out_dir> | convert <derived_dir>", file=sys.stderr)
        return 2
    print(json.dumps(doc, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
