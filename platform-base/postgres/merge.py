#!/usr/bin/env python3
"""merge.py — hooks/restore's MERGE: bring into a supabase that already holds ANOTHER office's rows the tables it LACKS.

  merge.py <container> <user> <dump> <absent|plan> <named tables, comma-separated, or ""> <results file>

Run by hooks/restore when DGO_RESTORE_MERGE is set (its header is the contract); never by hand. <dump> is the custom-
format archive hooks/backup writes (public + every indox_* schema). C21, DGO-2623: INDOX's tables move from vps1's
supabase to the HP's, whose `public` already holds the HP's own drive index — a restore with --clean would drop it.

WHAT IT RESTORES. Per object of the dump, against what the target holds NOW:
  - a table the target lacks: its definition, rows, defaults, sequences, constraints, indexes, triggers, policies,
    comments and grants. A schema the target lacks comes in whole.
  - the functions, types and sequences those need that the target also lacks — by the dump's own dependencies, and by
    name in a restored function's body (plpgsql records none) — and the functions over a restored table's row type.
    One the target lacks and nothing restored needs is NOT restored, and is named.
  - a table on BOTH sides is refused, said with both row counts, unless it is NAMED: then the archive's rows whose
    primary key is absent here are inserted (INSERT … ON CONFLICT (<pk>) DO NOTHING), in one transaction per table;
    the rows already here are kept as the target has them.
  - an extension the dump needs (gin_trgm_ops → pg_trgm): created in the schema the dump names, inside the restore's
    transaction, when this role may create it; otherwise said, and what needs it is not restored. One the target holds
    in another schema: the dump's references are pointed at it.
WHAT IT NEVER DOES. DROP, --clean, ALTER or GRANT on an object the target already has, set a sequence the target
already has, touch a table the target already has unless it is named — and then it only inserts.
ALL OR NOTHING. Everything absent goes in ONE transaction, with each restored table's count checked against the
archive's before it commits; any error and nothing of it stays. `plan` runs the very same transactions and rolls them
back: what would come in, measured, with nothing written.

THE RESULTS FILE (for hooks/restore's facts): `RESTORED <schema>.<table>` per table restored whole, `MERGED
<schema>.<table> <n>` per named table (n = the archive's rows now present here by primary key), `SCHEMA <schema>` per
schema created. Exit 0; 1 when nothing was written (a refusal, an error, a rolled-back transaction); 3 when the absent
tables committed and a named table failed (its own transaction rolled back).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile

# ── the dump, as pg_restore's verbose text output shows it ─────────────────────────────────────────────────────────
#
# `pg_restore -v -f -` prints every entry as
#     --
#     -- TOC entry 4412 (class 0 OID 18127)
#     -- Dependencies: 342
#     -- Data for Name: drive_files; Type: TABLE DATA; Schema: public; Owner: postgres
#     --
# then its SQL (or its COPY … FROM stdin; rows; \.). The ids, the dependencies and the (type, schema, name) are the
# archive's own TOC, so what is kept is decided per entry, exactly, and the kept entries are fed to psql as they are.
TOC = re.compile(rb"^-- TOC entry (\d+) \(class \d+ OID \d+\)\r?$")
DEPS = re.compile(rb"^-- Dependencies:((?: \d+)+)\r?$")
NAME = re.compile(rb"^-- (Data for )?Name: (.*); Type: (.*?); Schema: (.*?); Owner: (.*?)(?:; Tablespace: .*)?\r?$")
COPY = re.compile(rb"^COPY (.+?)(?: \((.*)\))? FROM stdin;\r?$")
# emitted BETWEEN entries (before the next one's header) when the defaults change; kept whatever entry they trail
SET_DEFAULT = re.compile(rb"^SET default_(?:tablespace|table_access_method) = [^;]*;\r?$")

REL = {"TABLE", "VIEW", "MATERIALIZED VIEW", "SEQUENCE"}
ROUTINES = {"FUNCTION", "PROCEDURE", "AGGREGATE"}
TYPES = {"TYPE", "DOMAIN"}
ON_TABLE = {"INDEX", "CONSTRAINT", "FK CONSTRAINT", "CHECK CONSTRAINT", "TRIGGER", "DEFAULT", "POLICY",
            "ROW SECURITY", "RULE", "STATISTICS"}
ON_OBJECT = {"COMMENT", "ACL", "SECURITY LABEL"}
DATA = {"TABLE DATA": "TABLE", "SEQUENCE SET": "SEQUENCE", "MATERIALIZED VIEW DATA": "MATERIALIZED VIEW"}

# Objects an extension provides, by the name a dump qualifies them with (search_path is '' in a dump, so every one
# is written <schema>.<name>). Only to SAY which extension a restored object needs and create it first; an object of
# an extension not listed here still fails loudly, inside the transaction, and nothing is written.
EXT_OBJECTS = {
    "pg_trgm": ("gin_trgm_ops", "gist_trgm_ops", "similarity", "word_similarity", "strict_word_similarity",
                "show_trgm"),
    "uuid-ossp": ("uuid_generate_v1", "uuid_generate_v1mc", "uuid_generate_v3", "uuid_generate_v4",
                  "uuid_generate_v5"),
    "pgcrypto": ("gen_random_bytes", "gen_salt", "crypt", "digest", "hmac", "pgp_sym_encrypt", "pgp_sym_decrypt"),
    "citext": ("citext",),
    "unaccent": ("unaccent",),
    "hstore": ("hstore",),
    "vector": ("vector", "halfvec", "vector_cosine_ops", "vector_l2_ops", "vector_ip_ops"),
}


def qi(name: str) -> str:
    """An identifier, always quoted."""
    return '"' + name.replace('"', '""') + '"'


def ql(text: str) -> str:
    """A string literal."""
    return "'" + text.replace("'", "''") + "'"


def qn(ns: str, name: str) -> str:
    return f"{qi(ns)}.{qi(name)}"


class Entry:
    __slots__ = ("id", "desc", "ns", "tag", "owner", "deps", "data", "sql", "status", "why", "rows", "cols")

    def __init__(self, eid):
        self.id, self.desc, self.ns, self.tag, self.owner = eid, None, "", "", ""
        self.deps, self.data, self.sql, self.status, self.why = [], False, [], "", ""
        self.rows, self.cols = None, None

    @property
    def key(self):
        return (self.ns, self.tag)

    def text(self):
        """The entry's SQL without pg_restore's header comments (which name other objects: an ACL's its routine's)."""
        return "".join(ln for ln in self.sql if not ln.startswith("--"))

    def label(self):
        return f"{self.desc} {self.ns}.{self.tag}" if self.ns not in ("", "-") else f"{self.desc} {self.tag}"


def tagged_lines(stream):
    """(entry, line) for every line of pg_restore's verbose text output; entry None for the preamble. An entry's
    lines are yielded only once its header is complete, so a caller knows what an entry is before its first line."""
    head, pend, held, copying = None, [], None, False
    for line in stream:
        if copying:
            yield head, line
            if line.rstrip(b"\r\n") == b"\\.":
                copying = False
            continue
        if held is not None:
            m = TOC.match(line.rstrip(b"\n"))
            if m:
                for p in pend:                                   # a header that never completed: its own lines
                    yield head, p
                head, pend, held = Entry(int(m.group(1))), [held, line], None
                continue
            h, held = held, None
            if head is not None and head.desc is None:
                pend.append(h)
            else:
                yield head, h
        bare = line.rstrip(b"\n")
        if bare.rstrip(b"\r") == b"--":
            held = line
            continue
        if head is not None and head.desc is None:
            pend.append(line)
            m = DEPS.match(bare)
            if m:
                head.deps = list(dict.fromkeys(int(x) for x in m.group(1).split()))   # a dump repeats some
            m = NAME.match(bare)
            if m:
                d = lambda i: m.group(i).decode("utf-8", "replace")      # noqa: E731
                head.tag, head.desc, head.ns, head.owner = d(2), d(3), d(4), d(5)
                head.data = bool(m.group(1)) or head.desc in DATA        # SEQUENCE SET has no "Data for" header
                for p in pend:
                    yield head, p
                pend = []
            continue
        yield head, line
        if head is not None and head.data and COPY.match(bare):
            copying = True
    if held is not None:
        pend.append(held)
    for p in pend:
        yield head, p


def idents(cols: str):
    """The column names of a COPY line's list, unquoted."""
    out = []
    for m in re.finditer(r'"((?:[^"]|"")*)"|([^,\s]+)', cols or ""):
        out.append(m.group(1).replace('""', '"') if m.group(1) is not None else m.group(2))
    return out


