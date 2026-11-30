"""Build and run a CBench project against a generated test main (ported from the relational-mutation-
testing baseline's `rmt/cbench.py`, only what stage 2 uses; the build is unchanged).

The project's tree is `datasets/CRUST_bench/<project>/cbench/tree.json`: every file the build reads, at
its CBench path, taken from the project's `c/` or from `cbench/vendor/` (make_data.py). `Project` materializes it
once in its scratch directory; `Project.run(test_c, patch=...)` copies it, applies `patch`
({relpath: new contents}), compiles the library sources plus the test main with gcc and runs it.

The build: library sources are the `.c` files under `src/` (else the project root) outside test,
example, tool and vendor directories, minus the ones defining `main` and the ones another source
`#include`s; header-only projects get a translation unit including every header; every directory
holding a header (and its ancestors) is on the include path; an include that resolves nowhere but
names a project header gets a forwarding shim; compile flags and link libraries fall back through
fixed lists; on an undefined symbol the sources (outside the library set, without `main`) that
define it are linked in. The test main runs with a timeout and empty stdin.

One change from rmt.cbench: the test main runs in its own build directory, not in the process's
working directory, where the concurrent drivers of a project raced on files with the same relative
name (a driver of file2str writes, reads and removes `file2str_test_input.bin`).
"""
from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "datasets" / "CRUST_bench"
MUTANTS = ROOT / "datasets" / "CRUST_bench_mutants"     # <project>/mutants.json (mutants.py)


def cbench(project: str) -> Path:
    """The project's CBench tree: tree.json and vendor/ (the files its c/ lacks)."""
    return DATASETS / project / "cbench"

MAIN_RE = re.compile(r"^[ \t]*(?:int|void)[ \t\n]+main[ \t]*\(", re.M)

SKIP_DIRS = {
    ".git", "build", "target", "test", "tests", "unit_tests", "testing",
    "bin", "app", "apps", "demo", "demos", "example", "examples",
    "benchmark", "benchmarks", "bench", "fuzz", "tools", "vendor", "third_party",
    "unity", "contrib", "doc", "docs",
}

LIB_SETS = (["-lm"], ["-lm", "-lpthread"], ["-lm", "-lpthread", "-lcrypto", "-lssl"])

# -fcommon: the pre-gcc-10 handling of tentative definitions, which projects sharing headers
# between translation units rely on.
CFLAGS = ["-w", "-std=gnu11", "-g", "-O0", "-fcommon"]

# Plain first, then -march=native (SIMD intrinsics), then gnu99 as well.
CFLAG_SETS = (
    CFLAGS,
    CFLAGS + ["-march=native"],
    CFLAGS + ["-march=native", "-std=gnu99"],
)

