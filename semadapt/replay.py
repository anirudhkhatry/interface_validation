"""Counterexample validation against the compiled C (plan M8, the note's Step 7).

Every counterexample of checks A–D comes from the symbolic C interpreter (`cfront.py`). Before
it is reported, the C executions it is about are re-run natively: the C source is compiled with
gcc (ASan/UBSan when available, `transport.render_c_harness`) and run on the witness inputs.
The claim of the counterexample is then re-evaluated with the *native* return values and
post-states in place of the interpreter's; only the mapping terms (alpha, beta, Obs) are
evaluated symbolically, under the witness model.

  confirmed = True    the native runs reproduce the claim (a refutation of the C program itself)
  confirmed = False   they do not: the interpreter and the compiled C disagree (a bug in the
                      checker's C model, or a sanitizer blind spot for undefined behaviour);
                      the verdict is kept and flagged, never dropped
  confirmed = None    not replayable: no gcc, the C does not compile standalone, a hybrid run
                      (D-cut: one call's result replaced), or an unsupported input shape

Also here: readable witnesses (`readable`: re-solve once for a small, non-zero model) and
witnesses as tests (`witness_inputs` / `witness_models`: confirmed counterexample inputs kept as
concrete C inputs, migrated through the frozen contract by the implementation loop).
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from typing import Callable

import z3

from . import deadline
from .cfront import CInputs, describe_c_input, field_region, make_c_inputs, run_c
from .engine import Outcome, run_concrete
from .types import CFunPtr, CInt, CPtr, CStruct, CVoid, leaf_paths
from .values import FunV, IntV, OpaqueV, PtrV, StructV, UnitV

ENABLED = os.environ.get("SEMADAPT_REPLAY", "1") != "0"    # native replay of failing findings
READABLE = os.environ.get("SEMADAPT_READABLE", "1") != "0"  # re-solve counterexamples for small models
READABLE_MS = 2000      # cap for one readable re-solve
SMALL = 100             # |x| <= SMALL for every scalar input and array cell
MAX_WITNESS_TESTS = 6   # per function, in the implementation loop


class Unreplayable(Exception):
    """The witness cannot be run natively (shape, compiler, ...)."""


@dataclass
class Witness:
    """What a counterexample claims about the C program, in replayable form.

    runs   : the C executions the claim is about, [(function, symbolic inputs of that copy)]
    claim  : claim(*native outcomes) -> z3 Bool over the model's symbols, the query's
             conclusion with the native outcomes in place of the interpreter's
    expect : "ret" (every run is defined) or "ub" (the single run is undefined)
    note   : why the witness is not replayable (claim is None)
    cuts   : per run, None or a D-cut (callee, occurrence k, replacement argument values or None):
             call #k of callee directly inside the run's function goes through a wrapper that
             reports its arguments and result (`captured`) and, with a replacement, calls the
             callee on those arguments instead"""
    model: object
    runs: list = field(default_factory=list)
    claim: Callable | None = None
    expect: str = "ret"
    note: str = ""
    cuts: list = field(default_factory=list)


# ----------------------------------------------------------- readable models


def _input_terms(inputs_list, N: int):
    """(term, guard, signed) for every scalar input and in-bound array cell of the copies."""
    out = []

    def scalar(v, guard=z3.BoolVal(True)):
        if isinstance(v, IntV):
            out.append((v.term, guard, v.signed))
        elif isinstance(v, StructV):
            for x in v.fields.values():
                scalar(x, guard)
    for inp in inputs_list:
        for v in inp.args.values():
            scalar(v)
        for key, info in inp.regions.items():
            for i in range(N):
                out.append((z3.Select(inp.mem[key], z3.BitVecVal(i, 64)),
                            z3.ULT(z3.BitVecVal(i, 64), info.size), info.elem.signed))
    return out


def readable(fs, mdl, inputs_list, N: int):
    """Re-solve a satisfied counterexample query `fs` for a readable model: every input small
    (|x| <= 10, else <= SMALL) and not all zero; failing that, only small. The constraints of the
    query are kept, so the new model is a counterexample of the same paths; if the re-solve
    fails or times out, the original model is kept. Never consults the check deadline (a found
    counterexample must not turn into a timeout)."""
    if not READABLE or mdl is None:
        return mdl
    try:
        terms = _input_terms(inputs_list, N)
        if not terms:
            return mdl
        def small(k):
            out = []
            for t, g, signed in terms:
                b = z3.BitVecVal(k, t.size())
                out.append(z3.Implies(g, z3.And(-b <= t, t <= b) if signed else z3.ULE(t, b)))
            return out
        nonzero = z3.Or([z3.And(g, t != 0) for t, g, _ in terms])
        for extra in ([*small(SMALL // 10), nonzero], [*small(SMALL), nonzero], small(SMALL)):
            ms = min(READABLE_MS, deadline.ms_left(READABLE_MS))
            if ms < 200:
                return mdl
            s = z3.Then("simplify", "propagate-values", "solve-eqs", "smt").solver()
            s.set("timeout", ms)
            s.add(*fs, *extra)
            if s.check() == z3.sat:
                return s.model()
    except (z3.Z3Exception, TypeError, AttributeError):
        pass
    return mdl


# ------------------------------------------------------------- native runs


class _Source:
    def __init__(self, source: str):
        self.source = source


class _HarnessProblem:
    """Just enough of `checker.Problem` for `transport.render_c_harness` (`source`: the C text to
    compile, when it differs from the interpreted program's)."""

    def __init__(self, prog, fname: str, N: int, loop_cap: int, source: str | None = None):
        self.prog = prog
        self.cprog = _Source(prog.source if source is None else source)
        self.cfn = prog[fname]
        self.inputs = make_c_inputs(self.cfn, N)
        self.loop_cap = loop_cap
        self._cache = {}

    def run_c_on(self, model):
        if id(model) not in self._cache:
            self._cache[id(model)] = (model, run_concrete(lambda ctx: run_c(self.prog, self.inputs, ctx), model,
                                                          loop_cap=self.loop_cap * 4))
        return self._cache[id(model)][1]


class _Renamed:
    """A model of copy `tag`'s symbols, seen through the untagged symbols of the harness."""

    def __init__(self, model, consts: list, funs: list):
        self.model, self.consts, self.funs = model, consts, funs

    def eval(self, e, model_completion=False):
        if self.consts:
            e = z3.substitute(e, *self.consts)
        if self.funs:
            e = z3.substitute_funs(e, *self.funs)
        return self.model.eval(e, model_completion=model_completion)


def _pairs(base: CInputs, side: CInputs):
    """Substitution untagged symbol -> the copy's symbol, for every input of the function."""
    consts, funs = [], []

    def val(b, s):
        if isinstance(b, IntV):
            consts.append((b.term, s.term))
        elif isinstance(b, StructV):
            for k in b.fields:
                val(b.fields[k], s.fields[k])
        elif isinstance(b, PtrV):
            consts.append((b.null, s.null))
        elif isinstance(b, OpaqueV):
            consts.append((b.term, s.term))
        elif isinstance(b, FunV):
            if not isinstance(s, FunV):
                raise Unreplayable(f"callback {type(s).__name__}")
            xs = [z3.Var(i, b.decl.domain(i)) for i in range(b.decl.arity())]
            funs.append((b.decl, s.decl(*xs)))
        else:
            raise Unreplayable(f"input of kind {type(b).__name__}")
    for n in base.args:
        val(base.args[n], side.args[n])
    for k, info in base.regions.items():
        consts.append((info.size, side.regions[k].size))
        consts.append((base.mem[k], side.mem[k]))
    consts = [(a, b) for a, b in consts if not a.eq(b)]
    funs = [(a, b) for a, b in funs if not z3.eq(a(*[z3.Var(i, a.domain(i)) for i in range(a.arity())]), b)]
    return consts, funs


_HARNESS_CACHE: dict = {}


def gcc_available() -> bool:
    return shutil.which("gcc") is not None


def native(prog, fname: str, inputs: CInputs, model, N: int, loop_cap: int, include_dirs=(), cut=None):
    """Run `fname` natively on copy `inputs` under `model`: (native result dict, harness text).
    The result has the shape of `transport.run_c_oracle` ({"ret", "post"}, ret == "ub" with
    the sanitizer's stderr when the run fails). `cut`: see `Witness.cuts`."""
    from .transport import render_c_harness, run_c_harness
    source = None if cut is None else cut_source(prog, fname, *cut, model)
    hp = _HarnessProblem(prog, fname, N, loop_cap, source)
    consts, funs = _pairs(hp.inputs, inputs)
    view = _Renamed(model, consts, funs)
    try:
        src = render_c_harness(hp, view)
    except (TypeError, KeyError, AttributeError, z3.Z3Exception) as e:
        raise Unreplayable(f"harness: {type(e).__name__}: {e}")
    if src not in _HARNESS_CACHE:
        try:
            _HARNESS_CACHE[src] = run_c_harness(src, include_dirs)
        except RuntimeError as e:   # gcc failed: the C source does not compile standalone
            raise Unreplayable("gcc failed: " + _first_error(str(e)))
        except OSError as e:
            raise Unreplayable(f"cannot run the harness: {e}")
    return _HARNESS_CACHE[src], src


def _first_error(text: str) -> str:
    for line in text.splitlines():
        if "error" in line:
            return line.strip()[:200]
    return ""


# ------------------------------------------------------------ D-cut runs


def _c_lit(v, t) -> str:
    from .transport import _c_lit as lit, _c_struct_lit
    return _c_struct_lit(v, t) if isinstance(t, CStruct) else lit(v, t)


def _body_end(source: str, line: int) -> int:
    """1-based line of the `}` closing the function defined at `line` (comments, strings skipped)."""
    lines = source.split("\n")
    text = "\n".join(lines[line - 1:])
    depth, i, n = 0, 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            i = text.find("\n", i)
            i = n if i < 0 else i
            continue
        if text.startswith("/*", i):
            i = text.find("*/", i + 2)
            i = n if i < 0 else i + 2
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return line + text.count("\n", 0, i)
        i += 1
    raise Unreplayable("end of the function body not found")


def cut_source(prog, ep: str, callee: str, k: int, replacement, model) -> str:
    """The C source with call #k of `callee` inside `ep` routed through `callee__cut`, which
    prints the call's arguments and result (as `mem cut!arg<i>[.field]` / `mem cut!ret` lines)
    and, given `replacement` (the callee's symbolic arguments of the alternative transition,
    concretized under `model`), calls the callee on those instead."""
    from .values import concretize
    fn, cf = prog[ep], prog[callee]
    if not fn.line or any(not isinstance(t, (CInt, CStruct)) for _, t in cf.params) or \
            not isinstance(cf.ret, (CInt, CStruct, CVoid)):
        raise Unreplayable(f"cut of {callee}: parameters or result outside int / struct")
    src = prog.source.split("\n")
    end = _body_end(prog.source, fn.line)
    params = ", ".join(f"{t} p{i}" for i, (_, t) in enumerate(cf.params)) or "void"
    proto = f"{cf.ret} {callee}__cut({params});"
    alt = [_c_lit(concretize(v, model), t) for v, (_, t) in zip(replacement, cf.params)] if replacement else None
    body = ["static int cut__seen;", f"{cf.ret} {callee}__cut({params}) {{", "    int k = cut__seen++;"]
    for i, (_, t) in enumerate(cf.params):
        body.append(f"    {t} a{i} = k == {k} ? {alt[i] if alt else f'p{i}'} : p{i};")
    call = f"{callee}({', '.join(f'a{i}' for i in range(len(cf.params)))})"
    body.append(f"    {call};" if isinstance(cf.ret, CVoid) else f"    {cf.ret} v = {call};")
    prints = []
    for i, (_, t) in enumerate(cf.params):
        prints += _print_leaves(f"cut!arg{i}", f"a{i}", t)
    if not isinstance(cf.ret, CVoid):
        prints += _print_leaves("cut!ret", "v", cf.ret)
    body.append(f"    if (k == {k}) {{")
    body += ["        " + p for p in prints]
    body.append("    }")
    body.append("    return;" if isinstance(cf.ret, CVoid) else "    return v;")
    body.append("}")
    out = (src[:fn.line - 1] + [proto, f"#define {callee}(...) {callee}__cut(__VA_ARGS__)"] +
           src[fn.line - 1:end] + [f"#undef {callee}"] + src[end:] + ["#include <stdio.h>", *body])
    return "\n".join(out)


def _print_leaves(key: str, expr: str, t) -> list:
    out = []
    leaves = [((), t)] if isinstance(t, CInt) else leaf_paths(t)
    for path, leaf in leaves:
        fmt, cast = ("%lld", "long long") if leaf.signed else ("%llu", "unsigned long long")
        acc = expr + "".join(f".{p}" for p in path)
        out.append(f'printf("mem {key}{"".join("." + p for p in path)} {fmt}\\n", ({cast}){acc});')
    return out


def captured(fn, out: Outcome):
    """(argument values, result) of the cut call, as reported by the native wrapper."""
    c = out.cut

    def value(key, t):
        if isinstance(t, CInt):
            return IntV(z3.BitVecVal(c[key][0], t.bits), t.bits, t.signed)
        if isinstance(t, CStruct):
            return StructV(t.name, {n: value(f"{key}.{n}", ft) for n, ft in t.fields})
        return UnitV()
    if "cut!ret" not in c and not any(k.startswith("cut!") for k in c):
        raise Unreplayable("the native run did not reach the cut call")
    return [value(f"cut!arg{i}", t) for i, (_, t) in enumerate(fn.params)], value("cut!ret", fn.ret)


def native_outcome(fn, inputs: CInputs, res: dict) -> Outcome:
    """The native result as an interpreter Outcome over copy `inputs`: constant return value,
    post-state = pre-state arrays with the natively observed cells stored."""
    t = fn.ret
    r = res["ret"]
    if isinstance(t, CInt):
        ret = IntV(z3.BitVecVal(r, t.bits), t.bits, t.signed)
    elif isinstance(t, CStruct):
        def build(st, path):
            fs = {}
            for n, ft in st.fields:
                fs[n] = build(ft, path + (n,)) if isinstance(ft, CStruct) else \
                    IntV(z3.BitVecVal(r[".".join(path + (n,))], ft.bits), ft.bits, ft.signed)
            return StructV(st.name, fs)
        ret = build(t, ())
    elif isinstance(t, CVoid):
        ret = UnitV()
    else:
        raise Unreplayable(f"return type {t}")
    post = dict(inputs.mem)
    cut = {}
    for key, cells in res["post"].items():
        if key.startswith("cut!"):
            cut[key] = cells
            continue
        if key not in post:
            continue
        arr = post[key]
        bits = inputs.regions[key].elem.bits
        for i, v in enumerate(cells):
            arr = z3.Store(arr, z3.BitVecVal(i, 64), z3.BitVecVal(v, bits))
        post[key] = arr
    out = Outcome("ret", ret, post=post)
    out.cut = cut
    return out


# ---------------------------------------------------------------- confirm


def _sanitized() -> bool:
    from . import transport
    return bool(transport._SANITIZE)


def confirm(cx, f) -> None:
    """Replay one failing finding natively; sets `f.confirmed` and `f.replay`."""
    w = getattr(f, "witness", None)
    if w is None or f.confirmed is not None or f.replay:
        return
    if w.claim is None:
        f.replay = w.note or "not replayable"
        return
    if w.runs and not gcc_available():
        f.replay = "not replayed: gcc not found"
        return
    try:
        incs = _include_dirs(cx.project.root)
        cuts = w.cuts or [None] * len(w.runs)
        results = [native(cx.prog, fname, inp, w.model, cx.N, cx.loop_cap, incs, cut)
                   for (fname, inp), cut in zip(w.runs, cuts)]
    except Unreplayable as e:
        f.replay = f"not replayed: {e}"
        return
    shown = "; ".join(_show_native(fname, r) for (fname, _), (r, _) in zip(w.runs, results))
    if w.expect == "ub":
        res = results[0][0]
        if res["ret"] == "ub":
            f.confirmed = True
            f.replay = "natively confirmed: " + _sanitizer_line(res.get("stderr", ""))
        elif not _sanitized():
            f.replay = "not replayed: no sanitizers, so undefined behaviour cannot be observed natively"
        else:
            f.confirmed = False
            f.replay = (f"NOT reproduced natively ({shown}): the compiled C shows no undefined behaviour "
                        "under ASan/UBSan (interpreter bug, or a sanitizer blind spot)")
        return
    bad = [(fname, r) for (fname, _), (r, _) in zip(w.runs, results) if r["ret"] == "ub"]
    if bad:
        f.confirmed = False
        f.replay = (f"NOT reproduced natively: {bad[0][0]} is undefined on the witness ("
                    f"{_sanitizer_line(bad[0][1].get('stderr', ''))}) but the interpreter ran it (interpreter bug)")
        return
    try:
        outs = [native_outcome(cx.prog[fname], inp, r) for (fname, inp), (r, _) in zip(w.runs, results)]
        holds = z3.is_true(w.model.eval(w.claim(*outs), model_completion=True))
    except (Unreplayable, TypeError, KeyError, ValueError, AttributeError, z3.Z3Exception) as e:
        f.replay = f"not replayed: {type(e).__name__}: {e}"
        return
    f.confirmed = holds
    if not w.runs:
        f.replay = ("confirmed by evaluation (a property of the mapping alone, no C execution involved)" if holds
                    else "NOT reproduced by evaluation of the mapping (checker bug)")
        return
    f.replay = (f"natively confirmed ({shown})" if holds else
                f"NOT reproduced natively ({shown}): the compiled C disagrees with the interpreter (interpreter bug)")


def _include_dirs(root) -> list:
    """The project directory and every directory below it that holds a header."""
    from pathlib import Path
    root = Path(root)
    return [str(root)] + sorted({str(h.parent) for h in root.rglob("*.h") if h.parent != root})


def _show_native(fname, r) -> str:
    post = ", ".join(f"{k}={v}" for k, v in r.get("post", {}).items())
    return f"{fname} -> ret {r['ret']}" + (f", post {post}" if post else "")


def _sanitizer_line(stderr: str) -> str:
    for line in stderr.splitlines():
        if "ERROR:" in line or "runtime error" in line:
            return line.strip()[:200]
    return (stderr.strip().splitlines() or ["non-zero exit"])[0][:200]


def confirm_all(cx, findings) -> None:
    """Replay every failing finding that carries a witness (cached findings are replayed once)."""
    if not ENABLED:
        return
    for f in findings:
        if not f.ok:
            try:
                confirm(cx, f)
            except Exception as e:   # replay only adds information: never let it break a check run
                f.replay = f"not replayed: {type(e).__name__}: {e}"


# --------------------------------------------------------- witnesses as tests


def witness_inputs(w: Witness) -> list:
    """Concrete C inputs of the witness's runs: [{"function": f, "inputs": {param: value}}]
    (ints, int lists, lists of struct dicts, "NULL", "ctx#N"); runs with callbacks are left out."""
    out = []
    for fname, inp in w.runs:
        if any(isinstance(t, CFunPtr) for _, t in inp.fn.params):
            continue
        try:
            vals = {n: describe_c_input(inp, n, w.model) for n, _ in inp.fn.params}
        except (TypeError, KeyError, z3.Z3Exception):
            continue
        out.append({"function": fname, "inputs": vals})
    return out


def model_from_concrete(inputs: CInputs, values: dict):
    """A z3 model of the (untagged) symbolic inputs `inputs` with the concrete `values`."""
    cs = []

    def scalar(v, x):
        if isinstance(v, IntV):
            cs.append(v.term == z3.BitVecVal(x, v.bits))
        elif isinstance(v, StructV):
            for k, y in v.fields.items():
                scalar(y, x[k])
        else:
            raise Unreplayable(type(v).__name__)
    fn = inputs.fn
    for n, t in fn.params:
        v, x = inputs.args[n], values[n]
        if isinstance(t, (CInt, CStruct)):
            scalar(v, x)
        elif isinstance(t, CPtr) and isinstance(t.elem, CVoid):
            cs.append(v.term == z3.BitVecVal(int(str(x).split("#", 1)[1]), 64))
        elif isinstance(t, CPtr) and isinstance(t.elem, (CInt, CStruct)):
            if x == "NULL":
                cs.append(v.null)
                continue
            cs.append(z3.Not(v.null))
            if isinstance(t.elem, CInt):
                info = inputs.regions[n]
                cs.append(info.size == len(x))
                cs += [z3.Select(inputs.mem[n], i) == z3.BitVecVal(y, info.elem.bits) for i, y in enumerate(x)]
            else:
                for path, leaf in leaf_paths(t.elem):
                    key = field_region(n, path)
                    cs.append(inputs.regions[key].size == len(x))
                    for i, item in enumerate(x):
                        for p in path:
                            item = item[p]
                        cs.append(z3.Select(inputs.mem[key], i) == z3.BitVecVal(item, leaf.bits))
        else:
            raise Unreplayable(f"parameter type {t}")
    s = z3.Solver()
    s.add(*cs)
    if s.check() != z3.sat:
        raise Unreplayable("inconsistent concrete inputs")
    return s.model()


def witness_models(state, problem, fname: str) -> list:
    """(model over `problem.inputs`, description) for every natively confirmed counterexample
    input of `fname` stored in the state: inputs that refuted an earlier (rejected) proposal."""
    out, seen = [], set()
    for c in state.counterexamples:
        if not getattr(c, "confirmed", None):
            continue
        for w in getattr(c, "witnesses", None) or []:
            if w.get("function") != fname:
                continue
            key = repr(sorted(w["inputs"].items()))
            if key in seen:
                continue
            seen.add(key)
            try:
                m = model_from_concrete(problem.inputs, w["inputs"])
            except (Unreplayable, KeyError, TypeError, ValueError, IndexError):
                continue
            out.append((m, f"witness of {c.id} (check {c.check}, round {c.round}) that refuted a rejected "
                           f"proposal: {c.obligation}"))
            if len(out) >= MAX_WITNESS_TESTS:
                return out
    return out
