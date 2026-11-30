"""Stage-2 counterfactual tests (semadapt/counterfactual_tests): recording at the boundary and transport to Rust,
on a small C library compiled with gcc (no LLM)."""
import shutil
import subprocess

import pytest

from semadapt.counterfactual_tests.crate import build_with_tests
from semadapt.counterfactual_tests.record import CGen, HEADER, Shapes, calls, definition, mask, observations
from semadapt.counterfactual_tests.transport import Untransportable, render_test, rust_str
from semadapt.mtypes.c_to_rust import check_proposal, lower_source

LIB = r"""
#include <stddef.h>
struct pt { int x; int y; };
/* a comment mentioning sum(int *a) that must not be taken for a definition */
static int clamp(int v) { return v < 0 ? 0 : v; }
int sum(const int *a, int n) { int s = 0; for (int i = 0; i < n; i++) s += clamp(a[i]); return s; }
void shift(struct pt *p, int dx) { p->x += dx; }
size_t fill(char *dest, size_t cap, char c) { size_t i = 0; for (; i + 1 < cap; i++) dest[i] = c; if (cap) dest[i] = 0; return i; }
int find(const char *s, char c) { for (int i = 0; s && s[i]; i++) if (s[i] == c) return i; return -1; }
"""

DOC = {"structs": {"pt": {"rust": "Pt", "fields": {"x": "i32", "y": "i32"}}},
       "functions": {"sum": {"params": {"a": "&[i32]", "n": "usize"}, "ret": "i32", "locals": {"s": "i32", "i": "usize"}},
                     "clamp": {"params": {"v": "i32"}, "ret": "i32"},
                     "shift": {"params": {"p": "&mut Pt", "dx": "i32"}, "ret": "()"},
                     "fill": {"params": {"dest": "&mut [u8]", "cap": "usize", "c": "u8"}, "ret": "usize",
                              "locals": {"i": "usize"}},
                     "find": {"params": {"s": "Option<&str>", "c": "u8"}, "ret": "i32", "locals": {"i": "usize"}}}}

DRIVER = r"""
int sum(const int *a, int n); struct pt { int x; int y; }; void shift(struct pt *p, int dx);
size_t fill(char *dest, size_t cap, char c); int find(const char *s, char c);
int main(void) {
  int a[3] = {1, -2, 3}; sum(a, 3);
  struct pt p = {4, 5}; shift(&p, 2);
  char b[4]; fill(b, 4, 'z');
  find("hello", 'l'); find(0, 'x');
  return 0;
}
"""

needs_gcc = pytest.mark.skipif(shutil.which("gcc") is None, reason="no gcc")


