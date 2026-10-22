"""Static semantic-role analysis (plan section 6, Milestone B).

Roles are inferred from the *source* function alone (syntax, annotations, and C-only
symbolic summaries) and from the *target signature* — never from comparing C and Rust
behaviour. They are evidence for the intendedness prior used by synthesis, so they
must stay independent of the target's (possibly buggy) behaviour.

C-side evidence used:
  * loop bounds + index expressions        -> pointer + bound, subranges
  * `p[*len]` / `++*len`                   -> logical length
  * `requires` annotations                  -> validity, capacity
  * path-sensitive write sets (symbolic)    -> out / in-out parameters
  * return constants vs. writes per path    -> status / success discriminator, sentinels
  * two-copy irrelevance checks (symbolic)  -> flag + payload
  * callback call sites                     -> function pointer + context
  * NULL tests                              -> nullable pointers
"""
from __future__ import annotations

from dataclasses import dataclass, field

import z3
from pycparser import c_ast

from . import dsl
from .cfront import CInputs, run_c
from .checker import Problem
from .engine import explore
from .types import CFunPtr, CInt, CPtr, CVoid, RClosure, ROption, RRange, RRef, RResult, RSlice, RTuple, RUnit, RVec
from .values import IntV, val_eq


@dataclass
class CRoles:
    params: dict = field(default_factory=dict)          # name -> set of role tags
    bounds: list = field(default_factory=list)          # (ptr, len Term, evidence)
    subranges: list = field(default_factory=list)       # (ptr, lo, hi, evidence)
    logical_len: list = field(default_factory=list)     # (ptr, len_ptr, evidence)
    capacity: list = field(default_factory=list)        # (ptr, len_ptr, cap, evidence)
    out_params: list = field(default_factory=list)      # (name, success Pred | None, evidence)
    inout: list = field(default_factory=list)
    status_values: set = field(default_factory=set)
    sentinel: object = None                            # (value, evidence)
    flag_payload: list = field(default_factory=list)    # (flag, payload, polarity '!=0'|'==0', evidence)
    closures: list = field(default_factory=list)        # (fptr, ctx, evidence)
    nullable: list = field(default_factory=list)        # (ptr, evidence)
    domain: list = field(default_factory=list)          # inferred D
    domain_evidence: list = field(default_factory=list)
    evidence: list = field(default_factory=list)        # all human-readable evidence

    def tag(self, name, role, why):
        self.params.setdefault(name, set()).add(role)
        self.evidence.append(f"{name}: {role} — {why}")

    def summary(self) -> str:
        return "\n".join(self.evidence)


# ------------------------------------------------------------- syntax


