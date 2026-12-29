"""The small streaming model, continued on the DGO's own recordings — on a CPU (DGO-4187).

Run as a process of its own by asr/learn.py, never imported by the service: torch and a training step are its memory,
which goes back when it ends.

    python -m asr.learn_model train  <rows.jsonl> <out.pt> --base <model.pt> --minutes 300
    python -m asr.learn_model eval   <model.pt> <rows.jsonl> --split test
    python -m asr.learn_model export <model.pt> <dir>
    python -m asr.learn_model check  <rows.jsonl> <name>=<dir of int8 files> …

A row is one clip: {"id", "wav" (16 kHz mono), "ref", "split"} — split train | test | general-train | general.

WHAT IT RUNS. The model is icefall's Zipformer2 transducer (ivrit-ai/zipformer2-66m-streaming-he: `model.pt` beside the
int8 files hear already runs). Its code is icefall's own, fetched into the image at a pinned commit (/opt/icefall, see
the Dockerfile). icefall imports k2, a compiled package with no wheel for this torch: the model takes from it only two
activations, written here in torch, and the pruned loss, in whose place stands torchaudio's whole RNN-T loss — clips are
at most 18 s, so the whole lattice fits. Checked 2026-12-27: on the owner's clips this model, loaded here, writes word
for word what the live int8 files write (0 of 73 words differ), and the same 7.65% / 7.4% over 112 clips.

WHAT IS TRAINED. The upper stacks, the predictor and the joiner (--from-stack 3: 48M of the 66M), each tensor's step
relative to its own size, on a cosine down to 5%. Ordinary Hebrew is mixed into every epoch, so it is not forgotten;
whether it was is measured (split `general`), and learn.py refuses a model that lost it.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import random
import sys
import time
import types

import torch
import torch.nn.functional as F

from .learn_text import edits, words

ICEFALL = os.environ.get("SPEECH_ICEFALL_DIR", "/opt/icefall")


# ── the packages icefall's files import, as far as this model uses them ─────────────────────────────────────────────
def _swoosh(shift: float, off: float):
    def value(x):
        return F.softplus(x - shift) - 0.08 * x - off

    def both(x):
        return value(x), torch.sigmoid(x - shift) - 0.08
    return value, both


def _make_pad_mask(lengths, max_len: int = 0):
    n = max(max_len, int(lengths.max()))
    return torch.arange(n, device=lengths.device)[None] >= lengths[:, None]


def _stubs() -> None:
    k2, ice = types.ModuleType("k2"), types.ModuleType("icefall")
    left, left_d = _swoosh(4.0, 0.035)
    right, right_d = _swoosh(1.0, 0.313261687)
    k2.swoosh_l = k2.swoosh_l_forward = left
    k2.swoosh_r = k2.swoosh_r_forward = right
    k2.swoosh_l_forward_and_deriv, k2.swoosh_r_forward_and_deriv = left_d, right_d
    utils = types.ModuleType("icefall.utils")
    utils.make_pad_mask = _make_pad_mask
    utils.torch_autocast = lambda *a, **k: torch.autocast("cpu", enabled=False)
    utils.num_tokens, utils.str2bool = None, bool
    utils.get_onnx_export_kwargs = lambda: {"dynamo": False}     # the exporter icefall's wrappers were written for
    face = types.ModuleType("encoder_interface")
    face.EncoderInterface = torch.nn.Module
    ckpt = types.ModuleType("icefall.checkpoint")
    for name in ("average_checkpoints", "average_checkpoints_with_averaged_model", "find_checkpoints", "load_checkpoint"):
        setattr(ckpt, name, None)
    train = types.ModuleType("train")
    train.add_model_arguments = train.get_model = train.get_params = None
    sys.modules.update({"k2": k2, "icefall": ice, "icefall.utils": utils, "icefall.checkpoint": ckpt,
                        "encoder_interface": face, "train": train})
    if not hasattr(torch.jit, "script"):    # gone in torch 2.16; the predictor has no branch on data: its trace is the graph
        torch.jit.script = lambda module: module
    sys.path.insert(0, ICEFALL)


_stubs()
from decoder import Decoder  # noqa: E402
from joiner import Joiner  # noqa: E402
from scaling import ScheduledFloat  # noqa: E402
from subsampling import Conv2dSubsampling  # noqa: E402
from zipformer import Zipformer2  # noqa: E402


class Model(torch.nn.Module):
    """encoder_embed, encoder, decoder, joiner under icefall's own names: its state dict loads, and is written back."""

    def __init__(self, c: dict) -> None:
        super().__init__()

        def ints(key):
            v = c[key]
            if isinstance(v, str):
                return tuple(int(x) for x in v.split(","))
            return tuple(v) if isinstance(v, (list, tuple)) else (int(v),)

        def dropout():
            return ScheduledFloat((0.0, 0.3), (20000.0, 0.1))
        dims = ints("encoder_dim")
        self.encoder_embed = Conv2dSubsampling(80, dims[0], dropout=dropout())
        self.encoder = Zipformer2(
            output_downsampling_factor=2, downsampling_factor=ints("downsampling_factor"),
            num_encoder_layers=ints("num_encoder_layers"), encoder_dim=dims,
            encoder_unmasked_dim=ints("encoder_unmasked_dim"), query_head_dim=ints("query_head_dim"),
            pos_head_dim=ints("pos_head_dim"), value_head_dim=ints("value_head_dim"), pos_dim=int(c["pos_dim"]),
            num_heads=ints("num_heads"), feedforward_dim=ints("feedforward_dim"),
            cnn_module_kernel=ints("cnn_module_kernel"), dropout=dropout(), warmup_batches=4000.0, causal=True,
            chunk_size=(64,), left_context_frames=(256,))
        self.decoder = Decoder(vocab_size=int(c["vocab_size"]), decoder_dim=int(c["decoder_dim"]), blank_id=0,
                               context_size=int(c["context_size"]))
        self.joiner = Joiner(encoder_dim=max(dims), decoder_dim=int(c["decoder_dim"]),
                             joiner_dim=int(c["joiner_dim"]), vocab_size=int(c["vocab_size"]))

    def encode(self, feats):
        x, n = self.encoder_embed(feats[None], torch.tensor([len(feats)]))
        y, m = self.encoder(x.permute(1, 0, 2), n, _make_pad_mask(n))
        return y.permute(1, 0, 2)[:, :int(m[0])]


