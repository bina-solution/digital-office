"""slicer — a model to G-code with the printer the person set up in Cura, without Cura's window (DGO-4331).

Cura's engine (CuraEngine, in the same image) takes VALUES: the formulas of Cura's settings («speed_infill is
speed_print», «the bed is as hot as the material says») are worked out by the desktop app before it calls the engine.
The engine alone, given the owner's files, would print with the factory's defaults. So this file does what the desktop
app does, from the same files, and hands the engine the result:

  the printer   <profile>/machine_instances/*.global.cfg — a stack: the person's own values over the quality over the
                material over the nozzle over the printer's settings (its start G-code) over Cura's definition of it
  its extruder  <profile>/extruders/*.extruder.cfg, the same shape. A printer whose extruder file is not there (a
                profile carried from another computer without it) is completed as Cura itself completes it — the
                definition's preferred nozzle and material — and with the person's own extruder values, which name the
                printer they belong to; the answer says so (`notes`)
  a value       the first container that has it; a formula is worked out where it was asked (Cura's getProperty,
                resolve, extruderValue, resolveOrValue)

Standard library only: it runs on the image's own python3. Nothing here writes into the profile.
"""
from __future__ import annotations

import ast
import configparser
import json
import math
import os
import re
import struct
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote_plus

ENGINE_DIR = Path(os.environ.get("CURA_ENGINE_DIR") or "/opt/cura")
RESOURCES = Path(os.environ.get("CURA_RESOURCES") or ENGINE_DIR / "share/cura/resources")
#: Cura's own data folder; one folder per Cura version under it
PROFILE = Path(os.environ.get("CURA_PROFILE") or "/config/.local/share/cura")
PREFERENCES = Path(os.environ.get("CURA_PREFERENCES") or "/config/.config/cura")
#: the longest one slice may take before the engine is stopped
SLICE_SECONDS = int(os.environ.get("CURA_SLICE_SECONDS") or 900)

#: a stack's containers by their number in the file (Cura's _ContainerIndexes), most specific first
USER, QUALITY_CHANGES, INTENT, QUALITY, MATERIAL, VARIANT, DEFINITION_CHANGES, DEFINITION = range(8)

#: a material file's words → Cura's settings (XmlMaterialProfile.__material_settings_setting_map)
MATERIAL_SETTINGS = {
    "print temperature": "default_material_print_temperature",
    "heated bed temperature": "default_material_bed_temperature",
    "standby temperature": "material_standby_temperature",
    "processing temperature graph": "material_flow_temp_graph",
    "print cooling": "cool_fan_speed",
    "retraction amount": "retraction_amount",
    "retraction speed": "retraction_speed",
    "adhesion tendency": "material_adhesion_tendency",
    "surface energy": "material_surface_energy",
    "build volume temperature": "build_volume_temperature",
    "anti ooze retract position": "material_anti_ooze_retracted_position",
    "anti ooze retract speed": "material_anti_ooze_retraction_speed",
    "break preparation position": "material_break_preparation_retracted_position",
    "break preparation speed": "material_break_preparation_speed",
    "break preparation temperature": "material_break_preparation_temperature",
    "break position": "material_break_retracted_position",
    "break speed": "material_break_speed",
    "break temperature": "material_break_temperature",
    "flush purge speed": "material_flush_purge_speed",
    "flush purge length": "material_flush_purge_length",
    "end of filament purge speed": "material_end_of_filament_purge_speed",
    "end of filament purge length": "material_end_of_filament_purge_length",
    "maximum park duration": "material_maximum_park_duration",
    "no load move factor": "material_no_load_move_factor",
}

#: the G-code's own bounds, as its header says them
BOUNDS = ("MINX", "MINY", "MINZ", "MAXX", "MAXY", "MAXZ")
#: what a person checks before a print: shown with every slice, read off the values the engine was given
HEADLINE = ("layer_height", "speed_print", "infill_sparse_density", "adhesion_type", "material_print_temperature",
            "material_bed_temperature", "machine_nozzle_size", "support_enable")


class Refused(Exception):
    """The request cannot be done as asked; the text says why, to the person who asked."""


# ── Cura's containers ───────────────────────────────────────────────────────────────────────────
def read_cfg(path: Path) -> configparser.ConfigParser:
    # Cura's own reading: no interpolation, and no comment lines — a start G-code's «; Home all axes» is its text
    c = configparser.ConfigParser(interpolation=None, comment_prefixes=())
    c.optionxform = str
    c.read_string(path.read_text(encoding="utf-8"))
    return c


