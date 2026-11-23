"""Contract-language extensions (CBMC W1-dsl): floats, chars, strings, fieldless enums, EmptyVec,
NullOr, `false`, and the integer operators `* / % << >> & | ^` -- syntax round trip, type checking,
z3 meaning of the arithmetic against Python, and the C translation compiled with gcc."""
import glob
import math
import random
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import pytest
import z3

from semadapt import dsl
from semadapt.cbmc.translate_ext import ctype_ext, int_ctype, translate_ext
from semadapt.cfront import CInputs, CUnsupported
from semadapt.dsl import AdapterTypeError, CSig, TypeChecker
from semadapt.semantics import TermEval, int_arith
from semadapt.syntax import (parse_struct_decls, parse_term, parse_type, print_struct_decls, print_term,
                             print_type)
from semadapt.types import (CInt, CPtr, RChar, RFieldlessEnum, RFloat, RInt, ROption, RStr, RUnit, RVec, TAny,
                            compatible, rust_of)
from semadapt.values import IntV, OptV, PtrV, SeqV, val_eq

ROOT = Path(__file__).resolve().parent.parent
TYPES = """#[repr(i8)]
enum PgnCheck { Mate = -1, None = 0, Single, Double }
enum Color { Red, Green = 5, Blue }
struct Node { v: i32, c: Color }
struct Named { name: String, ch: char, w: f64 }"""
STRUCTS = parse_struct_decls(TYPES)


# ------------------------------------------------------------------ syntax


ROUND_TRIP = [
    "a * b + c", "(a + b) * c", "a - b * c / d % e", "(n + 7) >> 3", "1 << k", "a & 0xff | b ^ c",
    "(a | b) ^ c", "a / (b / c)", "x >> 3 == 1 && y & 1 != 0", "m >> 3 <= n", "b / 32 < n_words",
    "x - -1", "-3 * x", "(x as u64) * 8", "x as u8 as char", "'a'", "'\\n'", "'\\''", "'\\\\'",
    "'\\u{e9}'", "'\\0'", "CharOf(x) == 'A'", "1.5", "-2.25", "0.1f32", "2e-3", "1e+300f64", "x * 2.0 < 1.5",
    "(f as i32) + 1", "false", "!(false) || true", "EmptyVec", "If(NonNull(p), VecView(p, n), EmptyVec)",
    "NullOr(p, *p)", "NullOr(node, Node { v: (*node).v, c: EnumOf(Color, (*node).c) })",
    "CStr(s)", "StrN(s, n)", "Len(CStr(s))", "CStr(a) == CStr(b)", "Some(CStr(s))",
    "EnumOf(PgnCheck, Return)", "PgnCheck::Single", "PgnCheck::None", "EnumOf(Color, x) == Color::Blue",
    "If(Return == 0, PgnCheck::None, PgnCheck::Mate)", "t.0.1", "(a, b).0", "x.0 * 2",
]


@pytest.mark.parametrize("text", ROUND_TRIP)
def test_round_trip(text):
    t = parse_term(text, STRUCTS)
    printed = print_term(t)
    assert parse_term(printed, STRUCTS) == t, printed
    assert print_term(parse_term(printed, STRUCTS)) == printed
    assert dsl.pretty(t)            # the message printer knows every term


def test_rust_precedence():
    p = lambda s: parse_term(s)
    assert p("a + b * c") == p("a + (b * c)")
    assert p("a << 1 + 2") == p("a << (1 + 2)")
    assert p("a & b == c") == p("(a & b) == c")          # Rust, unlike C
    assert p("a | b & c ^ d") == p("a | ((b & c) ^ d)")
    assert p("x as u8 * 2") == p("(x as u8) * 2")
    assert p("a - b - c") == p("(a - b) - c") != p("a - (b - c)")
    assert p("a && b") == dsl.And((dsl.Var("a"), dsl.Var("b")))   # && is not two &


def test_float_and_char_lexing():
    assert parse_term("t.0.1") == dsl.Field(dsl.Field(dsl.Var("t"), 0), 1)   # not the float 0.1
    assert parse_term("0.5f32") == dsl.FloatConst(0.5, RFloat(32))
    assert parse_term("-0.5") == dsl.FloatConst(-0.5, RFloat(None))
    assert parse_term("0x1F") == dsl.Const(31, TAny())
    assert parse_term("'\\x41'") == dsl.Const(65, RChar())
    assert parse_term("'\\r'") == dsl.Const(13, RChar())