def read_dump(stream):
    """{id: Entry} of the dump — DDL kept as text, data entries counted (rows, COPY columns), never kept."""
    entries, rowcount = {}, None
    for e, line in tagged_lines(stream):
        if e is None:
            continue
        if e.id not in entries:
            entries[e.id] = e
            rowcount = None
        if not e.data:
            e.sql.append(line.decode("utf-8", "replace"))
            continue
        bare = line.rstrip(b"\r\n")
        if rowcount is None:
            m = COPY.match(bare)
            if m:
                rowcount, e.cols, e.rows = 0, idents((m.group(2) or b"").decode("utf-8", "replace")), 0
        elif bare == b"\\.":
            e.rows, rowcount = rowcount, None
        else:
            rowcount += 1
            e.rows = rowcount
    return entries


# ── the target ─────────────────────────────────────────────────────────────────────────────────────────────────────

class Target:
    """What the target database holds, read once before anything is decided — and psql into it."""

    def __init__(self, container, user):
        self.c, self.u = container, user

    def psql_cmd(self, extra=()):
        return ["docker", "exec", "-i", self.c, "psql", "-X", "-q", "-At", "-F", "\x1f", "-v", "ON_ERROR_STOP=1",
                "-U", self.u, "-d", "postgres", *extra]

    def query(self, sql):
        r = subprocess.run(self.psql_cmd(), input=("SET search_path = '';\n" + sql).encode(), capture_output=True)
        if r.returncode != 0:
            raise SystemExit(f"[postgres/merge] reading the target failed: "
                             f"{r.stderr.decode('utf-8', 'replace').strip()[-600:]}")
        return [ln.split("\x1f") for ln in r.stdout.decode("utf-8", "replace").splitlines() if ln != ""]

    def read(self):
        q = self.query
        self.schemas = {r[0] for r in q("select nspname from pg_catalog.pg_namespace;")}
        self.rels = {(r[0], r[1]): r[2] for r in q(
            "select n.nspname, c.relname, c.relkind from pg_catalog.pg_class c "
            "join pg_catalog.pg_namespace n on n.oid = c.relnamespace;")}
        # the very form a dump's TOC names a routine by: name(argtypes), types formatted under search_path ''
        self.routines = {(r[0], r[1]) for r in q(
            "select n.nspname, p.proname || '(' || pg_catalog.oidvectortypes(p.proargtypes) || ')' "
            "from pg_catalog.pg_proc p join pg_catalog.pg_namespace n on n.oid = p.pronamespace;")}
        self.types = {(r[0], r[1]) for r in q(
            "select n.nspname, t.typname from pg_catalog.pg_type t "
            "join pg_catalog.pg_namespace n on n.oid = t.typnamespace;")}
        self.exts = {r[0]: r[1] for r in q(
            "select e.extname, n.nspname from pg_catalog.pg_extension e "
            "join pg_catalog.pg_namespace n on n.oid = e.extnamespace;")}
        self.available = {r[0]: r[1] == "t" for r in q(
            "select a.name, coalesce((select bool_or(v.trusted) from pg_catalog.pg_available_extension_versions v "
            "where v.name = a.name), false) from pg_catalog.pg_available_extensions a;")}
        me = q("select r.rolsuper, pg_catalog.has_database_privilege(current_user, current_database(), 'CREATE'), "
               "current_user from pg_catalog.pg_roles r where r.rolname = current_user;")[0]
        self.superuser, self.can_create, self.role = me[0] == "t", me[1] == "t", me[2]
        return self

    def may_create_extension(self, ext):
        return ext in self.available and (self.superuser or (self.available[ext] and self.can_create))

    def count(self, ns, name):
        return int(self.query(f"select count(*) from {qn(ns, name)};")[0][0])


