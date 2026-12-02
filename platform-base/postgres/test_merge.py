#!/usr/bin/env python3
"""test_merge.py — merge.py's decisions over a TINY FAKE DUMP: what pg_restore -v -f - prints for an archive of
eight objects, against a target that already holds one of its tables. No database, no docker.

  python3 platform-base/postgres/test_merge.py

What it holds (C21, DGO-2623): a table the target lacks comes in with its sequence, default, key, index, trigger and
the trigger's function; a table on both is never touched — not its rows, key, trigger or grant — unless named; a
function nothing restored needs stays out; the extension behind gin_trgm_ops is created, or pointed at where the
target holds it; a COPY row that looks like an entry header is a row; the stream fed to psql holds no DROP.
"""
from __future__ import annotations

import importlib.util
import io
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("pgmerge", HERE / "merge.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def entry(eid, name, typ, schema, deps=(), body="", data=False):
    head = ["--", f"-- TOC entry {eid} (class 0 OID {eid})"]
    if deps:
        head.append("-- Dependencies: " + " ".join(map(str, deps)))
    head += [f"-- {'Data for ' if data else ''}Name: {name}; Type: {typ}; Schema: {schema}; Owner: postgres",
             "-- Data Pos: 0", "--", ""]
    return "\n".join(head) + "\n" + body + "\n\n"


FAKE = "".join([
    "--\n-- PostgreSQL database dump\n--\n\nSET statement_timeout = 0;\n"
    "SELECT pg_catalog.set_config('search_path', '', false);\n\n",
    entry(1, "public", "SCHEMA", "-", body="-- *not* creating schema, since initdb creates it"),
    entry(2, "t1", "SCHEMA", "-", body="CREATE SCHEMA t1;"),
    entry(3, "touch()", "FUNCTION", "public", [1],
          "CREATE FUNCTION public.touch() RETURNS trigger LANGUAGE plpgsql AS $$begin return new; end$$;"),
    entry(4, "unused(text)", "FUNCTION", "public", [1],
          "CREATE FUNCTION public.unused(q text) RETURNS void LANGUAGE sql AS $$ select 1 $$;"),
    "SET default_table_access_method = heap;\n\n",
    entry(5, "a", "TABLE", "public", [1], "CREATE TABLE public.a (\n    id integer NOT NULL,\n    name text\n);"),
    entry(6, "a_id_seq", "SEQUENCE", "public", [1], "CREATE SEQUENCE public.a_id_seq;"),
    entry(7, "a_id_seq", "SEQUENCE OWNED BY", "public", [6, 5], "ALTER SEQUENCE public.a_id_seq OWNED BY public.a.id;"),
    entry(8, "a id", "DEFAULT", "public", [6, 5],
          "ALTER TABLE ONLY public.a ALTER COLUMN id SET DEFAULT nextval('public.a_id_seq'::regclass);"),
    entry(9, "p", "TABLE", "public", [1], "CREATE TABLE public.p (\n    id text NOT NULL\n);"),
    entry(10, "x", "TABLE", "t1", [2], "CREATE TABLE t1.x (\n    k text NOT NULL\n);"),
    entry(11, "a", "TABLE DATA", "public", [5], "COPY public.a (id, name) FROM stdin;\n1\t--\n"
          "2\t-- TOC entry 99 (class 0 OID 0)\n\\.", data=True),
    entry(12, "p", "TABLE DATA", "public", [9], "COPY public.p (id) FROM stdin;\nr1\nr2\nr3\n\\.", data=True),
    entry(13, "x", "TABLE DATA", "t1", [10], "COPY t1.x (k) FROM stdin;\nk1\n\\.", data=True),
    entry(14, "a_id_seq", "SEQUENCE SET", "public", [6], "SELECT pg_catalog.setval('public.a_id_seq', 2, true);"),
    entry(15, "a a_pkey", "CONSTRAINT", "public", [5],
          "ALTER TABLE ONLY public.a\n    ADD CONSTRAINT a_pkey PRIMARY KEY (id);"),
    entry(16, "p p_pkey", "CONSTRAINT", "public", [9],
          "ALTER TABLE ONLY public.p\n    ADD CONSTRAINT p_pkey PRIMARY KEY (id);"),
    entry(17, "a_name_trgm", "INDEX", "public", [5],
          "CREATE INDEX a_name_trgm ON public.a USING gin (name public.gin_trgm_ops);"),
    entry(18, "a trg_a", "TRIGGER", "public", [5, 3],
          "CREATE TRIGGER trg_a BEFORE UPDATE ON public.a FOR EACH ROW EXECUTE FUNCTION public.touch();"),
    entry(19, "p trg_p", "TRIGGER", "public", [9, 3],
          "CREATE TRIGGER trg_p BEFORE UPDATE ON public.p FOR EACH ROW EXECUTE FUNCTION public.touch();"),
    entry(20, "TABLE a", "ACL", "public", [5], "GRANT ALL ON TABLE public.a TO anon;"),
    entry(21, "TABLE p", "ACL", "public", [9], "GRANT ALL ON TABLE public.p TO anon;"),
    entry(22, "FUNCTION unused(q text)", "ACL", "public", [4], "GRANT ALL ON FUNCTION public.unused(q text) TO anon;"),
    entry(23, "SCHEMA public", "ACL", "-", [1], "GRANT USAGE ON SCHEMA public TO anon;"),
    "--\n-- PostgreSQL database dump complete\n--\n",
]).encode()


class FakeTarget:
    """The HP's shape: `public` holds p (with its key), nothing else of the archive; pg_trgm installable."""

    def __init__(self, exts=None):
        self.schemas = {"public", "pg_catalog", "extensions"}
        self.rels = {("public", "p"): "r", ("public", "p_pkey"): "i"}
        self.routines, self.types = set(), set()
        self.exts = exts or {}
        self.available = {"pg_trgm": True}
        self.superuser, self.can_create, self.role = True, True, "supabase_admin"

    def may_create_extension(self, ext):
        return ext in self.available


def parsed():
    return m.read_dump(io.BytesIO(FAKE))


def status(entries):
    return {(e.desc, e.ns, e.tag): e.status for e in entries.values() if not e.data}


def test_reads_every_entry_and_counts_rows():
    es = parsed()
    assert sorted(es) == list(range(1, 24)), sorted(es)
    data = m.data_of(es)
    # a row that reads like an entry header is a row: it is inside COPY
    assert data[("TABLE", "public", "a")].rows == 2
    assert data[("TABLE", "public", "a")].cols == ["id", "name"]
    assert data[("TABLE", "public", "p")].rows == 3
    assert es[14].data, "SEQUENCE SET is data"


def test_absent_comes_in_present_is_never_touched():
    es = parsed()
    plan = m.decide(es, FakeTarget())
    s = status(es)
    assert s[("TABLE", "public", "a")] == m.RESTORE
    assert s[("TABLE", "t1", "x")] == m.RESTORE and plan["schemas"] == ["t1"]
    assert s[("SEQUENCE", "public", "a_id_seq")] == m.RESTORE
    for k in [("DEFAULT", "public", "a id"), ("CONSTRAINT", "public", "a a_pkey"), ("INDEX", "public", "a_name_trgm"),
              ("TRIGGER", "public", "a trg_a"), ("ACL", "public", "TABLE a"), ("SEQUENCE OWNED BY", "public", "a_id_seq")]:
        assert s[k] == m.RESTORE, k
    assert s[("TABLE", "public", "p")] == m.PRESENT
    for k in [("CONSTRAINT", "public", "p p_pkey"), ("TRIGGER", "public", "p trg_p"), ("ACL", "public", "TABLE p"),
              ("ACL", "-", "SCHEMA public"), ("SCHEMA", "-", "public")]:
        assert s[k] == m.HERE, k
    assert s[("FUNCTION", "public", "touch()")] == m.RESTORE, "the restored trigger needs it"
    assert s[("FUNCTION", "public", "unused(text)")] == m.UNNEEDED
    assert [e.tag for e in plan["unneeded"]] == ["unused(text)"], "its ACL is not reported on its own"
    assert [e.tag for e in plan["present"]] == ["p"] and plan["merge"] == [] and not plan["problems"]
    keep = m.keep_ids(es)
    assert {11, 13, 14} <= keep, "the rows and the sequence of what is restored"
    assert not keep & {9, 12, 16, 19, 21, 23, 4, 22}, keep & {9, 12, 16, 19, 21, 23, 4, 22}


def test_the_stream_fed_to_psql():
    es = parsed()
    plan = m.decide(es, FakeTarget())
    head, filt, tail = m.absent_sql(es, plan, commit=True)
    out = b"".join(x for x in (filt(e, ln) for e, ln in m.tagged_lines(io.BytesIO(FAKE))) if x is not None)
    sql = (head.encode() + out + tail.encode()).decode()
    assert sql.startswith("BEGIN;\nCREATE EXTENSION IF NOT EXISTS \"pg_trgm\" WITH SCHEMA \"public\";\n")
    assert "SELECT pg_catalog.set_config('search_path', '', false);" in sql, "the dump's preamble"
    assert "SET default_table_access_method = heap;" in sql
    for want in ("CREATE TABLE public.a", "COPY public.a (id, name) FROM stdin;\n1\t--\n2\t-- TOC entry 99",
                 "CREATE TABLE t1.x", "CREATE SCHEMA t1;", "CREATE FUNCTION public.touch()", "trg_a",
                 "setval('public.a_id_seq', 2, true)", "GRANT ALL ON TABLE public.a TO anon;"):
        assert want in sql, want
    for never in ("CREATE TABLE public.p", "COPY public.p", "p_pkey", "trg_p", "public.unused",
                  "ON TABLE public.p", "SCHEMA public TO anon"):
        assert never not in sql, never
    assert "DROP" not in sql.upper().replace("ON COMMIT DROP", "")
    assert "<> 2 THEN RAISE EXCEPTION" in sql and "<> 1 THEN RAISE EXCEPTION" in sql, "counts checked in the txn"
    assert sql.rstrip().endswith("COMMIT;")
    assert m.absent_sql(es, plan, commit=False)[2].rstrip().endswith("ROLLBACK;"), "a plan rolls back"


def test_named_present_table_is_merged_and_unknown_name_refused():
    plan = m.decide(parsed(), FakeTarget(), named=["public.p"])
    assert [e.tag for e in plan["merge"]] == ["p"] and not plan["problems"]
    plan = m.decide(parsed(), FakeTarget(), named=["public.nope"])
    assert plan["problems"] == ["public.nope: named, but the archive has no such table"]


def test_extension_elsewhere_is_pointed_at():
    es = parsed()
    plan = m.decide(es, FakeTarget(exts={"pg_trgm": "extensions"}))
    assert plan["creates"] == [] and plan["rewrites"] == [("pg_trgm", "public", "extensions")]
    rw = m.rewriter(plan["rewrites"])
    assert rw(b"USING gin (name public.gin_trgm_ops);") == b'USING gin (name "extensions".gin_trgm_ops);'
    assert rw(b"SELECT public.touch();") == b"SELECT public.touch();"


def test_extension_that_cannot_be_created_keeps_out_what_needs_it():
    t = FakeTarget()
    t.available = {}
    es = parsed()
    plan = m.decide(es, t)
    s = status(es)
    assert s[("INDEX", "public", "a_name_trgm")] == m.SKIP and s[("TABLE", "public", "a")] == m.RESTORE
    assert any("pg_trgm" in x and "NOT restored" in x for x in plan["ext"]), plan["ext"]


def test_a_taken_index_name_refuses_before_anything_runs():
    t = FakeTarget()
    t.rels[("public", "a_name_trgm")] = "i"
    plan = m.decide(parsed(), t)
    assert plan["problems"] == ["INDEX public.a_name_trgm: the name is taken here"]


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    bad = 0
    for n, f in tests:
        try:
            f()
            print(f"PASS {n}")
        except AssertionError as ex:
            bad += 1
            print(f"FAIL {n}: {ex}")
    print(f"{len(tests) - bad}/{len(tests)} passed")
    sys.exit(1 if bad else 0)