@pytest.mark.parametrize("text", ["f32", "f64", "char", "&str", "String", "&String", "Option<Box<Node>>",
                                  "Vec<Vec<u8>>", "Option<&str>", "Result<Color, String>", "Vec<Color>",
                                  "Option<Box<Option<Box<Node>>>>", "(char, f32)"])
def test_type_round_trip(text):
    ty = parse_type(text, STRUCTS)
    assert print_type(ty) == text
    assert parse_type(print_type(ty), STRUCTS) == ty


def test_enum_declarations():
    e = STRUCTS["PgnCheck"]
    assert isinstance(e, RFieldlessEnum) and e.repr == "i8"
    assert e.variants == (("Mate", -1), ("None", 0), ("Single", 1), ("Double", 2))
    assert STRUCTS["Color"].variants == (("Red", 0), ("Green", 5), ("Blue", 6))
    assert STRUCTS["Node"].field("c") == STRUCTS["Color"]
    again = parse_struct_decls(print_struct_decls(STRUCTS))
    assert again == STRUCTS
    assert "enum P" not in str(parse_struct_decls("enum P { A(i32), B }\nstruct S { x: i32 }"))  # payloads skipped
    t = parse_term("Color::Green", STRUCTS)
    assert t.disc == 5 and parse_term("Color::Green") == t          # disc does not take part in equality


# ------------------------------------------------------------------ type checking

U8, I8, I32, U32, I64, U64 = CInt(8, False), CInt(8, True), CInt(32, True), CInt(32, False), CInt(64, True), CInt(64, False)
CSIG = CSig("f", [("x", I32), ("y", I32), ("u", U32), ("n", U64), ("b", I8), ("s", CPtr(I8, True)),
                  ("q", CPtr(U8)), ("p", CPtr(I32)), ("f", RFloat(64)), ("g", RFloat(32)), ("c", RChar()),
                  ("w", CPtr(U32))], I32)


def ty(text, mode="alpha"):
    return TypeChecker(CSIG, STRUCTS).check(parse_term(text, STRUCTS), mode)


@pytest.mark.parametrize("text,want", [
    ("x * y", RInt(32, True)), ("x / 2", RInt(32, True)), ("2 * x", RInt(32, True)), ("u >> 3", RInt(32, False)),
    ("u << n", RInt(32, False)), ("1 << x", RInt(32, True)), ("x & 0xff", RInt(32, True)), ("(n + 7) >> 3", RInt(64, False)),
    ("f * 2.0", RFloat(64)), ("2.0 * f", RFloat(64)), ("g + 0.5f32", RFloat(32)), ("f % 2.5", RFloat(64)),
    ("x as f64", RFloat(64)), ("f as i32", RInt(32, True)), ("g as f64", RFloat(64)), ("1.5", RFloat(None)),
    ("b as char", RChar()), ("(b as u8) as char", RChar()), ("c as u32", RInt(32, False)), ("CharOf(x)", RChar()),
    ("'a'", RChar()), ("CStr(s)", RStr()), ("StrN(q, n)", RStr()), ("Len(CStr(s))", RInt(64, False)),
    ("EnumOf(Color, x)", STRUCTS["Color"]), ("Color::Red", STRUCTS["Color"]), ("EnumOf(Color, x) as i32", RInt(32, True)),
    ("EmptyVec", RVec(TAny())), ("If(NonNull(q), VecView(q, n), EmptyVec)", RVec(RInt(8, False))),
    ("NullOr(p, *p)", ROption(RInt(32, True))), ("false", dsl.RBool()), ("x * y > 7", dsl.RBool()),
    ("f < 1.5 && g >= 0.5f32", dsl.RBool()), ("c < 'z'", dsl.RBool()), ("CStr(s) == StrN(q, n)", dsl.RBool()),
    ("EnumOf(Color, x) == Color::Blue", dsl.RBool()), ("If(x > 0, 1.0, f)", RFloat(64)),
])
def test_types(text, want):
    assert rust_of(ty(text)) == want


