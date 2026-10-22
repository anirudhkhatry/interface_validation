"""Adapter skeletons and the typed candidate space (plan section 7, steps 3-4).

Role pairings produce *skeletons*: adapter components with holes, e.g.

    alpha.a   := Slice(a, ?len)            ?len  in {n*, *pos, n - 1, n + 1, ...}
    gamma.ret := If(?ok, Some(?v), None)   ?ok   in {Return != 0*, Return == 1, ...}

Role-backed fillers (marked *) carry evidence and cost 0; generic fillers come from a
small typed grammar and cost their term size.
"""
from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field

from . import dsl
from .checker import Problem
from .dsl import (Adapter, Arith, Cast, Closure, Cmp, Const, Deref, Frame, Hole, If, Implies, NoneT,
                  NonNull, Not, OkT, ErrT, OptionIf, Post, Pre, Range, Return, Slice, SliceMut,
                  SomeT, Tuple, Unit, Var, VecView, lit, substitute, term_size)
from .roles import CRoles
from .types import (CFunPtr, CInt, CPtr, CVoid, RBool, RClosure, RInt, ROption, RRange, RRef,
                    RResult, RSlice, RTuple, RUnit, RVec, TAny, R_USIZE, compatible, rust_of)

GENERIC_BASE = 2.0
MAX_CHOICES = 300


@dataclass(frozen=True)
class Choice:
    term: dsl.Term
    cost: float
    evidence: tuple = ()


@dataclass
class Skeleton:
    key: str
    template: dsl.Term
    holes: dict            # hole name -> [Choice]
    base_cost: float
    evidence: tuple = ()

    def describe(self, top: int = 4) -> str:
        s = f"{dsl.pretty(self.template)}"
        if self.evidence:
            s += f"   [role: {'; '.join(self.evidence)}]"
        for h, cs in self.holes.items():
            fills = ", ".join(dsl.pretty(c.term) + ("*" if c.evidence else "") for c in cs[:top])
            s += f"\n        ?{h} in {{{fills}{', ...' if len(cs) > top else ''}}}"
        return s

    def instantiate(self) -> list[Choice]:
        names = list(self.holes)
        out = []
        for combo in itertools.product(*(self.holes[n] for n in names)):
            term = substitute(self.template, {Hole(n): c.term for n, c in zip(names, combo)})
            cost = self.base_cost + sum(c.cost for c in combo)
            ev = tuple(dict.fromkeys(self.evidence + tuple(e for c in combo for e in c.evidence)))
            out.append(Choice(term, cost, ev))
        return out


def _int_eq(ct, want) -> bool:
    return isinstance(ct, (CInt, RInt)) and isinstance(want, (CInt, RInt)) and \
        (ct.bits, ct.signed) == (want.bits, want.signed)


