"""cura's own side (DGO-4331): the profile worked out as Cura does, the slicing doors, and `dgo cura slice`.

    python3 apps/cura/test_cura.py

No Cura here: a small one is laid out in a temporary folder — definitions, a material, a nozzle, a person's printer as
the owner's was carried (no extruder file) — and the engine is a stand-in that writes down what it was given and
answers in the engine's own shape. What the real engine makes of these values is read on the office
(`./dgo cura slice`), never here.
"""
import http.client
import importlib
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "server"))

START = "; the person's start\n\tG28 ; Home all axes\n\tG29 ; Level\n\tM420 S1 ; Load mesh"
ENGINE = r'''#!/usr/bin/env python3
import json, os, struct, sys
a = sys.argv[1:]
if a == ["help"]:
    print("Cura_SteamEngine version 5.14.1"); sys.exit(0)
if os.getcwd() != "/":
    print("error: not from /"); sys.exit(127)
out, given, where, model = a[a.index("-o") + 1], {"g": {}}, "g", a[a.index("-l") + 1]
i = 0
while i < len(a):
    if a[i] == "-s":
        k, v = a[i + 1].split("=", 1); given[where][k] = v; i += 1
    elif a[i].startswith("-e"):
        where = a[i][1:]; given.setdefault(where, {})
    i += 1
with open(%r, "w") as f:
    json.dump(given, f)
g = given["g"]
if g.get("machine_name") == "breaks":
    open(out, "w").write(";FLAVOR:Marlin\n"); print("[error] it broke"); sys.exit(1)
data = open(model, "rb").read()                  # a binary STL, laid in the middle of the bed with 8 mm of brim or 15 of raft
pts = [struct.unpack_from("<9f", data, 96 + 50 * i) for i in range((len(data) - 84) // 50)]
around = {"none": 0, "raft": 15}.get(g["adhesion_type"], 8)
size = [max(max(p[a::3]) for p in pts) - min(min(p[a::3]) for p in pts) for a in range(3)]
bed = [float(g["machine_width"]), float(g["machine_depth"])]
box = [bed[a] / 2 + s * (size[a] / 2 + around) for s in (-1, 1) for a in (0, 1)]
if around == 8:                                  # the real engine cuts a brim at the edge, and not a raft
    box = [min(max(x, 0), bed[i %% 2]) for i, x in enumerate(box)]
box = [box[0], box[1], 0.2, box[2], box[3], size[2]]
head = ";FLAVOR:Marlin\n;TIME:2669\n;Filament used: 3.39862m\n;%%s:%%g\n;%%s:%%g\n;%%s:%%g\n;%%s:%%g\n;%%s:%%g\n;%%s:%%g\n"
names = ["MINX", "MINY", "MINZ", "MAXX", "MAXY", "MAXZ"]
if g["machine_name"] == "griffin":               # UltiMaker's own printers: the same, under other names
    head = head.replace(";TIME", ";PRINT.TIME").replace(";Filament used: 3.39862m\n", "")
    names = ["PRINT.SIZE.%%s.%%s" %% (n[:3], n[3]) for n in names]
if g["machine_name"] == "silent":
    head, names, box = ";FLAVOR:Marlin\n;TIME:2669\n", [], []
open(out, "w").write(head %% tuple(x for pair in zip(names, box) for x in pair) + g["machine_start_gcode"]
                     + "\n;LAYER_COUNT:100\nG1 F%%g X1\n" %% (float(given["e0"]["speed_print"]) * 60) + g["machine_end_gcode"])
'''


def cfg(path: Path, **sections) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(f"[{s}]\n" + "".join(f"{k} = {v}\n" for k, v in kv.items()) for s, kv in sections.items()),
                    encoding="utf-8")


def cube(path: Path, size: float = 20.0, deep: float = 0, high: float = 0) -> Path:
    v = [(x, y, z) for x in (0, size) for y in (0, deep or size) for z in (0, high or size)]
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4),
             (1, 5, 7), (1, 7, 3)]
    path.write_bytes(b"cube".ljust(80) + struct.pack("<I", 12) + b"".join(
        struct.pack("<12fH", 0, 0, 0, *[c for i in f for c in v[i]], 0) for f in faces))
    return path