@pytest.mark.parametrize("text,msg", [
    ("x * u", "mismatched"), ("f * 2", "float arithmetic"), ("f * g", "float arithmetic"), ("f << 2.0", "integers only"),
    ("x as char", "8-bit"), ("c as f64", "integer types only"), ("CStr(p)", "pointer to bytes"), ("CStr(x)", "pointer to bytes"),
    ("StrN(w, n)", "pointer to bytes"), ("EnumOf(Nope, x)", "unknown fieldless enum"), ("Color::Purple", "no variant"),
    ("EnumOf(Node, x)", "unknown fieldless enum"), ("NullOr(x, x)", "needs a pointer"), ("CharOf(f)", "integer code point"),
    ("f < g", "comparison of a float"), ("c < 1.5", "comparison of a float"), ("EnumOf(Color, x) < Color::Red", "ill-typed"),
    ("CStr(s) < CStr(s)", "ill-typed"), ("Len(x)", "Len needs"), ("x ** y", ""), ("f < 2", "integer literal"),
])
def test_type_errors(text, msg):
    with pytest.raises((AdapterTypeError, Exception)) as e:
        ty(text)
    assert msg in str(e.value)


def test_memory_reads_in_gamma_need_pre_post():
    with pytest.raises(AdapterTypeError, match="Pre"):
        ty("CStr(s)", "gamma")
    assert ty("Post(CStr(s))", "gamma") == RStr()


def test_enum_parsed_without_declaration_is_rejected():
    tc = TypeChecker(CSIG, STRUCTS)
    with pytest.raises(AdapterTypeError, match="without"):
        tc.check(parse_term("EnumOf(Color, x)"), "alpha")       # no `types` given to the parser


def test_compatibility():
    assert compatible(RStr(False), RStr(True))
    assert compatible(ROption(STRUCTS["Node"]), parse_type("Option<Box<Node>>", STRUCTS))
    assert compatible(RFloat(None), RFloat(32)) and not compatible(RFloat(64), RFloat(32))
    assert not compatible(RChar(), RInt(32, False))


def _reference_roots():
    return sorted({str(Path(x).parent.parent) for x in glob.glob(str(ROOT / "datasets/*/reference/contracts.json"))
                   + glob.glob(str(ROOT / "projects/*/reference/contracts.json"))})


# Reference contracts that did not type-check before the extensions (outside the DSL's reach).
KNOWN_FAILING = {
    ("CircularBuffer", "CircularBufferReset"), ("CircularBuffer", "CircularBufferGetCapacity"),
    ("CircularBuffer", "CircularBufferGetSize"), ("CircularBuffer", "CircularBufferGetDataSize"),
    ("bhshell", "xmalloc"), ("hamta", "hamt_fnv1_hash"),
}


def test_all_reference_contracts_still_parse_and_type_check():
    from semadapt.checks import Context
    from semadapt.interface import apply_proposal, init_state
    from semadapt.project import load_project
    roots = _reference_roots()
    assert len(roots) >= 61
    failing, checked = set(), 0
    for root in roots:
        p = load_project(root)
        st = init_state(p)
        apply_proposal(st, Path(root, "reference", "contracts.json").read_text(), "test")
        cx = Context(p, st)
        for name, fs in st.functions.items():
            if fs.contract is None:
                continue
            checked += 1
            if name in cx.errors:
                failing.add((Path(root).name, name))
                continue
            try:
                dsl.typecheck_adapter(cx.contracts[name], cx.prog[name].sig, cx.sigs[name], cx.structs)
            except AdapterTypeError:
                failing.add((Path(root).name, name))
                continue
            m = cx.contracts[name]               # printing and re-parsing every component is the identity
            for t in [*m.domain, *m.alpha.values(), m.gamma_ret, *m.gamma_post.values(), *m.obligations]:
                assert parse_term(print_term(t), cx.structs) == t, (root, name, print_term(t))
    assert checked >= 340
    assert failing <= KNOWN_FAILING, failing - KNOWN_FAILING
    # csyncmers' prescribed `base_to_bits(base: char)` was "unknown type 'char'" before
    assert ("csyncmers", "base_to_bits") not in failing


# ------------------------------------------------------------------ z3 semantics


def wrap(v, bits, signed):
    v &= (1 << bits) - 1
    return v - (1 << bits) if signed and v >> (bits - 1) else v


