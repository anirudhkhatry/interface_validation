"""The `guy_impl/migcheck 2` proposal matrix as a regression test (plan M8a).

`migcheck 2` checks hand-written correct and wrong proposals for find_first, append, apply,
clamp_upper (`examples.py`) and the note's Bytes example (`check_interfaces.py`) with Z3
scripts; `results.txt` lists the expected verdict of every constraint. Here the same proposals
are DSL contracts over `examples/` and `projects/bytes`, checked by `run_checks`.

Constraint mapping (results.txt -> ours):
  C1  local realizability, alpha(x1) = alpha(x2) => beta(out1) = beta(out2)     -> check B
  C2  eq. (3) on an inter-function edge                                      -> check C
      (the append -> append and apply -> apply edges come from client sequences, which the
      project format has no way to state before M5: n/a here)
  C3  observational adequacy, beta(o1) = beta(o2) => Obs(o1) = Obs(o2)        -> check D (entry)
      By default `_obs_eq` treats memory the call leaves unchanged as the caller's own
      knowledge, so our D is migcheck's "C3 adequacy, saved s(x) = pos0". migcheck's "C3
      without saved state" (refuted even for the correct find_first) is D with the saved state
      declared empty (`"saved": {"find_first": {}}`, M6).
  apply: the wrong proposals are checked with stateful callbacks (`"callbacks": "stateful"`,
      M5), where ctx carries a state; wrong B closes over its entry value (FrozenClosure).
  Bytes: "C3 (M = beta_make)" -> check D at entry point make_bytes, which observes the
      copied bytes themselves (a finer observation than the note's (Sum, |.|); both refute
      `strip`).

REFUTED cells must be refuted (the finding fails; with gcc the witness is natively confirmed).
VERIFIED cells must pass: `certified` (proved / exhaustive) or `validated` (bounded) — migcheck
proves them unboundedly, our verdict may still be bounded for loops the provers do not cover.
"""
import copy
import json
import shutil
from functools import lru_cache
from pathlib import Path

import pytest

from semadapt import replay
from semadapt.checks import run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
BYTES = ROOT / "projects" / "bytes"
GCC = shutil.which("gcc") is not None and replay.ENABLED

FF = {"requires": ["ValidRegion(a, n)", "ValidRegion(pos, 1)"],
      "obligations": ["Return == 0 => Frame(*pos)", "Frame(Slice(a, n))"]}
AP_REQ = ["ValidRegion(len, 1)", "*len < cap", "ValidCapacity(a, cap)"]
APL = {"requires": ["ValidRegion(a, n)"], "beta_ret": "()", "beta_post": {"a": "Post(SliceMut(a, n))"}}
CL = {"beta_ret": "Return"}

