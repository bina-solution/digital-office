"""`dgo comfyui run`, inside the container: the picture from standard input, the recipe and its options as words; waits,
says each state on standard error, and prints the result's file name."""
import json
import sys
import time
import urllib.error
import urllib.request as u
import uuid

BASE = "http://127.0.0.1:8080"


def call(path, data=None, kind=""):
    try:
        with u.urlopen(u.Request(BASE + path, data, {"Content-Type": kind} if kind else {}), timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            words = json.load(e).get("error")
        except ValueError:
            words = None
        sys.exit(f"comfyui: {words or e}")


def main():
    fields = {"recipe": sys.argv[1], **dict(a.split("=", 1) for a in sys.argv[2:])}
    mark = uuid.uuid4().hex
    body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
    body += f'--{mark}\r\nContent-Disposition: form-data; name="image"; filename="in"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
    body += sys.stdin.buffer.read() + f"\r\n--{mark}--\r\n".encode()
    job, was = call("/api/run", body, f"multipart/form-data; boundary={mark}"), ""
    while job["state"] not in ("done", "failed"):
        if job["state"] != was:
            was = job["state"]
            print(f"{job['id']} {was}", file=sys.stderr, flush=True)
        time.sleep(1)
        job = call("/api/jobs/" + job["id"])
    if job["state"] == "failed":
        sys.exit(f"comfyui: failed after {job['seconds']} s — {job['error']}")
    print(f"{job['id']} done in {job['seconds']} s, {job['size'][0]}×{job['size'][1]}, drive {job['drive']}", file=sys.stderr)
    print(job["url"].split("/")[-1])


main()
