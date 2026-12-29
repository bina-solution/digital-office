"""DGO-4180: score KwsEval's runs. Stdlib only.

    python3 score.py <runs_dir> <index.json>

Each run is <voice>-<snr>.tsv: the detector learned the other three voices' «היי עזריה» and heard <voice>'s
(positives), every voice's look-alike phrases (neg-*), and FLEURS Hebrew read speech (everything else).
A detection: a positive whose lowest score is under the threshold. A false accept: a dip under the threshold in a
negative; dips closer than the detector's refractory (150 frames) are one.
"""
import json, os, sys
from collections import defaultdict

REFRACTORY = 150


def load(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        p = line.rstrip("\n").split("\t")
        if len(p) < 3:
            continue
        dips = []
        if len(p) > 3 and p[3]:
            for d in p[3].split(" "):
                f, s = d.split(":")
                dips.append((int(f), float(s)))
        rows.append((os.path.basename(p[0]), float(p[1]), float(p[2]), dips))
    return rows


def events(dips, t):
    n, last = 0, -10 ** 9
    for f, s in dips:
        if s < t and f - last >= REFRACTORY:
            n += 1
            last = f
    return n


def main():
    runs_dir, index = sys.argv[1], sys.argv[2]
    text = {r["file"]: r["text"] for r in json.load(open(index, encoding="utf-8"))}
    runs = {f[:-4]: load(os.path.join(runs_dir, f)) for f in sorted(os.listdir(runs_dir)) if f.endswith(".tsv")}
    ts = [round(x * 0.1, 1) for x in range(10, 81)]
    by_snr = defaultdict(list)
    for name, rows in runs.items():
        by_snr[name.split("-", 1)[1]].append((name, rows))
    best = {}
    for snr, group in sorted(by_snr.items()):
        print(f"\n== noise: {snr} ==  (folds: {', '.join(n for n, _ in group)})")
        print(f"{'thr':>5} {'detect':>8} {'FA/h speech':>12} {'look-alike FA':>14}")
        table = []
        for t in ts:
            pos = det = 0
            fa = 0
            hours = 0.0
            la = la_n = 0
            for _, rows in group:
                for f, sec, mn, dips in rows:
                    if f.startswith("pos-"):
                        pos += 1
                        det += mn < t
                    elif f.startswith("neg-"):
                        la_n += 1
                        la += mn < t
                    else:
                        hours += max(0.0, sec - 1.0) / 3600
                        fa += events(dips, t)
            table.append((t, det / max(1, pos), fa / max(1e-9, hours), la / max(1, la_n), pos, hours))
        for t, d, fah, lar, pos, hours in table:
            if abs(t * 2 - round(t * 2)) < 1e-6:
                print(f"{t:5.1f} {100 * d:7.1f}% {fah:12.2f} {100 * lar:13.1f}%")
        ok = [r for r in table if r[2] <= 0.5]
        pick = max(ok, key=lambda r: (r[1], -r[2])) if ok else min(table, key=lambda r: r[2])
        best[snr] = pick
        print(f"pick (FA ≤ 0.5/h): thr {pick[0]} detect {100 * pick[1]:.1f}% FA/h {pick[2]:.2f} look-alike {100 * pick[3]:.1f}%"
              f"  [{pick[4]} positives, {pick[5]:.2f} h speech]")
    # per phrase, at the pick for the quietest condition
    snr0 = "none" if "none" in best else sorted(best)[0]
    t = best[snr0][0]
    print(f"\n== look-alike phrases at thr {t} ({snr0}) ==")
    per = defaultdict(lambda: [0, 0])
    for _, rows in by_snr[snr0]:
        for f, sec, mn, dips in rows:
            if f.startswith("neg-"):
                per[text.get(f, f)][1] += 1
                per[text.get(f, f)][0] += mn < t
    for k, (a, n) in sorted(per.items(), key=lambda kv: -kv[1][0]):
        print(f"  {a}/{n}  {k}")
    print("\n== positives missed at that threshold ==")
    for name, rows in by_snr[snr0]:
        miss = [f"{f}({mn:.2f})" for f, sec, mn, dips in rows if f.startswith("pos-") and mn >= t]
        if miss:
            print(f"  {name}: {' '.join(miss)}")


if __name__ == "__main__":
    main()