# ── deciding, per entry ────────────────────────────────────────────────────────────────────────────────────────────

RESTORE, HERE, PRESENT, CANDIDATE, SKIP, UNNEEDED, TAKEN = (
    "restore", "here", "present", "candidate", "skip", "unneeded", "taken")


def _owner(e, by_id):
    """The table (or domain) an ON_TABLE entry belongs to: the dependency its tag starts with (`<table> <name>`), or
    for an index or statistics object, the relation it depends on."""
    deps = [by_id[d] for d in e.deps if d in by_id]
    if e.desc in ("INDEX", "STATISTICS"):
        rels = [d for d in deps if d.desc in ("TABLE", "MATERIALIZED VIEW")]
        return rels[0] if len(rels) == 1 else None
    owners = [d for d in deps if d.desc in REL | TYPES and (e.tag == d.tag or e.tag.startswith(d.tag + " "))]
    owners.sort(key=lambda d: -len(d.tag))
    return owners[0] if owners else None


def _object_of(e, by_id):
    """The object a COMMENT / ACL / SECURITY LABEL is about: its one dependency in the dump (the schema's only when
    there is no other)."""
    deps = [by_id[d] for d in e.deps if d in by_id]
    if not deps:
        return None
    rest = [d for d in deps if d.desc != "SCHEMA"]
    return rest[0] if len(rest) == 1 else (deps[0] if len(deps) == 1 else None)


def _name_re(e):
    """How restored SQL refers to a candidate: a routine as `name(` (qualified or not — plpgsql bodies rarely
    qualify), a type or a sequence by its qualified name."""
    if e.desc in ROUTINES:
        name = e.tag.split("(", 1)[0]
        return re.compile(r'(?<![\w$])(?:"?%s"?\.)?"?%s"?\s*\(' % (re.escape(e.ns), re.escape(name)))
    return re.compile(r'(?<![\w$])"?%s"?\."?%s"?(?![\w$])' % (re.escape(e.ns), re.escape(e.tag)))