def convert(kind: str, value):
    """A value written as text (a .cfg, a material, `set=`) as its setting's type (SettingDefinition's from-string)."""
    if not isinstance(value, str):
        return value
    v = value.strip()
    if kind == "bool":
        if v.lower() in ("true", "1", "yes", "on"):
            return True
        if v.lower() in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"«{value}» is not true or false")
    if kind == "int":
        return int(float(v.replace(",", ".")))
    if kind == "float":
        n = float(v.replace(",", "."))
        if not math.isfinite(n):
            raise ValueError(f"«{value}» is not a number")
        return n
    if kind in ("polygon", "polygons"):
        return ast.literal_eval(v)
    if kind in ("extruder", "optional_extruder"):
        return str(int(v))
    return value


class Formula:
    """One of Cura's setting formulas: an expression over other settings (UM.Settings.SettingFunction)."""

    cache: dict[str, "Formula"] = {}

    def __init__(self, text: str):
        self.text = text
        try:
            tree = ast.parse(text.strip(), mode="eval")
        except SyntaxError as e:
            raise Refused(f"Cura's setting formula «{text[:80]}» cannot be read: {e.msg}") from None
        bound = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        self.names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - bound
        self.code = compile(tree, "<setting>", "eval")

    @classmethod
    def of(cls, text: str) -> "Formula":
        return cls.cache.get(text) or cls.cache.setdefault(text, cls(text))


#: a setting's properties that are formulas when they are text (its `value` always is)
FORMULAS = ("resolve", "limit_to_extruder", "enabled", "minimum_value", "maximum_value", "minimum_value_warning",
            "maximum_value_warning")
BUILTINS = {f.__name__: f for f in (abs, all, any, bool, float, int, len, list, map, max, min, round, set, sorted, str,
                                    sum, tuple, range, zip)}


class Definition:
    """A <id>.def.json with everything it inherits: `settings[key]` holds that setting's properties, flat."""

    def __init__(self, def_id: str):
        self.id = def_id
        self.settings: dict[str, dict] = {}
        self.metadata: dict = {}
        self.name = def_id
        self._load(def_id, set())

    def _load(self, def_id: str, seen: set) -> None:
        path = next((p for d in ("definitions", "extruders") for p in [RESOURCES / d / f"{def_id}.def.json"]
                     if p.is_file()), None)
        if path is None or def_id in seen:
            raise Refused(f"this Cura has no printer definition «{def_id}»")
        d = json.loads(path.read_text(encoding="utf-8"))
        if d.get("inherits"):
            self._load(d["inherits"], seen | {def_id})
        self.name = d.get("name", self.name)
        self.metadata.update(d.get("metadata") or {})
        self._flatten(d.get("settings") or {})
        for key, props in (d.get("overrides") or {}).items():
            self.settings.setdefault(key, {}).update(props)

    def _flatten(self, tree: dict) -> None:
        for key, s in tree.items():
            children = s.get("children") or {}
            if s.get("type") != "category":
                self.settings.setdefault(key, {}).update({k: v for k, v in s.items() if k != "children"})
            self._flatten(children)

    def get(self, key: str, prop: str):
        s = self.settings.get(key)
        if s is None:
            return None
        v = s.get(prop)
        if prop == "value":
            return s.get("default_value") if v is None else Formula.of(str(v)) if isinstance(v, str) else v
        return Formula.of(v) if prop in FORMULAS and isinstance(v, str) else v


class Values:
    """A container of values over a definition: a .inst.cfg, a material, or the request's own `set=`."""

    def __init__(self, cid: str, values: dict, meta: dict | None = None, name: str = "", definition: str = ""):
        self.id, self.values, self.meta, self.name, self.definition = cid, values, meta or {}, name or cid, definition

    @classmethod
    def of_file(cls, path: Path) -> "Values":
        c = read_cfg(path)
        g = dict(c["general"]) if c.has_section("general") else {}
        return cls(unquote_plus(path.name.split(".inst.cfg")[0]), dict(c["values"]) if c.has_section("values") else {},
                   dict(c["metadata"]) if c.has_section("metadata") else {}, g.get("name", ""), g.get("definition", ""))

    def get(self, key: str, prop: str, kind: str):
        if prop != "value" or key not in self.values:
            return None
        v = self.values[key]
        if isinstance(v, str) and v.startswith("="):
            return Formula.of(v[1:])
        try:
            return convert(kind, v)
        except (ValueError, SyntaxError):
            raise Refused(f"«{self.name}» holds {key} = {str(v)[:60]!r}, which is not a {kind}") from None