def small_cura(tmp_path: Path) -> dict:
    """Lays a small Cura out under tmp_path; returns the environment that names its folders."""
    res, profile, prefs = tmp_path / "cura/share/cura/resources", tmp_path / "profile", tmp_path / "prefs"
    s = lambda t, d, **k: {"type": t, "default_value": d, **k}                                        # noqa: E731
    base = {"version": 2, "name": "base", "settings": {"all": {"type": "category", "children": {
        "machine_name": s("str", "x", settable_per_extruder=False),
        "machine_width": s("float", 100, settable_per_extruder=False),
        "machine_depth": s("float", 100, settable_per_extruder=False),
        "machine_height": s("float", 100, settable_per_extruder=False),
        "machine_extruder_count": s("int", 1, settable_per_extruder=False),
        "machine_start_gcode": s("str", "G28", settable_per_extruder=False),
        "machine_end_gcode": s("str", "M84", settable_per_extruder=False),
        "material_bed_temp_prepend": s("bool", True, settable_per_extruder=False),
        "material_print_temp_prepend": s("bool", True, settable_per_extruder=False),
        "layer_height": s("float", 0.1, settable_per_extruder=False),
        "speed_print": s("float", 60, children={
            "speed_infill": s("float", 60, value="speed_print"),
            "speed_wall": s("float", 30, value="speed_print / 2")}),
        "infill_sparse_density": s("float", 20), "brim_width": s("float", 8),
        "infill_pattern": s("enum", "grid", options={"grid": "Grid", "lines": "Lines"},
                            value="'lines' if infill_sparse_density > 50 else 'grid'"),
        "machine_disallowed_areas": s("polygons", [], settable_per_extruder=False),
        "support_extruder_nr": s("extruder", "0", settable_per_extruder=False),
        "adhesion_type": s("enum", "brim", options={"brim": "Brim", "skirt": "Skirt", "raft": "Raft", "none": "None"},
                           settable_per_extruder=False, value="'skirt'",
                           resolve="'raft' if 'raft' in extruderValues('adhesion_type') else resolveOrValue('adhesion_type')"),
        "default_material_print_temperature": s("float", 210),
        "material_print_temperature": s("float", 210, value="default_material_print_temperature", minimum_value="-273.15",
                                        maximum_value="365", maximum_value_warning="285"),
        "raft_speed": s("float", 20, maximum_value="speed_print", enabled="resolveOrValue('adhesion_type') == 'raft'"),
        "default_material_bed_temperature": s("float", 60, settable_per_extruder=False,
                                              resolve="max(extruderValues('default_material_bed_temperature'))"),
        "material_bed_temperature": s("float", 60, settable_per_extruder=False,
                                      value="default_material_bed_temperature", maximum_value="200",
                                      maximum_value_warning="130", resolve="max(extruderValues('material_bed_temperature'))"),
        "machine_nozzle_size": s("float", 0.5), "material_diameter": s("float", 2.85),
        "retraction_amount": s("float", 6.5), "support_enable": s("bool", False)}}}}
    printer = {"version": 2, "name": "Ender-3 / Ender-3 v2", "inherits": "base", "metadata": {
        "has_materials": True, "has_variants": True, "has_machine_quality": True, "quality_definition": "maker_base",
        "preferred_material": "generic_pla", "preferred_variant_name": "0.4mm Nozzle", "preferred_quality_type": "standard",
        "machine_extruder_trains": {"0": "maker_extruder_0"}},
        "overrides": {"machine_width": {"default_value": 235}, "machine_depth": {"default_value": 235},
                      "machine_height": {"default_value": 250}, "speed_print": {"value": 50.0},
                      "machine_disallowed_areas": {"default_value": [        # the clips, at one side as Cura writes them
                          [[-117.5, 117.5], [-117.5, 108], [117.5, 108], [117.5, 117.5]]]},
                      "machine_end_gcode": {"default_value": "G1 X0 Y{machine_depth} ;Present"}}}
    train = {"version": 2, "name": "Extruder 1", "metadata": {"position": "0"}, "settings": {"m": {
        "type": "category", "children": {"extruder_nr": s("extruder", "0")}}},
        "overrides": {"material_diameter": {"default_value": 1.75}}}
    for path, d in ((res / "definitions/base.def.json", base), (res / "definitions/ender3.def.json", printer),
                    (res / "extruders/maker_extruder_0.def.json", train)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d), encoding="utf-8")
    for name, diameter in (("generic_pla", 2.85), ("generic_pla_175", 1.75)):
        p = res / f"materials/{name}.xml.fdm_material"
        p.parent.mkdir(exist_ok=True)
        p.write_text(f"""<?xml version="1.0"?><fdmmaterial xmlns="http://www.ultimaker.com/material"
          xmlns:cura="http://www.ultimaker.com/cura"><metadata><name><brand>Generic</brand><material>PLA</material>
          <color>Generic</color></name><GUID>{name}-guid</GUID></metadata><properties><diameter>{diameter}</diameter>
          </properties><settings><setting key="print temperature">200</setting>
          <setting key="heated bed temperature">60</setting><setting key="hardware compatible">yes</setting>
          <machine><machine_identifier product="other"/><setting key="heated bed temperature">99</setting></machine>
          <machine><machine_identifier product="ender3"/><setting key="heated bed temperature">50</setting>
          <hotend id="0.4mm Nozzle"><setting key="retraction amount">5</setting></hotend>
          <hotend id="0.8mm Nozzle"><setting key="retraction amount">9</setting></hotend></machine>
          </settings></fdmmaterial>""", encoding="utf-8")
    cfg(res / "variants/maker/ender3_0.4.inst.cfg", general={"name": "0.4mm Nozzle", "definition": "ender3"},
        metadata={"type": "variant", "hardware_type": "nozzle"}, values={"machine_nozzle_size": 0.4})
    cfg(res / "quality/maker/base_global_standard.inst.cfg", general={"name": "Standard", "definition": "maker_base"},
        metadata={"type": "quality", "quality_type": "standard", "global_quality": True}, values={"layer_height": 0.2})
    cfg(res / "quality/maker/base_PLA_standard.inst.cfg", general={"name": "Standard", "definition": "maker_base"},
        metadata={"type": "quality", "quality_type": "standard", "material": "generic_pla", "variant": "0.4mm Nozzle"},
        values={"support_enable": "=machine_nozzle_size > 5"})
    home = profile / "5.14"
    cfg(home / "machine_instances/My+Ender+%2F+v2.global.cfg",
        general={"id": "My Ender / v2", "name": "My Ender / v2"}, metadata={"type": "machine"},
        containers={0: "My Ender / v2_user", 1: "empty_quality_changes", 2: "empty_intent", 3: "base_global_standard",
                    4: "empty_material", 5: "empty_variant", 6: "My Ender / v2_settings", 7: "ender3"})
    cfg(home / "definition_changes/My+Ender+%2F+v2_settings.inst.cfg", general={"name": "s", "definition": "ender3"},
        metadata={"type": "definition_changes"}, values={"machine_start_gcode": START})
    cfg(home / "user/My+Ender+%2F+v2_user.inst.cfg", general={"name": "u", "definition": "ender3"},
        metadata={"type": "user", "machine": "My Ender / v2"}, values={"adhesion_type": "brim"})
    cfg(home / "user/maker_extruder_0+%232_user.inst.cfg", general={"name": "e", "definition": "ender3"},
        metadata={"type": "user", "extruder": "maker_extruder_0 #2"},
        values={"infill_sparse_density": "100.0", "speed_print": "150.0"})
    cfg(prefs / "5.14/cura.cfg", general={"version": 7}, cura={})
    given = tmp_path / "given.json"
    engine = tmp_path / "cura/CuraEngine"
    engine.write_text(ENGINE % str(given), encoding="utf-8")
    engine.chmod(0o755)
    flow = tmp_path / "flow"
    flow.mkdir()
    (flow / "flowpub.py").write_text(
        "import contextlib\nevents = []\n"
        "def emit(app, type_, title, data=None, link=''):\n    events.append((app, type_, title, data)); return True\n"
        "@contextlib.contextmanager\ndef span(app, kind, title, data=None, link=''):\n"
        "    emit(app, kind + '.started', title, data)\n    try:\n        yield\n    except BaseException:\n"
        "        emit(app, kind + '.failed', title, data)\n        raise\n    emit(app, kind + '.ended', title, data)\n")
    return {k: str(v) for k, v in {
        "CURA_ENGINE_DIR": tmp_path / "cura", "CURA_RESOURCES": res, "CURA_PROFILE": profile, "CURA_PREFERENCES": prefs,
        "CURA_JOBS": tmp_path / "jobs", "CURA_KEEP_JOBS": 2, "CURA_MAX_MB": 1, "FLOWPUB_DIR": flow}.items()}


