#!/usr/bin/env python3
"""A missing index is said in one line, like a refused one, never as a stack trace (DGO-3768).

`dgo catalog verify`, `list` and `show`, and `dgo app install <id>`, read the default index (.catalog/index-v1.json).
On a DGO that never built its catalog that file is not there, and the verbs ended in a FileNotFoundError traceback.
load_index now turns a missing index into the IndexError_ every caller already handles (catalog's main prints
«ERROR …» and exits 1; appinstall says «Install refused: …»).

    python3 -m pytest platform/manager/test_catalog_missing_index.py -q      (or: python3 <this file>)
"""
import importlib.util
import pathlib
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("catalog_missing_index", REPO / "platform/manager/catalog.py")
cat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cat)


def _refusal(ref):
    try:
        cat.load_index(ref)
    except cat.IndexError_ as e:
        return str(e)
    raise AssertionError(f"load_index({ref!r}) did not refuse")


def test_the_default_index_not_built_names_the_build():
    real = cat.DEFAULT_OUT
    with tempfile.TemporaryDirectory() as d:
        cat.DEFAULT_OUT = pathlib.Path(d) / ".catalog"
        try:
            msg = _refusal(str(cat.DEFAULT_OUT / cat.INDEX_NAME))
        finally:
            cat.DEFAULT_OUT = real
    assert "has not built its catalog yet" in msg and "`dgo catalog build`" in msg, msg


def test_a_missing_index_at_a_given_path_names_the_path():
    with tempfile.TemporaryDirectory() as d:
        ref = str(pathlib.Path(d) / "nowhere" / "index-v1.json")
        msg = _refusal(ref)
    assert msg == f"no index at {ref}", msg


if __name__ == "__main__":
    test_the_default_index_not_built_names_the_build()
    test_a_missing_index_at_a_given_path_names_the_path()
    print("ok test_catalog_missing_index: a missing index is one line, the default one names `dgo catalog build`")
