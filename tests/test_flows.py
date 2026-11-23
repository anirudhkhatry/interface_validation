"""Data flows by reaching definitions over access paths (semadapt/flows.py)."""
from pathlib import Path

import pytest

from semadapt.cfront import parse_c
from semadapt.flows import analyze

PROG = parse_c((Path(__file__).parent / "fixtures" / "flows_patterns.c").read_text())
LIB = {f for f in PROG.functions if not f.startswith("c_")}


def flows(caller):
    return sorted((f.producer, f.consumer, tuple(sorted(f.binding.items(), key=repr))) for f in analyze(PROG, caller, LIB))


@pytest.mark.parametrize("caller,want", [
    ("c_ret", [("make", "use", (("v", ("ret",)),))]),
    ("c_nested", [("make", "use", (("v", ("ret",)),))]),
    ("c_field", [("make", "use", (("v", ("ret",)),))]),                  # through p.a
    ("c_kill", []),                                                       # overwritten before use
    ("c_partial", []),                                                    # partly overwritten
])
def test_return_value_flows(caller, want):
    assert flows(caller) == want


def test_out_parameter_reaches_value_pointer_and_field_uses():
    got = flows("c_out")
    assert ("make_out", "len_of", (("b", ("deref", "out", ())),)) in got
    assert ("make_out", "len_ptr", (("b", ("arg", "out")),)) in got
    assert ("make_out", "field_use", (("n", ("deref", "out", ("len",))),)) in got


def test_returned_struct_reaches_pointer_and_field_uses():
    assert flows("c_val") == [("make_val", "field_use", (("n", ("ret_field", ("len",))),)),
                              ("make_val", "len_ptr", (("b", ("ret_ref",)),))]


def test_object_protocol_follows_the_last_writer():
    got = {(p, c) for p, c, _ in flows("c_proto")}
    assert got == {("init", "push"), ("push", "pop")}               # not init -> pop


def test_both_branches_flow():
    assert {p for p, _, _ in flows("c_branch")} == {"make", "other"}
