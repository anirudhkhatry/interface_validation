"""Source project model: functions, call graph, data-flow edges, entry points, observations.

A project directory contains C sources and a `migration.json` spec:

    {
      "name": "people",
      "sources": ["people.c"],                 # default: every *.c file
      "entry_points": ["run"],
      "observations": {"run": ["ret", "greeting"]},   # what the outside world sees:
                                               #   "ret" and/or pointer parameters (post-state)
      "fixed_interfaces": {"run": "fn run(r: &Record) -> (bool, i32)"},  # externally imposed
      "direct_composition": false,             # true: producer/consumer representations must agree
      "N": 3,
      "assumptions": ["alloc_succeeds"],       # environment assumptions (Step 1), reported verbatim
      "clients": {"client": {"requires": ["ValidRegion(src, n)"], "observations": ["ret"]}},
      "callbacks": "pure",                     # or "stateful": `void *ctx` is callback state (below)
      "saved": {"find_first": {"pos0": "Pre(*pos)"}},   # explicit saved caller state s(x) (check D, M6)
      "decoders": {"find_first": {"ret": "If(IsSome(r), 1, 0)", "pos": "If(IsSome(r), Unwrap(r), pos0)"}},
      "functions": ["find_first"],             # the functions to migrate (default: all but clients)
      "backend": "z3",                         # or "cbmc": C semantics by CBMC (semadapt/cbmc/)
      "cbmc": {"unwind": 5, "timeout": 120}    # CBMC options (semadapt/cbmc/checks_cbmc.py)
    }

Saved state (`saved`, per entry point; `adequacy.py`): absent = the default rule (memory the call
leaves unchanged is the caller's own knowledge); `{}` = none (observations compared exactly);
`{name: term}` = C pre-state terms the caller keeps. Decoders (`decoders`, per entry point E or
cut point `f@K`): the final decoder δ, one term per observation over `r` (the Rust result) and
the saved names.

Clients (`clients`, a list of C function names or a dict name -> {requires, observations}) are
C functions that stand for the outside world: call sequences over the library such as
`Bytes b = make_bytes(src, n); s = sum_bytes(b); l = stored_length(b);`. They are not
migrated (no contract, not in `functions`); they contribute data-flow edges and are the
entry points of check D's cuts. Their domain is `requires` (DSL text) plus their `//@
requires` annotations; their observations default to `["ret"]`.

Callbacks (`callbacks`): "pure" (default) models `int (*f)(int, void *)` as an uninterpreted
function of its arguments, the context an opaque token. "stateful" gives each `void *` parameter
an abstract state c (a one-cell region named after the parameter, observable like memory) and
a call f(x, ctx) the result G(x, c) and the next state H(x, c), both uninterpreted; the domain
assumption is that the callback writes only its context.

Data-flow edges are a call's return value reaching an argument of a later call in the same
caller (library function or client), by reaching definitions over access paths (`flows.py`):
directly, through locals, copies and struct fields (`p.a = make(); use(p.a)`), from either
branch of an `if`. One value can flow to several calls (`make -> sum`, `make -> length`); a
struct value carries the memory its pointer fields point to. Flows through out-parameters and
objects written through pointers (`make(&b); use(b)`, `init(&s); push(&s)`) are found by the
same analysis and checked by check E (`conversions.py`).

Argument edges record a caller passing one of its own pointer parameters, unchanged, to a
callee (`f1(T *p) { f2(p); }`): the callee then reads or writes memory the caller only
holds through its own interface, so the two Rust interfaces must agree on mutability.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from pycparser import c_ast

from . import dsl
from .cfront import CProgram, parse_c
from .types import CPtr


@dataclass(frozen=True)
class Edge:
    producer: str          # function whose return value flows
    consumer: str          # function receiving it
    param: str             # consumer parameter name
    caller: str            # function containing both calls
    line: int = 0

    def key(self) -> str:
        return f"{self.producer}->{self.consumer}.{self.param}@{self.caller}"


@dataclass
class ArgEdge:
    """`caller` passes its pointer parameter `cparam` unchanged as `callee`'s parameter `param`."""
    caller: str
    cparam: str
    callee: str
    param: str
    line: int = 0

    def key(self) -> str:
        return f"{self.caller}.{self.cparam}->{self.callee}.{self.param}"