def ref_arith(op, a, b, bits, signed):
    """Python meaning of the integer operators (semantics.int_arith's documentation)."""
    if op in ("/", "%"):
        q = abs(a) // abs(b)
        q = q if (a < 0) == (b < 0) else -q
        return wrap(q if op == "/" else a - b * q, bits, signed)
    if op in ("<<", ">>"):
        big = b < 0 or b >= bits
        if op == "<<":
            return 0 if big else wrap(a << b, bits, signed)
        return (-1 if a < 0 else 0) if big else a >> b
    return wrap({"+": a + b, "-": a - b, "*": a * b, "&": a & b, "|": a | b, "^": a ^ b}[op], bits, signed)


def rand_val(rng, bits, signed):
    lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
    return rng.choice([lo, hi, 0, 1, -1 if signed else 2, rng.randint(lo, hi), rng.randint(lo, hi),
                       rng.randint(-9, 9) if signed else rng.randint(0, 9)])


INT_TYPES = [(b, s) for b in (8, 16, 32, 64, 128) for s in (True, False)]
OPS = ["+", "-", "*", "/", "%", "<<", ">>", "&", "|", "^"]


def z3_value(v: IntV):
    r = z3.simplify(v.term).as_long()
    return wrap(r, v.bits, v.signed)


@pytest.mark.parametrize("bits,signed", INT_TYPES)
def test_int_arith_z3_matches_python(bits, signed):
    rng = random.Random(bits * 2 + signed)
    for op in OPS:
        for _ in range(60):
            a, b = rand_val(rng, bits, signed), rand_val(rng, bits, signed)
            if op in ("/", "%") and b == 0:
                continue
            kb, ks = (bits, signed)
            if op in ("<<", ">>"):                  # shift amounts of another type, small and huge
                kb, ks = rng.choice(INT_TYPES)
                b = rng.choice([0, 1, bits - 1, bits, bits + 1, rand_val(rng, kb, ks), rng.randint(0, bits)])
                b = wrap(b, kb, ks)
            reqs = []
            r = int_arith(op, IntV(z3.BitVecVal(a, bits), bits, signed), IntV(z3.BitVecVal(b, kb), kb, ks),
                          lambda c, m: reqs.append(c))
            assert (r.bits, r.signed) == (bits, signed)
            assert z3_value(r) == ref_arith(op, a, b, bits, signed), (op, a, b, bits, signed, kb, ks)
            if op in ("/", "%"):
                assert z3.is_true(z3.simplify(reqs[0]))


def test_division_by_zero_is_a_side_condition():
    reqs = []
    int_arith("/", IntV(z3.BitVecVal(5, 32), 32, True), IntV(z3.BitVecVal(0, 32), 32, True),
              lambda c, m: reqs.append((c, m)))
    assert z3.is_false(z3.simplify(reqs[0][0])) and "division by zero" in reqs[0][1]


def _eval(text, args, mem=None, regions=None):
    from semadapt.rustfront import LitV  # noqa: F401
    ev = TermEval(CInputs(None, args, mem or {}, regions or {}, [], "t."), 3)
    return ev, ev.ev(parse_term(text, STRUCTS), None)


def _bv(v, bits, signed=True):
    return IntV(z3.BitVecVal(v, bits), bits, signed)


def test_termeval_arith_literals_and_side_conditions():
    _, v = _eval("x * 3 + 1", {"x": _bv(7, 32)})
    assert z3_value(v) == 22
    _, v = _eval("1 << k", {"k": _bv(4, 8, False)})        # a literal takes the other operand's type
    assert (v.bits, z3_value(v)) == (8, 16)
    _, v = _eval("(n + 7) >> 3", {"n": _bv(17, 64, False)})
    assert z3_value(v) == 3
    ev, v = _eval("x / y", {"x": _bv(7, 32), "y": IntV(z3.BitVec("y", 32), 32, True)})
    s = z3.Solver()
    s.add(z3.Not(ev.side_condition()))
    assert s.check() == z3.sat and s.model()[z3.BitVec("y", 32)].as_long() == 0