class Stack:
    """A printer or an extruder: its containers, most specific first, over its definition; an extruder falls to its
    printer. `value()` is Cura's getProperty(key, "value") — GlobalStack's for the printer, ExtruderStack's below it."""

    def __init__(self, printer: "Printer", containers: list, definition: Definition, below: "Stack | None" = None):
        self.printer, self.containers, self.definition, self.below = printer, containers, definition, below
        self.cache: dict[str, object] = {}
        self.resolving: set[str] = set()
        self.running: set[str] = set()

    def kind(self, key: str) -> str:
        for s in (self, self.below):
            kind = s and s.definition.settings.get(key, {}).get("type")
            if kind:
                return kind
        return "str"

    def prop(self, key: str, prop: str):
        """The property as it is written (a value, or a Formula), from the first container that has it."""
        for c in self.containers:
            v = c.get(key, prop, self.kind(key))
            if v is not None:
                return v
        v = self.definition.get(key, prop)
        return self.below.prop(key, prop) if v is None and self.below else v

    def worked(self, v):
        """A Formula worked out here: every setting it names is this stack's (SettingFunction.__call__)."""
        if not isinstance(v, Formula):
            return v
        p = self.printer
        scope = {"__builtins__": BUILTINS, "math": math, "extruderValue": p.extruder_value,
                 "extruderValues": p.extruder_values, "resolveOrValue": p.machine.value,
                 "defaultExtruderPosition": lambda: "0", "anyExtruderWithMaterial": p.extruder_with_material,
                 "anyExtruderNrWithOrDefault": p.extruder_with}
        for name in v.names - scope.keys() - BUILTINS.keys():
            got = self.value(name)
            if got is not None:
                scope[name] = got
        try:
            return eval(v.code, scope)                       # noqa: S307 — Cura's own formulas, over BUILTINS alone
        except Refused:
            raise
        except Exception as e:                               # noqa: BLE001 — said with the formula, never a wrong value
            raise Refused(f"Cura's setting formula «{v.text[:120]}» failed: {type(e).__name__}: {e}") from None

    def value(self, key: str):
        if key in self.cache:
            return self.cache[key]
        if key in self.running and key not in self.resolving:
            raise Refused(f"Cura's setting «{key}» is worked out from itself")
        self.running.add(key)
        try:
            v = self._value(key)
        finally:
            self.running.discard(key)
        if not self.resolving:
            self.cache[key] = v
        return v

    def _value(self, key: str):
        per_extruder = self.prop(key, "settable_per_extruder") is not False
        if self.below:                                       # an extruder: what is the printer's is asked of the printer
            return self.worked(self.prop(key, "value")) if per_extruder else self.below.value(key)
        if key not in self.resolving and not self.set_by_person(key):
            resolve = self.definition.get(key, "resolve")
            if resolve is not None:
                self.resolving.add(key)
                try:
                    v = self.worked(resolve)
                finally:
                    self.resolving.discard(key)
                if v is not None:
                    return v
        limit = self.worked(self.prop(key, "limit_to_extruder"))
        if per_extruder and limit is not None and str(limit) != "-1":
            e = self.printer.extruder_at(limit)
            if e:
                return e.worked(e.prop(key, "value"))
        return self.worked(self.prop(key, "value"))

    def set_by_person(self, key: str) -> bool:
        # Cura's hasUserValue: the person's own values and their saved profile («grayPla») — over what is resolved
        return any(key in c.values for c in self.containers
                   if c.meta.get("type") in ("user", "quality_changes", "request"))

    def keys(self) -> list[str]:
        return list(dict.fromkeys([*(self.below.definition.settings if self.below else ()), *self.definition.settings]))


# ── the files ───────────────────────────────────────────────────────────────────────────────────
def profile_dir() -> Path | None:
    """The newest Cura version's folder that holds a printer."""
    def version(p: Path):
        return tuple(int(x) for x in p.name.split("."))
    have = [p for p in PROFILE.glob("*") if re.fullmatch(r"\d+(\.\d+)+", p.name)
            and any((p / "machine_instances").glob("*.global.cfg"))]
    return max(have, key=version) if have else None


class Shelf:
    """Where a container's id is a file: the person's profile first, then what Cura ships."""

    def __init__(self, profile: Path):
        self.profile = profile
        self._index: dict[str, dict[str, Path]] = {}

    def index(self, folder: str) -> dict[str, Path]:
        if folder not in self._index:
            suffix = ".xml.fdm_material" if folder == "materials" else ".inst.cfg"
            found = {}
            for base in (RESOURCES / folder, self.profile / folder):          # the profile last: it wins
                for p in sorted(base.rglob(f"*{suffix}")):
                    found[unquote_plus(p.name[: -len(suffix)])] = p
            self._index[folder] = found
        return self._index[folder]

    def values(self, folder: str, cid: str) -> Values | None:
        if not cid or cid.startswith("empty"):
            return None
        path = self.index(folder).get(cid)
        if path is None:
            raise Refused(f"the printer names {folder}/{cid}, and that file is not in Cura's profile")
        return Values.of_file(path)

    def material(self, cid: str, machine: Definition, nozzle: str = "") -> Values | None:
        """A material by its id, or by the id Cura gives it on one printer and nozzle (<file>_<printer>_<nozzle>)."""
        if not cid or cid.startswith("empty"):
            return None
        files = self.index("materials")
        base = max((f for f in files if cid == f or cid.startswith(f + "_")), key=len, default=None)
        if base is None:
            raise Refused(f"the printer's material «{cid}» is not in Cura's materials")
        return read_material(base, files[base], machine, nozzle)


