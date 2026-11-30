"""Build an accepted proposal's Rust interface as a crate and check that it compiles.

    python3 -m semadapt.mtypes.c_to_rust stubs SRC PROPOSAL.json --out DIR

writes DIR/Cargo.toml and DIR/src/lib.rs and runs `cargo check` on it:
  - every struct mapping of the proposal as `pub struct Rust { pub field: T, ... }` (the proposed field
    types; a generic mapping gets a PhantomData field for its parameters) and every enum of "enums";
  - every function signature the checker prints, as `pub fn ... { unimplemented!() }`;
  - an opaque stub for every type or module the proposal uses but does not define (`Config`,
    `libc::FILE`), found from the compiler's "cannot find" errors and repeated until nothing is
    missing. These are reported: the interface itself does not define them.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .report import _ident

HEADER = ("#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]\n"
          "use core::ffi::*;\nuse std::cell::RefCell;\nuse std::rc::{Rc, Weak};\n"
          "use std::collections::*;\n")


@dataclass
class Build:
    ok: bool
    source: str
    errors: list = field(default_factory=list)       # [{"code", "message", "line"}]
    external: list = field(default_factory=list)     # stubbed names the interface does not define
    duplicates: list = field(default_factory=list)   # Rust names mapped twice (the second is dropped)


def _generics(rust: str) -> tuple:
    """(name, "<'a, T>" or "", PhantomData field or "") of a struct mapping's Rust spelling."""
    m = re.match(r"^\s*([A-Za-z_]\w*)\s*(<.*>)?\s*$", rust)
    if not m:
        return rust.strip(), "", ""
    name, gen = m.group(1), m.group(2) or ""
    if not gen:
        return name, "", ""
    params = [p.strip() for p in gen[1:-1].split(",") if p.strip()]
    parts = [f"&{p} ()" if p.startswith("'") else p.split(":")[0].strip() for p in params]
    return name, gen, f"    pub _p: core::marker::PhantomData<({', '.join(parts)},)>,\n"


def declarations(doc: dict, derive: str = "") -> tuple:
    """(Rust declarations of the proposal's enums and struct mappings, [duplicate names]). `derive`:
    an attribute put on every struct (e.g. `#[derive(Debug, PartialEq)]` for tests that compare)."""
    out, seen, dups = [], set(), []
    for name, v in (doc.get("enums") or {}).items():
        variants = v.items() if isinstance(v, dict) else [(x, None) for x in v]
        body = ", ".join(f"{k} = {d}" if d is not None else k for k, d in variants)
        out.append(f"#[derive(Clone, Copy, PartialEq, Eq, Debug)]\npub enum {name} {{ {body} }}\n")
        seen.add(name)
    for key, st in (doc.get("structs") or {}).items():
        if not isinstance(st, dict):
            continue
        name, gen, phantom = _generics(st.get("rust", key))
        if name in seen:
            dups.append(name)
            continue
        seen.add(name)
        fields = []
        for f, t in (st.get("fields") or {}).items():
            if isinstance(t, dict):
                t = t.get("type")
            if t:
                fields.append(f"    pub {_ident(f)}: {t},\n")
        out.append(f"{derive}pub struct {name}{gen} {{\n{''.join(fields)}{phantom}}}\n")
    return "".join(out), dups


def _arity(source: str, name: str) -> tuple:
    """(lifetimes, type parameters) the source uses `name` with: `MaxHeap<'a, T>` -> (1, 1)."""
    m = re.search(r"\b" + re.escape(name) + r"\s*<", source)
    if not m:
        return 0, 0
    depth, i, args, cur = 1, m.end(), [], ""
    while i < len(source) and depth:
        ch = source[i]
        depth += (ch == "<") - (ch == ">")
        if depth == 1 and ch == ",":
            args.append(cur.strip())
            cur = ""
        elif depth:
            cur += ch
        i += 1
    args.append(cur.strip())
    args = [a for a in args if a]
    lts = sum(1 for a in args if a.startswith("'"))
    return lts, len(args) - lts