def test_termeval_chars_enums_and_options():
    ev, v = _eval("CharOf(x)", {"x": IntV(z3.BitVec("x", 32), 32, True)})
    s = z3.Solver()
    for bad in (-1, 0xD800, 0x110000):
        s.push()
        s.add(z3.BitVec("x", 32) == bad, ev.side_condition())
        assert s.check() == z3.unsat
        s.pop()
    s.add(z3.BitVec("x", 32) == 0xE9, ev.side_condition())
    assert s.check() == z3.sat
    _, v = _eval("b as char", {"b": _bv(-23, 8)})         # the byte 0xE9
    assert (v.bits, z3_value(v)) == (32, 0xE9)
    _, v = _eval("'a' < c", {"c": _bv(ord("b"), 32, False)})
    assert z3.is_true(z3.simplify(v.term))
    ev, v = _eval("EnumOf(PgnCheck, b)", {"b": IntV(z3.BitVec("b", 8), 8, True)})
    s = z3.Solver()
    s.add(ev.side_condition(), z3.BitVec("b", 8) == 3)
    assert s.check() == z3.unsat                            # 3 is not a discriminant
    _, v2 = _eval("PgnCheck::Mate", {})
    s = z3.Solver()
    s.add(ev.side_condition(), val_eq(v, v2, 3))
    assert s.check() == z3.sat and s.model()[z3.BitVec("b", 8)].as_long() == 0xFF
    ev, v = _eval("NullOr(p, x)", {"p": PtrV(None, z3.BitVecVal(0, 64), z3.BoolVal(True), I32), "x": _bv(1, 32)})
    assert isinstance(v, OptV) and z3.is_false(z3.simplify(v.some))
    _, v = _eval("false", {})
    assert z3.is_false(z3.simplify(v.term))


def test_termeval_empty_vec_meets_any_element_type():
    _, e = _eval("EmptyVec", {})
    s16 = SeqV(z3.Array("a", z3.BitVecSort(64), z3.BitVecSort(16)), z3.BitVecVal(0, 64), z3.BitVec("n", 64), 16, True)
    s = z3.Solver()
    s.add(val_eq(e, s16, 3))
    assert s.check() == z3.sat and s.model().eval(z3.BitVec("n", 64)).as_long() == 0
    from semadapt.values import ite_val
    m = ite_val(z3.Bool("c"), s16, e)
    assert m.elem_bits == 16


@pytest.mark.parametrize("text", ["1.5", "f * 2.0", "CStr(s)", "x as f64", "Some(1.5)"])
def test_floats_and_c_strings_need_cbmc(text):
    with pytest.raises(CUnsupported, match="CBMC"):
        _eval(text, {"x": _bv(1, 32), "f": None, "s": None})


# ------------------------------------------------------------------ C translation


class Ctx:
    """The core translator's interface, as far as the tests need it."""

    def __init__(self, params):
        self.tc = TypeChecker(CSig("f", params, RUnit()), STRUCTS)
        self.reqs = []

    def type_of(self, t):
        return self.tc.check(t, "alpha")

    def require(self, cond, msg):
        self.reqs.append(cond)

    def ctype(self, ty):
        ext = ctype_ext(ty, self)
        if ext:
            return ext
        if isinstance(ty, (CInt, RInt)):
            return int_ctype(ty.bits, ty.signed)
        if isinstance(ty, ROption):
            return f"struct opt_{self.ctype(ty.inner).replace(' ', '_')}"
        if isinstance(ty, RVec):
            return f"struct seq_{'i' if ty.elem.signed else 'u'}{ty.elem.bits}"
        raise NotImplementedError(ty)

    def c(self, t):
        r = translate_ext(t, self)
        if r is not None:
            return r
        if isinstance(t, dsl.Var):
            return t.name
        if isinstance(t, dsl.Const):
            return f"({t.value}LL)" if t.value >= 0 else f"(-{-t.value}LL)"
        if isinstance(t, dsl.Deref):
            return f"(*{self.c(t.e)})"
        if isinstance(t, dsl.Arith):               # +, - on integers: what the core does
            bits, signed = (lambda ty: (ty.bits, ty.signed))(self.type_of(t))
            T, U = int_ctype(bits, signed), int_ctype(max(bits, 32), False)
            return f"(({T})(({U})({self.c(t.a)}) {t.op} ({U})({self.c(t.b)})))"
        if isinstance(t, dsl.Cmp):
            return f"(({self.c(t.a)}) {t.op} ({self.c(t.b)}))"
        if isinstance(t, dsl.Cast):
            return f"(({self.ctype(t.ty)})({self.c(t.e)}))"
        if isinstance(t, dsl.Field) and t.index == "len":
            return f"({self.c(t.e)}).len"
        raise NotImplementedError(dsl.pretty(t))