def read_material(cid: str, path: Path, machine: Definition, nozzle: str = "") -> Values:
    """A .xml.fdm_material as values: the material's own, over them what it says of this printer, then of this nozzle."""
    root = ET.fromstring(path.read_text(encoding="utf-8"))
    for e in root.iter():                                    # the two namespaces say nothing a name here needs
        e.tag = e.tag.split("}")[-1]
    values: dict[str, str] = {}

    def settings(node) -> None:
        for s in node.findall("setting"):
            key = MATERIAL_SETTINGS.get(s.get("key"), s.get("key"))
            points = s.findall("point")
            if points:
                values[key] = str([[float(p.get("flow")), float(p.get("temperature"))] for p in points])
            elif s.text and " " not in key and key != "hardware":        # a word the map does not know is no setting
                values[key] = s.text.strip()
    diameter = root.findtext("properties/diameter")
    if diameter:
        values["material_diameter"] = diameter
    block = root.find("settings")
    if block is not None:
        settings(block)
        for m in block.findall("machine"):                   # what the material says of this one printer
            if any(i.get("product") in (machine.id, machine.name) for i in m.findall("machine_identifier")):
                settings(m)
                for h in m.findall("hotend"):
                    if nozzle and h.get("id") == nozzle:
                        settings(h)
    name = {k: (root.findtext(f"metadata/name/{k}") or "") for k in ("brand", "material", "color")}
    return Values(cid, values, {"type": "material", "guid": root.findtext("metadata/GUID") or "",
                                "diameter": diameter or "", **name}, f"{name['brand']} {name['material']}".strip())


# ── a printer ───────────────────────────────────────────────────────────────────────────────────
def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def printers() -> list[dict]:
    """The printers set up in Cura: [{id, name, definition, active, file}], by name."""
    home = profile_dir()
    if home is None:
        return []
    active = ""
    pref = PREFERENCES / home.name / "cura.cfg"
    if pref.is_file():
        active = read_cfg(pref).get("cura", "active_machine", fallback="")
    out = []
    for path in sorted((home / "machine_instances").glob("*.global.cfg")):
        c = read_cfg(path)
        mid = c.get("general", "id", fallback=unquote_plus(path.name[: -len(".global.cfg")]))
        out.append({"id": mid, "name": c.get("general", "name", fallback=mid),
                    "definition": c.get("containers", str(DEFINITION), fallback=""), "active": mid == active,
                    "file": str(path)})
    return out


def pick(asked: str = "") -> dict:
    """The printer a request means: the one it names, else the one active on Cura's screen, else the only one."""
    have = printers()
    if not have:
        raise Refused("no printer is set up in Cura yet — open its screen («פריסה להדפסה») and add one")
    names = ", ".join(f"«{p['name']}»" for p in have)
    if asked:
        want = plain(asked)
        hits = ([p for p in have if want and want in (plain(p["id"]), plain(p["name"]))]
                or [p for p in have if want and (want in plain(p["name"]) or want in plain(p["id"]))])
    else:
        hits = [p for p in have if p["active"]] or have
    if len(hits) == 1:
        return hits[0]
    if asked:
        raise Refused(f"«{asked}» is {'no printer' if not hits else 'more than one printer'} of Cura's here: {names}")
    raise Refused(f"Cura has {len(have)} printers and none is active on its screen — name one with --printer: {names}")


def check_overrides(machine: Definition, overrides: dict) -> None:
    """`set=` takes a value of a setting Cura has — never a formula, which would be code from the request."""
    for key, v in overrides.items():
        if key not in machine.settings:
            raise Refused(f"«{key}» is not a setting of Cura's")
        kind, options = machine.settings[key].get("type", "str"), machine.settings[key].get("options")
        if str(v).startswith("="):
            raise Refused(f"{key}: a value, not a formula")
        try:
            convert(kind, v)
        except (ValueError, SyntaxError):
            raise Refused(f"{key} = «{v}» is not a value of its kind: {kind}") from None
        if kind == "enum" and options and v not in options:
            raise Refused(f"{key} is one of: {', '.join(options)}")