class _Syntax(c_ast.NodeVisitor):
    """Collects loop bounds, index uses, callback calls, NULL tests and boolean uses."""

    def __init__(self, params):
        self.params = params
        self.loops = []              # stack of (var, lo Term, hi Term)
        self.index_uses = []         # (ptr, index-node, enclosing loops)
        self.len_increments = set()  # names p with ++*p / *p += 1
        self.calls = []              # (callee, [arg nodes])
        self.null_tests = set()
        self.bool_uses = set()
        self.id_uses: dict = {}
        self.returns = []            # expression nodes of `return` statements

    def visit_Return(self, node):
        self.returns.append(node.expr)
        self.generic_visit(node)

    def literal_returns(self) -> bool:
        def lit(n):
            return isinstance(n, c_ast.Constant) or (
                isinstance(n, c_ast.UnaryOp) and n.op == "-" and isinstance(n.expr, c_ast.Constant))
        return bool(self.returns) and all(n is not None and lit(n) for n in self.returns)

    def _term(self, n):
        if isinstance(n, c_ast.ID):
            return dsl.Var(n.name)
        if isinstance(n, c_ast.UnaryOp) and n.op == "*" and isinstance(n.expr, c_ast.ID):
            return dsl.Deref(dsl.Var(n.expr.name))
        if isinstance(n, c_ast.Constant):
            return dsl.Const(int(n.value.rstrip("uUlL"), 0), dsl.TAny())
        return None

    def visit_For(self, node):
        var, lo = None, dsl.lit(0)
        init = node.init
        if isinstance(init, c_ast.DeclList) and init.decls and init.decls[0].init is not None:
            var, lo = init.decls[0].name, self._term(init.decls[0].init)
        elif isinstance(init, c_ast.Assignment) and isinstance(init.lvalue, c_ast.ID):
            var, lo = init.lvalue.name, self._term(init.rvalue)
        hi = None
        c = node.cond
        if isinstance(c, c_ast.BinaryOp) and c.op in ("<", "!=") and isinstance(c.left, c_ast.ID) and c.left.name == var:
            hi = self._term(c.right)
        self.loops.append((var, lo, hi))
        self.generic_visit(node)
        self.loops.pop()

    def visit_ArrayRef(self, node):
        if isinstance(node.name, c_ast.ID):
            self.index_uses.append((node.name.name, node.subscript, list(self.loops)))
        self.generic_visit(node)

    def visit_UnaryOp(self, node):
        if node.op in ("++", "p++") and isinstance(node.expr, c_ast.UnaryOp) and node.expr.op == "*" \
                and isinstance(node.expr.expr, c_ast.ID):
            self.len_increments.add(node.expr.expr.name)
        if node.op == "!" and isinstance(node.expr, c_ast.ID):
            self.bool_uses.add(node.expr.name)
            self.null_tests.add(node.expr.name)
        self.generic_visit(node)

    def visit_Assignment(self, node):
        if node.op == "+=" and isinstance(node.lvalue, c_ast.UnaryOp) and node.lvalue.op == "*" \
                and isinstance(node.lvalue.expr, c_ast.ID):
            self.len_increments.add(node.lvalue.expr.name)
        self.generic_visit(node)

    def visit_FuncCall(self, node):
        if isinstance(node.name, c_ast.ID):
            self.calls.append((node.name.name, node.args.exprs if node.args else []))
        self.generic_visit(node)

    def visit_ID(self, node):
        self.id_uses[node.name] = self.id_uses.get(node.name, 0) + 1

    def _boolish(self, n):
        if isinstance(n, c_ast.ID):
            self.bool_uses.add(n.name)
            self.null_tests.add(n.name)

    def visit_If(self, node):
        self._boolish(node.cond)
        self.generic_visit(node)

    def visit_TernaryOp(self, node):
        self._boolish(node.cond)
        self.generic_visit(node)

    def visit_BinaryOp(self, node):
        if node.op in ("&&", "||"):
            self._boolish(node.left)
            self._boolish(node.right)
        if node.op in ("==", "!="):
            for a, b in ((node.left, node.right), (node.right, node.left)):
                if isinstance(a, c_ast.ID) and isinstance(b, c_ast.Cast) and isinstance(b.expr, c_ast.Constant) \
                        and b.expr.value == "0":
                    self.null_tests.add(a.name)
        self.generic_visit(node)


# ---------------------------------------------------------- inference


