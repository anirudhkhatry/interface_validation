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
      "N": 3
    }

Data-flow edges are found syntactically inside each caller: a call's result that is
passed (directly, or through a local variable assigned once from the call) as an argument
to another call. Out-parameter-mediated flows are not tracked yet.

Argument edges record a caller passing one of its own pointer parameters, unchanged, to a
callee (`f1(T *p) { f2(p); }`): the callee then reads or writes memory the caller only
holds through its own interface, so the two Rust interfaces must agree on mutability.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from pycparser import c_ast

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
class Project:
    name: str
    root: Path
    program: CProgram
    entry_points: list
    observations: dict
    fixed_interfaces: dict
    direct_composition: bool = False
    N: int = 3
    calls: dict = field(default_factory=dict)      # caller -> [callee] (in order)
    edges: list = field(default_factory=list)
    arg_edges: list = field(default_factory=list)

    @property
    def functions(self) -> list[str]:
        return list(self.program.functions)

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
            if p is not None and isinstance(node.init, c_ast.FuncCall):
                self.assigned[node.name] = p
        self.generic_visit(node)

    def visit_Assignment(self, node):
        if node.op == "=" and isinstance(node.lvalue, c_ast.ID):
            p = self._producer(node.rvalue) if isinstance(node.rvalue, c_ast.FuncCall) else None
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
                   spec.get("direct_composition", False), spec.get("N", 3))
    known = set(prog.functions)
    for name, fn in prog.functions.items():
        v = _Calls(known, [n for n, t in fn.params if isinstance(t, CPtr)])
        v.visit(fn.body)
        proj.calls[name] = v.calls
        for p, c, i, line in v.edges:
            proj.edges.append(Edge(p, c, prog[c].params[i][0], name, line))
        for cp, c, i, line in v.arg_flows:
            proj.arg_edges.append(ArgEdge(name, cp, c, prog[c].params[i][0], line))
    return proj