class Printer:
    """A printer's stacks, ready to be asked for values. `overrides` are the request's own, over everything."""

    def __init__(self, row: dict, overrides: dict | None = None):
        self.row, self.notes = row, []
        home = Path(row["file"]).parents[1]
        self.shelf = Shelf(home)
        c = read_cfg(Path(row["file"]))
        ids = {int(k): v for k, v in c["containers"].items()}
        definition = Definition(ids.get(DEFINITION, ""))
        check_overrides(definition, overrides or {})
        over = [Values("request", dict(overrides or {}), {"type": "request"})]
        self.machine = Stack(self, over + self._containers(ids, definition), definition)
        self.quality = next((x for x in self.machine.containers if x.meta.get("type") == "quality"), None)
        self.extruders: list[Stack] = []
        trains = definition.metadata.get("machine_extruder_trains") or {"0": "fdmextruder"}
        files = self._extruder_files(home)
        for position in sorted(trains, key=int):
            train = Definition(trains[position])
            made = files.get(position)
            own = self._containers(made, definition) if made else self._completed(home, trains[position], definition)
            self.extruders.append(Stack(self, over + own, train, self.machine))
        count = int(self.machine.value("machine_extruder_count") or 1)
        self.extruders = self.extruders[:count]
        self._check_limits(overrides or {})

    def _check_limits(self, overrides: dict) -> None:
        """Cura does not slice while a setting in use is past its limits (MachineErrorChecker), and neither does this: a
        nozzle at 900° is a fire, whoever asked for it. What Cura only colours yellow is a note, for what was asked."""
        for s in (self.machine, *self.extruders):
            for key in s.keys():
                shared = s.prop(key, "settable_per_extruder") is False
                if s.kind(key) not in ("int", "float") or shared != (s is self.machine):      # where it is used, once
                    continue
                v = s.value(key)
                if v is None:
                    continue
                low, high = (s.worked(s.prop(key, p)) for p in ("minimum_value", "maximum_value"))
                if (low is None or v >= float(low)) and (high is None or v <= float(high)):
                    if key in overrides:
                        low, high = (s.worked(s.prop(key, p + "_warning")) for p in ("minimum_value", "maximum_value"))
                        said = f"{key} = {v:g} is past what Cura warns about"
                        if ((low is not None and v < float(low)) or (high is not None and v > float(high))) \
                                and said not in self.notes:
                            self.notes.append(said)
                    continue
                if s.worked(s.prop(key, "enabled")) is False:
                    continue
                limit = f"at least {float(low):g}" if low is not None and v < float(low) else f"at most {float(high):g}"
                raise Refused(f"{key} = {v:g}: Cura allows {limit} on «{self.row['name']}»")

    def _containers(self, ids: dict, machine: Definition) -> list[Values]:
        s = self.shelf
        nozzle = s.values("variants", ids.get(VARIANT, ""))
        got = [s.values("user", ids.get(USER, "")), s.values("quality_changes", ids.get(QUALITY_CHANGES, "")),
               s.values("intent", ids.get(INTENT, "")), s.values("quality", ids.get(QUALITY, "")),
               s.material(ids.get(MATERIAL, ""), machine, nozzle.name if nozzle else ""), nozzle,
               s.values("definition_changes", ids.get(DEFINITION_CHANGES, ""))]
        return [c for c in got if c]

    def _extruder_files(self, home: Path) -> dict[str, dict]:
        out = {}
        for path in sorted((home / "extruders").glob("*.extruder.cfg")):
            c = read_cfg(path)
            if c.get("metadata", "machine", fallback="") == self.row["id"]:
                out[c.get("metadata", "position", fallback="0")] = {int(k): v for k, v in c["containers"].items()}
        return out

    def _completed(self, home: Path, train: str, machine: Definition) -> list[Values]:
        """The extruder of a printer whose extruder file is not in the profile: what Cura itself would give a new one
        (the preferred nozzle and material, the printer's quality), and the person's own extruder values, which name
        their extruder and their printer's definition."""
        meta, shelf = machine.metadata, self.shelf
        own = []
        for path in sorted((home / "user").glob("*.inst.cfg")):
            v = Values.of_file(path)
            if v.definition == machine.id and re.fullmatch(re.escape(train) + r"( #\d+)?", v.meta.get("extruder", "")):
                own.append(v)
        if len(own) > 1:
            raise Refused(f"«{self.row['name']}» has no extruder file in Cura's profile, and {len(own)} sets of extruder "
                          f"values could be its own — open the printer on Cura's screen once and it is written")
        user = own[0] if own else None
        changes = None
        if user and f"{user.meta['extruder']}_settings" in shelf.index("definition_changes"):
            changes = shelf.values("definition_changes", f"{user.meta['extruder']}_settings")
        nozzle = self._nozzle(machine)
        diameter = (changes.get("material_diameter", "value", "float") if changes else None) \
            or Definition(train).get("material_diameter", "value") or machine.get("material_diameter", "value") or 2.85
        material = self._material(str(meta.get("preferred_material") or ""), float(diameter), machine, nozzle)
        quality = self._quality(machine, nozzle, material)
        # the printer's own profile («grayPla») has a half for the extruder, under the same name
        theirs = next((c for c in self.machine.containers if c.meta.get("type") == "quality_changes"), None)
        halves = [Values.of_file(p) for p in shelf.index("quality_changes").values()] if theirs else []
        half = next((v for v in halves if v.name == theirs.name and v.definition == theirs.definition
                     and v.meta.get("position") == str(Definition(train).metadata.get("position", "0"))), None)
        self.notes.append(
            f"«{self.row['name']}» has no extruder file in Cura's profile: completed with "
            + " · ".join(x for x in (nozzle and nozzle.name, material and material.name,
                                     user and "the person's own extruder values") if x))
        return [c for c in (user, half, quality, material, nozzle, changes) if c]

    def _nozzle(self, machine: Definition) -> Values | None:
        want = machine.metadata.get("preferred_variant_name")
        if not (machine.metadata.get("has_variants") and want):
            return None
        for cid, path in self.shelf.index("variants").items():
            if cid.startswith(machine.id):
                v = Values.of_file(path)
                if v.definition == machine.id and v.name == want:
                    return v
        return None

    def _material(self, preferred: str, diameter: float, machine: Definition, nozzle: Values | None) -> Values | None:
        """Cura's VariantNode.preferredMaterial: the preferred one when its diameter fits, else its 1.75 mm twin."""
        files = self.shelf.index("materials")
        for cid in (preferred, preferred + "_175"):
            if machine.metadata.get("has_materials") and cid in files:
                m = read_material(cid, files[cid], machine, nozzle.name if nozzle else "")
                if round(float(m.meta["diameter"] or 2.85)) == round(diameter):
                    return m
        return None

    def _quality(self, machine: Definition, nozzle: Values | None, material: Values | None) -> Values | None:
        kind = self.quality.meta.get("quality_type") if self.quality else machine.metadata.get("preferred_quality_type")
        family = machine.metadata.get("quality_definition", machine.id)
        if not (kind and material and machine.metadata.get("has_machine_quality")):
            return None
        same = {material.id, re.sub(r"_175$", "", material.id), material.meta["guid"]}
        near = self.shelf.index("quality").values()
        if self.quality:                                     # the printer's qualities lie beside each other
            here = self.shelf.index("quality")[self.quality.id].parent
            near = [p for p in near if here in p.parents or p.parent == here]
        for path in near:
            v = Values.of_file(path)
            if (v.definition == family and v.meta.get("quality_type") == kind and v.meta.get("material") in same
                    and (nozzle is None or v.meta.get("variant") == nozzle.name)):
                return v
        return None

    # what Cura's formulas ask of the printer's extruders (cura/Settings/CuraFormulaFunctions.py)
    def extruder_at(self, position) -> Stack | None:
        n = int(float(position))
        n = 0 if n == -1 else n
        return self.extruders[n] if 0 <= n < len(self.extruders) else None

    def extruder_value(self, position, key: str):
        e = self.extruder_at(position)
        return e.worked(e.prop(key, "value")) if e else self.machine.value(key)

    def extruder_values(self, key: str) -> list:
        got = [e.worked(e.prop(key, "value")) for e in self.extruders]
        return [v for v in got if v is not None] or [self.machine.value(key)]

    def extruder_with(self, key: str) -> str:
        return next((str(i) for i in range(len(self.extruders)) if self.extruder_value(i, key)), "0")

    def extruder_with_material(self, key: str) -> str:
        return self.extruder_with(key)

    # ── what the engine is given ────────────────────────────────────────────────────────────────
    def settings(self) -> tuple[dict, list[dict]]:
        """(the printer's, each extruder's): name → value, as Cura's StartSliceJob sends them."""
        g = {k: self.machine.value(k) for k in self.machine.keys()}
        each = []
        for e in self.extruders:
            shared = {k for k in e.keys() if e.prop(k, "settable_per_extruder") is False}
            each.append({k: e.value(k) for k in e.keys() if k not in shared})
        # each extruder's words, and last — Cura's «extruder -1» — the printer's own
        words = [self._words(self.extruders[n], v) for n, v in (*enumerate({**g, **own} for own in each), (0, g))]
        # Cura heats the bed and the nozzle ahead of a start G-code that does not do so itself
        start = re.sub(r";.+?(\n|$)", "\n", str(g.get("machine_start_gcode") or ""))
        for flag, keys in (("material_bed_temp_prepend", ("material_bed_temperature", "material_bed_temperature_layer_0")),
                           ("material_print_temp_prepend",
                            ("material_print_temperature", "material_print_temperature_layer_0",
                             "default_material_print_temperature", "material_initial_print_temperature",
                             "material_final_print_temperature", "material_standby_temperature", "print_temperature"))):
            if g.get(flag):
                g[flag] = not re.search(r"\{(%s)(,\s?\w+)?\}" % "|".join(keys), start)
        for n, where in ((0, g), *enumerate(each)):
            for key in where:
                if key.endswith(("_gcode", "_code")) and isinstance(where[key], str):
                    where[key] = self._tokens(key, where[key], words, n)
        return g, each

    def _words(self, e: Stack, values: dict) -> dict:
        """What a start or end G-code may name, said of one extruder: every setting, and Cura's own few words."""
        material = next((c for c in e.containers if c.meta.get("type") == "material"), None)
        return {**values, "print_bed_temperature": values.get("material_bed_temperature"),
                "print_temperature": values.get("material_print_temperature"), "travel_speed": values.get("speed_travel"),
                "time": time.strftime("%H:%M:%S"), "date": time.strftime("%d-%m-%Y"), "day": time.strftime("%a"),
                "initial_extruder_nr": 0, "quality_name": self.quality.name if self.quality else "",
                "material_name": material.name if material else "",
                "material_type": material.meta["material"] if material else "",
                "material_brand": material.meta["brand"] if material else ""}

    def _tokens(self, key: str, text: str, words: list[dict], own: int) -> str:
        """`{machine_depth}` in a start or end G-code, as its value; `{print_temperature, 1}` as extruder 1's and
        `{…, -1}` as the printer's. One this file cannot work out stops the slice: a printer that is sent «{if …}» as a command does whatever it does."""
        def one(m):
            word, _, at = (x.strip() for x in m.group(1).partition(","))
            at = words[own].get(at, at) if at else own
            n = int(at) if re.fullmatch(r"-1|\d+", str(at)) else len(words)
            if n < len(words) - 1 and words[n].get(word) is not None:
                return str(words[n][word])
            raise Refused(f"{key} of «{self.row['name']}» holds «{{{m.group(1)[:60]}}}», which is not a setting here")
        return re.sub(r"\{([^{}\n]+)\}", one, text)