class CandidateSpace:
    def __init__(self, problem: Problem, roles: CRoles):
        self.problem = problem
        self.roles = roles
        self.csig = problem.csig
        self.rsig = problem.rsig
        self.cparams = dict(self.csig.params)
        self.domain = list(roles.domain)
        self.skeletons: dict = {}
        self._build()
        self.choices = {}
        for key, sks in self.skeletons.items():
            best: dict = {}
            for sk in sks:
                for c in sk.instantiate():
                    if c.term not in best or c.cost < best[c.term].cost:
                        best[c.term] = c
            self.choices[key] = sorted(best.values(), key=lambda c: (c.cost, dsl.pretty(c.term)))[:MAX_CHOICES]

    # ------------------------------------------------------------ atoms
    def scalar_locations(self) -> list[str]:
        """Pointer parameters that denote a single integer location (*p)."""
        out = []
        for n, t in self.csig.params:
            if isinstance(t, CPtr) and isinstance(t.elem, CInt):
                if any(n == o[0] for o in self.roles.out_params) or any(n == l[1] for l in self.roles.logical_len) \
                        or any(n == i[0] for i in self.roles.inout) and not any(n == b[0] for b in self.roles.bounds):
                    out.append(n)
        return out

    def int_atoms(self, ctx: str) -> list:
        atoms = [(Var(n), t) for n, t in self.csig.params if isinstance(t, CInt)]
        for n in self.scalar_locations():
            elem = self.cparams[n].elem
            if ctx == "alpha":
                atoms.append((Deref(Var(n)), elem))
            else:
                atoms.append((Post(Deref(Var(n))), elem))
                atoms.append((Pre(Deref(Var(n))), elem))
        if ctx == "gamma" and isinstance(self.csig.ret, CInt):
            atoms.insert(0, (Return(), self.csig.ret))
        return atoms

    def int_fillers(self, want, ctx: str, arith: bool = True, consts: bool = True) -> list[Choice]:
        out = []
        for term, ct in self.int_atoms(ctx):
            base = term if _int_eq(ct, want) else Cast(term, want)
            out.append(Choice(base, float(term_size(base))))
            if arith:
                for op in "+-":
                    a = Arith(op, base, Const(1, TAny()))
                    out.append(Choice(a, float(term_size(a)) + 2))
        if consts:
            for k in (0, 1):
                out.append(Choice(Const(k, want), 3.0))
        return out

    def ret_preds(self) -> list[Choice]:
        if not isinstance(self.csig.ret, CInt):
            return []
        out = []
        for op in ("!=", "=="):
            for k in (0, 1, -1):
                p = Cmp(op, Return(), lit(k))
                out.append(Choice(p, float(term_size(p))))
        for op in ("<", ">="):
            p = Cmp(op, Return(), lit(0))
            out.append(Choice(p, float(term_size(p))))
        return out

    def flag_preds(self) -> list[Choice]:
        out = []
        for n, t in self.csig.params:
            if isinstance(t, CInt):
                for op in ("!=", "=="):
                    p = Cmp(op, Var(n), lit(0))
                    out.append(Choice(p, float(term_size(p))))
            if isinstance(t, CPtr) and isinstance(t.elem, CInt):
                p = NonNull(Var(n))
                out.append(Choice(p, float(term_size(p))))
        return out

    @staticmethod
    def backed(term, why) -> Choice:
        return Choice(term, 0.0, (why,))

    def _add(self, key, template, holes=None, evidence=(), base=None):
        if base is None:
            base = 0.0 if evidence else GENERIC_BASE
        self.skeletons.setdefault(key, []).append(
            Skeleton(key, template, holes or {}, base, tuple(evidence)))

    def _merge(self, preferred: list[Choice], generic: list[Choice]) -> list[Choice]:
        seen = {c.term for c in preferred}
        return preferred + [c for c in generic if c.term not in seen]

    # ------------------------------------------------------------ build
    def _build(self):
        for name, t in self.rsig.params:
            self._alpha(f"alpha.{name}", name, t)
        self._gamma_ret("gamma.ret", self.rsig.ret)

    def _name_bonus(self, choices: list[Choice], rust_name: str) -> list[Choice]:
        out = []
        for c in choices:
            if isinstance(c.term, Var) and c.term.name == rust_name:
                out.append(Choice(c.term, c.cost - 0.5, c.evidence + (f"provenance: same parameter name `{rust_name}`",)))
            else:
                out.append(c)
        return out

    def _alpha(self, key, rname, t):
        R = self.roles
        if isinstance(t, RSlice):
            ctor = SliceMut if t.mut else Slice
            for p, pt in self.csig.params:
                if not (isinstance(pt, CPtr) and isinstance(pt.elem, CInt) and compatible(rust_of(pt.elem), t.elem)):
                    continue
                if t.mut and pt.const:
                    continue
                gen_len = self.int_fillers(R_USIZE, "alpha", consts=False)
                role = [self.backed(hi, why) for ptr, hi, why in R.bounds if ptr == p]
                ev = tuple(why for ptr, _, why in R.bounds if ptr == p)
                self._add(key, ctor(Var(p), Hole("len")), {"len": self._merge(role, gen_len)}, ev)
                for ptr, lo, hi, why in R.subranges:
                    if ptr == p:
                        self._add(key, ctor(dsl.Offset(Var(p), lo), Arith("-", hi, lo)), {}, (why,))
            return
        if isinstance(t, RRef) and isinstance(t.inner, RVec):
            for p, pt in self.csig.params:
                if not (isinstance(pt, CPtr) and isinstance(pt.elem, CInt) and not pt.const
                        and compatible(rust_of(pt.elem), t.inner.elem)):
                    continue
                for lp, lt in self.csig.params:
                    if not (isinstance(lt, CPtr) and isinstance(lt.elem, CInt) and not lt.const and lp != p):
                        continue
                    ll = [why for ptr, l, why in R.logical_len if ptr == p and l == lp]
                    caps = [Choice(None, 1.0)] + [Choice(Var(n), 1.0) for n, ct in self.csig.params
                                                  if _int_eq(ct, R_USIZE)]
                    role_caps = [self.backed(Var(c), why) for ptr, l, c, why in R.capacity if ptr == p]
                    caps = self._merge(role_caps, caps)
                    self._add(key, VecView(Var(p), Deref(Var(lp)), Hole("cap")), {"cap": caps}, tuple(ll))
            return
        if isinstance(t, ROption):
            inner = t.inner.inner if isinstance(t.inner, RRef) else t.inner
            for f, p, pol, why in R.flag_payload:
                pay = Var(p) if _int_eq(self.cparams[p], inner) else Cast(Var(p), inner)
                op = "!=" if pol == "!=0" else "=="
                self._add(key, OptionIf(Cmp(op, Var(f), lit(0)), pay), {}, (why,))
            for p, why in R.nullable:
                self._add(key, OptionIf(NonNull(Var(p)), Deref(Var(p))), {}, (why,))
            if isinstance(inner, RInt):
                self._add(key, OptionIf(Hole("p"), Hole("e")),
                          {"p": self.flag_preds(), "e": self.int_fillers(inner, "alpha", arith=False, consts=False)})
            return
        if isinstance(t, RClosure):
            for f, ft in self.csig.params:
                if not isinstance(ft, CFunPtr):
                    continue
                for c, ct in self.csig.params:
                    if isinstance(ct, CPtr) and isinstance(ct.elem, CVoid):
                        ev = tuple(why for ff, cc, why in R.closures if ff == f and cc == c)
                        self._add(key, Closure(Var(f), Var(c)), {}, ev)
            return
        if isinstance(t, RRange):
            for ptr, lo, hi, why in R.subranges:
                self._add(key, Range(lo, hi), {}, (why,))
            g = self.int_fillers(R_USIZE, "alpha", arith=False, consts=False)
            self._add(key, Range(Hole("lo"), Hole("hi")), {"lo": g, "hi": g})
            return
        if isinstance(t, (RInt, RRef)):
            want = t.inner if isinstance(t, RRef) else t
            self._add(key, Hole("v"), {"v": self._name_bonus(self.int_fillers(want, "alpha"), rname)})
            return
        if isinstance(t, RBool):
            self._add(key, Hole("p"), {"p": self.flag_preds()})
            return
        raise NotImplementedError(f"no skeletons for Rust parameter type {t}")

    def _gamma_ret(self, key, t):
        R = self.roles
        outs = [(o, s, why) for o, s, why in R.out_params]
        if isinstance(t, RUnit):
            self._add(key, Unit(), {}, ("Rust returns ()",))
            return
        if isinstance(t, ROption):
            inner = t.inner
            for o, succ, why in outs:
                if succ is not None:
                    v = Post(Deref(Var(o)))
                    v = v if _int_eq(self.cparams[o].elem, inner) else Cast(v, inner)
                    self._add(key, If(succ, SomeT(v), NoneT()), {}, (why, f"success discriminator {dsl.pretty(succ)}"))
            if R.sentinel is not None:
                k, why = R.sentinel
                v = Return() if _int_eq(self.csig.ret, inner) else Cast(Return(), inner)
                self._add(key, If(Cmp("==", Return(), lit(k)), NoneT(), SomeT(v)), {}, (why,))
            vals = self.int_fillers(inner, "gamma", consts=False)
            self._add(key, If(Hole("ok"), SomeT(Hole("v")), NoneT()), {"ok": self.ret_preds(), "v": vals})
            self._add(key, If(Hole("ok"), NoneT(), SomeT(Hole("v"))), {"ok": self.ret_preds(), "v": vals})
            return
        if isinstance(t, RResult):
            for o, succ, why in outs:
                if succ is not None:
                    v = Post(Deref(Var(o)))
                    v = v if _int_eq(self.cparams[o].elem, t.ok) else Cast(v, t.ok)
                    errs = [self.backed(Return() if _int_eq(self.csig.ret, t.err) else Cast(Return(), t.err),
                                        "the C status code carries the error")]
                    self._add(key, If(succ, OkT(v), ErrT(Hole("err"))),
                              {"err": self._merge(errs, self.int_fillers(t.err, "gamma", arith=False))},
                              (why, f"success discriminator {dsl.pretty(succ)}"))
            self._add(key, If(Hole("ok"), OkT(Hole("v")), ErrT(Hole("err"))),
                      {"ok": self.ret_preds(), "v": self.int_fillers(t.ok, "gamma", consts=False),
                       "err": self.int_fillers(t.err, "gamma", arith=False)})
            return
        if isinstance(t, RTuple):
            always = [o for o, s, why in outs if s is None]
            if len(always) == len(t.items) and all(_int_eq(self.cparams[o].elem, it) for o, it in zip(always, t.items)):
                why = f"out-parameters {', '.join(always)} in C parameter order"
                self._add(key, Tuple(tuple(Post(Deref(Var(o))) for o in always)), {}, (why,))
            holes = {f"v{i}": self.int_fillers(it, "gamma", arith=False, consts=False) for i, it in enumerate(t.items)}
            self._add(key, Tuple(tuple(Hole(f"v{i}") for i in range(len(t.items)))), holes)
            return
        if isinstance(t, RInt):
            fill = self.int_fillers(t, "gamma")
            if isinstance(self.csig.ret, CInt) and not R.status_values:
                r = Return() if _int_eq(self.csig.ret, t) else Cast(Return(), t)
                fill = self._merge([self.backed(r, "C returns the result value")], fill)
            self._add(key, Hole("v"), {"v": fill})
            return
        if isinstance(t, RBool):
            ev = ("status return used as truth value",) if R.status_values else ()
            self._add(key, Cmp("!=", Return(), lit(0)), {}, ev)
            self._add(key, Hole("p"), {"p": self.ret_preds()})
            return
        raise NotImplementedError(f"no skeletons for Rust return type {t}")

    # ------------------------------------------------------- candidates
    def keys(self) -> list[str]:
        return list(self.choices)

    def assemble(self, picks: dict) -> Adapter:
        alpha = {name: picks[f"alpha.{name}"].term for name, _ in self.rsig.params}
        gamma_ret = picks["gamma.ret"].term
        gamma_post = {p: Post(alpha[p]) for p in self.rsig.mut_params()}
        obligations = []
        evidence = {}
        for k, c in picks.items():
            evidence[k] = list(c.evidence) if c.evidence else ["no static evidence"]
        for p in self.rsig.mut_params():
            evidence[f"gamma.post.{p}"] = [f"same abstraction as alpha.{p}, applied to the post-state"]
        obligations = derive_obligations(alpha, gamma_ret)
        return Adapter(list(self.domain), alpha, gamma_ret, gamma_post, obligations, evidence)

    def covered(self, m: Adapter) -> list[str]:
        """C parameters that the adapter neither maps nor consumes (should be empty)."""
        used = set()
        for t in list(m.alpha.values()) + [m.gamma_ret] + list(m.gamma_post.values()):
            used |= dsl.free_vars(t)
        consumed = {c[2] for c in self.roles.capacity}
        return [n for n, _ in self.csig.params if n not in used and n not in consumed]

    def trivial(self, m: Adapter) -> str | None:
        """Adapters that do not actually relate the two functions."""
        if not isinstance(m.gamma_ret, Unit) and not any(
                isinstance(s, (Return, Pre, Post)) for s in dsl.subterms(m.gamma_ret)):
            return "gamma.ret does not observe the C transition"
        for k, t in m.alpha.items():
            if not dsl.free_vars(t):
                return f"alpha.{k} is a constant"
        return None

    def candidates(self):
        """Yield (cost, Adapter) in non-decreasing order of prior cost (k-way product)."""
        keys = self.keys()
        lists = [self.choices[k] for k in keys]
        if any(not l for l in lists):
            return
        start = (0,) * len(keys)
        heap = [(sum(l[0].cost for l in lists), start)]
        seen = {start}
        while heap:
            cost, idx = heapq.heappop(heap)
            picks = {k: lists[i][j] for i, (k, j) in enumerate(zip(keys, idx))}
            yield cost, self.assemble(picks)
            for i in range(len(idx)):
                if idx[i] + 1 < len(lists[i]):
                    nxt = idx[:i] + (idx[i] + 1,) + idx[i + 1:]
                    if nxt not in seen:
                        seen.add(nxt)
                        heapq.heappush(heap, (sum(lists[j][nxt[j]].cost for j in range(len(nxt))), nxt))

    def describe(self) -> str:
        lines = ["D = " + (" && ".join(dsl.pretty(p) for p in self.domain) or "true")]
        for e in self.roles.domain_evidence:
            lines.append(f"    D: {e}")
        for key, sks in self.skeletons.items():
            lines.append(f"{key}:")
            for sk in sorted(sks, key=lambda s: s.base_cost):
                lines.append("    " + sk.describe())
        return "\n".join(lines)

    def best(self) -> Adapter:
        return next(self.candidates())[1]


def derive_obligations(alpha: dict, gamma_ret) -> list:
    """Frame conditions implied by the adapter's shape.

    * an immutable borrow (`Slice`) of C memory: the C function must not modify it;
    * a C location read in only one branch of an `If` in gamma: on the other branch the
      C function must leave it unchanged (e.g. `ret == 0 => *pos unchanged`).
    """
    obl = []
    for t in alpha.values():
        if isinstance(t, Slice):
            obl.append(Frame(t))
    for sub in dsl.subterms(gamma_ret):
        if isinstance(sub, If):
            for branch, other, cond in ((sub.a, sub.b, Not(sub.p)), (sub.b, sub.a, sub.p)):
                for loc in {s.e for s in dsl.subterms(branch) if isinstance(s, Post) and isinstance(s.e, Deref)}:
                    if loc not in {s.e for s in dsl.subterms(other) if isinstance(s, (Post, Pre))}:
                        c = cond
                        if isinstance(cond, Not) and isinstance(cond.p, Cmp) and cond.p.op == "!=":
                            c = Cmp("==", cond.p.a, cond.p.b)
                        obl.append(Implies(c, Frame(loc)))
    return obl