def decide(entries, tgt, named=()):
    """Set every entry's status; returns the plan: {"tables", "present", "merge", "problems", "unneeded", "ext",
    "rewrites", "schemas", "unsupported"}."""
    by_id = entries
    problems, unsupported = [], []
    named = set(named)
    ddl = [e for e in entries.values() if not e.data]

    for e in ddl:
        d = e.desc
        if d == "SCHEMA":
            e.status = HERE if e.tag in tgt.schemas else RESTORE
        elif d in REL:
            kind = tgt.rels.get(e.key)
            if kind is None:
                e.status = RESTORE if d != "SEQUENCE" else CANDIDATE
            elif d == "TABLE":
                e.status, e.why = (PRESENT, "") if kind in ("r", "p") else (TAKEN, f"relkind {kind}")
            else:
                e.status = HERE
        elif d in ROUTINES:
            e.status = HERE if e.key in tgt.routines else CANDIDATE
        elif d in TYPES:
            e.status = HERE if e.key in tgt.types else CANDIDATE
        elif d in ON_TABLE | ON_OBJECT | {"DEFAULT ACL", "SEQUENCE OWNED BY"}:
            e.status = ""                                            # decided by what it belongs to, below
        else:
            e.status, e.why = SKIP, f"a {d} is not something a merge restores"
            unsupported.append(e)

    created = {e.tag for e in ddl if e.desc == "SCHEMA" and e.status == RESTORE}

    # a sequence follows its table: OWNED BY, or an identity column's (whose SEQUENCE entry depends on the table)
    for e in ddl:
        if e.desc == "SEQUENCE OWNED BY" or (e.desc == "SEQUENCE" and e.status == CANDIDATE):
            tables = [by_id[d] for d in e.deps if d in by_id and by_id[d].desc == "TABLE"]
            seq = e if e.desc == "SEQUENCE" else next(
                (by_id[d] for d in e.deps if d in by_id and by_id[d].desc == "SEQUENCE"), None)
            if not tables or seq is None or seq.status not in (CANDIDATE, RESTORE):
                continue
            if all(t.status == RESTORE for t in tables):
                seq.status = RESTORE
            else:
                seq.status, seq.why = SKIP, f"it belongs to {tables[0].ns}.{tables[0].tag}, which this merge does not restore"

    def settle_owned():
        for e in ddl:
            if e.desc in ON_TABLE:
                o = _owner(e, by_id)
            elif e.desc in ON_OBJECT:
                o = _object_of(e, by_id)
            elif e.desc == "DEFAULT ACL":
                o = next((s for s in ddl if s.desc == "SCHEMA" and s.tag == e.ns), None)
            elif e.desc == "SEQUENCE OWNED BY":
                parts = [by_id[d] for d in e.deps if d in by_id]
                e.status = RESTORE if parts and all(p.status == RESTORE for p in parts) else HERE
                continue
            else:
                continue
            if o is None:
                e.status, e.why = SKIP, "what it belongs to is not in the dump"
            elif o.status == RESTORE:
                e.status = RESTORE
            elif o.status in (HERE, PRESENT, TAKEN):
                e.status = HERE                                      # the target's own object: never touched
            elif o.status in (CANDIDATE, UNNEEDED):
                e.status, e.why = UNNEEDED, f"{o.label()} is not restored"   # said once, for the object
            else:
                e.status, e.why = SKIP, f"{o.label()} is not restored"

    # what the restored objects need: the dump's dependencies, the schemas that come in whole, a routine over a
    # restored table's row type, and names in restored SQL (plpgsql bodies record no dependencies)
    settle_owned()
    while True:
        restored = [e for e in ddl if e.status == RESTORE]
        needed = {d for e in restored for d in e.deps}
        text = "".join(e.text() for e in restored)
        grew = False
        for c in ddl:
            if c.status != CANDIDATE:
                continue
            on_restored = any(by_id[d].status == RESTORE and by_id[d].desc in REL | TYPES
                              for d in c.deps if d in by_id)
            if c.id in needed or c.ns in created or on_restored or _name_re(c).search(text):
                c.status, grew = RESTORE, True
        if not grew:
            break
        settle_owned()
    for c in ddl:
        if c.status == CANDIDATE:
            c.status, c.why = UNNEEDED, "the target lacks it and no restored object needs it"
    settle_owned()

    # extensions: which the restored SQL names, and where
    known = tgt.schemas | {e.tag for e in ddl if e.desc == "SCHEMA"}
    need = {}
    text = "".join(e.text() for e in ddl if e.status == RESTORE)
    for ext, objs in EXT_OBJECTS.items():
        for m in re.finditer(r'(?<![\w$"])"?([A-Za-z_][\w$]*)"?\."?(%s)"?(?![\w$])' % "|".join(objs), text):
            if m.group(1) in known:
                need.setdefault(ext, set()).add(m.group(1))
    ext_plan, rewrites, blocked = [], [], {}
    for ext, schemas in sorted(need.items()):
        if ext in tgt.exts:
            here = tgt.exts[ext]
            for s in sorted(schemas - {here}):
                rewrites.append((ext, s, here))
                ext_plan.append(f"extension {ext}: here in schema {here}; the dump's {s}.<its objects> are pointed "
                                f"at {here}")
            continue
        schema = sorted(schemas)[0]
        if not tgt.may_create_extension(ext):
            why = ("not available on this server" if ext not in tgt.available
                   else f"{tgt.role} may not create it")
            blocked[ext] = schemas
            ext_plan.append(f"extension {ext}: absent here and {why} — what needs it is NOT restored")
            continue
        if schema not in tgt.schemas:
            blocked[ext] = schemas
            ext_plan.append(f"extension {ext}: absent here; the dump names schema {schema}, which is not here yet — "
                            f"what needs it is NOT restored")
            continue
        for s in sorted(schemas - {schema}):
            rewrites.append((ext, s, schema))
        ext_plan.append(f"extension {ext}: absent here — created in schema {schema}, in the same transaction")
    creates = [(ext, sorted(s)[0]) for ext, s in sorted(need.items())
               if ext not in tgt.exts and ext not in blocked]
    for ext, schemas in blocked.items():
        pat = re.compile(r'(?<![\w$"])"?(%s)"?\."?(%s)"?(?![\w$])'
                         % ("|".join(map(re.escape, schemas)), "|".join(EXT_OBJECTS[ext])))
        for e in ddl:
            if e.status == RESTORE and pat.search(e.text()):
                e.status, e.why = SKIP, f"it needs extension {ext}"

    # nothing restored may depend on what is not there: skip it, and say so (to a fixpoint)
    while True:
        grew = False
        for e in ddl:
            if e.status != RESTORE:
                continue
            for d in e.deps:
                dep = by_id.get(d)
                if dep is not None and dep.status not in (RESTORE, HERE, PRESENT):
                    e.status, e.why, grew = SKIP, f"it needs {dep.label()}, which is not restored ({dep.why})", True
                    break
        if not grew:
            break

    # a name the target already uses (an index, a constraint's index) would fail the transaction: said before it runs
    for e in ddl:
        if e.status != RESTORE:
            continue
        if e.desc == "INDEX" and e.key in tgt.rels:
            problems.append(f"{e.label()}: the name is taken here")
        elif e.desc == "CONSTRAINT":
            o = _owner(e, by_id)
            con = e.tag[len(o.tag) + 1:] if o is not None else ""
            if con and (e.ns, con) in tgt.rels and re.search(r"\b(PRIMARY KEY|UNIQUE)\b", e.text()):
                problems.append(f"{e.label()}: its index name {e.ns}.{con} is taken here")

    tables = [e for e in ddl if e.desc == "TABLE" and e.status == RESTORE]
    present = [e for e in ddl if e.desc == "TABLE" and e.status in (PRESENT, TAKEN)]
    by_name = {f"{e.ns}.{e.tag}": e for e in ddl if e.desc == "TABLE"}
    merge, named_absent = [], []
    for n in sorted(named):
        e = by_name.get(n)
        if e is None:
            problems.append(f"{n}: named, but the archive has no such table")
        elif e.status == TAKEN:
            problems.append(f"{n}: named, but here that name is not a table ({e.why})")
        elif e.status == PRESENT:
            merge.append(e)
        elif e.status == RESTORE:
            named_absent.append(e)                               # absent here: restored whole, like every other
        else:
            problems.append(f"{n}: named, but it is not restored — {e.why}")
    return {"tables": tables, "present": present, "merge": merge, "named_absent": named_absent,
            "problems": problems, "ext": ext_plan,
            "creates": creates, "rewrites": rewrites, "schemas": sorted(created), "unsupported": unsupported,
            "unneeded": [e for e in ddl if e.status == UNNEEDED and e.desc not in ON_TABLE | ON_OBJECT],
            "skipped": [e for e in ddl if e.status == SKIP and e not in unsupported]}