# ── a model ─────────────────────────────────────────────────────────────────────────────────────
def stl_size(path: Path) -> tuple[list[float], list[float], int]:
    """(lowest corner, highest corner, triangles) of an STL, binary or text; refuses what is not one."""
    size = path.stat().st_size
    lo, hi, n = [math.inf] * 3, [-math.inf] * 3, 0

    def corner(p) -> None:
        for i in range(3):
            if not math.isfinite(p[i]):
                raise Refused("the model holds a corner that is not a number")
            lo[i], hi[i] = min(lo[i], p[i]), max(hi[i], p[i])
    with path.open("rb") as f:
        head = f.read(84)
        count = struct.unpack("<I", head[80:84])[0] if len(head) == 84 else 0
        if count and size == 84 + 50 * count:
            while chunk := f.read(50 * 4096):
                for t in struct.iter_unpack("<12fH", chunk):
                    corner(t[3:6]), corner(t[6:9]), corner(t[9:12])
                    n += 1
        elif head.lstrip()[:5].lower() == b"solid":
            f.seek(0)
            while line := f.readline(4096):                  # bounded: one «line» of 256 MB is no text STL
                w = line.split()
                if w[:1] == [b"vertex"]:
                    try:
                        corner([float(x) for x in w[1:4]] if len(w) >= 4 else [math.nan] * 3)
                    except ValueError:
                        raise Refused("the model holds a corner that is not a number") from None
                    n += 1
            n //= 3
    if not n:
        raise Refused("the model is not an STL file — export it from the CAD app as STL (FreeCAD: File → Export)")
    return lo, hi, n


