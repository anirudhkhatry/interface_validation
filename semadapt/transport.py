"""Correct-by-construction test transport through a contract.

A source test t_C (a z3 model over the C inputs) is transported through the *intended*
adapter M: the Rust inputs are alpha(t_C) and the Rust oracle is gamma(t_C, F_C(t_C)),
computed from the C execution — the target oracle is never guessed independently.

Two executable artefacts are produced:
  * a `#[cfg(test)]` module appended to the Rust source, run with `rustc --test`;
  * a native C harness that runs the original C function on t_C (with sanitizers when
    available), validating the interpreter-computed oracle against real C execution.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field

import z3

from .checker import Problem, concretize_int
from .dsl import Adapter
from .cfront import field_region, region_size
from .types import (CFunPtr, CInt, CPtr, CStruct, CVoid, RBool, RClosure, RInt, ROption, RRange, RRef,
                    RResult, RSlice, RStruct, RTuple, RUnit, RVec, leaf_paths, strip_ref)
from .values import ClosureV, IntV, StructV, concretize


@dataclass
class RustTest:
    name: str
    desc: str
    inputs: dict              # rust param -> concrete value (closures: ('Closure', table, default))
    expected_ret: object
    expected_post: dict       # &mut param -> concrete value
    model: object = None
    c_result: dict = field(default_factory=dict)


# ------------------------------------------------------------- transport


def _closure_table(problem: Problem, clo: ClosureV, model, c_out):
    """Concrete closure λx. f(x, ctx) on every point the C execution called f at."""
    decl, ctx = clo.uf
    tok = model.eval(ctx, model_completion=True)
    table = {}
    for _, args in getattr(c_out, "calls", []):
        x = args[0]
        xv = concretize(x, model)
        y = model.eval(decl(z3.BitVecVal(xv, decl.domain(0).size()), tok), model_completion=True)
        table[xv] = concretize(IntV(y, clo.ret_bits, True), model)
    return ("Closure", table, 0)


def transport(problem: Problem, adapter: Adapter, model, name: str = "t", desc: str = "") -> RustTest | None:
    """t_R = M(t_C). Returns None if t_C is not a defined C execution inside D."""
    if not z3.is_true(model.eval(problem.domain(adapter.domain), model_completion=True)):
        return None
    cp = problem.run_c_on(model)
    if cp.outcome.kind != "ret":
        return None
    vals, _ = problem.alpha_values(adapter)
    inputs = {}
    for (pname, _), v in zip(problem.rsig.params, vals):
        inputs[pname] = _closure_table(problem, v, model, cp.outcome) if isinstance(v, ClosureV) else concretize(v, model)
    g_ret, g_post, _, _ = problem.gamma(adapter, cp.outcome)
    return RustTest(name, desc, inputs, concretize(g_ret, model),
                    {k: concretize(v, model) for k, v in g_post.items()}, model,
                    interpreter_oracle(problem, model))


# ------------------------------------------------------------ Rust side


def rust_lit(v, t) -> str:
    t = strip_ref(t) if not (isinstance(t, RRef) and isinstance(t.inner, RVec)) else t
    if isinstance(t, RInt):
        return f"{v}{t}"
    if isinstance(t, RBool):
        return "true" if v else "false"
    if isinstance(t, RUnit):
        return "()"
    if isinstance(t, ROption):
        if v[0] == "None":
            return "None"
        inner = rust_lit(v[1], t.inner)
        return f"Some(&{inner})" if isinstance(t.inner, RRef) else f"Some({inner})"
    if isinstance(t, RResult):
        return f"Ok({rust_lit(v[1], t.ok)})" if v[0] == "Ok" else f"Err({rust_lit(v[1], t.err)})"
    if isinstance(t, RTuple):
        return "(" + ", ".join(rust_lit(x, it) for x, it in zip(v, t.items)) + ("," if len(t.items) == 1 else "") + ")"
    if isinstance(t, RRange):
        return f"{rust_lit(v[1], t.elem)}..{rust_lit(v[2], t.elem)}"
    if isinstance(t, (RSlice, RVec)) or (isinstance(t, RRef) and isinstance(t.inner, RVec)):
        elem = t.elem if isinstance(t, (RSlice, RVec)) else t.inner.elem
        items = v["vec"] if isinstance(v, dict) else v
        return "vec![" + ", ".join(rust_lit(x, elem) for x in items) + "]"
    if isinstance(t, RStruct):
        return f"{t.name} {{ " + ", ".join(f"{n}: {rust_lit(v[n], ft)}" for n, ft in t.fields) + " }"
    if isinstance(t, RClosure):
        _, table, default = v
        p, r = t.params[0], t.ret
        arms = "".join(f"{rust_lit(k, p)} => {rust_lit(val, r)}, " for k, val in sorted(table.items()))
        return f"|x: {p}| -> {r} {{ match x {{ {arms}_ => {rust_lit(default, r)} }} }}"
    raise TypeError(f"cannot render {v!r} at Rust type {t}")


def render_rust_test(problem: Problem, test: RustTest) -> str:
    rsig = problem.rsig
    lines = [f"    #[test]", f"    fn {test.name}() {{"]
    if test.desc:
        lines.append(f"        // {test.desc}")
    args = []
    for pname, t in rsig.params:
        v = test.inputs[pname]
        var = f"v_{pname}"
        if isinstance(t, RSlice):
            mut = "mut " if t.mut else ""
            lines.append(f"        let {mut}{var}: Vec<{t.elem}> = {rust_lit(v, t)};")
            args.append(f"&mut {var}" if t.mut else f"&{var}")
        elif isinstance(t, RRef) and isinstance(t.inner, RVec):
            elem = t.inner.elem
            cap = v.get("cap") if isinstance(v, dict) else None
            items = v["vec"] if isinstance(v, dict) else v
            if cap is not None:
                lines.append(f"        let mut {var}: Vec<{elem}> = Vec::with_capacity({cap});")
                lines.append(f"        {var}.extend_from_slice(&{rust_lit(items, RVec(elem))});")
            else:
                lines.append(f"        let mut {var}: Vec<{elem}> = {rust_lit(items, RVec(elem))};")
            args.append(f"&mut {var}" if t.mut else f"&{var}")
        elif isinstance(t, RRef) and t.mut:
            lines.append(f"        let mut {var}: {t.inner} = {rust_lit(v, t.inner)};")
            args.append(f"&mut {var}")
        elif isinstance(t, RRef):
            args.append(f"&{rust_lit(v, t.inner)}")
        else:
            args.append(rust_lit(v, t))
    call = f"{rsig.name}({', '.join(args)})"
    if isinstance(rsig.ret, RUnit):
        lines.append(f"        {call};")
    else:
        lines.append(f"        let r: {rsig.ret} = {call};")
        lines.append(f"        assert_eq!(r, {rust_lit(test.expected_ret, rsig.ret)});")
    for pname, ev in test.expected_post.items():
        t = dict(rsig.params)[pname]
        if isinstance(t, RSlice) or (isinstance(t, RRef) and isinstance(t.inner, RVec)):
            elem = t.elem if isinstance(t, RSlice) else t.inner.elem
            lines.append(f"        let e_{pname}: Vec<{elem}> = {rust_lit(ev, RVec(elem))};")
        else:
            inner = t.inner if isinstance(t, RRef) else t
            lines.append(f"        let e_{pname}: {inner} = {rust_lit(ev, inner)};")
        lines.append(f"        assert_eq!(v_{pname}, e_{pname});")
    lines.append("    }")
    return "\n".join(lines)


def render_struct_defs(structs: dict) -> str:
    """Rust definitions for the given RStructs (name -> RStruct), deriving what tests need."""
    out = []
    for st in structs.values():
        if not hasattr(st, "fields"):         # fieldless enums
            from .syntax import print_struct_decls
            out.append(print_struct_decls({st.name: st}) + "\n")
            continue
        fields = "".join(f"    {n}: {t},\n" for n, t in st.fields)
        out.append(f"#[derive(Debug, Clone, Copy, PartialEq, Eq)]\nstruct {st.name} {{\n{fields}}}\n")
    return "\n".join(out)


def render_rust_module(problem: Problem, tests: list[RustTest]) -> str:
    body = "\n\n".join(render_rust_test(problem, t) for t in tests)
    return f"\n#[cfg(test)]\n#[allow(unused_mut, unused_parens)]\nmod transported {{\n    use super::*;\n\n{body}\n}}\n"


def run_rust_tests(rust_source: str, module: str, timeout: int = 120) -> dict:
    """Compile `rust_source + module` with rustc --test and run it; returns {test name: passed}."""
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "lib.rs")
        with open(src, "w") as f:
            f.write("#![allow(dead_code, unused_variables)]\n" + rust_source + module)
        exe = os.path.join(d, "tests")
        c = subprocess.run(["rustc", "--edition", "2021", "--test", "-C", "overflow-checks=on",
                            "-o", exe, src], capture_output=True, text=True, timeout=timeout)
        if c.returncode != 0:
            raise RuntimeError("rustc failed:\n" + c.stderr)
        r = subprocess.run([exe, "--test-threads=1"], capture_output=True, text=True, timeout=timeout)
    results = {}
    for m in re.finditer(r"^test transported::(\w+) \.\.\. (ok|FAILED)", r.stdout, re.M):
        results[m.group(1)] = m.group(2) == "ok"
    return results


# --------------------------------------------------------------- C side


def interpreter_oracle(problem: Problem, model) -> dict:
    """The interpreter's concrete C result: return value and post-state of each region."""
    cp = problem.run_c_on(model)
    out = {"ret": None, "post": {}}
    if cp.outcome.kind != "ret":
        out["ret"] = cp.outcome.kind
        return out
    v = cp.outcome.value
    if isinstance(v, IntV):
        out["ret"] = concretize(v, model)
    elif isinstance(v, StructV):
        out["ret"] = _flat(concretize(v, model))
    for name, t in problem.cfn.params:
        if not (isinstance(t, CPtr) and isinstance(t.elem, (CInt, CStruct))) or z3.is_true(
                model.eval(problem.inputs.args[name].null, model_completion=True)):
            continue
        size = model.eval(region_size(problem.inputs.regions, name), model_completion=True).as_long()
        for path, leaf in leaf_paths(t.elem):
            if not isinstance(leaf, CInt):   # pointer fields (M5): no concrete value to compare
                continue
            key = field_region(name, path)
            out["post"][key] = [concretize_int(z3.Select(cp.outcome.post[key], i), model, leaf) for i in range(size)]
    return out


