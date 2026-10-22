"""Mutation-guided test generation and migration (README-2 phase 4, execution step 7).

Source functions are mutated at the C AST level; for each mutant a source/source product
(original and mutant run on the *same* symbolic inputs, under D) yields an input on which
they differ. The original's concrete outcome on that input is the expected value, and the
test is migrated mechanically through the contract:

    assert f_t(alpha(x)) == beta(x, f_s(x))

No target code is involved in generating the tests.
"""
from __future__ import annotations

import copy
import dataclasses
from dataclasses import dataclass, field

import z3
from pycparser import c_ast

from . import dsl
from .cfront import CProgram, CUnsupported, _parse_int_const, run_c
from .checker import Problem
from .engine import explore
from .transport import RustTest, interpreter_oracle, transport
from .values import u64, val_eq

OPERATORS = ["relational", "boundary", "arithmetic", "constant", "logical", "negate", "delete", "return"]

_REL_SWAPS = {"<": ["<=", ">", "!="], "<=": ["<", ">="], ">": [">=", "<"], ">=": [">", "<="],
              "==": ["!="], "!=": ["=="]}
_BOUNDARY = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
_ARITH_SWAPS = {"+": ["-"], "-": ["+"], "*": ["/", "+"], "/": ["*"], "%": ["/"]}
_COMPOUND_SWAPS = {"+=": "-=", "-=": "+=", "*=": "/=", "/=": "*="}


@dataclass
class Mutant:
    id: str
    function: str
    operator: str
    desc: str
    line: int
    program: CProgram


@dataclass
class MutationTest:
    mutant: Mutant
    model: object
    inputs: dict
    expected: dict
    reason: str = "output"      # 'output' | 'mutant-ub'


@dataclass
class MutationReport:
    killed: list = field(default_factory=list)       # [MutationTest]
    survived: list = field(default_factory=list)     # [Mutant]  equivalent or not killable within the bound
    unsupported: list = field(default_factory=list)  # [(Mutant, error)]

    @property
    def score(self) -> float:
        n = len(self.killed) + len(self.survived)
        return len(self.killed) / n if n else 0.0


# ------------------------------------------------------------- sites


def _walk(node, parent=None, attr=None, ctx=()):
    """Deterministic pre-order traversal yielding (node, parent, attr, ctx)."""
    yield node, parent, attr, ctx
    for name, child in node.children():
        sub = ctx
        if isinstance(node, (c_ast.For, c_ast.While, c_ast.DoWhile)) and name == "cond":
            sub = ctx + ("loopcond",)
        elif isinstance(node, (c_ast.If, c_ast.TernaryOp)) and name == "cond":
            sub = ctx + ("cond",)
        elif isinstance(node, c_ast.ArrayDecl):
            sub = ctx + ("dim",)
        yield from _walk(child, node, name, sub)


def _set_child(parent, attr, new):
    if "[" in attr:
        base, idx = attr[:-1].split("[")
        getattr(parent, base)[int(idx)] = new
    else:
        setattr(parent, attr, new)


def _const_value(text: str):
    if text.startswith("'"):
        return None
    try:
        return _parse_int_const(text)[0]
    except ValueError:
        return None