# name -> (example, contract of the one function)
PROPOSALS = {
    "find_first/correct": ("find_first", {
        **FF, "target": "fn find_first(a: &[i32], target: i32) -> Option<usize>",
        "alpha": {"a": "Slice(a, n)", "target": "target"}, "beta_ret": "If(Return != 0, Some(Post(*pos)), None)"}),
    "find_first/wrong A (HashSet input)": ("find_first", {
        **FF, "target": "fn find_first(a: &HashSet<i32>, target: i32) -> Option<usize>",
        "alpha": {"a": "Set(Slice(a, n))", "target": "target"},
        "beta_ret": "If(Return != 0, Some(Post(*pos)), None)"}),
    "find_first/wrong B (bool result)": ("find_first", {
        **FF, "target": "fn find_first(a: &[i32], target: i32) -> bool",
        "alpha": {"a": "Slice(a, n)", "target": "target"}, "beta_ret": "Return != 0"}),
    "append/correct": ("append", {
        "target": "fn append(a: &mut Vec<i32>, value: i32)", "requires": AP_REQ,
        "alpha": {"a": "VecView(a, *len, cap)", "value": "value"}, "beta_ret": "()",
        "beta_post": {"a": "Post(VecView(a, *len, cap))"}}),
    "append/wrong A (slice of cap, len dropped)": ("append", {
        "target": "fn append(a: &mut [i32], value: i32)",
        "requires": ["ValidRegion(len, 1)", "*len < cap", "ValidRegion(a, cap)"],
        "alpha": {"a": "SliceMut(a, cap)", "value": "value"}, "beta_ret": "()",
        "beta_post": {"a": "Post(SliceMut(a, cap))"}}),
    "append/wrong B (BTreeSet)": ("append", {
        "target": "fn append(a: &mut BTreeSet<i32>, value: i32)", "requires": AP_REQ,
        "alpha": {"a": "Set(Slice(a, *len))", "value": "value"}, "beta_ret": "()",
        "beta_post": {"a": "Post(Set(Slice(a, *len)))"}}),
    "apply/correct": ("apply", {
        **APL, "target": "fn apply(a: &mut [i32], f: impl FnMut(i32) -> i32)",
        "alpha": {"a": "SliceMut(a, n)", "f": "Closure(f, ctx)"}}),
    # With stateful callbacks (M5: call = result G(x, c), next state H(x, c), ctx observed):
    # an `Fn` closure that does not return ctx'
    "apply/wrong A (Fn closure, ctx effects dropped)": ("apply", {
        **APL, "target": "fn apply(a: &mut [i32], f: impl Fn(i32) -> i32)",
        "alpha": {"a": "SliceMut(a, n)", "f": "Closure(f, ctx)"}}),
    # ... and a closure over the entry value of ctx (map x -> f(x, ctx0))
    "apply/wrong B (ctx frozen at entry)": ("apply", {
        **APL, "target": "fn apply(a: &mut [i32], f: impl Fn(i32) -> i32)",
        "alpha": {"a": "SliceMut(a, n)", "f": "FrozenClosure(f, ctx)"}}),
    "clamp_upper/correct (Option, Some iff has_limit != 0)": ("clamp_upper", {
        **CL, "target": "fn clamp_upper(x: i32, limit: Option<i32>) -> i32",
        "alpha": {"x": "x", "limit": "OptionIf(has_limit != 0, limit)"}}),
    "clamp_upper/correct alt (i32::MAX sentinel)": ("clamp_upper", {
        **CL, "target": "fn clamp_upper(x: i32, limit: i32) -> i32",
        "alpha": {"x": "x", "limit": "If(has_limit != 0, limit, 2147483647)"}}),
    "clamp_upper/wrong A (has_limit ignored)": ("clamp_upper", {
        **CL, "target": "fn clamp_upper(x: i32, limit: i32) -> i32", "alpha": {"x": "x", "limit": "limit"}}),
    "clamp_upper/wrong B (Some iff has_limit == 1)": ("clamp_upper", {
        **CL, "target": "fn clamp_upper(x: i32, limit: Option<i32>) -> i32",
        "alpha": {"x": "x", "limit": "OptionIf(has_limit == 1, limit)"}}),
    "clamp_upper/wrong C (0 sentinel)": ("clamp_upper", {
        **CL, "target": "fn clamp_upper(x: i32, limit: i32) -> i32",
        "alpha": {"x": "x", "limit": "If(has_limit != 0, limit, 0)"}}),
}

# (proposal, results.txt constraint, our finding, expected) — every cell of results.txt for the four
# examples; C2 cells are n/a (no client edges, see the module docstring)
MATRIX = [
    ("find_first/correct", "C1", ("B", "find_first"), "VERIFIED"),
    ("find_first/correct", "C3 without saved state", ("D", "find_first"), "REFUTED"),
    ("find_first/correct", "C3 saved s(x)=pos0", ("D", "find_first"), "VERIFIED"),
    ("find_first/wrong A (HashSet input)", "C1", ("B", "find_first"), "REFUTED"),
    ("find_first/wrong A (HashSet input)", "C3 saved s(x)=pos0", ("D", "find_first"), "VERIFIED"),
    ("find_first/wrong B (bool result)", "C1", ("B", "find_first"), "VERIFIED"),
    ("find_first/wrong B (bool result)", "C3 without saved state", ("D", "find_first"), "REFUTED"),
    ("find_first/wrong B (bool result)", "C3 saved s(x)=pos0", ("D", "find_first"), "REFUTED"),
    ("append/correct", "C1", ("B", "append"), "VERIFIED"),
    ("append/correct", "C3", ("D", "append"), "VERIFIED"),
    ("append/wrong A (slice of cap, len dropped)", "C1", ("B", "append"), "REFUTED"),
    ("append/wrong A (slice of cap, len dropped)", "C3", ("D", "append"), "REFUTED"),
    ("append/wrong B (BTreeSet)", "C1", ("B", "append"), "VERIFIED"),
    ("append/wrong B (BTreeSet)", "C3", ("D", "append"), "REFUTED"),
    ("apply/correct", "C1", ("B", "apply"), "VERIFIED"),
    ("apply/correct", "C3", ("D", "apply"), "VERIFIED"),
    ("apply/wrong A (Fn closure, ctx effects dropped)", "C1", ("B", "apply"), "VERIFIED"),
    ("apply/wrong A (Fn closure, ctx effects dropped)", "C3", ("D", "apply"), "REFUTED"),
    ("apply/wrong B (ctx frozen at entry)", "C1", ("B", "apply"), "REFUTED"),
    ("apply/wrong B (ctx frozen at entry)", "C3", ("D", "apply"), "REFUTED"),
    ("clamp_upper/correct (Option, Some iff has_limit != 0)", "C1", ("B", "clamp_upper"), "VERIFIED"),
    ("clamp_upper/correct alt (i32::MAX sentinel)", "C1", ("B", "clamp_upper"), "VERIFIED"),
    ("clamp_upper/wrong A (has_limit ignored)", "C1", ("B", "clamp_upper"), "REFUTED"),
    ("clamp_upper/wrong B (Some iff has_limit == 1)", "C1", ("B", "clamp_upper"), "REFUTED"),
    ("clamp_upper/wrong C (0 sentinel)", "C1", ("B", "clamp_upper"), "REFUTED"),
]


