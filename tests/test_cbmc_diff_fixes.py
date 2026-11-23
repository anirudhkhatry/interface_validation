"""W2-diff (docs/milestones/CBMC_diff.md): one test per difference between the z3 and CBMC back ends
that was a bug (CBMC harness / runner, or the cfront interpreter), on small programs. The CBMC
tests are skipped when `cbmc` is not installed."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from semadapt import checks
from semadapt.checks import run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

needs_cbmc = pytest.mark.skipif(shutil.which("cbmc") is None, reason="cbmc is not installed")


def project(tmp_path, files: dict, contracts: dict, **spec):
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    srcs = spec.pop("sources", [n for n in files if n.endswith(".c")])
    (tmp_path / "migration.json").write_text(json.dumps({"name": "t", "sources": srcs, "N": spec.pop("N", 3),
                                                         **spec}))
    return tmp_path, json.dumps(contracts)


def run(root, text, which, backend):
    p = load_project(root)
    p.backend = backend
    st = init_state(p)
    assert apply_proposal(st, text, "test") == []
    by = {}
    for f in run_checks(p, st, which):
        by.setdefault((f.check, f.subject), []).append(f)
    return by


def verdicts(by, check, subject):
    return [f.verdict for f in by[(check, subject)]]


def both(root, text, which="AB"):
    return run(root, text, which, "z3"), run(root, text, which, "cbmc")


# ------------------------------------------------- assert() is a no-op on both back ends (inversion_list)

ASSERT_C = """
static int counter = 0;
int get(const int *p) {
    assert(counter > 0);
    return *p;
}
"""


@needs_cbmc
def test_failed_c_assert_is_not_undefined_behaviour(tmp_path):
    # inversion_list: `assert(_counter > 0)` with `static int _counter = 0` (no <assert.h> in the slice);
    # CBMC reported the failed assert as undefined behaviour, cfront ignores assert (an NDEBUG build)
    root, text = project(tmp_path, {"f.c": ASSERT_C}, {"functions": {"get": {
        "target": "fn get(p: &i32) -> i32", "requires": ["ValidRegion(p, 1)"], "alpha": {"p": "*p"},
        "beta_ret": "Return"}}})
    z, c = both(root, text)
    for by in (z, c):
        assert all(f.ok for f in by[("A", "get")]), [str(f) for f in by[("A", "get")]]
        assert verdicts(by, "B", "get") == ["valid"]


# ------------------------------------------------- isdigit without <ctype.h> (jccc)

ISDIGIT_C = """
int kind(char c) {
    if (isdigit(c)) return 0;
    return 1;
}
"""


@needs_cbmc
def test_isdigit_without_prototype_is_deterministic(tmp_path):
    # CBMC bound the implicit `int isdigit()` to its library model with an unbound parameter: B was
    # refuted with x1 = x2 = '8' and results 0 / 1
    root, text = project(tmp_path, {"f.c": ISDIGIT_C}, {"functions": {"kind": {
        "target": "fn kind(c: u8) -> u32", "alpha": {"c": "c as u8"}, "beta_ret": "Return as u32"}}})
    by = run(root, text, "AB", "cbmc")
    assert verdicts(by, "B", "kind") == ["valid"], [str(f) for f in by[("B", "kind")]]
    assert all(f.ok and not f.unsupported for f in by[("A", "kind")])


@needs_cbmc
def test_runner_rejects_library_calls_without_prototype():
    from semadapt.cbmc import runner
    src = "int main(void) { int r = isdigit('5'); __CPROVER_assert(r != 0, \"digit\"); return 0; }\n"
    res = runner.run(src, unwind=2, timeout=60, mode="assert", ub=False)
    assert res.status == "error" and "without a prototype" in res.message


# ------------------------------------------------- include directories (libutf)

UTF_H = '#include <stddef.h>\n#include <utf/extra.h>\nsize_t count(const unsigned char *s, size_t n);\n'
EXTRA_H = '#include <string.h>\n#define SHIFT 0\n'
SHADOW_H = '#error "a project string.h must not shadow <string.h>"\n'
COUNT_C = """#include "../../include/utf.h"
size_t count(const unsigned char *s, size_t n) {
    size_t k = 0;
    for (size_t i = 0; i < n; i++) k += (s[i] >> SHIFT) != 0;
    return k;
}
"""


@needs_cbmc
def test_harness_resolves_the_sources_own_includes(tmp_path):
    # libutf: the slice keeps `#include "../../include/utf.h"` from src/utf8/, and utf.h includes
    # <utf/extra.h>; c/include/utf/ also holds a string.h, which must not shadow <string.h>
    files = {"c/include/utf.h": UTF_H, "c/include/utf/extra.h": EXTRA_H, "c/include/utf/string.h": SHADOW_H,
             "c/count.c": COUNT_C, "c/src/utf8/.keep": ""}
    root, text = project(tmp_path, files, {"functions": {"count": {
        "target": "fn count(s: &[u8]) -> usize", "requires": ["ValidRegion(s, n)"], "alpha": {"s": "Slice(s, n)"},
        "beta_ret": "Return"}}}, sources=["c/include/utf.h", "c/count.c"])
    from semadapt.cbmc import harness
    dirs = harness.include_dirs(load_project(root))
    assert root.resolve() / "c" / "include" in dirs and root.resolve() / "c" / "include" / "utf" not in dirs
    by = run(root, text, "AB", "cbmc")
    for f in by[("A", "count")] + by[("B", "count")]:
        assert f.ok and not f.unsupported, str(f)


# ------------------------------------------------- static initializer order (roaring-bitmap)

INIT_C = """
const static unsigned zmax = 1 << 16;
const static unsigned ylow = 1 << 12;
const static unsigned high = zmax - ylow;
unsigned above(unsigned c) { return c > high; }
"""


@needs_cbmc
def test_static_initializers_run_in_source_order(tmp_path):
    # CBMC 6.7 initializes statics in name order: `high = zmax - ylow` read 0 - 0, so every c > 0 was
    # "above" (roaring-bitmap: a spurious out-of-bounds read in rset_contains_array)
    root, text = project(tmp_path, {"f.c": INIT_C}, {"functions": {"above": {
        "target": "fn above(c: u32) -> bool", "requires": ["c <= 61440"], "alpha": {"c": "c"},
        "beta_ret": "Return != 0", "obligations": ["Return == 0"]}}})
    assert load_project(root).program.derived_consts == {"high": "zmax - ylow"}
    z, c = both(root, text, "A")
    for by in (z, c):
        assert all(f.ok for f in by[("A", "above")]), [str(f) for f in by[("A", "above")]]


# ------------------------------------------------- the interpreter: Len, EvalError, char escapes, heap fields

LEN_C = "unsigned long size(const int *a, unsigned long n) { return n; }\n"


def test_len_is_evaluated_by_the_interpreter(tmp_path):
    # bigint_cstr: `Len(CStr(n))` crashed the whole z3 run (EvalError: Len was not interpreted)
    root, text = project(tmp_path, {"f.c": LEN_C}, {"functions": {"size": {
        "target": "fn size(a: &[i32]) -> usize", "requires": ["ValidRegion(a, n)"], "alpha": {"a": "Slice(a, n)"},
        "beta_ret": "Return", "obligations": ["Return == Len(Pre(Slice(a, n)))"]}}})
    by = run(root, text, "AB", "z3")
    assert all(f.ok and f.verdict == "valid" for f in by[("A", "size")]), [str(f) for f in by[("A", "size")]]
    bad = {"functions": {"size": {"target": "fn size(a: &[i32]) -> usize", "requires": ["ValidRegion(a, n)"],
                                  "alpha": {"a": "Slice(a, n)"}, "beta_ret": "Return",
                                  "obligations": ["Return == Len(Pre(Slice(a, n))) + 1"]}}}
    by = run(root, json.dumps(bad), "A", "z3")
    assert any(not f.ok for f in by[("A", "size")])


def test_evaluation_errors_are_inconclusive():
    from semadapt.semantics import EvalError

    def boom():
        raise EvalError("cannot evaluate X")
    f = checks._timed("A2", "f", ["f"], boom)
    assert f.ok and f.unsupported and "EvalError" in f.detail


def test_c_character_constants_match_gcc(tmp_path):
    # tisp: `case '\\r':` crashed cfront (ord() of a two-character string)
    from semadapt.cfront import _char_const
    consts = ["a", "\\n", "\\r", "\\t", "\\0", "\\\\", "\\'", "\\a", "\\v", "\\x41", "\\377", "\\xff", "\\101", "\\?"]
    if shutil.which("gcc") is None:
        pytest.skip("gcc is not installed")
    src = "#include <stdio.h>\nint main(void){\n" + "".join(f'printf("%d\\n", (int)\'{c}\');\n' for c in consts) + "}\n"
    (tmp_path / "c.c").write_text(src)
    subprocess.run(["gcc", "-o", str(tmp_path / "c"), str(tmp_path / "c.c")], check=True)
    want = [int(x) for x in subprocess.run([str(tmp_path / "c")], capture_output=True, text=True).stdout.split()]
    assert [_char_const(c) for c in consts] == want


ESC_C = r"""
char esc(char c) {
    switch (c) {
    case 'n': return '\n';
    case 'r': return '\r';
    case '\r': return ' ';
    default: return c;
    }
}
"""


@needs_cbmc
def test_escape_function_agrees(tmp_path):
    root, text = project(tmp_path, {"f.c": ESC_C}, {"functions": {"esc": {
        "target": "fn esc(c: u8) -> u8", "alpha": {"c": "c as u8"}, "beta_ret": "Return as u8",
        "obligations": ["c as u8 == 114 => Return as u8 == 13", "c as u8 == 13 => Return as u8 == 32"]}}})
    z, c = both(root, text)
    for by in (z, c):
        assert all(f.ok and not f.unsupported for f in by[("A", "esc")] + by[("B", "esc")])


STRING_C = """
#include <stdlib.h>
typedef struct { char *bytes; unsigned long size; } string_t;
string_t *new_string(unsigned long size) {
    string_t *str = malloc(sizeof(string_t));
    str->size = size;
    str->bytes = calloc(size, sizeof(char));
    return str;
}
"""


@needs_cbmc
def test_field_of_a_returned_struct_pointing_to_another_heap_block(tmp_path):
    # c-string: `Return.bytes` of a fresh struct whose field the C pointed to a calloc'd block was read
    # through the default block name `heap#1->bytes` (KeyError: unsupported on the z3 back end)
    root, text = project(tmp_path, {"f.c": STRING_C}, {
        "types": "struct StringT { bytes: Vec<i8>, size: usize }",
        "functions": {"new_string": {
            "target": "fn new_string(size: usize) -> StringT", "alpha": {"size": "size"},
            "beta_ret": "Post(StringT { bytes: VecView(Return.bytes, Return.size, Return.size), size: Return.size })",
            "obligations": ["Post(Return.size) == size"]}}})
    z, c = both(root, text)
    for by in (z, c):
        fs = by[("A", "new_string")] + by[("B", "new_string")]
        assert all(f.ok and not f.unsupported for f in fs), [str(f) for f in fs]


# ------------------------------------------------- resources and the undefined-behaviour gate


@needs_cbmc
def test_out_of_memory_is_a_resource_limit(monkeypatch):
    from semadapt.cbmc import runner
    monkeypatch.setenv("SEMADAPT_CBMC_MEM_MB", "150")
    src = ("int main(void) { int a[1000]; unsigned n; for (unsigned i = 0; i < n; i++) a[i % 1000] = i * i;\n"
           "  __CPROVER_assert(a[3] != 7, \"x\"); return 0; }\n")
    res = runner.run(src, unwind=3000, timeout=120, mode="assert", ub=False)
    assert res.status == "timeout" and "out of memory" in res.message


GATE_C = """
int pick(int a, int b) {
    if (b == 0) return a / b;
    return a;
}
"""


@needs_cbmc
def test_b_counterexample_through_undefined_behaviour_is_rechecked_on_defined_runs(tmp_path):
    # libm17 div16: the cover run of B is satisfied only through the division by zero (whose result
    # CBMC leaves arbitrary); the z3 back end compares defined executions only. The re-run with the
    # undefined-behaviour checks as assumptions decides B over defined executions.
    root, text = project(tmp_path, {"f.c": GATE_C}, {"functions": {"pick": {
        "target": "fn pick(a: i32, b: i32) -> i32", "alpha": {"a": "a", "b": "b"}, "beta_ret": "Return"}}})
    z, c = both(root, text, "B")
    assert verdicts(z, "B", "pick") == ["valid"]
    assert verdicts(c, "B", "pick") == ["valid"], [str(f) for f in c[("B", "pick")]]