def _run(lib_text: str, tmp_path, name="lib") -> list:
    (tmp_path / f"{name}.c").write_text(lib_text)
    (tmp_path / "main.c").write_text(HEADER + DRIVER)
    exe = tmp_path / name
    r = subprocess.run(["gcc", "-w", "-o", str(exe), str(tmp_path / f"{name}.c"), str(tmp_path / "main.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return calls(subprocess.run([str(exe)], capture_output=True, text=True).stdout)


def test_mask_and_definitions_ignore_comments():
    m = mask('int f(void) { /* sum(int *a) { */ return "sum(x){"[0]; }')
    assert "sum" not in m and len(m) == len('int f(void) { /* sum(int *a) { */ return "sum(x){"[0]; }')
    d = definition("sum", LIB)
    assert d is not None and d.ret == "int" and [n for _, n in d.params] == ["a", "n"]
    assert definition("clamp", LIB).storage == "static"


@needs_gcc
@pytest.mark.xfail(reason="stage 2 reads a slice's length from `len_of`, which the checker no longer accepts: a (pointer, length) pair is a slice and a usize, and nothing says which parameter is the length (pending)", strict=True)
def test_recording_through_the_migration_types(tmp_path):
    funcs = lower_source(LIB)
    text, done, why = CGen(Shapes(DOC, funcs)).instrument(LIB, list(DOC["functions"]))
    assert set(done) == {"sum", "clamp", "shift", "fill", "find"}, why
    cs = _run(text, tmp_path)
    by = {c["f"]: c for c in cs if c["depth"] == 0}
    assert by["sum"]["pre"]["a"] == [1, -2, 3] and by["sum"]["ret"] == 4
    assert [c["pre"]["v"] for c in cs if c["f"] == "clamp"] == [1, -2, 3]   # static, called from inside sum
    assert by["shift"]["post"]["p"] == {"x": 6, "y": 5}
    assert by["fill"]["post"]["dest"] == [122, 122, 122, 0] and by["fill"]["ret"] == 3
    finds = [c for c in cs if c["f"] == "find"]
    assert finds[0]["pre"]["s"] == list(b"hello") and finds[0]["ret"] == 2 and finds[1]["pre"]["s"] == {"null": 1}


@needs_gcc
def test_a_mutant_changes_the_observations(tmp_path):
    funcs = lower_source(LIB)
    gen = lambda t: CGen(Shapes(DOC, funcs)).instrument(t, list(DOC["functions"]))[0]
    orig = _run(gen(LIB), tmp_path, "orig")
    mut = _run(gen(LIB.replace("i + 1 < cap", "i < cap")), tmp_path, "mut")    # an off-by-one in fill
    assert observations(orig) != observations(mut)
    assert observations(orig) == observations(_run(gen(LIB), tmp_path, "again"))


@needs_gcc
@pytest.mark.xfail(reason="stage 2 reads a slice's length from `len_of`, which the checker no longer accepts: a (pointer, length) pair is a slice and a usize, and nothing says which parameter is the length (pending)", strict=True)
def test_transported_tests_compile_against_the_interface(tmp_path):
    if shutil.which("cargo") is None:
        pytest.skip("no cargo")
    funcs = lower_source(LIB)
    sh = Shapes(DOC, funcs)
    text, _, _ = CGen(sh).instrument(LIB, list(DOC["functions"]))
    cs = [c for c in _run(text, tmp_path) if c["depth"] == 0]
    tests = [render_test(f"t{i}", c["f"], sh.params(c["f"]), sh.ret(c["f"]), c) for i, c in enumerate(cs)]
    joined = "\n".join(tests)
    assert "sum(&[1i32, (-2i32), 3i32][..])" in joined and "assert_eq!(v1, Pt { x: 6i32, y: 5i32 }" in joined
    assert 'find(Some("hello"), 108u8)' in joined and "find(None, 120u8)" in joined
    _, js, res, _, _ = check_proposal(funcs, DOC)
    b = build_with_tests(DOC, js["signatures"], tests, tmp_path / "crate", "cft_demo")
    assert b.ok, b.errors


def test_values_outside_the_rust_type_are_not_transported():
    funcs = lower_source(LIB)
    sh = Shapes(DOC, funcs)
    with pytest.raises(Untransportable):           # a C int -1 into a usize result
        render_test("t", "fill", sh.params("fill"), sh.ret("fill"), {"pre": {"dest": [0], "c": 1}, "ret": -1, "post": {"dest": [0]}})
    assert rust_str('a"\n\x01é') == '"a\\"\\n\\u{1}é"'


def test_data_every_project_tree_and_mutants_resolve():
    from semadapt.counterfactual_tests import cbuild, mutants as M
    projects = sorted(d.name for d in cbuild.MUTANTS.iterdir() if d.is_dir())
    assert len(projects) == 90
    for p in projects:
        files = cbuild.tree(p)
        assert files and all(f.is_file() for f in files.values()), p
        for m in M.load(p):
            assert set(m.files) <= set(files), (p, m.id)


@needs_gcc
def test_a_baseline_mutant_builds_and_changes_the_run():
    from semadapt.counterfactual_tests import cbuild, mutants as M
    m = next(m for m in M.load("leftpad") if m.id == "m01")
    main = ('#include <stdio.h>\n#include <string.h>\n#include "leftpad.h"\n'
            'int main(void){ char buf[8]; memset(buf, 0, sizeof buf);'
            ' size_t n = leftpad("ab", "*", 5, buf, 4); printf("%zu %s\\n", n, buf); return 0; }\n')
    with cbuild.Project("leftpad", label=M.baseline_name("leftpad")) as proj:
        assert proj.lib_sources == ["src/leftpad.c"] and proj.headers == ["src/leftpad.h"]
        p = proj.run(main)
        pm = proj.run(main, patch=M.patch_contents(m))
    assert p.ok and p.returncode == 0 and p.stdout == "3 ***\n"
    assert pm.ok and pm.stdout == "4 ***a\n"          # the mutant writes one byte past dest_sz - 1