def _project(tmp: Path, example: str, observations=None, extra=None) -> Path:
    """examples/<example> without its prescribed interface (wrong proposals change the signature);
    `extra`: further migration.json settings."""
    ex = EXAMPLES / example
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "source.c").write_text((ex / "source.c").read_text())
    spec = json.loads((ex / "migration.json").read_text())
    spec["fixed_interfaces"] = {}
    if observations:
        spec["observations"] = observations
    spec.update(extra or {})
    (tmp / "migration.json").write_text(json.dumps(spec))
    return tmp


@lru_cache(maxsize=None)
def checked(name: str, root: str, no_saved_state: bool = False):
    """`no_saved_state`: check D with the saved state declared empty (migcheck's "C3 without
    saved state"); the apply/wrong proposals run with stateful callbacks."""
    example, contract = PROPOSALS[name]
    wrong_apply = name.startswith("apply/wrong")
    obs = {"apply": ["ret", "a", "ctx"]} if wrong_apply else None
    extra = {"callbacks": "stateful"} if wrong_apply else {}
    if no_saved_state:
        extra["saved"] = {example: {}}
    tag = name.replace("/", "_").replace(" ", "_") + ("_nosaved" if no_saved_state else "")
    p = load_project(_project(Path(root) / tag, example, obs, extra))
    st = init_state(p)
    assert apply_proposal(st, json.dumps({"types": "", "functions": {example: contract}}), "migcheck") == []
    fs = {(f.check, f.subject): f for f in run_checks(p, st)}
    return st, fs


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    return str(tmp_path_factory.mktemp("migcheck"))


def assert_cell(st, fs, finding, expected, abstract_callbacks=False):
    """`abstract_callbacks`: stateful callbacks are uninterpreted (G, H), so there is no C callback
    to compile and the witness cannot be replayed natively (as in test_stateful_callbacks.py)."""
    f = fs[finding]
    assert all(g.ok for g in fs.values() if g.check == "A"), [str(g) for g in fs.values() if not g.ok]
    if expected == "REFUTED":
        assert not f.ok, str(f)
        assert st.functions[finding[1]].mapping_status == "falsified"
        if GCC and not abstract_callbacks:
            assert f.confirmed is True, f.replay
    else:
        assert f.ok and f.verdict == "valid", str(f)     # passing (bounded or proved), never undecided


@pytest.mark.parametrize("name,constraint,finding,expected", MATRIX)
def test_proposal_matrix(root, name, constraint, finding, expected):
    st, fs = checked(name, root, "without saved state" in constraint)
    assert_cell(st, fs, finding, expected, abstract_callbacks=name.startswith("apply/wrong"))