def data_of(entries):
    """{(desc of the relation, ns, tag): data entry}"""
    return {(DATA[e.desc], e.ns, e.tag): e for e in entries.values() if e.data and e.desc in DATA}


def keep_ids(entries):
    """The ids pg_restore's stream keeps: every DDL entry to restore, and the data of what is restored."""
    rel = {(e.desc, e.ns, e.tag): e.status for e in entries.values() if not e.data}
    keep = {e.id for e in entries.values() if not e.data and e.status == RESTORE}
    for e in entries.values():
        if e.data and e.desc in DATA and rel.get((DATA[e.desc], e.ns, e.tag)) == RESTORE:
            keep.add(e.id)
    return keep


def rewriter(rewrites):
    """Point the dump's references to an extension's objects at the schema the target holds it in."""
    if not rewrites:
        return lambda b: b
    subs = []
    for ext, src, dst in rewrites:
        pat = re.compile(rb'(?<![\w$"])"?%s"?\.("?(?:%s)"?)(?![\w$])'
                         % (re.escape(src.encode()), b"|".join(o.encode() for o in EXT_OBJECTS[ext])))
        subs.append((pat, qi(dst).encode() + rb".\1"))

    def apply(line):
        for pat, rep in subs:
            line = pat.sub(rep, line)
        return line
    return apply