def load(path: str):
    """(model, its tokenizer, the checkpoint). weights_only: a checkpoint is data, never code."""
    d = torch.load(path, map_location="cpu", weights_only=True)
    m = Model(d["config"])
    missing, _extra = m.load_state_dict(d["model"], strict=False)    # extra: the pruned loss's two projections
    if missing:
        raise SystemExit(f"not in the checkpoint: {missing[:5]}")
    for mod in m.modules():                                          # every schedule at its end: not a cold start
        if hasattr(mod, "batch_count"):
            mod.batch_count = 1e6
    import sentencepiece

    proto = d["tokenizer"]
    sp = sentencepiece.SentencePieceProcessor(
        model_proto=proto.encode("latin1") if isinstance(proto, str) else bytes(proto))
    return m, sp, d


def _wav(path: str):
    import soundfile

    x, rate = soundfile.read(path, dtype="float32")
    if rate != 16000:
        raise SystemExit(f"{path}: {rate} Hz, not 16000")
    return torch.from_numpy(x)


def _seconds(path: str) -> float:
    import soundfile

    return soundfile.info(path).duration


def _fbank(x):
    from torchaudio.compliance.kaldi import fbank

    return fbank(x[None], num_mel_bins=80, sample_frequency=16000, dither=0.0, snip_edges=False,
                 high_freq=-400.0, low_freq=20.0)


@torch.inference_mode()
def greedy(m: Model, sp, x) -> str:
    """What the live engine writes for this clip: chunk 64, greedy, a second and a half of silence after it."""
    m.eval()
    enc = m.joiner.encoder_proj(m.encode(_fbank(torch.cat([x, torch.zeros(24000)]))))[0]
    hyp = [0, 0]

    def predict():
        return m.joiner.decoder_proj(m.decoder(torch.tensor([hyp[-2:]]), need_pad=False))[0, 0]
    dec = predict()
    for t in range(len(enc)):
        k = int(m.joiner(enc[t], dec, project_input=False).argmax())
        if k:
            hyp.append(k)
            dec = predict()
    return sp.decode(hyp[2:])