@dataclass
class Client:
    """A C function standing for the outside world (see the module docstring)."""
    name: str
    requires: list = field(default_factory=list)       # DSL predicate texts
    observations: list = field(default_factory=lambda: ["ret"])
    annotated: list = field(default_factory=list)      # dsl.Pred from `//@ requires`

    def adapter(self) -> dsl.Adapter:
        """The client's domain as a contract with no Rust side (used by check D's cuts)."""
        from .syntax import parse_term
        return dsl.Adapter(domain=[parse_term(r) for r in self.requires] + list(self.annotated),
                           alpha={}, gamma_ret=dsl.Unit())


@dataclass
class Project:
    name: str
    root: Path
    program: CProgram
    entry_points: list
    observations: dict
    fixed_interfaces: dict
    direct_composition: bool = False
    N: int = 3
    assumptions: list = field(default_factory=list)   # stated environment assumptions (reported, not checked)
    calls: dict = field(default_factory=dict)      # caller -> [callee] (in order)
    edges: list = field(default_factory=list)
    arg_edges: list = field(default_factory=list)
    clients: dict = field(default_factory=dict)    # name -> Client (not migrated)
    saved: dict = field(default_factory=dict)      # entry point -> {name: C pre-state term} (check D, plan M6)
    decoders: dict = field(default_factory=dict)   # point (E or f@K) -> {observation: decoder term} (plan M6)
    migrate: list | None = None    # `functions` in migration.json: the functions to migrate (default: all)
    backend: str = "z3"            # "z3" (default, cfront interpreter) or "cbmc" (semadapt/cbmc)
    cbmc: dict = field(default_factory=dict)       # CBMC back-end options (unwind, timeout, ...)

    @property
    def functions(self) -> list[str]:
        """The functions to migrate (clients excluded; only `migrate` when given)."""
        return [f for f in self.program.functions if f not in self.clients
                and (self.migrate is None or f in self.migrate)]

    def callees(self, f: str) -> list[str]:
        return [c for c in self.calls.get(f, []) if c in self.program.functions]

    def callers(self, f: str) -> list[str]:
        return [g for g, cs in self.calls.items() if f in cs]

    def topo_order(self) -> list[str]:
        """Callees before callers (so implementations can call already-defined functions)."""
        seen, out = set(), []

        def visit(f):
            if f in seen:
                return
            seen.add(f)
            for c in self.callees(f):
                visit(c)
            out.append(f)
        for f in self.functions:
            visit(f)
        if self.migrate is not None:       # library functions that are not migrated stay out
            mine = set(self.functions)
            out = [f for f in out if f in mine]
        return out

    def summary(self) -> str:
        lines = [f"project {self.name}: {len(self.functions)} functions, entry points {self.entry_points}"]
        for f in self.functions:
            cs = self.callees(f)
            lines.append(f"  {self.program[f].sig}" + (f"   calls {cs}" if cs else ""))
        for e in self.edges:
            lines.append(f"  data flow: {e.producer}() result -> {e.consumer}({e.param}) in {e.caller}")
        for e in self.arg_edges:
            lines.append(f"  argument: {e.caller}({e.cparam}) passed to {e.callee}({e.param})")
        for ep, obs in self.observations.items():
            lines.append(f"  observable at {ep}: {obs}")
        for c in self.clients.values():
            lines.append(f"  client {c.name} (not migrated) calls {self.callees(c.name)}, observes {c.observations}")
        return "\n".join(lines)