INCLUDED_C_RE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*[<"]([^">]+\.c)[>"]', re.M)
INCLUDE_RE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*[<"]([^">]+)[>"]', re.M)
# ld's --wrap protocol: a source defining __wrap_X / calling __real_X needs -Wl,--wrap=X.
WRAP_RE = re.compile(r"\b__(?:wrap|real)_(\w+)\b")
UNDEF_RE = re.compile(r"undefined reference to [`'\"]([A-Za-z_]\w*)")

SHIM_DIR = "_rmt_shims"
HEADER_TU = "_rmt_header_tu.c"


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _lib_root(proj):
    return proj / "src" if (proj / "src").is_dir() else proj


def _walk(proj, suffix):
    out = []
    for f in sorted(_lib_root(proj).rglob(f"*{suffix}")):
        if any(part in SKIP_DIRS for part in f.relative_to(proj).parts):
            continue
        out.append(f)
    return out


def _all_sources(proj):
    """Every .c under the project, skipping only VCS/build output."""
    out = []
    for f in sorted(proj.rglob("*.c")):
        if any(p in (".git", "build", "target") for p in f.relative_to(proj).parts):
            continue
        out.append(f)
    return out


def _included_c_files(proj, texts):
    """Relative paths of .c files that another translation unit `#include`s (amalgamation builds)."""
    by_rel = {f.relative_to(proj).as_posix(): f for f in _all_sources(proj)}
    included = set()
    for text in texts:
        for inc in INCLUDED_C_RE.findall(text):
            inc = inc.lstrip("./")
            for rel in by_rel:
                if rel == inc or rel.endswith("/" + inc):
                    included.add(rel)
    return included


def _wrap_flags(texts):
    syms = set()
    for text in texts:
        syms.update(WRAP_RE.findall(text))
    return [f"-Wl,--wrap={s}" for s in sorted(syms)]


def _defines(text, sym):
    """Does `text` look like it *defines* sym (not merely calls it)?"""
    pat = re.compile(r"^[^#/\n]*?\b" + re.escape(sym) + r"[ \t]*\([^;]*$", re.M)
    return bool(pat.search(text))


def _write_include_shims(proj, texts, incdirs):
    """A one-line forwarding header for an include that resolves nowhere on the include path but
    names a project header (exactly, or once punctuation is normalised)."""
    headers = [f for f in proj.rglob("*.h")
               if not any(p in (".git", "build", "target") for p in f.relative_to(proj).parts)]
    by_base, by_norm = {}, {}
    for h in headers:
        by_base.setdefault(h.name, h)
        by_norm.setdefault(_norm(h.name), h)

    wanted = set()
    for text in texts:
        for inc in INCLUDE_RE.findall(text):
            if not inc.endswith((".h", ".hpp")):
                continue
            if any((d / inc).exists() for d in incdirs):
                continue
            wanted.add(inc)

    shim = proj / SHIM_DIR
    made = False
    for inc in sorted(wanted):
        base = Path(inc).name
        target = by_base.get(base) or by_norm.get(_norm(base))
        if target is None or target.name == base and (proj / inc) == target:
            continue
        dest = shim / inc
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(f'#include "{target}"\n')
        made = True
    return shim if made else None


def _include_dirs(proj):
    dirs = {proj, proj / "src", proj / "include"}
    for f in proj.rglob("*.h"):
        if any(part in (".git", "build", "target") for part in f.parts):
            continue
        d = f.parent
        while True:
            dirs.add(d)
            if d == proj or proj not in d.parents:
                break
            d = d.parent
    return sorted(d for d in dirs if d.is_dir())


def tree(project: str) -> dict:
    """{relpath in the CBench tree: absolute path of its contents} for a project with a CBench tree."""
    t = json.loads((cbench(project) / "tree.json").read_text())
    return {rel: (DATASETS / project / src) if src.startswith("c/") else (cbench(project) / src)
            for rel, src in t["files"].items()}


def materialize(project: str, dest: Path) -> Path:
    """Write the project's CBench tree (tree.json) under `dest`."""
    t = json.loads((cbench(project) / "tree.json").read_text())
    dest.mkdir(parents=True, exist_ok=True)
    for d in t.get("dirs", []):
        (dest / d).mkdir(parents=True, exist_ok=True)
    for rel, src in tree(project).items():
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest / rel)
    return dest


@dataclass
class RunResult:
    stage: str          # "compile" | "link" | "run" | "ok"
    ok: bool
    returncode: int = 0
    stdout: str = ""
    stderr: str = ""
    detail: str = ""    # compiler/linker diagnostics, truncated

    @property
    def passed(self):
        """A test main passes iff it built AND exited 0."""
        return self.ok and self.returncode == 0