# ── writing ────────────────────────────────────────────────────────────────────────────────────────────────────────

def say(msg):
    print(f"[postgres/merge] {msg}", flush=True)


def stream_into_psql(tgt, dump, head_sql, filt, tail_sql, restore_args=("-v",)):
    """pg_restore <restore_args> -f - < dump  →  filt(entry, line) → psql (head_sql first, tail_sql last), in the
    target's container. Returns (rc, stdout, stderr of psql, stderr of pg_restore)."""
    with tempfile.TemporaryFile() as o, tempfile.TemporaryFile() as e, tempfile.TemporaryFile() as pe, \
            open(dump, "rb") as fh:
        p1 = subprocess.Popen(["docker", "exec", "-i", tgt.c, "pg_restore", *restore_args, "-f", "-"],
                              stdin=fh, stdout=subprocess.PIPE, stderr=pe)
        p2 = subprocess.Popen(tgt.psql_cmd(), stdin=subprocess.PIPE, stdout=o, stderr=e)
        broken = False
        try:
            p2.stdin.write(head_sql.encode())
            for ent, line in tagged_lines(p1.stdout):
                out = filt(ent, line)
                if out is not None:
                    p2.stdin.write(out)
            p2.stdin.write(tail_sql.encode())
        except BrokenPipeError:
            broken = True                                            # psql stopped on an error: its stderr says which
        finally:
            try:
                p2.stdin.close()
            except BrokenPipeError:
                pass
            if broken:
                p1.kill()
            p1.wait()
            p2.wait()
        for f in (o, e, pe):
            f.seek(0)
        rc = p2.returncode or (0 if broken else p1.returncode)
        return (rc, o.read().decode("utf-8", "replace"), e.read().decode("utf-8", "replace"),
                pe.read().decode("utf-8", "replace"))


def marks(stdout, tag):
    return [ln.split("\x1f")[1:] for ln in stdout.splitlines() if ln.split("\x1f")[0] == tag]


def errors_of(text):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    errs = [ln for ln in lines if "ERROR" in ln or "FATAL" in ln]
    return "\n".join((errs or lines)[:8])


def absent_sql(entries, plan, commit):
    """(head, filter, tail) of the one transaction that brings every absent object: the filter keeps, of
    pg_restore's verbose stream, the preamble and the kept entries; the tail checks each restored table's count
    against the archive's, prints them, and commits (or, for a plan, rolls back)."""
    keep = keep_ids(entries)
    rw = rewriter(plan["rewrites"])
    head = "BEGIN;\n" + "".join(f"CREATE EXTENSION IF NOT EXISTS {qi(x)} WITH SCHEMA {qi(s)};\n"
                                for x, s in plan["creates"])
    data = data_of(entries)
    checks, counts = [], []
    for t in plan["tables"]:
        d = data.get(("TABLE", t.ns, t.tag))
        n = qn(t.ns, t.tag)
        counts.append(f"SELECT 'DGO_COUNT', {ql(t.ns + '.' + t.tag)}, count(*) FROM {n}")
        if d is not None and d.rows is not None:
            checks.append(f"  IF (SELECT count(*) FROM {n}) <> {d.rows} THEN RAISE EXCEPTION "
                          f"'merge: % holds % rows, the archive {d.rows}', {ql(t.ns + '.' + t.tag)}, "
                          f"(SELECT count(*) FROM {n}); END IF;\n")
    tail = ""
    if checks:
        tail += "DO $dgo_merge$ BEGIN\n" + "".join(checks) + "END $dgo_merge$;\n"
    if counts:
        tail += "\nUNION ALL ".join(counts) + ";\n"
    tail += "COMMIT;\n" if commit else "ROLLBACK;\n"

    def filt(ent, line):
        if ent is None:
            return line                                              # the dump's preamble (SETs, search_path '')
        if ent.id in keep:
            if ent.data:
                return line
            return rw(line)
        if not ent.data and SET_DEFAULT.match(line.rstrip(b"\n")):
            return line
        return None
    return head, filt, tail