class Cura(unittest.TestCase):
    """Every case has a small Cura of its own, and the app's modules loaded over it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        env = mock.patch.dict(os.environ, small_cura(self.tmp))
        env.start()
        self.addCleanup(env.stop)
        path = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), path))
        sys.modules.pop("flowpub", None)
        import server
        import slicer
        self.slicer = importlib.reload(slicer)
        self.server = importlib.reload(server)
        self.home, self.prefs, self.given = self.tmp / "profile/5.14", self.tmp / "prefs", self.tmp / "given.json"

    def printer(self, asked="", **over):
        return self.slicer.Printer(self.slicer.pick(asked), over)

    def refused(self, text, f, *a, **k):
        with self.assertRaises(self.slicer.Refused) as e:
            f(*a, **k)
        self.assertRegex(str(e.exception), text)


class Profile(Cura):

    def test_a_printer_carried_without_its_extruder_prints_with_the_persons_own_values(self):
        p = self.printer()
        g, (e,) = p.settings()
        assert (e["speed_print"], e["speed_infill"], e["speed_wall"]) == (150.0, 150.0, 75.0)
        assert (e["infill_sparse_density"], e["infill_pattern"]) == (100.0, "lines")
        assert (e["machine_nozzle_size"], e["material_diameter"], e["material_print_temperature"]) == (0.4, 1.75, 200.0)
        assert g["material_bed_temperature"] == 50.0            # what the material says of THIS printer, not its 60
        assert e["retraction_amount"] == 5.0                    # … and of this nozzle
        assert (g["layer_height"], g["adhesion_type"], e["support_enable"]) == (0.2, "brim", False)
        assert len(p.notes) == 1 and "no extruder file" in p.notes[0] and "own extruder values" in p.notes[0]

    def test_the_extruder_file_is_used_when_the_profile_has_it(self):
        cfg(self.home / "extruders/maker_extruder_0+%232.extruder.cfg", general={"id": "maker_extruder_0 #2"},
            metadata={"type": "extruder_train", "machine": "My Ender / v2", "position": 0},
            containers={0: "maker_extruder_0 #2_user", 1: "empty_quality_changes", 2: "empty_intent", 3: "base_PLA_standard",
                        4: "generic_pla_175_ender3_0.4mm_Nozzle", 5: "ender3_0.4", 6: "empty_definition_changes",
                        7: "maker_extruder_0"})
        p = self.printer()
        g, (e,) = p.settings()
        assert p.notes == [] and (e["speed_print"], g["material_bed_temperature"], e["retraction_amount"]) == (150.0, 50.0, 5.0)

    def test_two_leftover_extruders_are_not_guessed_between(self):
        cfg(self.home / "user/maker_extruder_0+%233_user.inst.cfg", general={"name": "e", "definition": "ender3"},
            metadata={"type": "user", "extruder": "maker_extruder_0 #3"}, values={"speed_print": "20"})
        self.refused("2 sets of extruder values", self.printer)

    def test_a_custom_profile_brings_its_extruder_half(self):
        for who, meta, values in (("ender3_gray", {}, {"layer_height": 0.16}),
                                  ("extruder_gray", {"position": 0}, {"support_enable": True})):
            cfg(self.home / f"quality_changes/{who}.inst.cfg", general={"name": "grayPla", "definition": "maker_base"},
                metadata={"type": "quality_changes", "quality_type": "standard", **meta}, values=values)
        path = self.home / "machine_instances/My+Ender+%2F+v2.global.cfg"
        path.write_text(path.read_text().replace("empty_quality_changes", "ender3_gray"))
        g, (e,) = self.printer().settings()
        assert (g["layer_height"], e["support_enable"], e["speed_print"]) == (0.16, True, 150.0)

    def test_a_saved_profile_wins_over_what_cura_resolves(self):
        cfg(self.home / "quality_changes/ender3_gray.inst.cfg", general={"name": "grayPla", "definition": "maker_base"},
            metadata={"type": "quality_changes", "quality_type": "standard"},
            values={"default_material_bed_temperature": 65})
        path = self.home / "machine_instances/My+Ender+%2F+v2.global.cfg"
        path.write_text(path.read_text().replace("empty_quality_changes", "ender3_gray"))
        assert self.printer().settings()[0]["material_bed_temperature"] == 65.0       # not the material's 50

    def test_nothing_past_cura_s_limits_is_sliced(self):
        self.refused("material_print_temperature = 900: Cura allows at most 365", self.printer,
                     material_print_temperature="900")
        self.refused("material_bed_temperature = 400: Cura allows at most 200", self.printer, material_bed_temperature="400")
        self.refused("at least -273.15", self.printer, material_print_temperature="-300")
        for over, past in (({"material_print_temperature": "300"}, "material_print_temperature = 300"),
                           ({"material_bed_temperature": "140"}, "material_bed_temperature = 140")):
            assert self.printer(**over).notes[1:] == [f"{past} is past what Cura warns about"]
        self.printer(raft_speed="999")                         # past its limit, and not in use: Cura slices
        self.refused("raft_speed = 999: Cura allows at most 150", self.printer, raft_speed="999", adhesion_type="raft")
        path = self.home / "user/maker_extruder_0+%232_user.inst.cfg"
        path.write_text(path.read_text() + "default_material_print_temperature = 500\n")
        self.refused("material_print_temperature = 500", self.printer)               # the profile's own, all the same

    def test_two_extruders_each_get_their_own_values(self):
        defs = self.tmp / "cura/share/cura/resources"
        d = json.loads((defs / "definitions/ender3.def.json").read_text())
        d["metadata"]["machine_extruder_trains"]["1"] = "maker_extruder_1"
        d["overrides"]["machine_extruder_count"] = {"default_value": 2}
        (defs / "definitions/ender3.def.json").write_text(json.dumps(d))
        train = json.loads((defs / "extruders/maker_extruder_0.def.json").read_text())
        train["metadata"]["position"] = "1"
        train["settings"]["m"]["children"]["machine_extruder_start_code"] = {
            "type": "str", "default_value": "T1 S{material_print_temperature}"}
        (defs / "extruders/maker_extruder_1.def.json").write_text(json.dumps(train))
        for n, heat in ((0, 200), (1, 240)):
            cfg(self.home / f"user/e{n}.inst.cfg", general={"name": f"e{n}", "definition": "ender3"},
                metadata={"type": "user", "extruder": f"e{n}"}, values={"default_material_print_temperature": heat})
            cfg(self.home / f"extruders/e{n}.extruder.cfg", general={"id": f"e{n}"},
                metadata={"type": "extruder_train", "machine": "My Ender / v2", "position": n},
                containers={0: f"e{n}", 3: "base_PLA_standard", 4: "generic_pla_175", 5: "ender3_0.4"})
        text = "M109 T1 S{material_print_temperature, 1} T0 S{material_print_temperature} S{print_temperature, initial_extruder_nr}"
        g, each = self.printer(machine_start_gcode=text).settings()
        assert g["machine_start_gcode"] == "M109 T1 S240.0 T0 S200.0 S200.0"
        assert each[1]["machine_extruder_start_code"] == "T1 S240.0"
        g, _ = self.printer(machine_start_gcode="{print_temperature, -1}").settings()
        assert g["machine_start_gcode"] == "210"                 # -1 is the printer's own, no extruder's material in it
        for no in ("{print_temperature, 2}", "{print_temperature, -2}", "{print_temperature, x}"):
            self.refused("not a setting here", self.printer(machine_start_gcode=no).settings)

    def test_the_start_gcode_arrives_whole_and_its_tokens_are_values(self):
        g, _ = self.printer().settings()
        assert g["machine_start_gcode"].split("\n") == ["; the person's start", "G28 ; Home all axes", "G29 ; Level",
                                                        "M420 S1 ; Load mesh"]
        assert g["machine_end_gcode"] == "G1 X0 Y235 ;Present"
        assert (g["material_bed_temp_prepend"], g["material_print_temp_prepend"]) == (True, True)
        g, _ = self.printer(machine_start_gcode="M190 S{material_bed_temperature}\nM109 S{print_temperature, 0}").settings()
        assert g["machine_start_gcode"] == "M190 S50.0\nM109 S200.0"
        assert (g["material_bed_temp_prepend"], g["material_print_temp_prepend"]) == (False, False)

    def test_a_token_it_cannot_work_out_stops_the_slice(self):
        self.refused("not a setting here", self.printer(machine_start_gcode="{if speed_print > 3}").settings)

    def test_a_request_changes_one_slice_and_never_brings_a_formula(self):
        g, (e,) = self.printer(speed_print="120", adhesion_type="raft", support_enable="true").settings()
        assert (e["speed_infill"], g["adhesion_type"], e["support_enable"]) == (120.0, "raft", True)
        self.refused("not a setting", self.printer, nope="1")
        self.refused("not a formula", self.printer, speed_print="=__import__('os')")
        self.refused("not a value of its kind: float", self.printer, speed_print="fast")
        self.refused("not a value of its kind: float", self.printer, speed_print="nan")
        self.refused("not a value of its kind: extruder", self.printer, support_extruder_nr="abc")
        self.refused("one of: brim, skirt, raft", self.printer, adhesion_type="glue")

    def test_a_formula_reaches_nothing_but_settings(self):
        path = self.home / "user/maker_extruder_0+%232_user.inst.cfg"
        path.write_text(path.read_text().replace("150.0", "=open('/etc/passwd').read()"))
        self.refused("failed: NameError", self.printer)

    def test_the_printer_is_named_active_or_the_only_one(self):
        s = self.slicer
        assert s.pick("my ender")["id"] == s.pick("enderV2")["id"] == s.pick()["id"] == "My Ender / v2"
        self.refused("«prusa» is no printer", s.pick, "prusa")
        self.refused("is no printer", s.pick, "/")             # nothing left of the name: it is not «any of them»
        cfg(self.home / "machine_instances/Other+Ender.global.cfg", general={"id": "Other Ender", "name": "Other Ender"},
            containers={7: "ender3"})
        self.refused("2 printers and none is active", s.pick)
        self.refused("more than one printer", s.pick, "ender")
        cfg(self.prefs / "5.14/cura.cfg", cura={"active_machine": "Other Ender"})
        assert s.pick()["id"] == "Other Ender"

    def test_no_printer_is_said_with_where_to_add_one(self):
        for f in (self.home / "machine_instances").iterdir():
            f.unlink()
        assert self.slicer.printers() == []
        self.refused("no printer is set up", self.slicer.pick)

    def test_a_model_is_measured_before_the_engine_sees_it(self):
        s, f = self.slicer, self.tmp / "m.stl"
        lo, hi, n = s.stl_size(cube(f))
        assert (lo, hi, n) == ([0, 0, 0], [20, 20, 20], 12)
        f.write_text("solid a\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 2\nendloop\nendfacet\nendsolid")
        assert s.stl_size(f) == ([0, 0, 0], [1, 1, 2], 1)
        for bad in (b"", b"PK\x03\x04 a 3mf", b"solid but no corners", cube(f).read_bytes()[:-9]):
            f.write_bytes(bad)
            self.refused("not an STL", s.stl_size, f)
        f.write_bytes(cube(f).read_bytes().replace(struct.pack("<f", 20), struct.pack("<f", float("nan"))))
        self.refused("not a number", s.stl_size, f)
        room = {"machine_width": 235, "machine_depth": 235, "machine_height": 250}
        self.refused(r"300.0×300.0×300.0 mm and the printer prints 235×235×250", s.fits, [0, 0, 0], [300, 300, 300], room)
        self.refused("flat", s.fits, [0, 0, 0], [10, 10, 0], room)

    def test_what_is_printed_stays_on_the_bed(self):
        def slices(*size, **over):
            return self.slicer.slice_model(cube(self.tmp / "m.stl", *size), self.tmp / "o.gcode", self.printer(**over))
        self.refused("with its raft is 260.0×130.0×9.0 mm and does not fit on 235×235×250", slices, 230, 100, 9,
                     adhesion_type="raft")
        self.refused("keeps clear on its bed", slices, 210)                          # 4.5…230.5: over the clips
        self.refused("print as it is is 220.0", slices, 220, adhesion_type="none")
        cut = "the model reaches the bed's edge, so its brim is cut there: it holds less"
        assert cut in slices(230, 100, 9)["notes"]
        assert cut not in slices(230, 100, 9, adhesion_type="none")["notes"]
        got = slices(210, adhesion_type="none")
        assert got["layers"] == 100 and cut not in got["notes"] and "bounds" not in got
        assert cut not in slices(20)["notes"]
        got = slices(20, machine_name="griffin")
        assert (got["print_seconds"], got["layers"]) == (2669.0, 100)
        self.refused("fit on", slices, 230, 100, 9, machine_name="griffin", adhesion_type="raft")
        self.refused("did not say where", slices, 20, machine_name="silent")

    def test_every_side_of_the_bed_is_watched(self):
        bed = {"machine_width": 200, "machine_depth": 100, "machine_height": 50, "adhesion_type": "none"}
        on = self.slicer.on_the_bed
        on([0, 0, 0.2, 200, 100, 50], bed)
        for past in ([-1, 5, 0.2, 9, 9, 9], [5, -1, 0.2, 9, 9, 9], [5, 5, 0.2, 201, 9, 9], [5, 5, 0.2, 9, 101, 9],
                     [5, 5, 0.2, 9, 9, 51]):
            self.refused("does not fit on 200×100×50", on, past, bed)
        middle = {**bed, "machine_center_is_zero": True}
        on([-100, -50, 0.2, 100, 50, 9], middle)
        self.refused("does not fit", on, [0, 0, 0.2, 101, 9, 9], middle)
        # a clip 10 mm deep at one side, 100 mm wide on the left: the same depth is kept clear at the other side too
        clip = {**bed, "machine_disallowed_areas": [[[-100, 50], [-100, 40], [0, 40], [0, 50]]]}
        for x, y, clear in ((5, 85, False), (5, 2, False), (5, 40, True), (120, 85, True), (120, 2, True)):
            with self.subTest((x, y)):
                box = [x, y, 0.2, x + 10, y + 10, 9]
                on(box, clip) if clear else self.refused("keeps clear", on, box, clip)


def ask(url, body=None):
    req = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read(), e.headers


class Api(Cura):
    """The real server on a free port."""

    def setUp(self):
        super().setUp()
        self.server.JOBS.mkdir()
        self.server.Door.log_message = lambda *a: None
        httpd = self.server.ThreadingHTTPServer(("127.0.0.1", 0), self.server.Door)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{httpd.server_port}"
        self.stl = cube(self.tmp / "x.stl").read_bytes()


class Doors(Api):
    def test_a_slice_through_the_api(self):
        code, raw, _ = ask(self.url + "/api/slice?name=%D7%A0%D7%98%D7%9C%D7%94.stl&printer=ender&set=speed_print=120",
                           self.stl)
        d = json.loads(raw)
        self.assertEqual((code, d["ok"], d["op"]), (200, True, "slice"))
        row = d["data"]
        self.assertEqual((row["layers"], row["print_seconds"], row["filament_m"], row["file"]),
                         (100, 2669.0, 3.39862, "נטלה.gcode"))
        self.assertEqual((row["profile"]["speed_print"], row["profile"]["material_bed_temperature"]), (120.0, 50.0))
        given = json.loads(self.given.read_text())
        self.assertEqual((given["e0"]["speed_print"], given["g"]["center_object"]), ("120.0", "True"))
        code, gcode, head = ask(self.url + row["gcode"])
        self.assertEqual(code, 200)
        self.assertIn(b"G28 ; Home all axes\nG29 ; Level\nM420 S1", gcode)
        self.assertIn(b"G1 F7200 X1", gcode)
        self.assertTrue(head["Content-Disposition"].startswith("attachment; filename*=UTF-8''%D7"))
        self.assertEqual(sorted(p.name for p in (self.server.JOBS / row["job"]).iterdir()), ["job.json", "out.gcode"])
        events = self.server.flowpub.events
        self.assertEqual([e[1] for e in events], ["slice.started", "slice.ended", "gcode.ready"])
        self.assertEqual((events[2][3]["layers"], events[2][3]["job"]), (100, row["job"]))
        self.assertNotIn("נטלה", json.dumps(events, ensure_ascii=False))

    def test_a_slice_that_fails_leaves_nothing_and_says_so(self):
        code, raw, _ = ask(self.url + "/api/slice?set=machine_name=breaks", self.stl)
        d = json.loads(raw)
        self.assertEqual((code, d["ok"]), (422, False))
        self.assertIn("the engine failed (exit 1): [error] it broke", d["error"])
        self.assertEqual(list(self.server.JOBS.iterdir()), [])
        self.assertEqual(self.server.flowpub.events[-1][1], "slice.failed")
        self.assertFalse(self.server.ENGINE.locked())

    def test_nothing_follows_a_gcode_that_was_cut(self):
        job = json.loads(ask(self.url + "/api/slice", self.stl)[1])["data"]["job"]

        def cut(src, dst):
            dst.write(b"G28\n")
            raise OSError("gone")
        with mock.patch.object(self.server.shutil, "copyfileobj", cut), mock.patch.object(sys, "stderr", io.StringIO()):
            with self.assertRaises(http.client.IncompleteRead) as e:
                ask(self.url + f"/api/jobs/{job}/gcode")
        self.assertEqual(e.exception.partial, b"G28\n")                 # and not an error's words, sent as G-code

    def test_only_the_newest_slices_are_kept(self):
        for old in ("20200101-101010-aaaa", "20200102-101010-aaaa"):
            (self.server.JOBS / old).mkdir()
            (self.server.JOBS / old / "job.json").write_text(json.dumps({"job": old}))
        made = json.loads(ask(self.url + "/api/slice", self.stl)[1])["data"]["job"]
        rows = json.loads(ask(self.url + "/api/jobs")[1])["data"]
        self.assertEqual([r["job"] for r in rows], [made, "20200102-101010-aaaa"])
        self.assertEqual(ask(self.url + "/api/jobs/20200101-101010-aaaa/gcode")[0], 404)

    def test_a_wrong_call_is_refused_by_name(self):
        for path, body, code, said in (
                ("/api/slice", b"", 411, "Content-Length"),
                ("/api/slice", b"x" * ((1 << 20) + 1), 413, "over 1 MB"),
                ("/api/slice", b"not a model", 422, "not an STL"),
                ("/api/slice?quality=high", b"x", 400, "unknown parameter: quality"),
                ("/api/slice?set=speed_print", b"x", 400, "write it as"),
                ("/api/slice?printer=prusa", b"x", 422, "no printer"),
                ("/api/jobs/..%2f..%2fetc/gcode", None, 404, "no slice"),
                ("/api/jobs/20260101-101010-aaaa", None, 404, "no slice"),
                ("/api/nothing", None, 404, "no such door")):
            with self.subTest(path):
                try:
                    got, raw, _ = ask(self.url + path, body)
                except (ConnectionError, urllib.error.URLError):     # refused before the body was read: it may be cut
                    self.assertEqual(code, 413)
                    continue
                d = json.loads(raw)
                self.assertEqual((got, d["ok"]), (code, False))
                self.assertIn(said, d["error"])

    def test_ready_says_what_is_missing(self):
        self.assertEqual(json.loads(ask(self.url + "/readyz")[1])["data"],
                         {"engine": "Cura_SteamEngine version 5.14.1", "printers": 1})
        (self.tmp / "cura/CuraEngine").write_text("#!/bin/sh\necho 'libArcus.so: cannot open shared object file'\nexit 127\n")
        code, raw, _ = ask(self.url + "/readyz")
        self.assertEqual(code, 503)
        self.assertIn("libArcus", json.loads(raw)["error"])


@unittest.skipIf(os.name == "nt", "bash hooks")
class Slice(Api):
    """The real hooks, in a tree whose `dcx exec -T cura-api python3 /app/cli.py …` runs cli.py against the test's API."""

    def setUp(self):
        super().setUp()
        root, self.work = self.tmp / "office", self.tmp / "work"
        self.hooks = root / "apps/cura/hooks"
        self.hooks.mkdir(parents=True)
        (root / "scripts").mkdir()
        self.work.mkdir()
        (root / "apps/cura/cli.sh").write_bytes((HERE / "cli.sh").read_bytes())
        for h in (HERE / "hooks").iterdir():
            (self.hooks / h.name).write_bytes(h.read_bytes())
        (root / "scripts/lib.sh").write_text(
            'read_env_value() { echo test; }\n'
            'docker() { [ "${*: -1}" = cura-api-test ] || return 99; [ -z "${ASLEEP:-}" ] && echo true; }\n'
            'dcx() { [ "$1 $2 $3 $4 $5" = "exec -T cura-api python3 /app/cli.py" ] || return 99; shift 5\n'
            '  [ -n "${CUT:-}" ] && [ "$1" = gcode ] && { printf half; return 1; }\n'
            f'  CURA_API="${{API:-{self.url}}}" "{sys.executable}" "{HERE}/server/cli.py" "$@"; }}\n')
        cube(self.work / "my cube.stl")
        cube(self.work / "a.stl")

    def run_hook(self, verb, *args, **env):
        return subprocess.run(["bash", str(self.hooks / verb), *args], cwd=self.work, capture_output=True, text=True,
                              encoding="utf-8", timeout=60, env={**os.environ, **env})

    def test_the_gcode_lands_beside_the_model(self):
        r = self.run_hook("slice", "my cube.stl", "--printer", "ender v2")
        self.assertEqual(r.returncode, 0, r.stderr)
        gcode = (self.work / "my cube.gcode").read_text()
        self.assertIn("G28 ; Home", gcode)
        self.assertIn("G1 F9000 X1", gcode)
        self.assertTrue(gcode.endswith(";Present"))
        self.assertIn("100 layers · 0:44 h · 3.40 m", r.stdout)
        self.assertIn("speed 150 mm/s · nozzle 200° · bed 50°", r.stdout)
        self.assertIn("note: ", r.stdout)
        self.assertIn("→ my cube.gcode", r.stderr)
        r = self.run_hook("slice", "my cube.stl", "-o", "b.gcode", "--set", "speed_print=100", "--json")
        self.assertEqual(json.loads(r.stdout)["profile"]["speed_print"], 100.0)
        self.assertIn("G1 F6000", (self.work / "b.gcode").read_text())
        self.assertEqual(self.run_hook("jobs").stdout.count("my cube.gcode"), 2)
        self.assertIn("My Ender / v2", self.run_hook("printers").stdout)
        r = self.run_hook("slice", "a.stl", "--set", "machine_name=griffin")
        self.assertIn("100 layers · 0:44 h\nspeed 150", r.stdout)          # its filament is not said: no «0.00 m»

    def test_never_half_a_gcode(self):
        (self.work / "a.gcode").write_text("the good one")
        r = self.run_hook("slice", "a.stl", CUT="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("dgo cura gcode 2", r.stderr)
        self.assertEqual((self.work / "a.gcode").read_text(), "the good one")
        self.assertFalse(list(self.work.glob("*.part")))

    def test_an_answer_that_was_cut_is_not_a_gcode(self):
        class Cut(BaseHTTPRequestHandler):                     # 200, a length, and less than it
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "1000")
                self.end_headers()
                self.wfile.write(b"G28\n")

            def log_message(self, *a):
                pass
        httpd = self.server.ThreadingHTTPServer(("127.0.0.1", 0), Cut)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        r = self.run_hook("gcode", "20260101-101010-aaaa", API=f"http://127.0.0.1:{httpd.server_port}")
        self.assertEqual((r.returncode, r.stdout), (1, "G28\n"))
        self.assertIn("arrived 996 bytes short", r.stderr)

    def test_an_api_that_does_not_run_is_said_with_the_way_back(self):
        for verb, args in (("slice", ["a.stl"]), ("jobs", []), ("printers", []), ("gcode", ["x"])):
            with self.subTest(verb):
                r = self.run_hook(verb, *args, ASLEEP="1")
                self.assertEqual(r.returncode, 3)
                self.assertIn("cura-api-test does not run on this office — ./dgo apps start cura", r.stderr)

    def test_what_is_wrong_is_said_with_its_exit_code(self):
        (self.work / "a.txt").write_text("words")
        for args, code, said, env in (
                ((), 2, "usage", {}), (("a.stl", "b.stl"), 2, "usage", {}), (("a.stl", "--printer"), 2, "usage", {}),
                (("a.stl", "--fast"), 2, "unknown flag: --fast", {}), (("gone.stl",), 1, "no such file", {}),
                (("a.stl", "--set", "speed_print"), 2, "write it as --set", {}),
                (("a.stl", "--printer", "prusa"), 1, "no printer", {}), (("a.txt",), 1, "not an STL", {}),
                (("a.stl",), 3, "does not answer", {"API": "http://127.0.0.1:9"})):
            with self.subTest(args):
                r = self.run_hook("slice", *args, **env)
                self.assertEqual(r.returncode, code, r.stderr)
                self.assertIn(said, r.stderr)
                self.assertFalse(list(self.work.glob("*.gcode*")))


