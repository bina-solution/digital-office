#!/usr/bin/env python3
"""test_images_overlay.py — images.yml's own `plan` passes on this tree (DGO-4106).

platform/profiles/ci-images.yml is written by hand, and images.yml refuses to build anything while it does not name
every app that has an image. That workflow runs in the public repository alone, so an app added here turned the public
copy red after its release, five versions long. The two steps are taken out of the workflow and run as they are: what is
asked here is what is asked there.
"""
import os
import pathlib
import subprocess
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


def steps():
    plan = yaml.safe_load((ROOT / ".github/workflows/images.yml").read_text(encoding="utf-8"))["jobs"]["plan"]["steps"]
    return (next(s["run"] for s in plan if s.get("id") == "set"),
            next(s["run"] for s in plan if s.get("name") == "The overlay names the same set"))


class Overlay(unittest.TestCase):
    def plan(self, overlay):
        """The workflow's two steps over this tree's apps and the given overlay → (exit code, what was said)."""
        choose, compare = steps()
        with tempfile.TemporaryDirectory() as t:
            tmp = pathlib.Path(t)
            for d in ("apps", "platform-base", "scripts"):
                (tmp / d).symlink_to(ROOT / d)
            (tmp / "platform/profiles").mkdir(parents=True)
            (tmp / "platform/profiles/ci-images.yml").write_text(overlay, encoding="utf-8")
            env = {"PATH": os.environ["PATH"], "HOME": t, "GITHUB_OUTPUT": str(tmp / "out"), "WANT": ""}
            r = subprocess.run(["bash", "-c", choose], cwd=tmp, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out = dict(ln.split("=", 1) for ln in (tmp / "out").read_text().splitlines())
            compare = compare.replace("${{ steps.set.outputs.apps }}", out["apps"]).replace("/tmp/", f"{t}/")
            self.assertNotIn("${{", compare)
            r = subprocess.run(["bash", "-c", compare], cwd=tmp, env=dict(env, SKIP=out["skip"]), capture_output=True, text=True)
            return r.returncode, r.stdout + r.stderr

    def test_the_overlay_names_every_image_the_workflow_builds(self):
        code, said = self.plan((ROOT / "platform/profiles/ci-images.yml").read_text(encoding="utf-8"))
        self.assertEqual(code, 0, "platform/profiles/ci-images.yml — «+» is missing there, «-» is named and not built:\n" + said)

    def test_a_missing_app_is_found(self):
        whole = (ROOT / "platform/profiles/ci-images.yml").read_text(encoding="utf-8")
        line = next(ln for ln in whole.splitlines() if ln.strip().startswith("image:") and "/digital-office/archify:" in ln)
        code, said = self.plan(whole.replace(line + "\n", ""))
        self.assertEqual(code, 1)
        self.assertIn("+archify", said)


if __name__ == "__main__":
    unittest.main()
