"""Persistent migration state (README-2, "Suggested Agent State").

Representation decisions (contracts), validation evidence (findings/counterexamples) and
implementation status are kept separate. Everything is plain JSON so a run can stop while
an LLM batch is pending and resume later.

Mapping status:        proposed -> falsified | vacuous (requires admits no input) | inconclusive (a check
                       timed out, or no execution within the bound) | validated | certified -> frozen
Implementation status: not_started | compiling | failing_tests | passing_tests
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import dsl
from .syntax import parse_signature, parse_term, print_signature, print_term

MAPPING_STATUSES = ("proposed", "falsified", "vacuous", "inconclusive", "validated", "certified")
# The note's report vocabulary (Step 7) for each stored status.
VERDICTS = {"proposed": "-", "falsified": "refuted", "vacuous": "vacuous", "inconclusive": "unknown (undecided)",
            "validated": "unknown (bounded)", "certified": "verified"}


@dataclass
class Contract:
    """Textual contract for one function: f_t(alpha(x)) = beta(x, f_s(x)) under requires."""
    target: str                                  # Rust signature text
    alpha: dict                                  # rust param -> term text
    beta_ret: str                                # term text over Return / Pre / Post
    beta_post: dict = field(default_factory=dict)  # rust &mut param -> term text
    requires: list = field(default_factory=list)   # predicate texts (D)
    obligations: list = field(default_factory=list)
    rationale: str = ""
    invariants: list = field(default_factory=list)  # proposed loop invariants (predicate texts), never trusted

    def signature(self, structs) -> dsl.RSig:
        return parse_signature(self.target, structs)

    def adapter(self, structs) -> dsl.Adapter:
        p = lambda s: parse_term(s, structs)
        return dsl.Adapter(domain=[p(r) for r in self.requires],
                           alpha={k: p(v) for k, v in self.alpha.items()},
                           gamma_ret=p(self.beta_ret),
                           gamma_post={k: p(v) for k, v in self.beta_post.items()},
                           obligations=[p(o) for o in self.obligations])

    @staticmethod
    def from_adapter(sig: dsl.RSig, m: dsl.Adapter, rationale: str = "") -> "Contract":
        return Contract(print_signature(sig), {k: print_term(v) for k, v in m.alpha.items()},
                        print_term(m.gamma_ret), {k: print_term(v) for k, v in m.gamma_post.items()},
                        [print_term(d) for d in m.domain], [print_term(o) for o in m.obligations], rationale)

    def text(self) -> str:
        lines = [f"target    {self.target}"]
        if self.requires:
            lines.append(f"requires  {' && '.join(self.requires)}")
        for k, v in self.alpha.items():
            lines.append(f"alpha.{k:<4} = {v}")
        lines.append(f"beta.ret   = {self.beta_ret}")
        for k, v in self.beta_post.items():
            lines.append(f"beta.post.{k} = {v}")
        for o in self.obligations:
            lines.append(f"oblig      {o}")
        for i in self.invariants:
            lines.append(f"invariant  {i}")
        return "\n".join(lines)


@dataclass
class FunctionState:
    name: str
    source_sig: str
    contract: Contract | None = None
    mapping_status: str = "proposed"
    status_reason: str = ""
    frozen: bool = False
    implementation: str | None = None
    implementation_status: str = "not_started"
    feedback: str = ""                          # pending test/compiler feedback for the next attempt
    assumptions: list = field(default_factory=list)   # assumption report (checks.assumption_report)
    history: list = field(default_factory=list)


@dataclass
class EdgeState:
    key: str
    producer: str
    consumer: str
    param: str
    caller: str
    requirement: str = "unchecked"     # unchecked | direct | adapter | impossible
    adapter: str | None = None         # term text over the producer's target value `v`
    status: str = "unchecked"          # conversions (M4): verified | validated | refuted | missing | impossible
    attempts: list = field(default_factory=list)   # refuted LLM conversions with counterexamples (CEGIS)


@dataclass
class CounterexampleState:
    id: str
    check: str                 # A | B | C | D
    obligation: str
    source_inputs: dict
    mapped_values: dict
    affected: list
    repair_status: str = "open"   # open | repaired | dismissed
    round: int = 0
    confirmed: bool | None = None  # replayed on the compiled C (replay.py); None = not replayed
    replay: str = ""
    witnesses: list = field(default_factory=list)   # confirmed concrete C inputs: [{"function", "inputs"}]


@dataclass
class MigrationState:
    project: str
    types: str = ""                                   # Rust type declarations (structs)
    functions: dict = field(default_factory=dict)     # name -> FunctionState
    edges: dict = field(default_factory=dict)         # key -> EdgeState
    observations: dict = field(default_factory=dict)  # entry point -> [observable]
    counterexamples: list = field(default_factory=list)
    pending_batches: list = field(default_factory=list)
    log: list = field(default_factory=list)
    round: int = 0          # interface rounds
    impl_round: int = 0     # implementation rounds

    def note(self, msg: str):
        self.log.append(f"[round {self.round}] {msg}")

    def save(self, path: str | Path):
        Path(path).write_text(json.dumps(asdict(self), indent=2))

    @staticmethod
    def load(path: str | Path) -> "MigrationState":
        d = json.loads(Path(path).read_text())
        fns = {}
        for k, v in d["functions"].items():
            c = v.pop("contract")
            fns[k] = FunctionState(**v, contract=Contract(**c) if c else None)
        d["functions"] = fns
        d["edges"] = {k: EdgeState(**v) for k, v in d["edges"].items()}
        d["counterexamples"] = [CounterexampleState(**c) for c in d["counterexamples"]]
        return MigrationState(**d)

    def frozen(self) -> bool:
        return all(f.frozen for f in self.functions.values())

    def table(self) -> str:
        rows = [f"{'function':<12} {'mapping':<13} {'verdict':<20} {'impl':<14} target"]
        for f in self.functions.values():
            tgt = f.contract.target if f.contract else "-"
            rows.append(f"{f.name:<12} {f.mapping_status + ('*' if f.frozen else ''):<13} "
                        f"{VERDICTS.get(f.mapping_status, '-'):<20} {f.implementation_status:<14} {tgt}")
        return "\n".join(rows)


def stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")