def score(m: Model, sp, rows: list[dict], tag: str) -> dict:
    n = wrong = 0
    out = []
    for r in rows:
        hyp = greedy(m, sp, _wav(r["wav"]))
        ref = words(r["ref"])
        e = edits(ref, words(hyp))
        n, wrong = n + len(ref), wrong + e
        out.append({"id": r["id"], "hyp": hyp, "err": e, "n": len(ref)})
    res = {"score": tag, "clips": len(rows), "words": n, "errors": wrong, "wer": round(100 * wrong / max(1, n), 2)}
    print(json.dumps(res), flush=True)
    return {**res, "rows": out}


def _loss(m: Model, x, y: list[int]):
    from torchaudio.functional import rnnt_loss

    if random.random() < 0.5:                                       # the same words a little slower or faster
        x = F.interpolate(x[None, None], scale_factor=1 / random.choice((0.93, 0.96, 1.04, 1.07)), mode="linear")[0, 0]
    f = _fbank(x).clone()
    mean = f.mean()
    for _ in range(2):                                              # a band and a moment hidden (SpecAugment)
        w, a = random.randint(0, 12), random.randint(0, 67)
        f[:, a:a + w] = mean
        w = random.randint(0, max(1, min(30, len(f) // 12)))
        a = random.randint(0, max(0, len(f) - w))
        f[a:a + w] = mean
    enc = m.encode(f)
    dec = m.decoder(torch.tensor([[0] + y]))
    return rnnt_loss(m.joiner(enc[:, :, None], dec[:, None]), torch.tensor([y], dtype=torch.int32),
                     torch.tensor([enc.shape[1]], dtype=torch.int32), torch.tensor([len(y)], dtype=torch.int32),
                     blank=0, reduction="sum")


def _save(path: str, d: dict, m: Model) -> None:
    tmp = path + ".tmp"
    torch.save({**d, "model": {**d["model"], **m.state_dict()}}, tmp)
    os.replace(tmp, path)


def _resume(path: str, m: Model) -> dict | None:
    """Where the night before stopped, its weights put into the model; None: there is none, or it cannot be read."""
    if not path or not os.path.isfile(path):
        return None
    try:
        was = torch.load(path, map_location="cpu", weights_only=True)
        m.load_state_dict(was.pop("model"))
        return was
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"the training kept from another night cannot be read: {exc}") from exc


def train(a: argparse.Namespace) -> None:
    """Epochs until there were --epochs of them, or the minutes are up: then --progress holds where it stopped, and the
    next night goes on from there (a night on one busy core is about one epoch). After each: both scores, and the checkpoint kept when the office's own test is
    better than every one before it (by --gain points at least, against the start) and ordinary Hebrew is within --lose points of where it started."""
    torch.manual_seed(7)
    random.seed(7)
    with open(a.rows, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    m, sp, d = load(a.base)
    own: list = []
    general: list = []
    for r in rows:
        if r["split"] not in ("train", "general-train"):
            continue
        y, seconds = sp.encode(r["ref"]), _seconds(r["wav"])
        if 0 < len(y) <= 130 and len(y) < seconds * 24:              # the sound is read at its step: hours of it do not fit
            (own if r["split"] == "train" else general).append((r["wav"], y, seconds))
    if not own:
        raise SystemExit("no clip to learn from")
    own.sort()                                             # the table comes shuffled; an epoch's order is its own
    test = [r for r in rows if r["split"] == "test"]
    plain = [r for r in rows if r["split"] == "general"]
    t0, end = time.time(), a.minutes * 60
    was = _resume(a.progress, m)
    first = was["first"] if was else score(m, sp, test, "test before")
    first_plain = was["first_plain"] if was else score(m, sp, plain, "general before")
    best = was["best"] if was else first["wer"]
    for p in m.encoder_embed.parameters():
        p.requires_grad_(a.from_stack <= 0)
    for i, stack in enumerate(m.encoder.encoders):
        for p in stack.parameters():
            p.requires_grad_(i >= a.from_stack)
    ps = [p for p in m.parameters() if p.requires_grad]
    opt = torch.optim.AdamW([{"params": [p], "lr": a.rel * max(1e-3, float(p.detach().pow(2).mean().sqrt()))} for p in ps],
                            betas=(0.9, 0.98), weight_decay=0.0)
    base = [g["lr"] for g in opt.param_groups]
    print(json.dumps({"clips": len(own), "minutes": round(sum(c[2] for c in own) / 60, 1),
                      "general_clips": len(general), **({"goes_on": [was["epoch"], was["at"]]} if was else {})}), flush=True)
    step, epoch, at = 0, was["epoch"] if was else 1, was["at"] if was else 0       # the epoch being done, and its next clip

    def keep_place() -> None:
        if a.progress:
            tmp = a.progress + ".tmp"
            torch.save({"model": m.state_dict(), "epoch": epoch, "at": at, "first": first, "first_plain": first_plain,
                        "best": best}, tmp)
            os.replace(tmp, a.progress)

    while time.time() - t0 < end and epoch <= a.epochs:
        # a bank of many hours: a different part of it each epoch, so an epoch stays one night's work
        order = random.Random(epoch)                       # the same order when an epoch is taken up again
        data = order.sample(own, min(len(own), a.clips)) + order.sample(general, min(len(general), a.general))
        order.shuffle(data)
        run = []
        for i in range(at, len(data), a.accum):
            m.train()
            batch = data[i:i + a.accum]
            toks = sum(len(y) for _, y, _ in batch)
            part = min(1.0, (epoch - 1 + i / len(data)) / a.epochs)
            for g, lr in zip(opt.param_groups, base):
                g["lr"] = lr * min(1.0, (step + 1) / 10) * (0.05 + 0.95 * 0.5 * (1 + math.cos(math.pi * part)))
            total = 0.0
            for wav, y, _ in batch:
                v = _loss(m, _wav(wav), y)
                if torch.isfinite(v):
                    (v / toks).backward()
                    total += float(v)
            torch.nn.utils.clip_grad_norm_(ps, 5.0)
            opt.step()
            opt.zero_grad(set_to_none=True)
            step += 1
            run.append(total / toks)
            at = i + a.accum
            if step % 10 == 0:
                keep_place()
            if time.time() - t0 >= end:
                break
        keep_place()
        if at < len(data):
            break                                          # the night ended in the middle of it
        print(json.dumps({"epoch": epoch, "step": step, "loss": round(sum(run) / max(1, len(run)), 4),
                          "minutes": round((time.time() - t0) / 60, 1)}), flush=True)
        now, now_plain = score(m, sp, test, "test"), score(m, sp, plain, "general")
        # the first one kept beats the start by --gain points: over a few hundred words, less than that is chance
        if now["wer"] < best and now["wer"] <= first["wer"] - a.gain and now_plain["wer"] <= first_plain["wer"] + a.lose:
            best = now["wer"]
            _save(a.out, d, m)
            print(json.dumps({"kept": epoch, "wer": now["wer"], "general": now_plain["wer"], "words": first["words"],
                              "before": {"test": first["wer"], "general": first_plain["wer"]}}), flush=True)
        epoch, at = epoch + 1, 0
        keep_place()
    print(json.dumps({"done": True, "before": {"test": first["wer"], "general": first_plain["wer"]}, "best": best,
                      "words": first["words"], "epochs": epoch - 1, "left": a.epochs - epoch + 1}), flush=True)


def check(table: str, models: list[str]) -> None:
    """Each `name=folder` of int8 files hears the test's clips and ordinary Hebrew's as the service will: sherpa-onnx,
    the clip, a second and a half of quiet. What decides is this, never the training's own score."""
    import numpy as np
    import sherpa_onnx

    with open(table, encoding="utf-8") as f:
        rows = [r for r in map(json.loads, f) if r["split"] in ("test", "general")]
    for item in models:
        name, folder = item.split("=", 1)
        rec = sherpa_onnx.OnlineRecognizer.from_transducer(
            num_threads=1, model_type="zipformer2",
            **{k: os.path.join(folder, k + ".int8.onnx") for k in ("encoder", "decoder", "joiner")},
            tokens=os.path.join(folder, "tokens.txt"))
        total: dict[str, list[int]] = {"test": [0, 0], "general": [0, 0]}
        for r in rows:
            s = rec.create_stream()
            s.accept_waveform(16000, _wav(r["wav"]).numpy())
            s.accept_waveform(16000, np.zeros(24000, dtype=np.float32))
            s.input_finished()
            while rec.is_ready(s):
                rec.decode_stream(s)
            hyp, ref = rec.get_result(s), words(r["ref"])
            hyp = hyp if isinstance(hyp, str) else hyp.text
            total[r["split"]][0] += edits(ref, words(hyp))
            total[r["split"]][1] += len(ref)
        for split, (e, n) in total.items():
            print(json.dumps({"model": name, "split": split, "words": n, "errors": e, "wer": round(100 * e / max(1, n), 2)}),
                  flush=True)


@torch.no_grad()
def export(path: str, out: str) -> None:
    """The three int8 files sherpa-onnx runs, and tokens.txt, by icefall's own export functions."""
    spec = importlib.util.spec_from_file_location("icefall_export", os.path.join(ICEFALL, "export-onnx-streaming.py"))
    x = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(x)
    m, sp, _ = load(path)
    os.makedirs(out, exist_ok=True)
    m.eval()
    x.convert_scaled_to_non_scaled(m, inplace=True)
    x.export_decoder_model_onnx(x.OnnxDecoder(decoder=m.decoder, decoder_proj=m.joiner.decoder_proj),
                                f"{out}/decoder.onnx", opset_version=13)
    x.export_joiner_model_onnx(x.OnnxJoiner(output_linear=m.joiner.output_linear), f"{out}/joiner.onnx", opset_version=13)
    x.export_encoder_model_onnx(x.OnnxEncoder(encoder=m.encoder, encoder_embed=m.encoder_embed,
                                              encoder_proj=m.joiner.encoder_proj), f"{out}/encoder.onnx", opset_version=13)
    for name, ops in (("encoder", ["MatMul"]), ("decoder", ["MatMul", "Gather"]), ("joiner", ["MatMul"])):
        x.quantize_dynamic(model_input=f"{out}/{name}.onnx", model_output=f"{out}/{name}.int8.onnx",
                           op_types_to_quantize=ops, weight_type=x.QuantType.QInt8)
        os.unlink(f"{out}/{name}.onnx")
    with open(f"{out}/tokens.txt", "w", encoding="utf-8") as f:
        for i in range(sp.get_piece_size()):
            f.write(f"{sp.id_to_piece(i)} {i}\n")
    print(json.dumps({"exported": sorted(os.listdir(out))}), flush=True)


def main() -> None:
    p = argparse.ArgumentParser(prog="learn_model")
    s = p.add_subparsers(dest="do", required=True)
    e = s.add_parser("eval")
    e.add_argument("model")
    e.add_argument("rows")
    e.add_argument("--split", default="test")
    t = s.add_parser("train")
    t.add_argument("rows")
    t.add_argument("out")
    t.add_argument("--base", required=True)
    t.add_argument("--minutes", type=float, default=300)
    t.add_argument("--epochs", type=int, default=6)
    t.add_argument("--progress", default="")
    t.add_argument("--from-stack", type=int, default=3)
    t.add_argument("--rel", type=float, default=4e-4)
    t.add_argument("--accum", type=int, default=8)
    t.add_argument("--general", type=int, default=40)
    t.add_argument("--clips", type=int, default=500)
    t.add_argument("--gain", type=float, default=0.3)
    t.add_argument("--lose", type=float, default=1.0)
    x = s.add_parser("export")
    x.add_argument("model")
    x.add_argument("out")
    c = s.add_parser("check")
    c.add_argument("rows")
    c.add_argument("models", nargs="+")
    a = p.parse_args()
    try:                                       # out of memory, this is what goes — never the service beside it
        with open("/proc/self/oom_score_adj", "w", encoding="ascii") as f:
            f.write("1000")
    except OSError:
        pass
    if a.do == "train":
        train(a)
    elif a.do == "check":
        check(a.rows, a.models)
    elif a.do == "export":
        export(a.model, a.out)
    else:
        m, sp, _ = load(a.model)
        with open(a.rows, encoding="utf-8") as f:
            rows = [r for r in map(json.loads, f) if r["split"] == a.split]
        for r in score(m, sp, rows, a.split)["rows"]:
            print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