def restore_absent(tgt, dump, entries, plan, commit):
    """The one transaction that brings every absent object. Returns {(ns, table): rows} as counted inside it."""
    head, filt, tail = absent_sql(entries, plan, commit)
    rc, out, err, perr = stream_into_psql(tgt, dump, head, filt, tail)
    if rc != 0:
        raise RuntimeError(errors_of(err) or errors_of(perr) or f"psql exited {rc}")
    return {tuple(r[0].split(".", 1)): int(r[1]) for r in marks(out, "DGO_COUNT")}


def merge_table(tgt, dump, t, d, commit):
    """Insert the archive's rows of table t whose primary key is absent here — one transaction. Returns
    (archive rows, inserted, present by key after, rows here after)."""
    n = qn(t.ns, t.tag)
    reg = ql(n)
    pk = [r[0] for r in tgt.query(
        f"select a.attname from pg_catalog.pg_index i join pg_catalog.pg_attribute a on a.attrelid = i.indrelid "
        f"and a.attnum = any(i.indkey) where i.indrelid = {reg}::pg_catalog.regclass and i.indisprimary "
        f"order by pg_catalog.array_position(i.indkey::pg_catalog.int2[], a.attnum);")]
    cols = {r[0]: (r[1], r[2]) for r in tgt.query(
        f"select attname, attgenerated, attidentity from pg_catalog.pg_attribute where attrelid = "
        f"{reg}::pg_catalog.regclass and attnum > 0 and not attisdropped;")}
    if d is None or d.cols is None:
        raise RuntimeError("the archive holds no rows for it")
    if not pk:
        raise RuntimeError("it has no primary key here, so the archive's rows cannot be told from the target's")
    missing = [c for c in d.cols if c not in cols]
    if missing:
        raise RuntimeError(f"the archive's column(s) {', '.join(missing)} are not in the table here")
    if any(c not in d.cols for c in pk):
        raise RuntimeError(f"the archive lacks the primary key column(s) {', '.join(c for c in pk if c not in d.cols)}")
    ins = [c for c in d.cols if not cols[c][0]]                       # a generated column is never written
    over = " OVERRIDING SYSTEM VALUE" if any(cols[c][1] == "a" for c in ins) else ""
    clist, ilist = ", ".join(map(qi, d.cols)), ", ".join(map(qi, ins))
    on = " AND ".join(f"x.{qi(c)} = m.{qi(c)}" for c in pk)
    head = (f"BEGIN;\nCREATE TEMP TABLE dgo_merge_in ON COMMIT DROP AS SELECT {clist} FROM {n} WITH NO DATA;\n")
    tail = (f"SELECT 'DGO_IN', count(*) FROM pg_temp.dgo_merge_in;\n"
            f"WITH ins AS (INSERT INTO {n} ({ilist}){over} SELECT {ilist} FROM pg_temp.dgo_merge_in "
            f"ON CONFLICT ({', '.join(map(qi, pk))}) DO NOTHING RETURNING 1) SELECT 'DGO_INSERTED', count(*) FROM ins;\n"
            f"SELECT 'DGO_PRESENT', count(*) FROM pg_temp.dgo_merge_in m WHERE EXISTS (SELECT 1 FROM {n} x WHERE {on});\n"
            f"SELECT 'DGO_TOTAL', count(*) FROM {n};\n"
            f"DO $dgo_merge$ BEGIN IF (SELECT count(*) FROM pg_temp.dgo_merge_in m WHERE NOT EXISTS "
            f"(SELECT 1 FROM {n} x WHERE {on})) > 0 THEN RAISE EXCEPTION 'merge: archive rows of % still absent', "
            f"{ql(t.ns + '.' + t.tag)}; END IF; END $dgo_merge$;\n"
            + ("COMMIT;\n" if commit else "ROLLBACK;\n"))
    into = f"COPY pg_temp.dgo_merge_in ({clist}) FROM stdin;\n".encode()
    state = {"copy": False}

    def filt(ent, line):
        if ent is None:
            return line
        if ent.data and ent.desc == "TABLE DATA" and (ent.ns, ent.tag) == (t.ns, t.tag):
            if not state["copy"] and COPY.match(line.rstrip(b"\n")):
                state["copy"] = True
                return into
            return line
        return None

    rc, out, err, perr = stream_into_psql(tgt, dump, head, filt, tail,
                                          restore_args=("-v", "-a", "-n", t.ns, "-t", t.tag))
    if rc != 0:
        raise RuntimeError(errors_of(err) or errors_of(perr) or f"psql exited {rc}")
    if not state["copy"]:
        raise RuntimeError("the archive's rows of it were not found in the dump")
    v = {k: int(marks(out, k)[0][0]) for k in ("DGO_IN", "DGO_INSERTED", "DGO_PRESENT", "DGO_TOTAL")}
    return v["DGO_IN"], v["DGO_INSERTED"], v["DGO_PRESENT"], v["DGO_TOTAL"]