def _flat(d: dict, prefix: str = "") -> dict:
    """{'age': 1, 'inner': {'x': 2}} -> {'age': 1, 'inner.x': 2} (struct metadata dropped)."""
    out = {}
    for k, v in d.items():
        if k == "__struct__":
            continue
        if isinstance(v, dict):
            out.update(_flat(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def _c_struct_lit(v: dict, t: CStruct) -> str:
    parts = []
    for n, ft in t.fields:
        parts.append(f".{n} = " + (_c_struct_lit(v[n], ft) if isinstance(ft, CStruct) else _c_lit(v[n], ft)))
    return f"({t}){{{', '.join(parts)}}}"


def _c_lit(v: int, t: CInt) -> str:
    return f"({t})({v}LL)" if v < 0 else f"({t})({v}ULL)"


def render_c_harness(problem: Problem, model) -> str:
    fn = problem.cfn
    cp = problem.run_c_on(model)
    pre, setup, args, prints, frees = [], [], [], [], []
    for name, t in fn.params:
        v = problem.inputs.args[name]
        if isinstance(t, CInt):
            args.append(_c_lit(concretize(v, model), t))
        elif isinstance(t, CStruct):
            args.append(_c_struct_lit(concretize(v, model), t))
        elif isinstance(t, CPtr) and isinstance(t.elem, CStruct):
            if z3.is_true(model.eval(v.null, model_completion=True)):
                args.append("NULL")
                continue
            size = model.eval(region_size(problem.inputs.regions, name), model_completion=True).as_long()
            et = t.elem
            setup.append(f"    {et} *buf_{name} = calloc({size}, sizeof({et}));")   # exact: ASan sees overruns
            for path, leaf in leaf_paths(et):
                key, acc = field_region(name, path), ".".join(path)
                for i in range(size):
                    val = concretize_int(z3.Select(problem.inputs.mem[key], i), model, leaf)
                    setup.append(f"    buf_{name}[{i}].{acc} = {_c_lit(val, leaf)};")
                fmt, cast = ("%lld", "long long") if leaf.signed else ("%llu", "unsigned long long")
                prints.append(f'    printf("mem {key}"); for (int i = 0; i < {size}; ++i) printf(" {fmt}", ({cast})buf_{name}[i].{acc}); printf("\\n");')
            args.append(f"buf_{name}")
            frees.append(f"    free(buf_{name});")
        elif isinstance(t, CPtr) and isinstance(t.elem, CVoid):
            tok = model.eval(v.term, model_completion=True).as_long()
            setup.append(f"    long tok_{name} = {_c_lit(tok if tok < 2 ** 63 else tok - 2 ** 64, CInt(64, True))};")
            args.append(f"(void *)&tok_{name}")
        elif isinstance(t, CPtr) and isinstance(t.elem, CInt):
            if z3.is_true(model.eval(v.null, model_completion=True)):
                args.append("NULL")
                continue
            size = model.eval(problem.inputs.regions[name].size, model_completion=True).as_long()
            et = t.elem
            setup.append(f"    {et} *buf_{name} = malloc({size} * sizeof({et}));")
            for i in range(size):
                setup.append(f"    buf_{name}[{i}] = {_c_lit(concretize_int(z3.Select(problem.inputs.mem[name], i), model, et), et)};")
            args.append(f"buf_{name}")
            frees.append(f"    free(buf_{name});")
            fmt, cast = ("%lld", "long long") if et.signed else ("%llu", "unsigned long long")
            prints.append(f'    printf("mem {name}"); for (int i = 0; i < {size}; ++i) printf(" {fmt}", ({cast})buf_{name}[i]); printf("\\n");')
        elif isinstance(t, CFunPtr):
            decl = v.decl
            ctx_params = [n for n, ct in fn.params if isinstance(ct, CPtr) and isinstance(ct.elem, CVoid)]
            body = []
            for _, cargs in [c for c in getattr(cp.outcome, "calls", []) if c[0] == name]:
                terms = [a.term for a in cargs]
                xs = [model.eval(a, model_completion=True) for a in terms]
                y = model.eval(decl(*xs), model_completion=True).as_long()
                y = y - (1 << t.ret.bits) if t.ret.signed and y >= 1 << (t.ret.bits - 1) else y
                conds = []
                for i, (pt, xv) in enumerate(zip(t.params, xs)):
                    n = xv.as_long()
                    if isinstance(pt, CPtr):
                        n = n - 2 ** 64 if n >= 2 ** 63 else n
                        conds.append(f"*(long *)p{i} == {n}LL")
                    else:
                        n = n - (1 << pt.bits) if pt.signed and n >= 1 << (pt.bits - 1) else n
                        conds.append(f"p{i} == {_c_lit(n, pt)}")
                body.append(f"    if ({' && '.join(conds) or '1'}) return {_c_lit(y, t.ret)};")
            params = ", ".join(f"{'void *' if isinstance(pt, CPtr) else str(pt) + ' '}p{i}" for i, pt in enumerate(t.params))
            pre.append(f"static {t.ret} cb_{name}({params}) {{\n" + "\n".join(dict.fromkeys(body)) +
                       f"\n    return 0;\n}}")
            args.append(f"cb_{name}")
            del ctx_params
    call = f"{fn.name}({', '.join(args)})"
    if isinstance(fn.ret, CInt):
        fmt, cast = ("%lld", "long long") if fn.ret.signed else ("%llu", "unsigned long long")
        callline = f'    {fn.ret} r = {call};\n    printf("ret {fmt}\\n", ({cast})r);'
    elif isinstance(fn.ret, CStruct):
        outs = []
        for path, leaf in leaf_paths(fn.ret):
            acc = ".".join(path)
            fmt, cast = ("%lld", "long long") if leaf.signed else ("%llu", "unsigned long long")
            outs.append(f'    printf("retf {acc} {fmt}\\n", ({cast})r.{acc});')
        callline = f"    {fn.ret} r = {call};\n" + "\n".join(outs)
    else:
        callline = f"    {call};\n    printf(\"ret void\\n\");"
    # the standard headers behind cfront.PRELUDE's typedefs (sources excerpted without their includes)
    return ("#include <stdio.h>\n#include <stdlib.h>\n#include <stddef.h>\n#include <stdint.h>\n#include <stdbool.h>\n"
            "#include <assert.h>\n#include <string.h>\n"
            "#include <limits.h>\n#include <string.h>\n#include <sys/types.h>\n" + problem.cprog.source + "\n\n"
            + "\n\n".join(pre) + "\n\nint main(void) {\n" + "\n".join(setup) + "\n" + callline + "\n"
            + "\n".join(prints + frees) + "\n    return 0;\n}\n")


_SANITIZE: list | None = None


def _gcc_flags(d) -> list:
    global _SANITIZE
    if _SANITIZE is None:
        probe = os.path.join(d, "probe.c")
        with open(probe, "w") as f:
            f.write("int main(void){return 0;}\n")
        ok = subprocess.run(["gcc", "-fsanitize=undefined,address", probe, "-o", os.path.join(d, "probe")],
                            capture_output=True).returncode == 0
        if ok:
            ok = subprocess.run([os.path.join(d, "probe")], capture_output=True).returncode == 0
        _SANITIZE = ["-fsanitize=undefined,address", "-fno-sanitize-recover=all"] if ok else []
    return _SANITIZE


def run_c_oracle(problem: Problem, model) -> dict:
    """Compile and run the native C harness; returns the same shape as interpreter_oracle."""
    return run_c_harness(render_c_harness(problem, model))


def run_c_harness(source: str, include_dirs=()) -> dict:
    """Compile and run a harness from `render_c_harness` (with sanitizers when available);
    `include_dirs` are searched for the project's own headers."""
    with tempfile.TemporaryDirectory() as d:
        src, exe = os.path.join(d, "h.c"), os.path.join(d, "h")
        with open(src, "w") as f:
            f.write(source)
        incs = [f"-I{i}" for i in include_dirs]
        c = subprocess.run(["gcc", "-O0", "-w", *_gcc_flags(d), *incs, src, "-o", exe], capture_output=True, text=True)
        if c.returncode != 0:
            raise RuntimeError("gcc failed:\n" + c.stderr)
        r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        return {"ret": "ub", "post": {}, "stderr": r.stderr}
    out = {"ret": None, "post": {}}
    for line in r.stdout.splitlines():
        parts = line.split()
        if parts[0] == "ret":
            out["ret"] = None if parts[1] == "void" else int(parts[1])
        elif parts[0] == "retf":
            out["ret"] = out["ret"] if isinstance(out["ret"], dict) else {}
            out["ret"][parts[1]] = int(parts[2])
        elif parts[0] == "mem":
            out["post"][parts[1]] = [int(x) for x in parts[2:]]
    return out


def oracle_agrees(problem: Problem, model) -> bool:
    return run_c_oracle(problem, model) == interpreter_oracle(problem, model)


def transport_tests(problem: Problem, adapter: Adapter, source_tests) -> list[RustTest]:
    out = []
    for i, st in enumerate(source_tests):
        t = transport(problem, adapter, st.model, f"t_{i}", st.mutation)
        if t is not None:
            out.append(t)
    return out