def fits(lo: list[float], hi: list[float], g: dict) -> None:
    model = [hi[i] - lo[i] for i in range(3)]
    room = [float(g[k]) for k in ("machine_width", "machine_depth", "machine_height")]
    if any(model[i] > room[i] for i in range(3)):
        raise Refused("the model is {:.1f}×{:.1f}×{:.1f} mm and the printer prints {:g}×{:g}×{:g} mm".format(*model, *room))
    if min(model) <= 0:
        raise Refused("the model is flat: {:.1f}×{:.1f}×{:.1f} mm".format(*model))


# ── the engine ──────────────────────────────────────────────────────────────────────────────────
def command(printer: Printer, g: dict, each: list[dict], model: Path, out: Path) -> list[str]:
    cmd = [str(ENGINE_DIR / "CuraEngine"), "slice", "-v",
           "-d", f"{RESOURCES / 'definitions'}:{RESOURCES / 'extruders'}",
           "-j", str(RESOURCES / "definitions" / f"{printer.machine.definition.id}.def.json")]
    # the engine lays the model in the middle of the bed and on it: on the screen a person does
    for key, v in {**g, "center_object": True}.items():
        cmd += ["-s", f"{key}={v}"]
    for i, settings in enumerate(each):
        cmd += [f"-e{i}"]
        for key, v in {**settings, "center_object": True}.items():
            cmd += ["-s", f"{key}={v}"]
    return cmd + ["-e0", "-l", str(model), "-o", str(out)]