def main(argv):
    if len(argv) != 7:
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 1
    container, user, dump, mode, named_csv, results = argv[1:]
    if mode not in ("absent", "plan"):
        raise SystemExit(f"[postgres/merge] mode {mode!r}: absent or plan")
    commit = mode == "absent"
    named = [x.strip() for x in named_csv.split(",") if x.strip()]
    named = [x if "." in x else f"public.{x}" for x in named]
    tgt = Target(container, user).read()

    with subprocess.Popen(["docker", "exec", "-i", container, "pg_restore", "-v", "-f", "-"],
                          stdin=open(dump, "rb"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        entries = read_dump(p.stdout)
    if p.returncode != 0 or not entries:
        raise SystemExit(f"[postgres/merge] pg_restore could not read {dump} (rc {p.returncode})")
    plan = decide(entries, tgt, named)
    data = data_of(entries)
    rows = lambda e: (data.get(("TABLE", e.ns, e.tag)).rows if data.get(("TABLE", e.ns, e.tag)) else None)  # noqa

    say(f"{'PLAN — nothing is written' if not commit else 'merge'} into {container} as {user}: "
        f"{len(plan['tables'])} table(s) the target lacks, {len(plan['present'])} on both, "
        f"{len(plan['schemas'])} schema(s) to create ({', '.join(plan['schemas']) or 'none'})")
    for line in plan["ext"]:
        say("  " + line)
    merging = {f"{e.ns}.{e.tag}" for e in plan["merge"]}
    for e in plan["present"]:
        if f"{e.ns}.{e.tag}" in merging:
            continue
        here = tgt.count(e.ns, e.tag) if e.status == PRESENT else "-"
        say(f"  = {e.ns}.{e.tag}: REFUSED — on both sides (here {here} rows, the archive {rows(e)}); "
            f"name it to insert the archive's rows whose id is absent here"
            + (f" — and here it is not a table ({e.why})" if e.status == TAKEN else ""))
    for e in plan["named_absent"]:
        say(f"  {e.ns}.{e.tag}: named, but the target lacks it — restored whole, like every absent table")
    for e in plan["unneeded"]:
        say(f"  - {e.label()}: not restored — {e.why}")
    for e in plan["unsupported"] + plan["skipped"]:
        say(f"  ! {e.label()}: not restored — {e.why}")
    if plan["problems"]:
        for p in plan["problems"]:
            say(f"  ! {p}")
        say("REFUSED — nothing written")
        return 1

    status = 0
    res = []
    if plan["tables"]:
        try:
            counted = restore_absent(tgt, dump, entries, plan, commit)
        except RuntimeError as ex:
            say(f"the transaction of the absent tables FAILED and was rolled back — nothing of it written:\n{ex}")
            return 1
        for t in plan["tables"]:
            got = counted.get((t.ns, t.tag))
            say(f"  + {t.ns}.{t.tag}: {got} rows (the archive {rows(t)})"
                + ("" if commit else " — rolled back"))
            res.append(f"RESTORED {t.ns}.{t.tag}")
        res += [f"SCHEMA {s}" for s in plan["schemas"]]
        say(f"{len(plan['tables'])} table(s) {'committed' if commit else 'measured and rolled back'}, "
            f"with every count equal to the archive's")
    else:
        say("no table to restore whole: the target has every table of the archive")

    for t in plan["merge"]:
        try:
            n_in, n_ins, n_pres, n_total = merge_table(tgt, dump, t, data.get(("TABLE", t.ns, t.tag)), commit)
        except RuntimeError as ex:
            say(f"  ~ {t.ns}.{t.tag}: FAILED, its transaction rolled back — {ex}")
            status = 3 if (commit and res) else 1            # 3: something of this run did commit
            continue
        say(f"  ~ {t.ns}.{t.tag}: {n_ins} of the archive's {n_in} rows inserted, {n_in - n_ins} already here "
            f"(kept as the target has them); {n_total} rows here {'now' if commit else 'after it — rolled back'}")
        res.append(f"MERGED {t.ns}.{t.tag} {n_pres}")

    if commit:
        with open(results, "w", encoding="utf-8") as fh:
            fh.write("".join(r + "\n" for r in res))
    return status


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except BrokenPipeError:
        sys.exit(1)
