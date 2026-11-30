"""The interface crate with the transported tests: compiled with `cargo test --no-run`.

The crate is the accepted interface as `semadapt.mtypes.stubs` builds it (struct and enum
declarations, `unimplemented!()` bodies, opaque stubs for names the interface uses but does not
define), with `#[derive(Debug, PartialEq)]` on every struct so the tests can `assert_eq!`, and the
tests in a `#[cfg(test)]` module. Compiling proves the tests are well-typed against the interface;
running them needs an implementation of it.
"""
from __future__ import annotations

from pathlib import Path

from ..mtypes.c_to_rust.stubs import Build, build

DERIVE = "#[derive(Debug, PartialEq)]\n"


def module(tests: list) -> str:
    body = "\n\n".join("    " + t.replace("\n", "\n    ") for t in tests)
    return "\n#[cfg(test)]\n#[allow(unused_mut, unused_parens, clippy::all)]\nmod cft_tests {\n    use super::*;\n\n" + body + "\n}\n"


def build_with_tests(doc: dict, signatures: list, tests: list, crate: Path, name: str) -> Build:
    return build(doc, signatures, crate, name, derive=DERIVE, tests=module(tests))
