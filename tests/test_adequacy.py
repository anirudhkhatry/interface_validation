"""Plan M6 (the note's Step 5): constraint 3 by backward propagation through proved summaries,
explicit saved caller state s(x), and final decoders δ (`semadapt/adequacy.py`).

* the note's client (`projects/bytes_struct`): the D-cut `make_bytes@client` is proved for all
  sizes for the identity `Vec<u8>`, `strip` is refuted (bounded, real) and the propagation route
  cannot prove it (its summary-level witness has equal sums and different lengths);
* the decoder δ(v) = (Sum(v) as u32, Len(v)) is accepted for identity and rejected for strip;
* `find_first` (migcheck 2, example 1): `Option<usize>` refuted without saved state, proved with
  s(x) = pos₀; `bool` refuted even with s(x) = pos₀; the default saved state is reported."""
import copy
import json
from pathlib import Path

import pytest

from semadapt import adequacy, checks
from semadapt.checks import Context, Finding, run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

ROOT = Path(__file__).resolve().parent.parent
BYTES = ROOT / "projects" / "bytes_struct"
REF = json.loads((BYTES / "reference" / "contracts.json").read_text())
CLIENT_DECODER = {"make_bytes@client": {"ret.sum": "Sum(r) as u32", "ret.len": "Len(r)"}}


def strip_proposal():
    d = copy.deepcopy(REF)
    d["functions"]["make_bytes"]["beta_ret"] = "Strip(Post(VecView(Return.data, Return.len)))"
    for f in ("sum_bytes", "stored_length"):
        d["functions"][f]["alpha"]["b"] = "Strip(VecView(b.data, b.len))"
    return d


def run(root, d, **settings):
    p = load_project(root)
    for k, v in settings.items():
        setattr(p, k, v)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(d), "test") == []
    return p, st, {(f.check, f.subject): f for f in run_checks(p, st)}


@pytest.fixture(scope="module")
def ref_run():
    return run(BYTES, REF, decoders=CLIENT_DECODER)


@pytest.fixture(scope="module")
def strip_run():
    return run(BYTES, strip_proposal(), decoders=CLIENT_DECODER)


# ------------------------------------------------------------ propagation


def test_client_cut_proved_by_propagation_for_identity(ref_run):
    _, _, fs = ref_run
    cut = fs[("D", "make_bytes@client")]
    assert cut.ok and cut.proved
    # the requirement read off the continuation: the sum (as u32) and the length of v
    assert "backward propagation" in cut.detail
    assert "Sum(Pre(Slice(b.data, b.len))) as u32" in cut.detail and "b.len [b := v]" in cut.detail
    assert "via sum_bytes: summary" in cut.detail and "via stored_length: inlined" in cut.detail
    for g in ("sum_bytes", "stored_length"):
        assert fs[("D", f"{g}@client")].proved


def test_strip_refuted_at_the_client_and_not_provable_by_propagation(strip_run):
    p, st, fs = strip_run
    cut = fs[("D", "make_bytes@client")]
    assert not cut.ok                        # the bounded counterexample (a real execution)
    # the propagation route on its own: no proof, and its summary-level witness violates the
    # requirement exactly in the length (equal sums)
    f = Finding("D", "make_bytes@client", True, "propagation only")
    adequacy.prove_cut(Context(p, st), f, "client", ["ret"], "make_bytes", 0, p.clients["client"].adapter())
    assert not f.proved and "does not follow from equal beta values" in f.detail
    assert "'sum': 0" in f.detail and f.detail.count("'len'") == 2


def test_propagation_needs_the_summaries():
    """Without sum_bytes's obligation the continuation's sum is unconstrained: no proof, the cut
    stays bounded (never a wrong proof)."""
    d = copy.deepcopy(REF)
    d["functions"]["sum_bytes"]["obligations"] = []
    _, _, fs = run(BYTES, d)
    cut = fs[("D", "make_bytes@client")]
    assert cut.ok and not cut.proved and "propagation" in cut.detail


# ---------------------------------------------------------------- decoders


def test_decoder_accepts_sum_and_length_for_identity(ref_run):
    _, st, fs = ref_run
    f = fs[("D", "decoder:make_bytes@client")]
    assert f.ok and f.proved, f.detail
    assert "does not establish internal adequacy" in f.obligation
    assert {s.mapping_status for s in st.functions.values()} == {"validated"}   # decoders do not decide statuses