def test_every_proposal_has_its_verdict(root):
    """A proposal is rejected iff results.txt refutes some constraint other than 'C3 without saved state'."""
    rejected = {"find_first/wrong A (HashSet input)", "find_first/wrong B (bool result)",
                "append/wrong A (slice of cap, len dropped)", "append/wrong B (BTreeSet)",
                "apply/wrong A (Fn closure, ctx effects dropped)", "apply/wrong B (ctx frozen at entry)",
                "clamp_upper/wrong A (has_limit ignored)", "clamp_upper/wrong B (Some iff has_limit == 1)",
                "clamp_upper/wrong C (0 sentinel)"}
    for name, (example, _) in PROPOSALS.items():
        st, _ = checked(name, root)
        status = st.functions[example].mapping_status
        assert (status == "falsified") == (name in rejected), (name, status)


def test_correct_proposals_are_verified_where_the_provers_reach(root):
    """migcheck proves every VERIFIED cell for all sizes; ours is certified where loop-free or proved."""
    want = {"append/correct": "certified", "clamp_upper/correct (Option, Some iff has_limit != 0)": "certified",
            "clamp_upper/correct alt (i32::MAX sentinel)": "certified",
            # find_first: B by the lockstep product, D by the aligned product (M7: the copy that
            # leaves the loop first waits for the other); apply (pure callback model): B by the
            # aligned product in lockstep, D by its sequential composition -- both within the
            # product's 15 s share of a finding's budget, so a loaded machine may leave them bounded
            "find_first/correct": "certified", "apply/correct": ("certified", "validated")}
    for name, status in want.items():
        st, _ = checked(name, root)
        got = st.functions[PROPOSALS[name][0]].mapping_status
        assert got in (status if isinstance(status, tuple) else (status,)), (name, got)


# --------------------------------------------------------------------- Bytes


REF = json.loads((BYTES / "reference" / "contracts.json").read_text())


def bytes_proposal(kind: str) -> dict:
    """check_interfaces.py's two proposals at the level available today (pointer + length form,
    no client sequences, no edge conversions):
      original  beta_make = strip, alpha_sum = strip, alpha_len = strip
      repaired  beta_make = id,    alpha_sum = strip, alpha_len = id   (strip moved to the consumer)"""
    d = copy.deepcopy(REF)
    d["functions"]["sum_bytes"]["alpha"]["data"] = "Strip(Slice(data, len))"
    if kind == "original":
        d["functions"]["make_bytes"]["beta_ret"] = "Strip(Post(VecView(data, n)))"
        d["functions"]["stored_length"]["alpha"]["data"] = "Strip(Slice(data, len))"
    return d


@lru_cache(maxsize=None)
def bytes_checked(kind: str):
    p = load_project(BYTES)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(bytes_proposal(kind)), "migcheck") == []
    return st, {(f.check, f.subject): f for f in run_checks(p, st)}


@pytest.mark.parametrize("kind,constraint,finding,expected", [
    ("original", "C1 sum_bytes", ("B", "sum_bytes"), "VERIFIED"),
    ("original", "C1 stored_length", ("B", "stored_length"), "REFUTED"),
    ("original", "C3 (M = beta_make)", ("D", "make_bytes"), "REFUTED"),
    ("repaired", "C1 sum_bytes", ("B", "sum_bytes"), "VERIFIED"),
    ("repaired", "C1 stored_length", ("B", "stored_length"), "VERIFIED"),
    ("repaired", "C1 make_bytes", ("B", "make_bytes"), "VERIFIED"),
    ("repaired", "C3 (M = beta_make)", ("D", "make_bytes"), "VERIFIED"),
])
def test_bytes_proposals(kind, constraint, finding, expected):
    st, fs = bytes_checked(kind)
    f = fs[finding]
    if expected == "REFUTED":
        assert not f.ok, str(f)
        if GCC:
            assert f.confirmed is True, f.replay
    else:
        # passing; migcheck proves these for all lengths, ours is proved for B (summary route /
        # product, tests/test_summaries.py) and bounded for D at make_bytes (copy loop, no product)
        assert f.ok and f.verdict == "valid", str(f)


def test_bytes_strip_witness_has_the_notes_shape():
    """The note's witness [7] vs [0, 7]: two byte strings with the same Strip but different lengths."""
    _, fs = bytes_checked("original")
    cex = fs[("B", "stored_length")].counterexample
    d1, d2 = cex["x1"]["data"][:cex["x1"]["len"]], cex["x2"]["data"][:cex["x2"]["len"]]
    strip = lambda d: d[next((i for i, x in enumerate(d) if x != 0), len(d)):]
    assert strip(d1) == strip(d2) and len(d1) != len(d2)