def _stub(name: str, indent: str = "", derive: str = "", source: str = "") -> str:
    # braced, not `struct X;`: a unit struct is also a value, and a parameter `x: *mut x` would then be
    # read as a pattern of that value; with the parameters the interface uses it with (`MaxHeap<'a, T>`)
    lts, tys = _arity(source, name)
    if not lts and not tys:
        return f"{indent}{derive}pub struct {name} {{ _opaque: () }}\n"
    ps = [f"'l{i}" for i in range(lts)] + [f"T{i}" for i in range(tys)]
    phantom = ", ".join([f"&'l{i} ()" for i in range(lts)] + [f"T{i}" for i in range(tys)])
    return f"{indent}{derive}pub struct {name}<{', '.join(ps)}> {{ _opaque: core::marker::PhantomData<({phantom},)> }}\n"


def cargo_check(crate: Path, tests: bool = False) -> list:
    """`cargo check` of a crate (`cargo test --no-run` with tests): [(code, message, source line)]."""
    cmd = ["cargo", "test", "--no-run"] if tests else ["cargo", "check"]
    r = subprocess.run([*cmd, "--offline", "--quiet", "--message-format=json"], cwd=crate,
                       capture_output=True, text=True, timeout=600,
                       env={**os.environ, "CARGO_TARGET_DIR": str(crate / "target")})
    lines = (crate / "src" / "lib.rs").read_text().splitlines()
    errs = []
    for line in r.stdout.splitlines():
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = m.get("message") if m.get("reason") == "compiler-message" else None
        if not msg or msg.get("level") != "error" or msg.get("message", "").startswith("aborting"):
            continue
        ln = msg["spans"][0]["line_start"] if msg.get("spans") else 0
        errs.append(((msg.get("code") or {}).get("code") or "", msg["message"],
                     lines[ln - 1].strip() if 0 < ln <= len(lines) else ""))
    if r.returncode != 0 and not errs:
        tail = [l for l in (r.stderr or "").splitlines() if l.strip()]
        errs.append(("cargo", tail[-1] if tail else "cargo check failed", ""))
    return errs


def write_crate(crate: Path, name: str, source: str):
    (crate / "src").mkdir(parents=True, exist_ok=True)
    pkg = re.sub(r"[^a-z0-9_]", "_", name.lower()) or "interface"
    if pkg[0].isdigit():
        pkg = "p_" + pkg                         # a cargo package name cannot start with a digit
    (crate / "Cargo.toml").write_text(f'[package]\nname = "{pkg}_interface"\nversion = "0.1.0"\n'
                                      f'edition = "2021"\n\n[lib]\npath = "src/lib.rs"\n')
    (crate / "src" / "lib.rs").write_text(source)


def build(doc: dict, signatures: list, crate: Path, name: str = "interface", derive: str = "",
          tests: str = "") -> Build:
    """Write the interface crate to `crate` and check it, stubbing what the interface does not
    define until nothing is missing. `tests`: a test module appended to lib.rs (then checked with
    `cargo test --no-run`); `derive`: an attribute for every struct."""
    decls, dups = declarations(doc, derive)
    body = "\n".join(f"pub {s} {{ unimplemented!() }}" for s in signatures) + "\n"
    top, mods = set(), {}
    for _ in range(10):
        used = decls + body
        stubs = "".join(_stub(x, "", derive, used) for x in sorted(top)) + "".join(
            f"pub mod {m} {{\n" + "".join(_stub(x, "    ", derive, used) for x in sorted(xs)) + "}\n"
            for m, xs in sorted(mods.items()))
        source = HEADER + stubs + decls + body + tests
        write_crate(crate, name, source)
        errs = cargo_check(crate, bool(tests))
        new = False
        for _, msg, _ in errs:
            m = re.search(r"cannot find type `(\w+)` in (?:module|crate) `(\w+)`", msg)
            if m and m.group(1) not in mods.setdefault(m.group(2), set()):
                mods[m.group(2)].add(m.group(1))
                new = True
                continue
            m = re.search(r"cannot find (?:module or crate|crate|module) `(\w+)`", msg)
            if m and m.group(1) not in mods:
                mods[m.group(1)] = set()
                new = True
                continue
            m = re.search(r"cannot find type `(\w+)` in this scope", msg)
            if m and m.group(1) not in top:
                top.add(m.group(1))
                new = True
        if not new:
            break
    external = sorted(top) + sorted(f"{m}::{x}" for m, xs in mods.items() for x in xs)
    return Build(not errs, source, [{"code": c, "message": m, "line": l} for c, m, l in errs], external, dups)