def infer_c_roles(problem: Problem) -> CRoles:
    fn = problem.cfn
    ptypes = dict(fn.params)
    roles = CRoles()
    syn = _Syntax(ptypes)
    syn.visit(fn.body)
    req = list(fn.requires)

    # pointer + bound / subrange from loop-indexed accesses
    for ptr, sub, loops in syn.index_uses:
        if ptr not in ptypes or not isinstance(ptypes[ptr], CPtr):
            continue
        if isinstance(sub, c_ast.ID):
            for var, lo, hi in reversed(loops):
                if var == sub.name and hi is not None:
                    if lo == dsl.lit(0):
                        if not any(b[0] == ptr and b[1] == hi for b in roles.bounds):
                            why = f"{ptr}[{var}] is accessed for {var} in [0, {dsl.pretty(hi)})"
                            roles.bounds.append((ptr, hi, why))
                            roles.tag(ptr, "pointer+bound", why)
                            if isinstance(hi, dsl.Var):
                                roles.tag(hi.name, "length", why)
                    elif isinstance(lo, dsl.Var):
                        why = f"{ptr}[{var}] is accessed for {var} in [{dsl.pretty(lo)}, {dsl.pretty(hi)})"
                        if not any(s[0] == ptr for s in roles.subranges):
                            roles.subranges.append((ptr, lo, hi, why))
                            roles.tag(ptr, "pointer+subrange", why)
                    break
        elif isinstance(sub, c_ast.UnaryOp) and sub.op == "*" and isinstance(sub.expr, c_ast.ID):
            lp = sub.expr.name
            why = f"{ptr} is indexed at *{lp}" + (" and *%s is incremented" % lp if lp in syn.len_increments else "")
            if not any(l[0] == ptr for l in roles.logical_len):
                roles.logical_len.append((ptr, lp, why))
                roles.tag(lp, "logical-length", why)

    # annotations: validity, capacity
    for p in req:
        for q in _conjuncts(p):
            if isinstance(q, dsl.ValidRegion) and isinstance(q.p, dsl.Var):
                if isinstance(q.n, dsl.Var) and not any(b[0] == q.p.name for b in roles.bounds):
                    why = f"requires {dsl.pretty(q)}"
                    roles.bounds.append((q.p.name, q.n, why))
                    roles.tag(q.p.name, "pointer+bound", why)
            if isinstance(q, dsl.ValidCapacity) and isinstance(q.p, dsl.Var) and isinstance(q.cap, dsl.Var):
                ptr, cap = q.p.name, q.cap.name
                lp = next((l[1] for l in roles.logical_len if l[0] == ptr), None)
                bounded = any(isinstance(r, dsl.Cmp) and r.op in ("<", "<=") and r.b == dsl.Var(cap)
                              and r.a == dsl.Deref(dsl.Var(lp or "")) for p2 in req for r in _conjuncts(p2))
                why = f"requires {dsl.pretty(q)}" + (f" and *{lp} < {cap}" if bounded else "")
                roles.capacity.append((ptr, lp, cap, why))
                roles.tag(cap, "capacity", why)

    # callbacks: f(..., ctx) with ctx a void* parameter passed unchanged at every call
    for name, t in fn.params:
        if not isinstance(t, CFunPtr):
            continue
        calls = [args for callee, args in syn.calls if callee == name]
        roles.tag(name, "function-pointer", f"{name} has type {t}")
        for cname, ct in fn.params:
            if isinstance(ct, CPtr) and isinstance(ct.elem, CVoid) and calls and all(
                    args and isinstance(args[-1], c_ast.ID) and args[-1].name == cname for args in calls):
                uses = syn.id_uses.get(cname, 0)
                why = f"{cname} is passed unchanged as the last argument of every call to {name} ({len(calls)} call site(s))"
                if uses == len(calls):
                    why += f"; {cname} has no other uses"
                roles.closures.append((name, cname, why))
                roles.tag(cname, "callback-context", why)

    # nullable pointers / flags (syntactic boolean use)
    for name, t in fn.params:
        if isinstance(t, CPtr) and name in syn.null_tests:
            why = f"{name} is tested against NULL"
            roles.nullable.append((name, why))
            roles.tag(name, "nullable", why)

    # semantic summaries (C only): writes per path, return constants
    D0 = problem.domain(req)
    # per-path write sets need the unmerged path structure
    paths = [p for p in problem.c_paths(D0, merge=False) if p.outcome.kind == "ret"]
    _infer_outputs(problem, roles, paths, ptypes, syn.literal_returns())

    # flag + payload by two-copy irrelevance checks
    flags = [n for n in syn.bool_uses if isinstance(ptypes.get(n), CInt)]
    for f in flags:
        roles.tag(f, "flag", f"{f} is used directly as a condition")
        for p, t in fn.params:
            if p == f or not isinstance(t, CInt):
                continue
            fv = problem.inputs.args[f].term
            when_zero = _can_influence(problem, D0, p, fv == 0)
            when_nonzero = _can_influence(problem, D0, p, fv != 0)
            if when_nonzero and not when_zero:
                why = f"{p} cannot influence the result when {f} == 0, but can when {f} != 0"
                roles.flag_payload.append((f, p, "!=0", why))
                roles.tag(p, "payload", why)
            elif when_zero and not when_nonzero:
                why = f"{p} cannot influence the result when {f} != 0, but can when {f} == 0"
                roles.flag_payload.append((f, p, "==0", why))
                roles.tag(p, "payload", why)

    # inferred domain: annotations + validity implied by roles (from source evidence only)
    dom = list(req)
    mentioned = {dsl.pretty(q) for p in req for q in _conjuncts(p)}
    def add(p, why):
        if dsl.pretty(p) not in mentioned:
            dom.append(p)
            mentioned.add(dsl.pretty(p))
            roles.domain_evidence.append(f"{dsl.pretty(p)} — {why}")
    for ptr, hi, why in roles.bounds:
        add(dsl.ValidRegion(dsl.Var(ptr), hi), why)
    for ptr, lo, hi, why in roles.subranges:
        add(dsl.Cmp("<=", lo, hi), why)
    for name, _, why in roles.out_params + [(n, None, w) for n, w in roles.inout]:
        if not any(name == c[1] for c in roles.capacity) and not any(name == b[0] for b in roles.bounds) \
                and not any(name == l[0] for l in roles.logical_len):
            if not any(name == n for n, _ in roles.nullable):
                add(dsl.ValidRegion(dsl.Var(name), dsl.lit(1)), f"{name} is dereferenced at offset 0")
    for ptr, lp, why in roles.logical_len:
        add(dsl.ValidRegion(dsl.Var(lp), dsl.lit(1)), f"*{lp} is read")
    roles.domain = dom
    return roles