def slice_model(model: Path, out: Path, printer: Printer) -> dict:
    """Slice `model` into `out`. Returns what the person is told: the values used, the layers, the time, the filament."""
    g, each = printer.settings()
    lo, hi, triangles = stl_size(model)
    fits(lo, hi, g)
    env = {"LD_LIBRARY_PATH": str(ENGINE_DIR), "PATH": "/usr/bin:/bin", "HOME": "/tmp"}
    t0 = time.monotonic()
    try:
        # from `/` alone: the engine comes out of an AppImage whose loader's path is relative («lib64/ld-linux…»), and
        # from any other folder it «does not exist»
        r = subprocess.run(command(printer, g, each, model.resolve(), out.resolve()), env=env, cwd="/",
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=SLICE_SECONDS)
    except subprocess.TimeoutExpired:
        raise Refused(f"the engine did not finish in {SLICE_SECONDS} s") from None
    log = r.stdout.decode("utf-8", errors="replace")
    if r.returncode != 0 or not out.is_file() or not out.stat().st_size:
        said = [x for x in log.splitlines() if re.search(r"error|critical", x, re.I)]
        raise Refused(f"the engine failed (exit {r.returncode}): {' / '.join(said[-3:])[:400] or log[-300:]}")
    said = facts(out)
    on_the_bed(said.pop("bounds"), g)
    first = {**g, **(each[0] if each else {})}
    brim = 2 * float(first.get("brim_width") or 0) if g.get("adhesion_type") == "brim" else 0
    if any(hi[i] - lo[i] + brim > float(g[k]) for i, k in enumerate(("machine_width", "machine_depth"))):
        printer.notes.append("the model reaches the bed's edge, so its brim is cut there: it holds less")
    return {"printer": printer.row["name"], "seconds": round(time.monotonic() - t0, 1), "triangles": triangles,
            "size_mm": [round(hi[i] - lo[i], 2) for i in range(3)], "bytes": out.stat().st_size, **said,
            "profile": {k: first.get(k) for k in HEADLINE}, "notes": printer.notes}


def facts(out: Path) -> dict:
    """What the G-code's own header says of the print: the layers, the time and the filament. UltiMaker's own flavor
    (Griffin) writes the same under longer names: PRINT.TIME, PRINT.SIZE.MIN.X."""
    head = {}
    with out.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = re.sub(r"^;PRINT\.(?:SIZE\.(MIN|MAX)\.)?", r";\1", line)
            m = re.match(r";(TIME|Filament used|LAYER_COUNT|M(?:IN|AX)[XYZ]):\s*(-?[\d.]+)", line)
            if m:
                head.setdefault(m.group(1), float(m.group(2)))
            if "LAYER_COUNT" in head:
                break
    return {"layers": int(head.get("LAYER_COUNT", 0)) or None, "print_seconds": head.get("TIME"),
            "filament_m": head.get("Filament used"), "bounds": [head.get(k) for k in BOUNDS]}


def on_the_bed(bounds: list, g: dict) -> None:
    """Refuses a G-code that prints past the bed or over an area the printer keeps clear (a bed's clips). The model fits
    — `fits` measured it — but what is laid around it may not: the engine cuts a brim or a skirt at the bed's edge, and
    lays a raft past it."""
    if None in bounds:
        raise Refused("the engine did not say where on the bed it prints")
    x0, y0, _, x1, y1, z1 = bounds
    w, d, h = (float(g[k]) for k in ("machine_width", "machine_depth", "machine_height"))
    left, front = (-w / 2, -d / 2) if g.get("machine_center_is_zero") else (0.0, 0.0)
    around = f"with its {g.get('adhesion_type')}" if g.get("adhesion_type") not in (None, "none") else "as it is"
    size = f"the print {around} is {x1 - x0:.1f}×{y1 - y0:.1f}×{z1:.1f} mm"
    if x0 < left or y0 < front or x1 > left + w or y1 > front + d or z1 > h:
        raise Refused(f"{size} and does not fit on {w:g}×{d:g}×{h:g} mm — a smaller model, or --set adhesion_type=none")
    for area in g.get("machine_disallowed_areas") or []:
        xs, ys = [left + w / 2 + p[0] for p in area], [p[1] for p in area]
        # measured from the middle of the bed; Cura's scene counts depth the other way, so both ways are kept clear
        for low, high in ((min(ys), max(ys)), (-max(ys), -min(ys))):
            if x0 < max(xs) and x1 > min(xs) and y0 < front + d / 2 + high and y1 > front + d / 2 + low:
                raise Refused(f"{size} and reaches an area «{g.get('machine_name')}» keeps clear on its bed (clips) — a "
                              f"smaller model, or lay it by hand on Cura's screen")