class _Calls(c_ast.NodeVisitor):
    def __init__(self, known, ptr_params=()):
        self.known = known
        self.ptr_params = set(ptr_params)   # the caller's own pointer parameters
        self.calls = []
        self.assigned = {}    # local -> callee whose result it holds
        self.edges = []       # (producer, consumer, arg index, line)
        self.arg_flows = []   # (caller param, consumer, arg index, line)

    def _producer(self, node):
        if isinstance(node, c_ast.FuncCall) and isinstance(node.name, c_ast.ID) and node.name.name in self.known:
            return node.name.name
        if isinstance(node, c_ast.ID):
            return self.assigned.get(node.name)
        return None

    def visit_Decl(self, node):
        if node.init is not None:
            p = self._producer(node.init)
            if p is not None and isinstance(node.init, (c_ast.FuncCall, c_ast.ID)):
                self.assigned[node.name] = p
        self.generic_visit(node)

    def visit_Assignment(self, node):
        if node.op == "=" and isinstance(node.lvalue, c_ast.ID):
            p = self._producer(node.rvalue) if isinstance(node.rvalue, (c_ast.FuncCall, c_ast.ID)) else None
            if p is not None:
                self.assigned[node.lvalue.name] = p
            else:
                self.assigned.pop(node.lvalue.name, None)
        self.generic_visit(node)

    def visit_FuncCall(self, node):
        if isinstance(node.name, c_ast.ID) and node.name.name in self.known:
            self.calls.append(node.name.name)
            for i, a in enumerate(node.args.exprs if node.args else []):
                p = self._producer(a)
                if p is not None:
                    self.edges.append((p, node.name.name, i, node.coord.line if node.coord else 0))
                elif isinstance(a, c_ast.ID) and a.name in self.ptr_params:
                    self.arg_flows.append((a.name, node.name.name, i, node.coord.line if node.coord else 0))
        self.generic_visit(node)


def load_project(root: str | Path) -> Project:
    root = Path(root)
    spec = json.loads((root / "migration.json").read_text())
    files = spec.get("sources") or sorted(p.name for p in root.glob("*.c"))
    source = "\n".join((root / f).read_text() for f in files)
    prog = parse_c(source)
    proj = Project(spec.get("name", root.name), root, prog, spec.get("entry_points", []),
                   spec.get("observations", {}), spec.get("fixed_interfaces", {}),
                   spec.get("direct_composition", False), spec.get("N", 3),
                   list(spec.get("assumptions", [])))
    proj.saved = dict(spec.get("saved", {}))
    if spec.get("functions") is not None:
        proj.migrate = list(spec["functions"])
    proj.backend = spec.get("backend", "z3")
    if proj.backend not in ("z3", "cbmc"):
        raise ValueError(f"backend must be \"z3\" or \"cbmc\", not {proj.backend!r}")
    proj.cbmc = dict(spec.get("cbmc", {}))
    proj.decoders = dict(spec.get("decoders", {}))
    clients = spec.get("clients", [])
    for c in clients:
        if c not in prog.functions:
            raise ValueError(f"client {c} is not a C function of the project"
                             + (f" ({prog.unsupported[c]})" if c in prog.unsupported else ""))
        cs = clients[c] if isinstance(clients, dict) else {}
        proj.clients[c] = Client(c, list(cs.get("requires", [])), list(cs.get("observations", ["ret"])),
                                 list(prog[c].requires))
    if spec.get("callbacks", "pure") == "stateful":
        for fn in prog.functions.values():
            fn.stateful_callbacks = True
    elif spec.get("callbacks", "pure") != "pure":
        raise ValueError(f"callbacks must be \"pure\" or \"stateful\", not {spec['callbacks']!r}")
    known = set(prog.functions) - set(proj.clients)
    for name, fn in prog.functions.items():
        v = _Calls(known, [n for n, t in fn.params if isinstance(t, CPtr)])
        v.visit(fn.body)
        proj.calls[name] = v.calls
        for cp, c, i, line in v.arg_flows:
            proj.arg_edges.append(ArgEdge(name, cp, c, prog[c].params[i][0], line))
    from .flows import all_flows        # return values reaching a later call's argument (flows.py)
    seen = set()
    for fl in all_flows(prog, known):
        for q, b in fl.binding.items():
            e = Edge(fl.producer, fl.consumer, q, fl.caller, fl.line)
            if b == ("ret",) and e.key() not in seen:
                seen.add(e.key())
                proj.edges.append(e)
    if proj.migrate is not None:      # flows inside code that is not migrated are library-internal
        mig = set(proj.functions)
        proj.edges = [e for e in proj.edges if e.producer in mig and e.consumer in mig
                      and (e.caller in mig or e.caller in proj.clients)]
        proj.arg_edges = [e for e in proj.arg_edges if e.caller in mig and e.callee in mig]
    return proj