def _conjuncts(p):
    if isinstance(p, dsl.And):
        for q in p.ps:
            yield from _conjuncts(q)
    else:
        yield p


def _const(term):
    t = z3.simplify(term)
    if z3.is_bv_value(t):
        return t
    return None


def _signed(v, bits):
    n = v.as_long()
    return n - (1 << bits) if n >= 1 << (bits - 1) else n


def _infer_outputs(problem: Problem, roles: CRoles, paths, ptypes, literal_returns: bool):
    fn = problem.cfn
    ret_consts, nonconst = [], 0
    if isinstance(fn.ret, CInt):
        for p in paths:
            c = _const(p.outcome.value.term)
            if c is None:
                nonconst += 1
            else:
                ret_consts.append(_signed(c, fn.ret.bits))
        negatives = sorted({v for v in ret_consts if v < 0})
        if literal_returns and nonconst == 0:
            roles.status_values = set(ret_consts)
            roles.evidence.append(f"return: status/discriminant — every return statement is a literal, values {sorted(set(ret_consts))}")
        elif len(negatives) == 1 and (nonconst or not literal_returns) and fn.ret.signed:
            k = negatives[0]
            why = f"some paths return the constant {k}, the others a computed non-negative value"
            roles.sentinel = (k, why)
            roles.evidence.append(f"return: sentinel {k} — {why}")

    for name, t in fn.params:
        if not (isinstance(t, CPtr) and isinstance(t.elem, CInt)):
            continue
        writes_on, nowrite_on, read_first = [], [], False
        for p in paths:
            accesses = [(k, r) for k, r, _ in p.outcome.trace if r == name]
            if accesses and accesses[0][0] == "read":
                read_first = True
            target = writes_on if any(k == "write" for k, _ in accesses) else nowrite_on
            target.append(p)
        if not writes_on:
            continue
        if any(l[0] == name for l in roles.logical_len):
            roles.tag(name, "buffer", f"{name} is written at its logical end (index *{next(l[1] for l in roles.logical_len if l[0] == name)})")
            continue
        if read_first:
            why = f"{name} is read and written"
            roles.inout.append((name, why))
            roles.tag(name, "in-out", why)
            continue
        success = None
        if roles.status_values:
            s_w = {_signed(_const(p.outcome.value.term), fn.ret.bits) for p in writes_on}
            s_n = {_signed(_const(p.outcome.value.term), fn.ret.bits) for p in nowrite_on}
            if s_w and not (s_w & s_n):
                ret = dsl.Return()
                if s_w == {0}:
                    success = dsl.Cmp("==", ret, dsl.lit(0))   # errno convention: 0 means success
                elif len(s_n) == 1:
                    k = next(iter(s_n))
                    success = dsl.Cmp("!=", ret, dsl.lit(k))
                elif len(s_w) == 1 and success is None:
                    success = dsl.Cmp("==", ret, dsl.lit(next(iter(s_w))))
        why = f"{name} is written but never read" + (
            f"; written exactly on paths returning {sorted({_signed(_const(p.outcome.value.term), fn.ret.bits) for p in writes_on})}"
            if success is not None else ("; written on every path" if not nowrite_on else ""))
        roles.out_params.append((name, success, why))
        roles.tag(name, "out-param", why)
        if success is not None:
            roles.evidence.append(f"return: success discriminator {dsl.pretty(success)} — guards the write to *{name}")