class Declarations(unittest.TestCase):
    def test_the_screen_is_probed_where_it_is_routed_and_both_services_are_one_cura(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML")
        app = json.loads((HERE / "app.json").read_text(encoding="utf-8"))
        services = yaml.safe_load((HERE / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
        door, probe = f":{app['routing'][0]['port']}/", app["health"]["probe"]["http"]
        self.assertTrue(probe.endswith("cura" + door), probe)
        self.assertEqual(app["routing"][0]["module"]["url"] + "/", probe)
        self.assertTrue(services["cura"]["healthcheck"]["test"][-1].endswith(door), services["cura"]["healthcheck"])
        # the tile's window is on a host of its own: the stream has to name the console, or the window is empty
        framed = next(e for e in services["cura"]["environment"] if e.startswith("SELKIES_FRAME_ANCESTORS="))
        for console in ("http://console.localhost,", "https://console.${DEPLOYMENT_DOMAIN:-localhost}"):
            self.assertIn(console, framed)
        self.assertEqual(services["cura"]["image"], services["cura-api"]["image"])
        binds = {v.split(":")[0].replace("../../", ""): v for v in services["cura-api"]["volumes"]}
        self.assertTrue(binds["data/cura/config"].endswith(":ro"))
        self.assertLessEqual(set(app["data"]["paths"]), set(binds))
        self.assertEqual(app["capabilities"][0]["endpoint"], "http://cura-api:8080")
        # data/cura/jobs is made by whoever runs dgo (uid 1000, 755): root without this right cannot write into it
        self.assertEqual((services["cura-api"]["cap_drop"], services["cura-api"]["cap_add"]), (["ALL"], ["DAC_OVERRIDE"]))


if __name__ == "__main__":
    unittest.main()