def _sites(body, operators):
    """[(operator, index, description, apply(node, parent, attr))]; `index` locates the node
    in the traversal of a deep copy of `body`."""
    out = []
    for i, (n, parent, attr, ctx) in enumerate(_walk(body)):
        line = getattr(n.coord, "line", 0) if n.coord else 0
        if isinstance(n, c_ast.BinaryOp):
            if n.op in _REL_SWAPS:
                if "loopcond" in ctx and n.op in _BOUNDARY:
                    if "boundary" in operators:
                        new = _BOUNDARY[n.op]
                        out.append(("boundary", i, line, f"loop bound `{n.op}` -> `{new}`", _op_setter(new)))
                elif "relational" in operators:
                    for new in _REL_SWAPS[n.op]:
                        out.append(("relational", i, line, f"`{n.op}` -> `{new}`", _op_setter(new)))
            elif n.op in _ARITH_SWAPS and "arithmetic" in operators:
                for new in _ARITH_SWAPS[n.op]:
                    out.append(("arithmetic", i, line, f"`{n.op}` -> `{new}`", _op_setter(new)))
            elif n.op in ("&&", "||") and "logical" in operators:
                new = "||" if n.op == "&&" else "&&"
                out.append(("logical", i, line, f"`{n.op}` -> `{new}`", _op_setter(new)))
        elif isinstance(n, c_ast.Assignment) and n.op in _COMPOUND_SWAPS and "arithmetic" in operators:
            new = _COMPOUND_SWAPS[n.op]
            out.append(("arithmetic", i, line, f"`{n.op}` -> `{new}`", _op_setter(new)))
        elif isinstance(n, c_ast.UnaryOp) and n.op in ("++", "--", "p++", "p--") and "arithmetic" in operators:
            new = {"++": "--", "--": "++", "p++": "p--", "p--": "p++"}[n.op]
            out.append(("arithmetic", i, line, f"`{n.op.lstrip('p')}` -> `{new.lstrip('p')}`", _op_setter(new)))
        elif isinstance(n, c_ast.Constant) and "constant" in operators and "dim" not in ctx:
            k = _const_value(n.value)
            if k is not None:
                news = sorted({k + 1, k - 1, 0 if k != 0 else 1} - {k})
                for new in news:
                    out.append(("constant", i, line, f"constant {k} -> {new}", _const_setter(new)))
        if "negate" in operators and isinstance(parent, (c_ast.If, c_ast.While, c_ast.For, c_ast.DoWhile, c_ast.TernaryOp)) \
                and attr == "cond" and n is not None:
            out.append(("negate", i, line, f"negate condition of `{type(parent).__name__.lower()}`", _negate))
        if "delete" in operators and isinstance(parent, c_ast.Compound) and isinstance(
                n, (c_ast.Assignment, c_ast.UnaryOp, c_ast.FuncCall)):
            out.append(("delete", i, line, f"delete statement `{_brief(n)}`", _delete))
        if "return" in operators and isinstance(n, c_ast.Return) and n.expr is not None:
            k = _const_value(n.expr.value) if isinstance(n.expr, c_ast.Constant) else None
            for new in (0, 1):
                if k != new:
                    out.append(("return", i, line, f"`return {_brief(n.expr)}` -> `return {new}`", _return_const(new)))
            if k is None:
                out.append(("return", i, line, f"`return {_brief(n.expr)}` -> `return -({_brief(n.expr)})`", _return_neg))
    return out


def _brief(n) -> str:
    from pycparser import c_generator
    s = c_generator.CGenerator().visit(n)
    return s if len(s) <= 40 else s[:37] + "..."


def _op_setter(new):
    def apply(n, parent, attr):
        n.op = new
    return apply


def _const_setter(new):
    def apply(n, parent, attr):
        if new < 0:
            _set_child(parent, attr, c_ast.UnaryOp("-", c_ast.Constant(n.type, str(-new), n.coord), n.coord))
        else:
            n.value = str(new)
    return apply


def _negate(n, parent, attr):
    _set_child(parent, attr, c_ast.UnaryOp("!", n, n.coord))


def _delete(n, parent, attr):
    _set_child(parent, attr, c_ast.EmptyStatement(n.coord))


def _return_const(new):
    def apply(n, parent, attr):
        n.expr = c_ast.Constant("int", str(new), n.coord)
    return apply


def _return_neg(n, parent, attr):
    n.expr = c_ast.UnaryOp("-", n.expr, n.coord)


def mutate(prog: CProgram, fname: str, operators: list[str] | None = None) -> list[Mutant]:
    """All first-order mutants of function `fname` (other functions are shared unchanged)."""
    operators = operators or OPERATORS
    fn = prog[fname]
    out = []
    for op, idx, line, desc, apply in _sites(fn.body, operators):
        body = copy.deepcopy(fn.body)
        node, parent, attr, _ = list(_walk(body))[idx]
        apply(node, parent, attr)
        functions = dict(prog.functions)
        functions[fname] = dataclasses.replace(fn, body=body)
        mprog = dataclasses.replace(prog, functions=functions)
        out.append(Mutant(f"{fname}#{len(out)}", fname, op, desc, line, mprog))
    return out