def _can_influence(problem: Problem, D, var: str, cond) -> bool:
    """Can changing C argument `var` change the C outcome while `cond` holds? (two-copy product)"""
    inp = problem.inputs
    old = inp.args[var]
    new = IntV(z3.BitVec(f"{var}!alt", old.bits), old.bits, old.signed)
    args2 = dict(inp.args)
    args2[var] = new
    inp2 = CInputs(inp.fn, args2, inp.mem, inp.regions, inp.bounds, inp.tag)
    D2 = z3.substitute(D, (old.term, new.term))
    p1 = [p for p in problem.c_paths(D) if p.outcome.kind == "ret"]
    p2 = [p for p in explore(lambda ctx: run_c(problem.cprog, inp2, ctx), [D2], loop_cap=problem.loop_cap,
                             merge=problem.merge) if p.outcome.kind == "ret"]
    s = z3.Then("simplify", "propagate-values", "solve-eqs", "smt").solver()  # see checks._solve
    s.add(D, D2, cond)
    for a in p1:
        for b in p2:
            diff = [z3.Not(val_eq(a.outcome.value, b.outcome.value, problem.N))]
            for r in inp.regions:
                diff.append(a.outcome.post[r] != b.outcome.post[r])
            s.push()
            s.add(a.cond, b.cond, z3.Or(diff))
            if s.check() == z3.sat:
                return True
            s.pop()
    return False


# --------------------------------------------------------- Rust roles


def infer_rust_roles(rsig: dsl.RSig) -> dict:
    """Role of every Rust parameter and of the return type, read off the signature."""
    def role(t):
        if isinstance(t, RSlice):
            return "mutable-slice" if t.mut else "slice"
        if isinstance(t, RRef) and isinstance(t.inner, RVec):
            return "mutable-vec" if t.mut else "vec"
        if isinstance(t, RVec):
            return "owned-vec"
        if isinstance(t, ROption):
            return "option"
        if isinstance(t, RResult):
            return "result"
        if isinstance(t, RTuple):
            return "tuple"
        if isinstance(t, RClosure):
            return "closure"
        if isinstance(t, RRange):
            return "range"
        if isinstance(t, RUnit):
            return "unit"
        return "scalar"
    out = {n: role(t) for n, t in rsig.params}
    out["<return>"] = role(rsig.ret)
    return out