class Project:
    """A project with a CBench tree prepared for repeated build-and-run cycles. `project`: the datasets/CRUST_bench/ name;
    `label`: the name in the scratch directory's prefix (the baseline's name, as rmt.cbench used)."""

    def __init__(self, project, label=None):
        if not (cbench(project) / "tree.json").exists():
            raise FileNotFoundError(cbench(project) / "tree.json")
        self.name = project
        self._tmp = tempfile.TemporaryDirectory(prefix=f"rmt_{label or project}_")
        self.workdir = Path(self._tmp.name)
        # outside the build directories b<n>, so the copies never include it
        self._src = tempfile.TemporaryDirectory(prefix=f"cft_tree_{project}_")
        self.path = materialize(project, Path(self._src.name) / "proj")

        srcs = _walk(self.path, ".c")
        self.headers = [f.relative_to(self.path).as_posix() for f in _walk(self.path, ".h")]
        self.sources = [f.relative_to(self.path).as_posix() for f in srcs]
        self.mains = [s for s in self.sources
                      if MAIN_RE.search((self.path / s).read_text(errors="ignore"))]
        # amalgamation includes, scanned from library candidates only (a test TU may include the
        # library source; that must not disqualify it)
        texts = [self.read(s) for s in self.sources
                 if s not in self.mains] + [self.read(h) for h in self.headers]
        included = _included_c_files(self.path, texts)
        # header-only: no .c at all, or a lone .c that is just a driver main
        self.lib_sources = [s for s in self.sources if s not in self.mains and s not in included]
        self.header_only = not self.lib_sources
        self.extra_sources = []  # sources outside the library set the linker needed
        self.link_libs = None    # discovered on first successful link, then reused
        self.cflags = None       # first CFLAG_SETS entry that compiled everything
        self.ldflags = _wrap_flags(texts)
        # one Project is shared by a project's mutants, which run concurrently
        self._seq = itertools.count()

    def close(self):
        self._tmp.cleanup()
        self._src.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def read(self, relpath):
        return (self.path / relpath).read_text(errors="ignore")

    def _missing_symbol_sources(self, ld_stderr):
        """Sources outside the library set (without `main`) that define a symbol the link is missing."""
        syms = set(UNDEF_RE.findall(ld_stderr))
        if not syms:
            return []
        taken = set(self.lib_sources) | set(self.extra_sources) | set(self.mains)
        out = []
        for f in _all_sources(self.path):
            rel = f.relative_to(self.path).as_posix()
            if rel in taken:
                continue
            text = f.read_text(errors="ignore")
            if MAIN_RE.search(text):
                continue
            if any(_defines(text, s) for s in syms):
                out.append(rel)
        return out

    def run(self, test_c=None, patch=None, timeout=20, stdout_limit=8000):
        """Compile the library (with `patch` applied) plus `test_c`, then run it.

        patch: {relpath: new_contents}. test_c: source text providing main().
        With test_c=None this is a build-only probe (link against a stub main).
        """
        d = self.workdir / f"b{next(self._seq)}"
        if d.exists():
            shutil.rmtree(d)
        shutil.copytree(self.path, d / "proj", symlinks=True,
                        ignore=shutil.ignore_patterns(".git"))
        proj = d / "proj"
        for rel, text in (patch or {}).items():
            (proj / rel).write_text(text)

        incdirs = _include_dirs(proj)
        shim = _write_include_shims(
            proj, [(proj / s).read_text(errors="ignore")
                   for s in self.lib_sources + self.headers], incdirs)
        incs = [f"-I{p}" for p in ([shim] if shim else []) + incdirs]

        srcs = [proj / s for s in self.lib_sources]
        if self.header_only:
            tu = proj / HEADER_TU
            tu.write_text("".join(f'#include "{proj / h}"\n' for h in self.headers))
            srcs = [tu]

        main_c = d / "_rmt_main.c"
        main_c.write_text(test_c if test_c is not None else "int main(void){return 0;}\n")
        srcs = srcs + [proj / s for s in self.extra_sources] + [main_c]

        objs, fail = [], None
        for base in ([self.cflags] if self.cflags else CFLAG_SETS):
            cflags = list(base)
            objs, fail = [], None
            for f in srcs:
                obj = d / (f.name + f".{len(objs)}.o")
                r = subprocess.run(["gcc", "-c", *cflags, str(f), "-o", str(obj), *incs],
                                   capture_output=True, text=True, timeout=180)
                if r.returncode != 0:
                    who = "test main" if f == main_c else f.name
                    fail = f"[{who}]\n{r.stderr[-3000:]}"
                    break
                objs.append(str(obj))
            if fail is None:
                self.cflags = list(base)
                break
        if fail is not None:
            return RunResult("compile", False, detail=fail)

        exe = d / "_rmt_exe"
        # link; on undefined symbols pull in the sources that define them (once per project)
        for _ in range(4):
            tries = [self.link_libs] if self.link_libs else list(LIB_SETS)
            for libs in tries:
                r = subprocess.run(["gcc", *objs, "-o", str(exe), *self.ldflags, *libs],
                                   capture_output=True, text=True, timeout=180)
                if r.returncode == 0:
                    self.link_libs = libs
                    break
            if r.returncode == 0:
                break
            new = self._missing_symbol_sources(r.stderr)
            if not new:
                return RunResult("link", False, detail=r.stderr[-3000:])
            for s in new:
                obj = d / (Path(s).name + f".x{len(objs)}.o")
                c = subprocess.run(["gcc", "-c", *(self.cflags or CFLAGS),
                                    str(proj / s), "-o", str(obj), *incs],
                                   capture_output=True, text=True, timeout=180)
                if c.returncode != 0:
                    return RunResult("link", False, detail=r.stderr[-3000:])
                objs.append(str(obj))
                self.extra_sources.append(s)
        else:
            return RunResult("link", False, detail=r.stderr[-3000:])

        try:
            p = subprocess.run([str(exe)], capture_output=True, text=True,
                               timeout=timeout, input="", cwd=d,
                               env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
        except subprocess.TimeoutExpired:
            return RunResult("run", True, returncode=124, stderr="TIMEOUT")
        return RunResult("ok", True, returncode=p.returncode,
                         stdout=p.stdout[-stdout_limit:], stderr=p.stderr[-4000:])