# --------------------------------------------------------- kill tests


def _region_diff(problem: Problem, a_post, b_post):
    diffs = []
    for r, info in problem.inputs.regions.items():
        for i in range(problem.N):
            iv = u64(i)
            diffs.append(z3.And(z3.ULT(iv, info.size), z3.Select(a_post[r], iv) != z3.Select(b_post[r], iv)))
    return diffs


def _observation_diff(problem: Problem, a_out, b_out, observe):
    if observe is not None:
        ra, pa, _, _ = problem.gamma(observe, a_out)
        rb, pb, _, _ = problem.gamma(observe, b_out)
        return z3.Or([z3.Not(val_eq(ra, rb, problem.N))] + [z3.Not(val_eq(pa[k], pb[k], problem.N)) for k in pa])
    return z3.Or([z3.Not(val_eq(a_out.value, b_out.value, problem.N))] + _region_diff(problem, a_out.post, b_out.post))


def kill_test(problem: Problem, mutant: Mutant, domain: list | None = None, merge: bool = False,
              observe: dsl.Adapter | None = None) -> MutationTest | None:
    """A source input in D on which the original and the mutant are distinguishable.

    With `observe` (a contract), only differences visible through beta count.
    Returns None if the mutant is equivalent (or not distinguishable within the bound).

    `merge` defaults to False: with state merging, a speculated branch that ends in UB
    terminates the whole path and the complementary world is never explored (mutants
    frequently introduce such UB), so merged exploration can miss distinguishing inputs.
    """
    preds = list(problem.cfn.requires) if domain is None else domain
    if observe is not None and domain is None:
        preds = list(observe.domain)
    D = problem.domain(preds)
    orig = [p for p in problem.c_paths(D, merge=merge) if p.outcome.kind == "ret"]
    mpaths = explore(lambda ctx: run_c(mutant.program, problem.inputs, ctx), [D],
                     loop_cap=problem.loop_cap, merge=merge)
    s = z3.Then("simplify", "propagate-values", "solve-eqs", "smt").solver()  # see checks._solve
    s.add(D)
    # prefer observable output differences over mutant UB (more telling tests)
    for want in ("ret", "ub"):
        for a in orig:
            for b in mpaths:
                if b.outcome.kind != want:
                    continue
                diff = _observation_diff(problem, a.outcome, b.outcome, observe) if want == "ret" else z3.BoolVal(True)
                s.push()
                s.add(a.cond, b.cond, diff)
                r = s.check()
                if r == z3.sat:
                    m = s.model()
                    s.pop()
                    return MutationTest(mutant, m, problem.describe_inputs(m), interpreter_oracle(problem, m),
                                        "output" if want == "ret" else "mutant-ub")
                s.pop()
    return None


def generate_mutation_tests(problem: Problem, operators: list[str] | None = None,
                            observe: dsl.Adapter | None = None, max_per_operator: int | None = None,
                            report: MutationReport | None = None) -> list[MutationTest]:
    """One distinguishing source test per killable mutant of the problem's C function."""
    report = report if report is not None else MutationReport()
    per_op: dict = {}
    for m in mutate(problem.cprog, problem.cfn.name, operators):
        if max_per_operator is not None and per_op.get(m.operator, 0) >= max_per_operator:
            continue
        try:
            t = kill_test(problem, m, observe=observe)
        except (CUnsupported, RecursionError, RuntimeError) as e:
            report.unsupported.append((m, str(e)))
            continue
        if t is None:
            report.survived.append(m)
        else:
            per_op[m.operator] = per_op.get(m.operator, 0) + 1
            report.killed.append(t)
    return report.killed


def migrate(problem: Problem, adapter: dsl.Adapter, tests: list[MutationTest]) -> list[RustTest]:
    """Mechanical migration: assert f_t(alpha(x)) == beta(x, f_s(x)) for each source test."""
    out = []
    for i, t in enumerate(tests):
        rt = transport(problem, adapter, t.model, f"m_{i}", f"kills {t.mutant.id}: {t.mutant.desc}")
        if rt is not None:
            out.append(rt)
    return out
