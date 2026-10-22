"""Textual contract syntax: print/parse round trip over all reference contracts."""
import pytest

from semadapt import dsl
from semadapt.benchmarks import ALL, ground_truth, load_benchmark
from semadapt.state import Contract
from semadapt.syntax import (parse_signature, parse_struct_decls, parse_term, print_signature,
                             print_struct_decls, print_term)


def _terms(m):
    return list(m.domain) + list(m.alpha.values()) + [m.gamma_ret] + list(m.gamma_post.values()) + list(m.obligations)


@pytest.mark.parametrize("name", ALL)
def test_round_trip_reference_contracts(name):
    m = ground_truth(name)
    for t in _terms(m):
        assert parse_term(print_term(t)) == t, print_term(t)
    sig = load_benchmark(name).rsig
    assert print_signature(parse_signature(print_signature(sig))) == print_signature(sig)
    c = Contract.from_adapter(sig, m)
    m2 = c.adapter({})
    assert _terms(m2) == _terms(m)


def test_precedence_and_structs():
    structs = parse_struct_decls("#[derive(Debug)]\nstruct Person { age: i32, name: i32 }")
    for s in ["Person { age: r.age, name: r.name }", "(*p).age + 1", "*len < cap && ValidRegion(a, n)",
              "Return == 0 => Frame(*pos)", "If(Return != 0, Some(Post(*pos) as usize), None)",
              "!(a == b || c != d)", "(Return != 0, Post(*greeting))", "x - -1", "a - (b - c)"]:
        t = parse_term(s, structs)
        assert parse_term(print_term(t), structs) == t, s
    assert isinstance(parse_term("Person { age: r.age }", structs), dsl.StructLit)
    assert parse_term("a - (b - c)") != parse_term("a - b - c")
    assert "struct Person { age: i32, name: i32 }" in print_struct_decls(structs)
