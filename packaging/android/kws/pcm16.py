"""DGO-4180: WAV (float32 or PCM16, any channels) -> 16-bit PCM mono, same rate. Stdlib only.

    python3 pcm16.py <in_dir> <out_dir>
"""
import array, os, struct, sys


def read(path):
    b = open(path, "rb").read()
    if b[:4] != b"RIFF" or b[8:12] != b"WAVE":
        raise ValueError("not a wav")
    i, fmt, data = 12, None, None
    while i + 8 <= len(b):
        cid, n = b[i:i + 4], struct.unpack("<I", b[i + 4:i + 8])[0]
        body = b[i + 8:i + 8 + n]
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
            if fmt[0] == 0xFFFE and len(body) >= 26:          # WAVE_FORMAT_EXTENSIBLE: the real tag is in the GUID
                fmt = (struct.unpack("<H", body[24:26])[0],) + fmt[1:]
        elif cid == b"data":
            data = body
        i += 8 + n + (n & 1)
    tag, ch, rate, _, _, bits = fmt
    if tag == 3 and bits == 32:
        a = array.array("f"); a.frombytes(data[:len(data) // 4 * 4])
        x = [max(-1.0, min(1.0, v)) for v in a]
    elif tag == 1 and bits == 16:
        a = array.array("h"); a.frombytes(data[:len(data) // 2 * 2])
        x = [v / 32768.0 for v in a]
    else:
        raise ValueError(f"format {tag}/{bits}")
    if ch > 1:
        x = [sum(x[j:j + ch]) / ch for j in range(0, len(x) - ch + 1, ch)]
    return rate, x


def write(path, rate, x):
    pcm = array.array("h", (int(round(v * 32767)) for v in x))
    d = pcm.tobytes()
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVE")
        f.write(b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16))
        f.write(b"data" + struct.pack("<I", len(d)) + d)


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    os.makedirs(dst, exist_ok=True)
    n = sec = 0
    for f in sorted(os.listdir(src)):
        if not f.endswith(".wav"):
            continue
        try:
            rate, x = read(os.path.join(src, f))
        except ValueError as e:
            print("skip", f, e)
            continue
        if rate != 16000:
            print("skip", f, "rate", rate)
            continue
        write(os.path.join(dst, f), rate, x)
        n += 1
        sec += len(x) / rate
    print(f"{n} files, {sec / 3600:.2f} h")