def test_decoder_rejects_sum_and_length_for_strip(strip_run):
    _, _, fs = strip_run
    f = fs[("D", "decoder:make_bytes@client")]
    assert not f.ok and not f.affected
    cex = f.counterexample
    assert cex["decoded"]["ret.sum"] == cex["observed"]["ret.sum"]
    assert cex["decoded"]["ret.len"] < cex["observed"]["ret.len"]       # strip lost the leading zeros


@pytest.mark.parametrize("term, why", [
    ("Sum(Pre(Slice(src, n))) as u32", "reads source state"),        # re-running the source
    ("n", "neither the Rust result nor a saved value"),               # a source input not saved
    ("Return.len", "reads source state"),
])
def test_decoder_syntactic_guard(term, why):
    _, _, fs = run(BYTES, REF, decoders={"make_bytes@client": {"ret.sum": "Sum(r) as u32", "ret.len": term}})
    f = fs[("D", "decoder:make_bytes@client")]
    assert not f.ok and why in f.detail


def test_decoder_must_give_every_observation():
    _, _, fs = run(BYTES, REF, decoders={"make_bytes@client": {"ret.sum": "Sum(r) as u32"}})
    assert not fs[("D", "decoder:make_bytes@client")].ok


# ------------------------------------------------------- find_first, saved state

FIND_FIRST = ROOT / "examples" / "find_first"
OPTION = {"types": "", "functions": {"find_first": {
    "target": "fn find_first(a: &[i32], target: i32) -> Option<usize>",
    "requires": ["ValidRegion(a, n)", "ValidRegion(pos, 1)"],
    "alpha": {"a": "Slice(a, n)", "target": "target"},
    "beta_ret": "If(Return != 0, Some(Post(*pos)), None)",
    "obligations": ["Return == 0 || Return == 1", "Return == 0 => Frame(*pos)"]}}}
BOOL = copy.deepcopy(OPTION)
BOOL["functions"]["find_first"].update(target="fn find_first(a: &[i32], target: i32) -> bool", beta_ret="Return != 0")
OBS = {"find_first": ["ret", "pos"]}        # migcheck 2: Obs = (r, pos')
POS0 = {"find_first": {"pos0": "Pre(*pos)"}}


def ff(d, **settings):
    return run(FIND_FIRST, d, fixed_interfaces={}, observations=OBS, **settings)


def test_find_first_option_refuted_without_saved_state():
    _, _, fs = ff(OPTION, saved={"find_first": {}})
    f = fs[("D", "find_first")]
    assert not f.ok and "no saved state" in f.detail
    cex = f.counterexample
    assert cex["beta (equal)"] == ("None",)                          # not found in either run ...
    assert cex["observations x1"][1] != cex["observations x2"][1]    # ... *pos left at the caller's value


def test_find_first_option_verified_with_saved_pos0():
    _, st, fs = ff(OPTION, saved=POS0)
    f = fs[("D", "find_first")]
    assert f.ok and f.proved and "pos0 = Pre(*pos)" in f.detail


def test_find_first_bool_refuted_even_with_saved_pos0():
    _, _, fs = ff(BOOL, saved=POS0)
    f = fs[("D", "find_first")]
    assert not f.ok
    assert f.counterexample["beta (equal)"] is True
    assert f.counterexample["observations x1"][1] != f.counterexample["observations x2"][1]   # found at different positions


def test_default_saved_state_is_declared_and_reported():
    p, st, fs = ff(OPTION)
    f = fs[("D", "find_first")]
    assert f.ok and "default saved state s(x)" in f.detail       # today's rule, now named
    rows = checks.assumption_report(p, st, "find_first")
    assert any("default saved state s(x)" in r["clause"] and r["status"] == "model" for r in rows)
    p2, st2, _ = ff(OPTION, saved=POS0)
    assert any("pos0" in a for a in checks.model_assumptions(p2, "find_first"))


def test_find_first_decoder_with_saved_pos0():
    good = {"find_first": {"ret": "If(IsSome(r), 1, 0)", "pos": "If(IsSome(r), Unwrap(r), pos0)"}}
    _, _, fs = ff(OPTION, saved=POS0, decoders=good)
    f = fs[("D", "decoder:find_first")]
    assert f.ok and f.proved
    bad = {"find_first": {"ret": "If(IsSome(r), 1, 0)", "pos": "If(IsSome(r), Unwrap(r), 0)"}}
    _, _, fs = ff(OPTION, saved=POS0, decoders=bad)
    f = fs[("D", "decoder:find_first")]
    assert not f.ok and f.counterexample["decoded"]["pos"] != f.counterexample["observed"]["pos"]
    # without the saved value the decoder cannot even be written: pos0 is not available
    _, _, fs = ff(OPTION, decoders=good)
    assert not fs[("D", "decoder:find_first")].ok