PRELUDE = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
struct seq_u8 { const uint8_t *p; size_t len; };
struct seq_i16 { const int16_t *p; size_t len; };
struct opt_int32_t { bool some; int32_t val; };
static bool sa_seq_eq_u8(const uint8_t *p1, size_t n1, const uint8_t *p2, size_t n2) {
    if (n1 != n2) return false;
    for (size_t i = 0; i < n1; i++) if (p1[i] != p2[i]) return false;
    return true;
}
"""


def _run_c(body: str) -> list[str]:
    if shutil.which("gcc") is None:
        pytest.skip("gcc not installed")
    with tempfile.TemporaryDirectory() as d:
        src, exe = Path(d, "t.c"), Path(d, "t")
        src.write_text(PRELUDE + "int main(void) {\n" + body + "return 0;\n}\n")
        c = subprocess.run(["gcc", "-std=gnu11", "-O0", "-Wall", "-Wno-unused", "-Wno-type-limits",
                            "-Wno-tautological-compare", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                            str(src), "-o", str(exe), "-lm"], capture_output=True, text=True)
        assert c.returncode == 0, c.stderr[-3000:]
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and "runtime error" not in r.stderr, r.stderr[-2000:]
        return r.stdout.split()


def test_translate_int_ops_compile_and_agree_with_python():
    rng = random.Random(7)
    body, want = [], []
    for bits, signed in [t for t in INT_TYPES if t[0] < 128]:
        T = int_ctype(bits, signed)
        for op in ["*", "/", "%", "<<", ">>", "&", "|", "^"]:
            for _ in range(10):
                kb, ks = (bits, signed)
                a, b = rand_val(rng, bits, signed), rand_val(rng, bits, signed)
                if op in ("<<", ">>"):
                    kb, ks = rng.choice([t for t in INT_TYPES if t[0] < 128])
                    b = wrap(rng.choice([0, 1, bits - 1, bits, bits + 3, rand_val(rng, kb, ks)]), kb, ks)
                if op in ("/", "%") and b == 0:
                    b = 1
                K = int_ctype(kb, ks)
                ctx = Ctx([("x", CInt(bits, signed)), ("y", CInt(kb, ks))])
                expr = ctx.c(dsl.Arith(op, dsl.Var("x"), dsl.Var("y")))
                fmt, cast = ("%lld", "long long") if signed else ("%llu", "unsigned long long")
                body.append(f'{{ {T} x = ({T}){a}LL; {K} y = ({K}){b}LL; '
                            f'printf("{fmt}\\n", ({cast})({expr})); }}')
                want.append(ref_arith(op, a, b, bits, signed))
    got = [int(x) for x in _run_c("\n".join(body))]
    assert got == want


def test_translate_literal_operands():
    ctx = Ctx([("x", CInt(8, False)), ("k", CInt(32, True))])
    exprs = {"1 << k": 1 << 5 & 0xFFFFFFFF, "x * 3": (200 * 3) & 0xFF, "(x as u64) * 3": 600, "200 / x": 1,
             "x & 0xf0 | 1": 0xC9 & 0xF0 | 1, "-7 / 2": -3, "-7 % 2": -1, "(k + 3) >> 1": 4}
    body = "".join(f'{{ uint8_t x = 200; int32_t k = 5; printf("%lld\\n", (long long)({ctx.c(parse_term(s))})); }}\n'
                   for s in exprs)
    assert [int(v) for v in _run_c(body)] == list(exprs.values())


def r32(x):
    return struct.unpack("f", struct.pack("f", x))[0]


def ref_f2i(x, bits, signed):
    if math.isnan(x):
        return 0
    lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
    if math.isinf(x):
        return hi if x > 0 else lo
    return max(lo, min(hi, int(x)))


def test_translate_floats_compile_and_agree_with_python():
    vals = [0.1, -2.5, 3.75, 1e10, -1e-3, 7.0]
    body, want = [], []
    for fb in (32, 64):
        T = "float" if fb == 32 else "double"
        rnd = r32 if fb == 32 else (lambda v: v)
        ctx = Ctx([("f", RFloat(fb)), ("g", RFloat(fb))])
        for a in vals:
            for b in vals:
                for op in "+-*/%":
                    expr = ctx.c(dsl.Arith(op, dsl.Var("f"), dsl.Var("g")))
                    body.append(f'{{ {T} f = {a!r}; {T} g = {b!r}; printf("%a\\n", (double)({expr})); }}')
                    x, y = rnd(a), rnd(b)
                    r = {"+": x + y, "-": x - y, "*": x * y, "/": x / y, "%": math.fmod(x, y)}[op]
                    want.append(rnd(r))
            lit = "0.1f32" if fb == 32 else "0.1"
            for s in [f"f == {lit}", f"f < {lit}", f"f * 2.0 >= {lit}"]:
                body.append(f'{{ {T} f = {a!r}; {T} g = 0; printf("%a\\n", (double)({ctx.c(parse_term(s))})); }}')
                x, l = rnd(a), rnd(0.1)
                want.append(float({"==": x == l, "<": x < l, ">=": rnd(x * 2.0) >= l}[s.split()[-2]]))
    specials = [float("nan"), float("inf"), float("-inf"), 1e20, -1e20, 3.7, -3.7, 255.9, 256.0, -0.5,
                2147483647.5, -2147483648.9, 9.3e18, 1.8e19, -9.3e18, 4294967296.0, 128.0, -129.0]
    for fb in (32, 64):
        T = "float" if fb == 32 else "double"
        for bits, signed in [(8, True), (8, False), (16, True), (32, True), (32, False), (64, True), (64, False)]:
            ctx = Ctx([("f", RFloat(fb))])
            expr = ctx.c(dsl.Cast(dsl.Var("f"), RInt(bits, signed)))
            for v in specials:
                lit = repr(v) if math.isfinite(v) else {"nan": "NAN", "inf": "INFINITY", "-inf": "-INFINITY"}[repr(v)]
                cast = "long long" if signed else "unsigned long long"
                body.append(f'{{ {T} f = {lit}; printf("%a\\n", (double)({cast})({expr})); }}')
                want.append(float(ref_f2i(r32(v) if fb == 32 else v, bits, signed)))
    got = [float.fromhex(x) if x not in ("nan", "-nan") else float("nan") for x in _run_c("\n".join(body))]
    assert len(got) == len(want)
    for g, w in zip(got, want):
        assert g == w or (math.isnan(g) and math.isnan(w)), (g, w)


def test_translate_chars_strings_enums_options():
    ctx = Ctx([("s", CPtr(I8, True)), ("q", CPtr(U8)), ("n", U64), ("b", I8), ("x", I32), ("p", CPtr(I32)),
               ("c", RChar())])
    cases = [
        ("CStr(s).len", 5), ("CStr(s) == StrN(q, 5)", 1), ("CStr(s) == StrN(q, 4)", 0), ("CStr(s) != StrN(q, n)", 1),
        ("b as char", 0xE9), ("CharOf(x)", 0x1F600), ("'a' < c", 1), ("c == 'z'", 1), ("c as u8", ord("z")),
        ("EnumOf(PgnCheck, b) == PgnCheck::Mate", 0), ("EnumOf(Color, x - 128506) == Color::Blue", 1),
        ("PgnCheck::Mate", -1), ("EnumOf(Color, 6) as i8", 6), ("EmptyVec.len", 0), ("false", 0),
        ("NullOr(p, *p).some", 1), ("NullOr(p, *p).val", 42), ("x * 2 >> 1 == x", 1),
    ]
    body = []
    for text, _ in cases:
        t = parse_term(text.replace(".len", "").replace(".some", "").replace(".val", ""), STRUCTS)
        expr = ctx.c(t) + (".len" if text.endswith(".len") else ".some" if text.endswith(".some")
                           else ".val" if text.endswith(".val") else "")
        body.append(f'printf("%lld\\n", (long long)({expr}));')
    pre = ('const int8_t s[] = "hello"; uint8_t q[] = "hello"; uint64_t n = 3; int8_t b = (int8_t)0xE9; '
           'int32_t x = 0x1F600; int32_t v = 42; int32_t *p = &v; uint32_t c = 122;\n')
    got = [int(v) for v in _run_c(pre + "\n".join(body))]
    assert got == [w for _, w in cases]
    assert any("0x10FFFF" in r for r in ctx.reqs)            # CharOf's side condition
    assert any("((int64_t)-1LL)" in r for r in ctx.reqs)     # EnumOf(PgnCheck, ..) membership
    assert translate_ext(parse_term("x + 1"), ctx) is None   # the core's job
    assert translate_ext(parse_term("x < 1"), ctx) is None
