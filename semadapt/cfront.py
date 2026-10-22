"""C front end: pycparser-based parsing plus a symbolic/concrete interpreter.

Supported subset: integer scalars, pointers to integer arrays (one region per pointer
parameter, regions disjoint), `void *` contexts, function-pointer callbacks (modelled
as uninterpreted functions), loops/branches/short-circuiting, and calls to other
functions in the same file. Undefined behaviour (NULL/out-of-bounds access, signed
overflow, division by zero) ends the path with an 'ub' outcome.

Structs: struct values are `StructV`s (by value: params, locals, returns, initializer lists,
compound literals); memory reached through a struct pointer parameter is field-sensitive —
one region per leaf field, named `"<param>.<field>[.<subfield>]"`, all sharing the
parameter's allocated size.

Real-code support (CRUST-bench): GNU/C11 noise is neutralised by the preprocessor
(`__attribute__`, `inline`, `__extension__`, `restrict`, `_Static_assert`, `#pragma`); the
prelude defines the <stdint.h>/<limits.h> names; scalar typedefs, enums (constants are
`int`s), `switch` (cases tried in order, fall-through until `break`), bit builtins
(`__builtin_parity/popcount/clz/ctz[l|ll]`, `__builtin_expect`), `labs`, `memcpy`/`memmove`/
`memset` on integer regions and `memcmp` on byte regions (returns -1/0/1), file-scope
`const` scalars and read-only tables (writes are UB), local fixed-size arrays (a fresh region
per declaration; uninitialised cells are unspecified symbols), and `sizeof` (struct size =
sum of leaf sizes, no padding). I/O is ignored: `printf`/`fprintf`/`puts`/`putchar`/`assert`
evaluate their non-string arguments and return 0. Functions outside the subset (floating
point, varargs, ...) are skipped at parse time and reported in `CProgram.unsupported`; mutable
globals are recorded and rejected on use; pointers to never-defined structs are opaque.

Preconditions are written as annotations immediately before a function:

    //@ requires valid(a, n)
    //@ requires *len < cap && storage(a, cap)
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field

import z3
from pycparser import c_ast, c_parser

from . import dsl
from .engine import BoundExceeded, Outcome, PathCtx
from .ranges import no_overflow
from .types import (C_INT, CFunPtr, CInt, CPtr, CStruct, CVoid, TAny, Type, leaf_paths)
from .values import (BV64, BoolV, FunV, IntV, OpaqueV, PtrV, StructV, UnitV, concretize, convert_int,
                     get_path, set_path, u64)

PRELUDE = """typedef unsigned long size_t;
typedef long ptrdiff_t;
typedef long ssize_t;
typedef signed char int8_t;
typedef short int16_t;
typedef int int32_t;
typedef long int64_t;
typedef unsigned char uint8_t;
typedef unsigned short uint16_t;
typedef unsigned int uint32_t;
typedef unsigned long uint64_t;
typedef unsigned char u_int8_t;
typedef unsigned short u_int16_t;
typedef unsigned int u_int32_t;
typedef unsigned long u_int64_t;
typedef signed char int_least8_t;
typedef short int_least16_t;
typedef int int_least32_t;
typedef long int_least64_t;
typedef unsigned char uint_least8_t;
typedef unsigned short uint_least16_t;
typedef unsigned int uint_least32_t;
typedef unsigned long uint_least64_t;
typedef signed char int_fast8_t;
typedef long int_fast16_t;
typedef long int_fast32_t;
typedef long int_fast64_t;
typedef unsigned char uint_fast8_t;
typedef unsigned long uint_fast16_t;
typedef unsigned long uint_fast32_t;
typedef unsigned long uint_fast64_t;
typedef long intptr_t;
typedef unsigned long uintptr_t;
typedef long intmax_t;
typedef unsigned long uintmax_t;
typedef long time_t;
typedef long clock_t;
typedef long off_t;
typedef _Bool bool;
typedef struct __semadapt_FILE FILE;
typedef struct __semadapt_va_list *va_list;
extern FILE *stdin, *stdout, *stderr;
#define NULL ((void*)0)
#define true 1
#define false 0
#define CHAR_BIT 8
#define SCHAR_MAX 127
#define SCHAR_MIN (-128)
#define UCHAR_MAX 255
#define CHAR_MAX 127
#define CHAR_MIN (-128)
#define SHRT_MAX 32767
#define SHRT_MIN (-32768)
#define USHRT_MAX 65535
#define INT_MAX 2147483647
#define INT_MIN (-2147483647-1)
#define UINT_MAX 4294967295U
#define LONG_MAX 9223372036854775807L
#define LONG_MIN (-9223372036854775807L-1)
#define ULONG_MAX 18446744073709551615UL
#define LLONG_MAX 9223372036854775807L
#define LLONG_MIN (-9223372036854775807L-1)
#define ULLONG_MAX 18446744073709551615UL
#define INT8_MAX 127
#define INT8_MIN (-128)
#define UINT8_MAX 255
#define INT16_MAX 32767
#define INT16_MIN (-32768)
#define UINT16_MAX 65535
#define INT32_MAX 2147483647
#define INT32_MIN (-2147483647-1)
#define UINT32_MAX 4294967295U
#define INT64_MAX 9223372036854775807L
#define INT64_MIN (-9223372036854775807L-1)
#define UINT64_MAX 18446744073709551615UL
#define SIZE_MAX 18446744073709551615UL
#define EXIT_SUCCESS 0
#define EXIT_FAILURE 1
"""

# GNU / C11 extensions neutralised by the preprocessor (gcc -E -D...)
_PP_DEFINES = ["-D__attribute__(x)=", "-D__attribute(x)=", "-D__inline=", "-D__inline__=", "-Dinline=",
               "-D__extension__=", "-D__restrict=", "-D__restrict__=", "-Drestrict=", "-D_Noreturn=",
               "-D__volatile__=volatile", "-D__const=const", "-D_Static_assert(...)=",
               "-D__asm__(...)=", "-D__declspec(x)=", "-D__forceinline=",
               "-U__GNUC__", "-U__BMI2__", "-U__SSE2__", "-U__AVX2__"]

_TYPE_NAMES = {
    ("int",): CInt(32, True), ("signed",): CInt(32, True), ("signed", "int"): CInt(32, True),
    ("unsigned",): CInt(32, False), ("unsigned", "int"): CInt(32, False),
    ("long",): CInt(64, True), ("long", "int"): CInt(64, True), ("long", "long"): CInt(64, True),
    ("unsigned", "long"): CInt(64, False), ("unsigned", "long", "long"): CInt(64, False),
    ("size_t",): CInt(64, False), ("uint64_t",): CInt(64, False),
    ("ptrdiff_t",): CInt(64, True), ("ssize_t",): CInt(64, True), ("int64_t",): CInt(64, True),
    ("int32_t",): CInt(32, True), ("uint32_t",): CInt(32, False),
    ("char",): CInt(8, True), ("signed", "char"): CInt(8, True),
    ("unsigned", "char"): CInt(8, False), ("uint8_t",): CInt(8, False),
    ("short",): CInt(16, True), ("unsigned", "short"): CInt(16, False),
    ("_Bool",): CInt(8, False), ("bool",): CInt(8, False),
    ("void",): CVoid(),
}


class CUnsupported(Exception):
    pass


def _where(node) -> str:
    c = getattr(node, "coord", None)
    if c is None or not c.line or (c.file and not c.file.endswith("src.c")):
        return ""
    return f" (line {c.line})"


_SCALAR_WORDS = {"signed", "unsigned", "char", "short", "int", "long", "_Bool"}


def _scalar_type(names) -> Type | None:
    """Integer type of a keyword combination such as `unsigned short int`, `long long`,
    `long unsigned int`, `signed char` (None if `names` is not such a combination)."""
    words = [w for w in names if w not in ("const", "volatile")]
    if not words or any(w not in _SCALAR_WORDS for w in words):
        return None
    if "_Bool" in words:
        return CInt(8, False)
    signed = "unsigned" not in words
    core = [w for w in words if w not in ("signed", "unsigned", "int")]
    if not core:
        return CInt(32, signed)
    if core == ["char"]:
        return CInt(8, signed)
    if core == ["short"]:
        return CInt(16, signed)
    if all(w == "long" for w in core) and len(core) <= 2:
        return CInt(64, signed)
    return None


def _enum_consts(tenv: dict) -> dict:
    return tenv.setdefault("#enums", {})


def register_enum(node: c_ast.Enum, tenv: dict):
    """Record the constants of an enum definition (values as C `int`)."""
    if node.values is None:
        return
    nxt = 0
    for e in node.values.enumerators:
        v = const_eval(e.value, tenv) if e.value is not None else nxt
        _enum_consts(tenv)[e.name] = v
        nxt = v + 1


def sizeof_type(t: Type) -> int:
    """Size in bytes. Structs: sum of their leaf sizes (no padding is modelled)."""
    if isinstance(t, CInt):
        return t.bits // 8
    if isinstance(t, (CPtr, CFunPtr)):
        return 8
    if isinstance(t, CStruct):
        return sum(sizeof_type(ft) for _, ft in t.fields)
    raise CUnsupported(f"sizeof({t})")


def _wrap(v: int, t: CInt) -> int:
    v &= (1 << t.bits) - 1
    return v - (1 << t.bits) if t.signed and v >= 1 << (t.bits - 1) else v


def const_eval(n, tenv: dict) -> int:
    """Value of an integer constant expression (enum values, file-scope initializers)."""
    if isinstance(n, c_ast.Constant):
        if n.type == "string":
            raise CUnsupported(f"string literal in a constant expression{_where(n)}")
        return _parse_int_const(n.value)[0]
    if isinstance(n, c_ast.ID):
        if n.name in tenv.get("#enums", {}):
            return tenv["#enums"][n.name]
        if n.name in tenv.get("#consts", {}):
            return tenv["#consts"][n.name][0]
        raise CUnsupported(f"`{n.name}` is not a constant{_where(n)}")
    if isinstance(n, c_ast.UnaryOp):
        if n.op == "sizeof":
            if isinstance(n.expr, c_ast.Typename):
                return sizeof_type(ctype_of(n.expr, tenv))
            raise CUnsupported(f"sizeof of an expression in a constant expression{_where(n)}")
        v = const_eval(n.expr, tenv)
        return {"-": -v, "+": v, "~": ~v, "!": int(not v)}[n.op]
    if isinstance(n, c_ast.BinaryOp):
        a, b = const_eval(n.left, tenv), const_eval(n.right, tenv)
        if n.op in ("/", "%"):
            if b == 0:
                raise CUnsupported(f"division by zero in a constant expression{_where(n)}")
            q = abs(a) // abs(b) * (1 if (a >= 0) == (b >= 0) else -1)
            return q if n.op == "/" else a - q * b
        ops = {"+": a + b, "-": a - b, "*": a * b, "<<": a << b if b >= 0 else 0, ">>": a >> b if b >= 0 else 0,
               "&": a & b, "|": a | b, "^": a ^ b, "&&": int(bool(a) and bool(b)), "||": int(bool(a) or bool(b)),
               "<": int(a < b), "<=": int(a <= b), ">": int(a > b), ">=": int(a >= b), "==": int(a == b), "!=": int(a != b)}
        return ops[n.op]
    if isinstance(n, c_ast.Cast):
        v = const_eval(n.expr, tenv)
        t = ctype_of(n.to_type, tenv)
        return _wrap(v, t) if isinstance(t, CInt) else v
    if isinstance(n, c_ast.TernaryOp):
        return const_eval(n.iftrue, tenv) if const_eval(n.cond, tenv) else const_eval(n.iffalse, tenv)
    raise CUnsupported(f"non-constant expression {type(n).__name__}{_where(n)}")


def define_struct(node: c_ast.Struct, tenv: dict, alias: str | None = None) -> CStruct:
    """Register a struct definition in `tenv` (keys `"struct <tag>"`)."""
    name = node.name or alias or f"anon{id(node)}"
    # (a field `struct name *next` still sees the tag as undefined -> an opaque pointer)
    fields = tuple((d.name, ctype_of(d.type, tenv)) for d in node.decls)
    st = CStruct(name, fields, None if node.name else alias)
    tenv[f"struct {name}"] = st
    return st


def ctype_of(node, tenv: dict | None = None) -> Type:
    """C type of a pycparser declarator. `tenv` holds struct tags (`"struct x"`) and typedefs."""
    tenv = {} if tenv is None else tenv
    if isinstance(node, c_ast.Typename):
        return ctype_of(node.type, tenv)
    if isinstance(node, c_ast.TypeDecl):
        inner = node.type
        if isinstance(inner, c_ast.Struct):
            if inner.decls is not None:
                return define_struct(inner, tenv)
            key = f"struct {inner.name}"
            if key not in tenv:
                raise CUnsupported(f"incomplete or unknown {key}")
            return tenv[key]
        if isinstance(inner, c_ast.Enum):
            register_enum(inner, tenv)
            return C_INT          # enum-typed values are ints
        if not isinstance(inner, c_ast.IdentifierType):
            raise CUnsupported(f"type {type(inner).__name__}{_where(node)}")
        key = tuple(inner.names)
        if key in _TYPE_NAMES:
            return _TYPE_NAMES[key]
        if len(key) == 1 and key[0] in tenv:
            return tenv[key[0]]
        if len(key) == 1 and key[0] in tenv.get("#lazy", {}):
            tenv[key[0]] = ctype_of(tenv["#lazy"][key[0]], tenv)   # resolve now (struct defined later)
            return tenv[key[0]]
        t = _scalar_type(key)
        if t is not None:
            return t
        raise CUnsupported(f"type {' '.join(key)}{_where(node)}")
    if isinstance(node, c_ast.PtrDecl):
        inner = node.type
        if isinstance(inner, c_ast.FuncDecl):
            params = tuple(ctype_of(p.type, tenv) for p in (inner.args.params if inner.args else [])
                           if not isinstance(p, c_ast.EllipsisParam))
            params = tuple(p for p in params if not isinstance(p, CVoid))
            return CFunPtr(ctype_of(inner.type, tenv), params)
        const = "const" in getattr(inner, "quals", [])
        if isinstance(inner, c_ast.TypeDecl) and isinstance(inner.type, c_ast.Struct) \
                and inner.type.decls is None and f"struct {inner.type.name}" not in tenv:
            return CPtr(CVoid(), const)   # pointer to an incomplete / not-yet-defined struct: opaque
        if isinstance(inner, c_ast.TypeDecl) and isinstance(inner.type, c_ast.IdentifierType) \
                and len(inner.type.names) == 1 and inner.type.names[0] in tenv.get("#lazy", {}) \
                and _mentions_incomplete_struct(tenv["#lazy"][inner.type.names[0]], tenv):
            try:
                return CPtr(ctype_of(inner, tenv), const)
            except CUnsupported:
                return CPtr(CVoid(), const)   # pointer to an opaque typedef'd struct
        return CPtr(ctype_of(inner, tenv), const)
    if isinstance(node, c_ast.ArrayDecl):
        return CPtr(ctype_of(node.type, tenv), "const" in getattr(node.type, "quals", []))
    raise CUnsupported(f"declarator {type(node).__name__}{_where(node)}")


@dataclass
class CFunction:
    name: str
    params: list            # [(name, Type)]
    ret: Type
    body: c_ast.Compound
    requires: list = field(default_factory=list)   # [dsl.Pred]
    line: int = 0

    @property
    def sig(self) -> dsl.CSig:
        return dsl.CSig(self.name, list(self.params), self.ret)


@dataclass
class CTable:
    """A file-scope read-only array (`static const T t[] = {...}`)."""
    name: str
    elem: CInt
    values: list


@dataclass
class CProgram:
    functions: dict
    source: str
    structs: dict = field(default_factory=dict)   # tag -> CStruct
    tenv: dict = field(default_factory=dict)      # "struct tag" / typedef name -> Type
    unsupported: dict = field(default_factory=dict)      # function name -> reason it was skipped
    mutable_globals: dict = field(default_factory=dict)  # name -> line (not modelled)

    def __getitem__(self, name) -> CFunction:
        return self.functions[name]

    @property
    def enums(self) -> dict:
        return self.tenv.get("#enums", {})

    @property
    def consts(self) -> dict:
        """File-scope scalar constants: name -> (value, CInt)."""
        return self.tenv.get("#consts", {})

    @property
    def tables(self) -> dict:
        """File-scope read-only arrays: name -> CTable."""
        return self.tenv.get("#tables", {})


def _c_string(text: str) -> list:
    """Bytes of a C string literal (with its terminating NUL)."""
    body = text[1:-1]
    data = body.encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1")
    return list(data) + [0]


def _global_decl(ext: c_ast.Decl, tenv: dict, mutable: dict):
    """File-scope variable: const scalars and const arrays are modelled, the rest recorded."""
    if "extern" in (ext.storage or []):
        return
    t = ext.type
    if isinstance(t, c_ast.ArrayDecl):
        elem_decl = t.type
        const = "const" in getattr(elem_decl, "quals", [])
        if not const:
            mutable[ext.name] = ext.coord.line if ext.coord else 0
            return
        elem = ctype_of(elem_decl, tenv)
        if not isinstance(elem, CInt):
            raise CUnsupported(f"read-only table `{ext.name}` of {elem}{_where(ext)}")
        if isinstance(ext.init, c_ast.Constant) and ext.init.type == "string":
            vals = _c_string(ext.init.value)
        elif isinstance(ext.init, c_ast.InitList):
            vals = []
            for item in ext.init.exprs:
                if isinstance(item, c_ast.NamedInitializer):
                    idx = const_eval(item.name[0], tenv)
                    vals += [0] * max(0, idx + 1 - len(vals))
                    vals[idx] = const_eval(item.expr, tenv)
                else:
                    vals.append(const_eval(item, tenv))
        else:
            raise CUnsupported(f"table `{ext.name}` without initializer{_where(ext)}")
        if t.dim is not None:
            n = const_eval(t.dim, tenv)
            vals = (vals + [0] * n)[:n]
        tenv.setdefault("#tables", {})[ext.name] = CTable(ext.name, elem, [_wrap(v, elem) for v in vals])
        return
    if isinstance(t, c_ast.TypeDecl):
        if isinstance(t.type, c_ast.Enum):
            register_enum(t.type, tenv)
        if isinstance(t.type, c_ast.Struct) and t.type.decls is not None:
            define_struct(t.type, tenv)
        if ext.name is None:
            return
        if "const" in (t.quals or []) and ext.init is not None:
            ty = ctype_of(t, tenv)
            if isinstance(ty, CInt):
                tenv.setdefault("#consts", {})[ext.name] = (_wrap(const_eval(ext.init, tenv), ty), ty)
                return
        mutable[ext.name] = ext.coord.line if ext.coord else 0
        return
    if isinstance(t, c_ast.PtrDecl) and ext.name is not None:
        mutable[ext.name] = ext.coord.line if ext.coord else 0


def _mentions_incomplete_struct(node, tenv: dict) -> bool:
    """Does a typedef refer to a struct tag that is not defined yet (defined later in the file)?"""
    if isinstance(node, c_ast.Struct):
        return node.decls is None and f"struct {node.name}" not in tenv
    return any(_mentions_incomplete_struct(c, tenv) for _, c in node.children())


def parse_c(source: str) -> CProgram:
    annotations = []  # (line, kind, text)
    for i, line in enumerate(source.splitlines(), start=1):
        m = re.match(r"\s*//@\s*(requires)\s+(.*?);?\s*$", line)
        if m:
            annotations.append((i, m.group(1), m.group(2)))
    # blank (not delete) lines, so `//@` annotations keep their line numbers
    cleaned = "\n".join("" if re.match(r"\s*#\s*(include|pragma)", l) else l for l in source.splitlines())
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "prelude.h"), "w") as f:
            f.write(PRELUDE)
        with open(os.path.join(d, "src.c"), "w") as f:
            f.write(cleaned)
        r = subprocess.run(["gcc", "-E", *_PP_DEFINES, "-include", "prelude.h", "src.c"], cwd=d,
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise CUnsupported(f"preprocessing failed: {r.stderr.strip()[:500]}")
        pre = r.stdout
    try:
        ast = c_parser.CParser().parse(pre, filename="src.c")
    except Exception as e:  # pycparser ParseError
        raise CUnsupported(f"C parse error: {e}")
    functions, tenv, unsupported, mutable, lines = {}, {}, {}, {}, []
    global_decls = {}
    for ext in ast.ext:
        if isinstance(ext, c_ast.Typedef):
            t = ext.type
            try:
                if isinstance(t, c_ast.TypeDecl) and isinstance(t.type, c_ast.Struct) and t.type.decls is not None:
                    tenv[ext.name] = define_struct(t.type, tenv, alias=ext.name)
                elif _mentions_incomplete_struct(t, tenv):
                    tenv.setdefault("#lazy", {})[ext.name] = t   # resolved at first use
                else:
                    tenv[ext.name] = ctype_of(t, tenv)
            except CUnsupported:
                tenv.setdefault("#lazy", {})[ext.name] = t
            continue
        if isinstance(ext, c_ast.Decl) and isinstance(ext.type, c_ast.Struct):
            if ext.type.decls is not None:
                try:
                    define_struct(ext.type, tenv)
                except CUnsupported:
                    pass   # functions using it are reported individually
            continue
        if isinstance(ext, c_ast.Decl) and isinstance(ext.type, c_ast.Enum):
            register_enum(ext.type, tenv)
            continue
        if isinstance(ext, c_ast.Decl) and not isinstance(ext.type, c_ast.FuncDecl):
            try:
                _global_decl(ext, tenv, mutable)
            except CUnsupported as e:
                mutable[ext.name] = f"{e}"
            if ext.name in mutable:
                global_decls[ext.name] = ext
            continue
        if not isinstance(ext, c_ast.FuncDef):
            continue
        decl = ext.decl
        fdecl = decl.type
        lines.append((ext.coord.line, decl.name))
        try:
            params = []
            for p in (fdecl.args.params if fdecl.args else []):
                if isinstance(p, c_ast.EllipsisParam):
                    raise CUnsupported("variadic function")
                if isinstance(p, c_ast.Typename) and isinstance(ctype_of(p, tenv), CVoid):
                    continue
                params.append((p.name, ctype_of(p.type, tenv)))
            functions[decl.name] = CFunction(decl.name, params, ctype_of(fdecl.type, tenv), ext.body,
                                             line=ext.coord.line)
        except CUnsupported as e:
            unsupported[decl.name] = str(e) if "(line" in str(e) else f"{e}{_where(ext)}"
    # attach annotations to the next function definition below them
    lines.sort()
    for line, kind, text in annotations:
        target = next((name for l, name in lines if l > line), None)
        if target is None or target not in functions:
            continue
        functions[target].requires.append(parse_c_pred(text))
    # a file-scope variable that no function ever writes is a constant, `const` or not
    written = _possibly_written_globals([f.body for f in functions.values()], set(mutable))
    for name, ext in global_decls.items():
        if name in written or ext.init is None:
            continue
        quals = ext.type.type.quals if isinstance(ext.type, c_ast.ArrayDecl) else ext.type.quals
        try:
            quals.append("const")
            probe = {}
            _global_decl(ext, tenv, probe)
            if name not in probe:
                mutable.pop(name, None)
        except CUnsupported:
            pass
        finally:
            quals.remove("const")
    structs = {k[len("struct "):]: v for k, v in tenv.items() if k.startswith("struct ")}
    return CProgram(functions, source, structs, tenv, unsupported, mutable)


def _possibly_written_globals(bodies, names: set) -> set:
    """Globals that may be written: assigned, incremented, address taken, or passed by name
    to a function (an array decays to a pointer the callee could write through). Local
    declarations shadowing a global are treated conservatively (still counted)."""
    out = set()

    def root(n):
        while isinstance(n, (c_ast.ArrayRef, c_ast.StructRef)):
            n = n.name
        if isinstance(n, c_ast.UnaryOp) and n.op == "*":
            return root(n.expr)
        return n.name if isinstance(n, c_ast.ID) else None

    class V(c_ast.NodeVisitor):
        def visit_Assignment(self, n):
            out.add(root(n.lvalue))
            self.generic_visit(n)

        def visit_UnaryOp(self, n):
            if n.op in ("++", "--", "p++", "p--", "&"):
                out.add(root(n.expr))
            self.generic_visit(n)

        def visit_FuncCall(self, n):
            for a in (n.args.exprs if n.args else []):
                if isinstance(a, c_ast.ID):
                    out.add(a.name)
            self.generic_visit(n)
    for b in bodies:
        V().visit(b)
    return out & names


# --------------------------------------------- annotation expressions -> DSL


def parse_c_pred(text: str) -> dsl.Pred:
    ast = c_parser.CParser().parse(f"void __annot(void) {{ __x = ({text}); }}")
    expr = ast.ext[0].body.block_items[0].rvalue
    return _to_pred(expr)


def _is_null(node) -> bool:
    return isinstance(node, c_ast.Cast) and isinstance(node.expr, c_ast.Constant) and node.expr.value == "0"


def _to_pred(n) -> dsl.Pred:
    if isinstance(n, c_ast.BinaryOp):
        if n.op == "&&":
            return dsl.And((_to_pred(n.left), _to_pred(n.right)))
        if n.op == "||":
            return dsl.Or((_to_pred(n.left), _to_pred(n.right)))
        if n.op in ("==", "!=") and (_is_null(n.right) or (isinstance(n.right, c_ast.ID) and n.right.name == "NULL")):
            p = dsl.NonNull(_to_term(n.left))
            return p if n.op == "!=" else dsl.Not(p)
        if n.op in ("==", "!=", "<", "<=", ">", ">="):
            return dsl.Cmp(n.op, _to_term(n.left), _to_term(n.right))
    if isinstance(n, c_ast.UnaryOp) and n.op == "!":
        return dsl.Not(_to_pred(n.expr))
    if isinstance(n, c_ast.FuncCall):
        name = n.name.name
        args = [_to_term(a) for a in n.args.exprs]
        if name == "valid":
            return dsl.ValidRegion(args[0], args[1])
        if name == "storage":
            return dsl.ValidCapacity(args[0], args[1])
        if name == "nonnull":
            return dsl.NonNull(args[0])
        if name == "disjoint":
            return dsl.Disjoint((args[0], args[1]), (args[2], args[3]))
    return dsl.Cmp("!=", _to_term(n), dsl.lit(0))


def _to_term(n) -> dsl.Term:
    if isinstance(n, c_ast.ID):
        return dsl.Var(n.name)
    if isinstance(n, c_ast.Constant):
        return dsl.Const(_parse_int_const(n.value)[0], TAny())
    if isinstance(n, c_ast.UnaryOp) and n.op == "*":
        return dsl.Deref(_to_term(n.expr))
    if isinstance(n, c_ast.UnaryOp) and n.op == "-" and isinstance(n.expr, c_ast.Constant):
        return dsl.Const(-_parse_int_const(n.expr.value)[0], TAny())
    if isinstance(n, c_ast.BinaryOp) and n.op in "+-":
        return dsl.Arith(n.op, _to_term(n.left), _to_term(n.right))
    if isinstance(n, c_ast.ArrayRef):
        return dsl.Deref(dsl.Offset(_to_term(n.name), _to_term(n.subscript)))
    if isinstance(n, c_ast.StructRef):
        base = _to_term(n.name)
        return dsl.Field(dsl.Deref(base) if n.type == "->" else base, n.field.name)
    raise CUnsupported(f"annotation term {type(n).__name__}")


def _parse_int_const(text: str) -> tuple[int, CInt]:
    t = text.lower()
    if t.startswith("'"):
        body = text[1:-1]
        esc = {"\\n": 10, "\\t": 9, "\\0": 0, "\\\\": 92, "\\'": 39}
        return (esc[body] if body in esc else ord(body)), C_INT
    suffix = re.search(r"[ul]+$", t)
    s = suffix.group(0) if suffix else ""
    digits = t[: len(t) - len(s)]
    if digits.startswith("0x"):
        v = int(digits, 16)
    elif digits.startswith("0b"):
        v = int(digits[2:], 2)
    elif digits.startswith("0") and len(digits) > 1:
        v = int(digits, 8)
    else:
        v = int(digits)
    unsigned, long_ = "u" in s, "l" in s
    decimal = not (digits.startswith(("0x", "0b")) or (digits.startswith("0") and len(digits) > 1))
    # C11 6.4.4.1: the first type of the list that can represent the value; hexadecimal,
    # octal and binary constants may also take the unsigned type of each rank
    if decimal:
        candidates = [CInt(32, False)] if unsigned else [CInt(32, True)]
        candidates += [CInt(64, False)] if unsigned else [CInt(64, True)]
    else:
        candidates = [CInt(32, False)] if unsigned else [CInt(32, True), CInt(32, False)]
        candidates += [CInt(64, False)] if unsigned else [CInt(64, True), CInt(64, False)]
    if long_:
        candidates = [c for c in candidates if c.bits == 64]
    for c in candidates:
        hi = (1 << (c.bits - 1)) - 1 if c.signed else (1 << c.bits) - 1
        if v <= hi:
            return v, c
    return v, CInt(64, False)


# --------------------------------------------------------------- inputs


@dataclass
class RegionInfo:
    size: object        # BV64 symbolic allocated size (elements)
    elem: CInt
    param: str          # parameter owning the region (struct field regions share it)


def field_region(base: str, path: tuple) -> str:
    """Region name of a leaf field of the structs behind pointer region `base`."""
    return base + "".join(f".{f}" for f in path)


def region_size(regions: dict, name: str):
    """Allocated size of region `name`; a struct region is known through its field regions."""
    r = regions.get(name)
    if r is not None:
        return r.size
    for r in regions.values():
        if r.param == name:
            return r.size
    raise KeyError(name)


def field_type(t: Type, path: tuple) -> Type:
    for f in path:
        t = t.field(f)
    return t


def sym_struct(t: CStruct, prefix: str) -> StructV:
    """A struct value with one fresh symbol per leaf field, named `prefix.field...`."""
    fields = {}
    for n, ft in t.fields:
        if isinstance(ft, CStruct):
            fields[n] = sym_struct(ft, f"{prefix}.{n}")
        elif isinstance(ft, CInt):
            fields[n] = IntV(z3.BitVec(f"{prefix}.{n}", ft.bits), ft.bits, ft.signed)
        else:
            raise CUnsupported(f"struct field of type {ft}")
    return StructV(t.name, fields)


def zero_c(t: Type):
    if isinstance(t, CInt):
        return IntV(z3.BitVecVal(0, t.bits), t.bits, t.signed)
    if isinstance(t, CStruct):
        return StructV(t.name, {n: zero_c(ft) for n, ft in t.fields})
    if isinstance(t, CPtr):
        return PtrV(None, u64(0), z3.BoolVal(True), t.elem, t.const)
    raise CUnsupported(f"zero value of {t}")


@dataclass
class CInputs:
    """Symbolic inputs of a C function: arguments, pre-state memory, region metadata."""
    fn: CFunction
    args: dict
    mem: dict
    regions: dict
    bounds: list
    tag: str = ""


def make_c_inputs(fn: CFunction, N: int, tag: str = "") -> CInputs:
    args, mem, regions, bounds = {}, {}, {}, []
    for name, t in fn.params:
        sym = f"{tag}{name}"
        if isinstance(t, CInt):
            args[name] = IntV(z3.BitVec(sym, t.bits), t.bits, t.signed)
        elif isinstance(t, CPtr) and isinstance(t.elem, CVoid):
            args[name] = OpaqueV(z3.BitVec(sym, 64))
        elif isinstance(t, CPtr) and isinstance(t.elem, CInt):
            size = z3.BitVec(f"{sym}!size", 64)
            regions[name] = RegionInfo(size, t.elem, name)
            mem[name] = z3.Array(f"{sym}!mem", BV64, z3.BitVecSort(t.elem.bits))
            args[name] = PtrV(name, u64(0), z3.Bool(f"{sym}!null"), t.elem, t.const)
            bounds.append(z3.ULE(size, N))
        elif isinstance(t, CStruct):
            args[name] = sym_struct(t, sym)
        elif isinstance(t, CPtr) and isinstance(t.elem, CStruct):
            size = z3.BitVec(f"{sym}!size", 64)
            for path, leaf in leaf_paths(t.elem):
                if not isinstance(leaf, CInt):
                    raise CUnsupported(f"struct field of type {leaf}")
                key = field_region(name, path)
                regions[key] = RegionInfo(size, leaf, name)
                mem[key] = z3.Array(f"{tag}{key}!mem", BV64, z3.BitVecSort(leaf.bits))
            args[name] = PtrV(name, u64(0), z3.Bool(f"{sym}!null"), t.elem, t.const)
            bounds.append(z3.ULE(size, N))
        elif isinstance(t, CFunPtr):
            sorts = [z3.BitVecSort(64) if isinstance(p, CPtr) else z3.BitVecSort(p.bits) for p in t.params]
            decl = z3.Function(f"{sym}!fn", *sorts, z3.BitVecSort(t.ret.bits))
            args[name] = FunV(decl, name)
        else:
            raise CUnsupported(f"parameter type {t}")
    return CInputs(fn, args, mem, regions, bounds, tag)


# ------------------------------------------------------------ interpreter


class UBSignal(Exception):
    pass


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _NoMerge(Exception):
    """Two branch states cannot be merged; the caller falls back to forking."""


def _escapes(node, in_loop: bool = False, in_switch: bool = False) -> bool:
    """Does `node` contain control flow leaving it (return/goto, a break that is not inside
    a nested loop or switch, a continue not inside a nested loop)? Such regions are never
    merged."""
    if isinstance(node, (c_ast.Return, c_ast.Goto, c_ast.Label)):
        return True
    if isinstance(node, c_ast.Break):
        return not (in_loop or in_switch)
    if isinstance(node, c_ast.Continue):
        return not in_loop
    loop = in_loop or isinstance(node, (c_ast.For, c_ast.While, c_ast.DoWhile))
    switch = in_switch or isinstance(node, c_ast.Switch)
    return any(_escapes(c, loop, switch) for _, c in node.children())


def merge_c(cond, a, b):
    """If(cond, a, b) over C values."""
    if a is b:
        return a
    if isinstance(a, IntV) and isinstance(b, IntV):
        if (a.bits, a.signed) != (b.bits, b.signed):
            t = arith_conv(CInt(a.bits, a.signed), CInt(b.bits, b.signed))
            a, b = convert_int(a, t.bits, t.signed), convert_int(b, t.bits, t.signed)
        return a if z3.eq(a.term, b.term) else IntV(z3.If(cond, a.term, b.term), a.bits, a.signed)
    if isinstance(a, PtrV) and isinstance(b, PtrV) and a.region == b.region:
        return PtrV(a.region, z3.If(cond, a.off, b.off), z3.If(cond, a.null, b.null), a.elem, a.const)
    if isinstance(a, OpaqueV) and isinstance(b, OpaqueV):
        return OpaqueV(z3.If(cond, a.term, b.term))
    if isinstance(a, FunV) and isinstance(b, FunV) and a.decl == b.decl:
        return a
    if isinstance(a, UnitV) and isinstance(b, UnitV):
        return a
    if isinstance(a, StructV) and isinstance(b, StructV) and a.name == b.name:
        return StructV(a.name, {k: merge_c(cond, a.fields[k], b.fields[k]) for k in a.fields})
    if a is None or b is None:
        return a if b is None else b
    raise _NoMerge()


class _Break(Exception):
    pass


class _ArrayCell(list):
    """Variable cell of a name declared as an array (its value is the decayed pointer)."""


@dataclass
class _InMem:
    """Marker value of a local variable whose address was taken: it now lives in memory."""
    ptr: PtrV


class _Continue(Exception):
    pass


def promote(t: CInt) -> CInt:
    return C_INT if t.bits < 32 else t


def arith_conv(a: CInt, b: CInt) -> CInt:
    a, b = promote(a), promote(b)
    if a == b:
        return a
    if a.signed == b.signed:
        return a if a.bits >= b.bits else b
    u, s = (a, b) if not a.signed else (b, a)
    if u.bits >= s.bits:
        return u
    return s


class CInterp:
    def __init__(self, prog: CProgram, ctx: PathCtx, mem: dict, regions: dict):
        self.prog = prog
        self.ctx = ctx
        self.mem = dict(mem)
        self.regions = dict(regions)   # local arrays and tables add regions of their own
        self.scopes: list[dict] = []
        self.trace: list = []   # ('read'|'write', region, offset)
        self.calls: list = []   # (callee param name, [arg values])
        self.depth = 0
        self.readonly: set = set()
        self.arrays: dict = {}  # region -> (elem type, length) for named arrays (sizeof)
        self.local_seq = 0
        self.globals: dict = {}
        for name, (v, t) in prog.consts.items():
            self.globals[name] = [IntV(z3.BitVecVal(v, t.bits), t.bits, t.signed), t]
        for name, tab in prog.tables.items():
            region = f"@{name}"
            arr = z3.K(BV64, z3.BitVecVal(0, tab.elem.bits))
            for i, v in enumerate(tab.values):
                arr = z3.Store(arr, u64(i), z3.BitVecVal(v, tab.elem.bits))
            self.mem[region] = arr
            self.regions[region] = RegionInfo(u64(len(tab.values)), tab.elem, region)
            self.readonly.add(region)
            self.arrays[region] = (tab.elem, len(tab.values))
            self.globals[name] = _ArrayCell([PtrV(region, u64(0), z3.BoolVal(False), tab.elem, True),
                                              CPtr(tab.elem, True)])

    def ub(self, msg):
        self.ctx.commit_guards()
        raise UBSignal(msg)

    # --------------------------------------------------------- merging
    def _cells(self):
        return [cell for scope in self.scopes for cell in scope.values()]

    def snapshot(self):
        cells = self._cells()
        return cells, [c[0] for c in cells], dict(self.mem)

    def restore(self, snap):
        cells, vals, mem = snap
        for c, v in zip(cells, vals):
            c[0] = v
        self.mem = dict(mem)

    def both_possible(self, c) -> bool:
        c = z3.simplify(c)
        return (self.ctx.merge and not z3.is_true(c) and not z3.is_false(c)
                and self.ctx.feasible(c) and self.ctx.feasible(z3.Not(c)))

    def speculate(self, cond, then_fn, else_fn):
        """Run both sides under guards and merge the states; raises _NoMerge (state restored).

        If a speculated side ends the path (UB / bound), the other side is explored by a
        replay that forks at this speculation point instead (`spec_abort` / `forced`)."""
        mode, k = self.ctx.spec_begin()
        if mode != "M":
            self.ctx.forced(cond, mode)
            return then_fn() if mode else else_fn()
        snap = self.snapshot()
        cells = snap[0]
        self.ctx.push_guard(cond)
        try:
            rt = then_fn()
        except (UBSignal, BoundExceeded):
            self.ctx.spec_abort(k, True)
            raise
        finally:
            self.ctx.pop_guard()
        tv, tm = [c[0] for c in cells], dict(self.mem)
        self.restore(snap)
        self.ctx.push_guard(z3.Not(cond))
        try:
            re_ = else_fn()
        except (UBSignal, BoundExceeded):
            self.ctx.spec_abort(k, False)
            raise
        finally:
            self.ctx.pop_guard()
        ev, em = [c[0] for c in cells], dict(self.mem)
        try:
            merged = [merge_c(cond, a, b) for a, b in zip(tv, ev)]
            result = merge_c(cond, rt, re_)
        except _NoMerge:
            self.restore(snap)
            raise
        for c, v in zip(cells, merged):
            c[0] = v
        mem = {}
        for r in set(tm) | set(em):   # a local array may exist on one side only
            if r not in em or r not in tm:
                mem[r] = tm.get(r, em.get(r))
            else:
                mem[r] = tm[r] if z3.eq(tm[r], em[r]) else z3.If(cond, tm[r], em[r])
        self.mem = mem
        return result

    # ---------------------------------------------------------- memory
    def _check(self, p: PtrV, what: str):
        if p.region is None:
            self.ub(f"NULL {what}")
        if self.ctx.branch(p.null):
            self.ub(f"NULL {what}")
        if not self.ctx.branch(z3.ULT(p.off, region_size(self.regions, p.region))):
            self.ub(f"out-of-bounds {what} of {p.region}")

    def load(self, p: PtrV):
        if isinstance(p.elem, CStruct):
            return self.load_path(p, ())
        if not isinstance(p.elem, CInt):
            raise CUnsupported("load of non-integer")
        self._check(p, "read")
        self.trace.append(("read", p.region, p.off))
        return IntV(z3.Select(self.mem[p.region], p.off), p.elem.bits, p.elem.signed)

    def store(self, p: PtrV, v):
        if isinstance(p.elem, CStruct):
            return self.store_path(p, (), v)
        self._check(p, "write")
        if p.region in self.readonly:
            self.ub(f"write to read-only object {p.region}")
        self.trace.append(("write", p.region, p.off))
        v = convert_int(v, p.elem.bits, p.elem.signed)
        self.mem[p.region] = z3.Store(self.mem[p.region], p.off, v.term)

    def _read_struct(self, region, t, path, off):
        ft = field_type(t, path)
        if isinstance(ft, CStruct):
            return StructV(ft.name, {n: self._read_struct(region, t, path + (n,), off) for n, _ in ft.fields})
        return IntV(z3.Select(self.mem[field_region(region, path)], off), ft.bits, ft.signed)

    def load_path(self, p: PtrV, path: tuple):
        """Read field `path` (or the whole struct, path=()) of the struct at `p`."""
        self._check(p, "read")
        self.trace.append(("read", p.region, p.off))
        return self._read_struct(p.region, p.elem, path, p.off)

    def store_path(self, p: PtrV, path: tuple, v):
        self._check(p, "write")
        self.trace.append(("write", p.region, p.off))
        sub = field_type(p.elem, path)
        for leaf, lt in leaf_paths(sub):
            key = field_region(p.region, path + leaf)
            x = convert_int(get_path(v, leaf), lt.bits, lt.signed)
            self.mem[key] = z3.Store(self.mem[key], p.off, x.term)

    # ----------------------------------------------------------- calls
    def call(self, name: str, args: list):
        fn = self.prog[name]
        if len(args) != len(fn.params):
            raise CUnsupported(f"arity mismatch calling {name}")
        self.depth += 1
        if self.depth > 16:
            raise CUnsupported("recursion too deep")
        saved = self.scopes
        self.scopes = [{}]
        for (pname, ptype), v in zip(fn.params, args):
            self.scopes[0][pname] = [self.coerce(v, ptype), ptype]
        try:
            self.exec(fn.body)
            result = UnitV() if isinstance(fn.ret, CVoid) else None
            if result is None:
                raise CUnsupported(f"{name}: control reaches end of non-void function")
        except _Return as r:
            result = UnitV() if isinstance(fn.ret, CVoid) else self.coerce(r.value, fn.ret)
        finally:
            self.scopes = saved
            self.depth -= 1
        return result

    def coerce(self, v, t: Type):
        if isinstance(t, CStruct):
            if isinstance(v, StructV) and v.name == t.name:
                return v
            raise CUnsupported(f"cannot convert {v} to {t}")
        if isinstance(t, CInt):
            if isinstance(v, IntV):
                return convert_int(v, t.bits, t.signed)
            raise CUnsupported(f"cannot convert {v} to {t}")
        if isinstance(t, CPtr):
            if isinstance(v, PtrV):
                if isinstance(t.elem, CVoid):
                    return v
                if v.region is not None and isinstance(v.elem, CInt) and isinstance(t.elem, CInt) \
                        and v.elem.bits != t.elem.bits:
                    raise CUnsupported(f"pointer cast reinterprets a {v.elem} region as {t.elem} "
                                       "(type punning across element sizes is not modelled)")
                return PtrV(v.region, v.off, v.null, t.elem if not isinstance(v.elem, CVoid) or v.region is None else v.elem, t.const)
            if isinstance(v, OpaqueV):
                return v
            if isinstance(v, IntV):  # integer constant 0
                return PtrV(None, u64(0), z3.BoolVal(True), t.elem, t.const)
        return v

    # ------------------------------------------------------- variables
    def lookup(self, name):
        for s in reversed(self.scopes):
            if name in s:
                return s[name]
        if name in self.globals:
            return self.globals[name]
        if name in self.prog.enums:
            v = self.prog.enums[name]
            return [IntV(z3.BitVecVal(v, 32), 32, True), C_INT]
        if name in self.prog.mutable_globals:
            raise CUnsupported(f"mutable global variable `{name}` is not modelled")
        raise CUnsupported(f"unknown identifier {name}")

    # ------------------------------------------------------- statements
    def exec(self, s):
        if s is None:
            return
        m = getattr(self, f"s_{type(s).__name__}", None)
        if m is None:
            self.eval(s)  # expression statement
            return
        m(s)

    def s_Compound(self, s):
        self.scopes.append({})
        try:
            for item in s.block_items or []:
                self.exec(item)
        finally:
            self.scopes.pop()

    def s_Typedef(self, s):
        self.prog.tenv[s.name] = ctype_of(s.type, self.prog.tenv)

    def s_Decl(self, s):
        if s.name is None:  # local struct / enum definition without a variable
            if isinstance(s.type, c_ast.Struct) and s.type.decls is not None:
                define_struct(s.type, self.prog.tenv)
            if isinstance(s.type, c_ast.Enum):
                register_enum(s.type, self.prog.tenv)
            return
        if isinstance(s.type, c_ast.FuncDecl):   # local prototype
            return
        if "static" in (s.storage or []) and "const" not in getattr(s.type, "quals", []) \
                and not (isinstance(s.type, c_ast.ArrayDecl) and "const" in getattr(s.type.type, "quals", [])):
            raise CUnsupported(f"static local variable `{s.name}`{_where(s)}")
        if isinstance(s.type, c_ast.ArrayDecl):
            return self.local_array(s)
        t = ctype_of(s.type, self.prog.tenv)
        if isinstance(s.init, c_ast.InitList):
            v = self.init_list(s.init, t)
        else:
            v = self.coerce(self.eval(s.init), t) if s.init is not None else self._undef(t, s.name)
        self.scopes[-1][s.name] = [v, t]

    def local_array(self, s):
        """`T buf[K];` / `T buf[K] = {...};`: a fresh region per execution of the declaration."""
        if isinstance(s.type.type, c_ast.ArrayDecl):
            raise CUnsupported(f"multi-dimensional local array `{s.name}`{_where(s)}")
        elem = ctype_of(s.type.type, self.prog.tenv)
        init = s.init
        items = None
        if isinstance(init, c_ast.InitList):
            items = list(init.exprs)
        elif isinstance(init, c_ast.Constant) and init.type == "string":
            items = [c_ast.Constant("int", str(b)) for b in _c_string(init.value)]
        elif init is not None:
            raise CUnsupported(f"array initializer {type(init).__name__}{_where(s)}")
        if s.type.dim is not None:
            n = const_eval(s.type.dim, self.prog.tenv)
        elif items is not None:
            n = len(items)
        else:
            raise CUnsupported(f"array `{s.name}` without size{_where(s)}")
        self.local_seq += 1
        region = f"@{s.name}#{self.local_seq}"
        leaves = [((), elem)] if isinstance(elem, CInt) else (
            leaf_paths(elem) if isinstance(elem, CStruct) else None)
        if leaves is None or any(not isinstance(lt, CInt) for _, lt in leaves):
            raise CUnsupported(f"local array of {elem}{_where(s)}")
        for path, lt in leaves:
            key = field_region(region, path)
            self.regions[key] = RegionInfo(u64(n), lt, region)
            if items is None:   # unspecified contents, named deterministically per run
                self.mem[key] = z3.Array(f"undef!{key}", BV64, z3.BitVecSort(lt.bits))
            else:
                self.mem[key] = z3.K(BV64, z3.BitVecVal(0, lt.bits))
        p = PtrV(region, u64(0), z3.BoolVal(False), elem, False)
        self.arrays[region] = (elem, n)
        for i, item in enumerate(items or []):
            if i >= n:
                break
            q = PtrV(region, u64(i), z3.BoolVal(False), elem, False)
            if isinstance(elem, CStruct):
                v = self.init_list(item, elem) if isinstance(item, c_ast.InitList) else self.coerce(self.eval(item), elem)
            else:
                v = self.coerce(self.eval(item), elem)
            self.store(q, v)
        self.scopes[-1][s.name] = _ArrayCell([p, CPtr(elem, False)])

    def init_list(self, node, t: Type):
        """Value of a brace initializer (positional and designated; missing fields are zero)."""
        if not isinstance(t, CStruct):
            exprs = node.exprs if isinstance(node, c_ast.InitList) else [node]
            return self.coerce(self.eval(exprs[0]), t) if exprs else zero_c(t)
        names = [n for n, _ in t.fields]
        vals, pos = {}, 0
        for item in node.exprs:
            if isinstance(item, c_ast.NamedInitializer):
                if len(item.name) != 1:
                    raise CUnsupported("nested designators")
                fname, expr = item.name[0].name, item.expr
                pos = names.index(fname) + 1
            else:
                fname, expr = names[pos], item
                pos += 1
            ft = t.field(fname)
            vals[fname] = self.init_list(expr, ft) if isinstance(expr, c_ast.InitList) else self.coerce(self.eval(expr), ft)
        return StructV(t.name, {n: vals[n] if n in vals else zero_c(ft) for n, ft in t.fields})

    def s_DeclList(self, s):
        for d in s.decls:
            self.s_Decl(d)

    def _undef(self, t, name):
        if isinstance(t, CStruct):
            return StructV(t.name, {n: self._undef(ft, f"{name}.{n}") for n, ft in t.fields})
        if isinstance(t, CInt):
            return IntV(z3.FreshConst(z3.BitVecSort(t.bits), f"undef_{name}"), t.bits, t.signed)
        return PtrV(None, u64(0), z3.BoolVal(True), getattr(t, "elem", CVoid()))

    def s_EmptyStatement(self, s):
        pass

    def s_Return(self, s):
        raise _Return(self.eval(s.expr) if s.expr is not None else UnitV())

    def s_Break(self, s):
        raise _Break()

    def s_Continue(self, s):
        raise _Continue()

    def s_If(self, s):
        c = self.cond(s.cond)
        if not _escapes(s) and self.both_possible(c):
            try:
                self.speculate(c, lambda: self.exec(s.iftrue),
                               lambda: self.exec(s.iffalse) if s.iffalse is not None else None)
                return
            except _NoMerge:
                pass
        if self.ctx.branch(c):
            self.exec(s.iftrue)
        elif s.iffalse is not None:
            self.exec(s.iffalse)

    def _loop(self, cond, body, step, test_first=True):
        # loop exits always fork: N+1 paths with concrete indices are cheaper to solve than
        # one merged path with symbolic indices; branches inside the body are merged
        count = 0
        while True:
            if test_first and cond is not None and not self.ctx.branch(self.cond(cond)):
                break
            count += 1
            self.ctx.check_loop(count)
            try:
                self.exec(body)
            except _Break:
                break
            except _Continue:
                pass
            if step is not None:
                self.eval(step)
            if not test_first and not self.ctx.branch(self.cond(cond)):
                break

    def s_Switch(self, s):
        """Cases are tried in source order (one branch per label), then execution falls
        through from the selected label until `break`; `default` if no label matches."""
        v = self.eval(s.cond)
        if not isinstance(v, IntV):
            raise CUnsupported(f"switch on a non-integer{_where(s)}")
        v = convert_int(v, max(32, v.bits), v.signed)
        items = s.stmt.block_items if isinstance(s.stmt, c_ast.Compound) else [s.stmt]
        items = items or []
        if any(not isinstance(it, (c_ast.Case, c_ast.Default)) for it in items):
            raise CUnsupported(f"statements outside case labels in switch{_where(s)}")
        start = None
        for i, it in enumerate(items):
            if isinstance(it, c_ast.Case):
                k = self.eval(it.expr)
                k = convert_int(k, v.bits, v.signed)
                if self.ctx.branch(v.term == k.term):
                    start = i
                    break
        if start is None:
            start = next((i for i, it in enumerate(items) if isinstance(it, c_ast.Default)), None)
        if start is None:
            return
        self.scopes.append({})
        try:
            for it in items[start:]:
                for st in it.stmts or []:
                    self.exec(st)
        except _Break:
            pass
        finally:
            self.scopes.pop()

    def s_For(self, s):
        self.scopes.append({})
        try:
            if s.init is not None:
                self.exec(s.init)
            self._loop(s.cond, s.stmt, s.next)
        finally:
            self.scopes.pop()

    def s_While(self, s):
        self._loop(s.cond, s.stmt, None)

    def s_DoWhile(self, s):
        self._loop(s.cond, s.stmt, None, test_first=False)

    # ------------------------------------------------------ expressions
    def cond(self, e):
        v = self.eval(e)
        return self.truth(v)

    def truth(self, v):
        if isinstance(v, IntV):
            return v.term != 0
        if isinstance(v, BoolV):
            return v.term
        if isinstance(v, PtrV):
            return z3.BoolVal(False) if v.region is None else z3.Not(v.null)
        if isinstance(v, OpaqueV):
            return v.term != 0
        raise CUnsupported(f"truth value of {v}")

    def ctype(self, v) -> Type:
        if isinstance(v, IntV):
            return CInt(v.bits, v.signed)
        if isinstance(v, PtrV):
            return CPtr(v.elem, v.const)
        if isinstance(v, StructV):
            return self.prog.structs[v.name]
        return CVoid()

    def eval(self, e):
        m = getattr(self, f"e_{type(e).__name__}", None)
        if m is None:
            raise CUnsupported(f"expression {type(e).__name__}{_where(e)}")
        return m(e)

    def e_Constant(self, e):
        if e.type == "string":
            raise CUnsupported(f"string literal{_where(e)}")
        if e.type in ("float", "double"):
            raise CUnsupported(f"floating-point constant{_where(e)}")
        v, t = _parse_int_const(e.value)
        return IntV(z3.BitVecVal(v, t.bits), t.bits, t.signed)

    def e_ID(self, e):
        if e.name in self.prog.functions and not any(e.name in s for s in self.scopes):
            raise CUnsupported(f"taking address of C functions{_where(e)}")
        v = self.lookup(e.name)[0]
        return self.load(v.ptr) if isinstance(v, _InMem) else v

    def address_of_var(self, name: str, path: tuple = ()):
        """`&x` / `&x.f` for a local variable or parameter: move it into a one-element memory
        region (once); from then on every read and write of `x` goes through that memory."""
        cell = self.lookup(name)
        if isinstance(cell, _ArrayCell):
            if path:
                raise CUnsupported("address of a field of an array variable")
            return cell[0]
        if not isinstance(cell[0], _InMem):
            t = cell[1]
            leaves = [((), t)] if isinstance(t, CInt) else (leaf_paths(t) if isinstance(t, CStruct) else None)
            if leaves is None or any(not isinstance(lt, CInt) for _, lt in leaves):
                raise CUnsupported(f"address of a variable of type {t}")
            self.local_seq += 1
            region = f"@&{name}#{self.local_seq}"
            for leaf, lt in leaves:
                key = field_region(region, leaf)
                self.regions[key] = RegionInfo(u64(1), lt, region)
                self.mem[key] = z3.K(BV64, z3.BitVecVal(0, lt.bits))
            ptr = PtrV(region, u64(0), z3.BoolVal(False), t, False)
            value = cell[0]
            cell[0] = _InMem(ptr)
            self.store(ptr, value)
        ptr = cell[0].ptr
        if not path:
            return ptr
        ft = field_type(ptr.elem, path)
        if not isinstance(ft, CInt):
            raise CUnsupported("address of a struct-typed field")
        return PtrV(field_region(ptr.region, path), u64(0), z3.BoolVal(False), ft, False)

    def e_ExprList(self, e):
        v = None
        for x in e.exprs:
            v = self.eval(x)
        return v

    def e_Cast(self, e):
        t = ctype_of(e.to_type, self.prog.tenv)
        v = self.eval(e.expr)
        if isinstance(t, CPtr) and isinstance(v, IntV):
            return PtrV(None, u64(0), z3.BoolVal(True), t.elem, t.const)
        if isinstance(t, CVoid):
            return UnitV()
        return self.coerce(v, t)

    def e_TernaryOp(self, e):
        c = self.cond(e.cond)
        if self.both_possible(c):
            try:
                return self.speculate(c, lambda: self.eval(e.iftrue), lambda: self.eval(e.iffalse))
            except _NoMerge:
                pass
        return self.eval(e.iftrue) if self.ctx.branch(c) else self.eval(e.iffalse)

    def e_ArrayRef(self, e):
        return self.load(self.ptr_add(self.eval(e.name), self.eval(e.subscript), "+"))

    def e_StructRef(self, e):
        f = e.field.name
        if e.type == "->":
            p = self.eval(e.name)
            if not isinstance(p, PtrV) or not isinstance(p.elem, CStruct):
                raise CUnsupported("-> on a non-struct pointer")
            return self.load_path(p, (f,))
        v = self.eval(e.name)
        if not isinstance(v, StructV):
            raise CUnsupported(". on a non-struct value")
        return v.fields[f]

    def e_CompoundLiteral(self, e):
        return self.init_list(e.init, ctype_of(e.type, self.prog.tenv))

    _IO = {"printf", "fprintf", "puts", "putchar", "fputs", "fputc", "putc", "assert", "fflush", "perror"}

    def e_FuncCall(self, e):
        name = e.name.name if isinstance(e.name, c_ast.ID) else None
        exprs = e.args.exprs if e.args else []
        if name in self._IO and not any(name in s for s in self.scopes):
            # I/O ignored: evaluate the non-string arguments for their effects, return 0
            for a in exprs:
                if isinstance(a, c_ast.Constant) and a.type == "string":
                    continue
                if isinstance(a, c_ast.ID) and a.name in ("stdin", "stdout", "stderr"):
                    continue
                self.eval(a)
            return IntV(z3.BitVecVal(0, 32), 32, True)
        if name is not None and name.startswith("__builtin_") or name in self._LIB:
            if name not in self.prog.functions:
                return self.builtin(name, [self.eval(a) for a in exprs], e)
        args = [self.eval(a) for a in exprs]
        if name is not None and any(name in s for s in self.scopes):
            f, ft = self.lookup(name)
            if not isinstance(f, FunV) or not isinstance(ft, CFunPtr):
                raise CUnsupported("call through non-function value")
            conv = []
            for a, pt in zip(args, ft.params):
                a = self.coerce(a, pt)
                conv.append(a.term if isinstance(a, (IntV, OpaqueV)) else self._ptr_token(a))
            self.calls.append((name, args))
            return IntV(f.decl(*conv), ft.ret.bits, ft.ret.signed)
        if name == "abs":
            v = self.coerce(args[0], C_INT)
            if not self.ctx.branch(v.term != z3.BitVecVal(-2 ** 31, 32)):
                self.ub("abs(INT_MIN)")
            return IntV(z3.If(v.term < 0, -v.term, v.term), 32, True)
        if name in self.prog.functions:
            return self.call(name, args)
        if name in self.prog.unsupported:
            raise CUnsupported(f"call to `{name}`, which is outside the supported subset: "
                               f"{self.prog.unsupported[name]}")
        raise CUnsupported(f"call to unknown function {name}{_where(e)}")

    # ------------------------------------------------------- builtins
    _LIB = {"labs", "llabs", "memcpy", "memmove", "memset", "memcmp"}

    @staticmethod
    def _uint(v: IntV, bits: int) -> object:
        return convert_int(v, bits, False).term

    def builtin(self, name: str, args: list, e):
        base = name[len("__builtin_"):] if name.startswith("__builtin_") else name
        if base in ("parity", "parityl", "parityll", "popcount", "popcountl", "popcountll"):
            x = self._uint(args[0], 64 if base[-1] == "l" else 32)
            n = x.size()
            bits = [z3.ZeroExt(31, z3.Extract(i, i, x)) for i in range(n)]
            if base.startswith("parity"):
                r = z3.ZeroExt(31, z3.Extract(0, 0, x))
                for i in range(1, n):
                    r = r ^ z3.ZeroExt(31, z3.Extract(i, i, x))
            else:
                r = bits[0]
                for b in bits[1:]:
                    r = r + b
            return IntV(r, 32, True)
        if base in ("clz", "clzl", "clzll", "ctz", "ctzl", "ctzll"):
            x = self._uint(args[0], 64 if base[-1] == "l" else 32)
            n = x.size()
            if not self.ctx.branch(x != 0):
                self.ub(f"{name}(0) is undefined")
            # nested If: the bit tested last becomes the outermost test, so build from the far
            # end — clz: LSB first, MSB outermost; ctz: MSB first, LSB outermost
            r = z3.BitVecVal(n, 32)
            for bit in (range(n) if base.startswith("clz") else range(n - 1, -1, -1)):
                count = n - 1 - bit if base.startswith("clz") else bit
                r = z3.If(z3.Extract(bit, bit, x) == 1, z3.BitVecVal(count, 32), r)
            return IntV(r, 32, True)
        if base == "expect":
            return args[0]
        if base in ("labs", "llabs"):
            v = self.coerce(args[0], CInt(64, True))
            if not self.ctx.branch(v.term != z3.BitVecVal(-2 ** 63, 64)):
                self.ub(f"{name}(LONG_MIN)")
            return IntV(z3.If(v.term < 0, -v.term, v.term), 64, True)
        if base in ("memcpy", "memmove", "memset", "memcmp"):
            return self.mem_op(base, args, e)
        raise CUnsupported(f"builtin {name}{_where(e)}")

    def _elements(self, p: PtrV, n: IntV, what: str, e):
        """Element count covered by `n` bytes at `p` (integer element regions only)."""
        if not isinstance(p, PtrV) or not isinstance(p.elem, CInt):
            raise CUnsupported(f"{what} on a non-integer region{_where(e)}")
        size = p.elem.bits // 8
        nb = convert_int(n, 64, False).term
        if size == 1:
            return nb
        if not self.ctx.branch(z3.URem(nb, size) == 0):
            raise CUnsupported(f"{what} of a partial {p.elem} element{_where(e)}")
        return z3.UDiv(nb, size)

    def _check_range(self, p: PtrV, count, what: str):
        if p.region is None or self.ctx.branch(z3.And(count != 0, p.null)):
            self.ub(f"NULL {what}")
        size = region_size(self.regions, p.region)
        if not self.ctx.branch(z3.Or(count == 0, z3.And(z3.ULE(p.off, size), z3.ULE(count, size - p.off)))):
            self.ub(f"out-of-bounds {what} of {p.region}")

    def mem_op(self, base: str, args: list, e):
        i = z3.BitVec(f"memidx!{self.local_seq}", 64)
        if base in ("memcpy", "memmove"):
            dst, src, n = args
            count = self._elements(dst, n, base, e)
            if not isinstance(src, PtrV) or not isinstance(src.elem, CInt) or src.elem.bits != dst.elem.bits:
                raise CUnsupported(f"{base} between differently typed regions{_where(e)}")
            self._check_range(dst, count, f"{base} write")
            self._check_range(src, count, f"{base} read")
            if dst.region in self.readonly:
                self.ub(f"write to read-only object {dst.region}")
            if base == "memcpy" and dst.region == src.region and not self.ctx.branch(
                    z3.Or(z3.ULE(dst.off + count, src.off), z3.ULE(src.off + count, dst.off))):
                self.ub("memcpy of overlapping regions")
            old, srcm = self.mem[dst.region], self.mem[src.region]
            self.mem[dst.region] = z3.Lambda([i], z3.If(z3.And(z3.UGE(i, dst.off), z3.ULT(i, dst.off + count)),
                                                       z3.Select(srcm, src.off + (i - dst.off)), z3.Select(old, i)))
            self.trace.append(("write", dst.region, dst.off))
            return dst
        if base == "memset":
            dst, v, n = args
            count = self._elements(dst, n, base, e)
            self._check_range(dst, count, "memset write")
            if dst.region in self.readonly:
                self.ub(f"write to read-only object {dst.region}")
            byte = convert_int(v, 8, False).term
            bits = dst.elem.bits
            if bits == 8:
                fill = byte
            else:
                b = z3.simplify(byte)
                if not z3.is_bv_value(b) or b.as_long() not in (0, 0xFF):
                    raise CUnsupported(f"memset of a {dst.elem} region with a non-uniform byte{_where(e)}")
                fill = z3.BitVecVal(0 if b.as_long() == 0 else -1, bits)
            old = self.mem[dst.region]
            self.mem[dst.region] = z3.Lambda([i], z3.If(z3.And(z3.UGE(i, dst.off), z3.ULT(i, dst.off + count)),
                                                       fill, z3.Select(old, i)))
            self.trace.append(("write", dst.region, dst.off))
            return dst
        a, b, n = args
        for q in (a, b):
            if not isinstance(q, PtrV) or not isinstance(q.elem, CInt) or q.elem.bits != 8:
                raise CUnsupported(f"memcmp on non-byte regions{_where(e)}")
        count = convert_int(n, 64, False).term
        self._check_range(a, count, "memcmp read")
        self._check_range(b, count, "memcmp read")
        res, done, k = z3.BitVecVal(0, 32), z3.BoolVal(False), 0
        while self.ctx.branch(z3.ULT(u64(k), count)):   # one fork per compared byte
            self.ctx.check_loop(k + 1)
            x = z3.ZeroExt(24, z3.Select(self.mem[a.region], a.off + k))
            y = z3.ZeroExt(24, z3.Select(self.mem[b.region], b.off + k))
            sign = z3.If(z3.ULT(x, y), z3.BitVecVal(-1, 32), z3.BitVecVal(1, 32))
            res = z3.If(done, res, z3.If(x == y, res, sign))
            done = z3.Or(done, x != y)
            k += 1
        return IntV(res, 32, True)

    def _ptr_token(self, p):
        raise CUnsupported("passing data pointers to callbacks")

    def ptr_add(self, p, i, op):
        if isinstance(i, PtrV):
            p, i = i, p
        if not isinstance(p, PtrV) or not isinstance(i, IntV):
            raise CUnsupported("pointer arithmetic on non-pointer")
        k = convert_int(i, 64, i.signed).term
        return PtrV(p.region, p.off + k if op == "+" else p.off - k, p.null, p.elem, p.const)

    def lvalue(self, e):
        """Return a ('var', cell) or ('mem', ptr) location."""
        if isinstance(e, c_ast.ID):
            cell = self.lookup(e.name)
            if isinstance(cell[0], _InMem):
                return ("mem", cell[0].ptr)
            return ("var", cell)
        if isinstance(e, c_ast.ArrayRef):
            return ("mem", self.ptr_add(self.eval(e.name), self.eval(e.subscript), "+"))
        if isinstance(e, c_ast.UnaryOp) and e.op == "*":
            p = self.eval(e.expr)
            if not isinstance(p, PtrV):
                raise CUnsupported("deref of non-pointer")
            return ("mem", p)
        if isinstance(e, c_ast.StructRef):
            f = e.field.name
            if e.type == "->":
                p = self.eval(e.name)
                if not isinstance(p, PtrV) or not isinstance(p.elem, CStruct):
                    raise CUnsupported("-> on a non-struct pointer")
                return ("mfield", p, (f,))
            base = self.lvalue(e.name)
            if base[0] in ("var", "mem"):
                return ("vfield" if base[0] == "var" else "mfield", base[1], (f,))
            return (base[0], base[1], base[2] + (f,))
        raise CUnsupported(f"lvalue {type(e).__name__}")

    def read_loc(self, loc):
        kind = loc[0]
        if kind == "var":
            return loc[1][0]
        if kind == "mem":
            return self.load(loc[1])
        if kind == "vfield":
            return get_path(loc[1][0], loc[2])
        return self.load_path(loc[1], loc[2])

    def write_loc(self, loc, v):
        kind = loc[0]
        if kind == "var":
            loc[1][0] = self.coerce(v, loc[1][1])
        elif kind == "mem":
            self.store(loc[1], self.coerce(v, loc[1].elem))
        elif kind == "vfield":
            cell, path = loc[1], loc[2]
            cell[0] = set_path(cell[0], path, self.coerce(v, field_type(cell[1], path)))
        else:
            p, path = loc[1], loc[2]
            self.store_path(p, path, self.coerce(v, field_type(p.elem, path)))

    def e_Assignment(self, e):
        loc = self.lvalue(e.lvalue)
        rhs = self.eval(e.rvalue)
        if e.op != "=":
            rhs = self.binop(e.op[:-1], self.read_loc(loc), rhs)
        self.write_loc(loc, rhs)
        return self.read_loc(loc) if loc[0] in ("var", "vfield") else rhs

    def sizeof(self, e) -> int:
        if isinstance(e, c_ast.Typename):
            return sizeof_type(ctype_of(e, self.prog.tenv))
        if isinstance(e, c_ast.ID):
            cell = self.lookup(e.name)
            if isinstance(cell, _ArrayCell):   # declared as an array, not a pointer to one
                elem, n = self.arrays[cell[0].region]
                return sizeof_type(elem) * n
        if isinstance(e, c_ast.ArrayRef) or (isinstance(e, c_ast.UnaryOp) and e.op == "*"):
            base = self.eval(e.name if isinstance(e, c_ast.ArrayRef) else e.expr)
            if isinstance(base, PtrV):
                return sizeof_type(base.elem)
        snap = (dict(self.mem), list(self.trace))   # sizeof does not evaluate its operand
        try:
            v = self.eval(e)
        finally:
            self.mem, self.trace = snap
        return sizeof_type(self.ctype(v))

    def e_UnaryOp(self, e):
        op = e.op
        if op == "sizeof":
            return IntV(u64(self.sizeof(e.expr)), 64, False)
        if op in ("++", "--", "p++", "p--"):
            loc = self.lvalue(e.expr)
            old = self.read_loc(loc)
            new = self.binop("+" if "+" in op else "-", old, IntV(z3.BitVecVal(1, 32), 32, True))
            self.write_loc(loc, new)
            return old if op.startswith("p") else self.read_loc(loc)
        if op == "*":
            p = self.eval(e.expr)
            if not isinstance(p, PtrV):
                raise CUnsupported("deref of non-pointer")
            return self.load(p)
        if op == "&":
            if isinstance(e.expr, c_ast.ArrayRef):
                return self.ptr_add(self.eval(e.expr.name), self.eval(e.expr.subscript), "+")
            if isinstance(e.expr, c_ast.UnaryOp) and e.expr.op == "*":
                return self.eval(e.expr.expr)
            if isinstance(e.expr, c_ast.ID):
                return self.address_of_var(e.expr.name)
            if isinstance(e.expr, c_ast.StructRef) and e.expr.type == "." and isinstance(e.expr.name, c_ast.ID):
                return self.address_of_var(e.expr.name.name, (e.expr.field.name,))
            raise CUnsupported(f"address of {type(e.expr).__name__}")
        if op == "!":
            return IntV(z3.If(self.truth(self.eval(e.expr)), z3.BitVecVal(0, 32), z3.BitVecVal(1, 32)), 32, True)
        v = self.eval(e.expr)
        if not isinstance(v, IntV):
            raise CUnsupported(f"unary {op} on non-integer")
        t = promote(CInt(v.bits, v.signed))
        v = convert_int(v, t.bits, t.signed)
        if op == "-":
            if t.signed and not self.ctx.branch(v.term != z3.BitVecVal(1 << (t.bits - 1), t.bits)):
                self.ub("signed overflow in negation")
            return IntV(-v.term, t.bits, t.signed)
        if op == "~":
            return IntV(~v.term, t.bits, t.signed)
        if op == "+":
            return v
        raise CUnsupported(f"unary {op}")

    def e_BinaryOp(self, e):
        if e.op in ("&&", "||"):
            lhs = self.cond(e.left)
            if self.both_possible(lhs):
                one, zero = IntV(z3.BitVecVal(1, 32), 32, True), IntV(z3.BitVecVal(0, 32), 32, True)
                rhs = lambda: IntV(z3.If(self.cond(e.right), one.term, zero.term), 32, True)
                try:
                    if e.op == "&&":
                        return self.speculate(lhs, rhs, lambda: zero)
                    return self.speculate(lhs, lambda: one, rhs)
                except _NoMerge:
                    pass
            return self._short_circuit(e, lhs)
        return self.binop(e.op, self.eval(e.left), self.eval(e.right))

    def _short_circuit(self, e, lhs):
        if e.op == "&&":
            if not self.ctx.branch(lhs):
                return IntV(z3.BitVecVal(0, 32), 32, True)
            return IntV(z3.If(self.cond(e.right), z3.BitVecVal(1, 32), z3.BitVecVal(0, 32)), 32, True)
        if e.op == "||":
            if self.ctx.branch(lhs):
                return IntV(z3.BitVecVal(1, 32), 32, True)
            return IntV(z3.If(self.cond(e.right), z3.BitVecVal(1, 32), z3.BitVecVal(0, 32)), 32, True)

    def binop(self, op, a, b):
        if isinstance(a, OpaqueV) or isinstance(b, OpaqueV):
            return self.opaque_binop(op, a, b)
        if isinstance(a, PtrV) or isinstance(b, PtrV):
            return self.ptr_binop(op, a, b)
        if not isinstance(a, IntV) or not isinstance(b, IntV):
            raise CUnsupported(f"binary {op} on {a}, {b}")
        if op in ("<<", ">>"):
            ta = promote(CInt(a.bits, a.signed))
            a = convert_int(a, ta.bits, ta.signed)
            b = convert_int(b, ta.bits, False)
            r = a.term << b.term if op == "<<" else (a.term >> b.term if ta.signed else z3.LShR(a.term, b.term))
            return IntV(r, ta.bits, ta.signed)
        t = arith_conv(CInt(a.bits, a.signed), CInt(b.bits, b.signed))
        x, y = convert_int(a, t.bits, t.signed).term, convert_int(b, t.bits, t.signed).term
        if op in ("<", "<=", ">", ">=", "==", "!="):
            if t.signed or op in ("==", "!="):
                r = {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y, "==": x == y, "!=": x != y}[op]
            else:
                r = {"<": z3.ULT(x, y), "<=": z3.ULE(x, y), ">": z3.UGT(x, y), ">=": z3.UGE(x, y)}[op]
            return IntV(z3.If(r, z3.BitVecVal(1, 32), z3.BitVecVal(0, 32)), 32, True)
        if t.signed and op in "+-*" and not no_overflow(op, x, y, True):
            ok = {"+": z3.And(z3.BVAddNoOverflow(x, y, True), z3.BVAddNoUnderflow(x, y)),
                  "-": z3.And(z3.BVSubNoOverflow(x, y), z3.BVSubNoUnderflow(x, y, True)),
                  "*": z3.And(z3.BVMulNoOverflow(x, y, True), z3.BVMulNoUnderflow(x, y))}[op]
            if not self.ctx.branch(ok):
                self.ub(f"signed overflow in {op}")
        if op in "/%":
            if not self.ctx.branch(y != 0):
                self.ub("division by zero")
            if t.signed and not self.ctx.branch(z3.Not(z3.And(x == 1 << (t.bits - 1), y == -1))):
                self.ub("signed overflow in division")
        r = {"+": lambda: x + y, "-": lambda: x - y, "*": lambda: x * y,
             "/": lambda: x / y if t.signed else z3.UDiv(x, y),
             "%": lambda: z3.SRem(x, y) if t.signed else z3.URem(x, y),
             "&": lambda: x & y, "|": lambda: x | y, "^": lambda: x ^ y}[op]()
        return IntV(r, t.bits, t.signed)

    def opaque_binop(self, op, a, b):
        """Opaque handles (`void *` contexts, pointers to incomplete structs): only (in)equality,
        with NULL as the token 0."""
        def token(v):
            if isinstance(v, OpaqueV):
                return v.term
            if isinstance(v, PtrV) and v.region is None:
                return z3.BitVecVal(0, 64)
            if isinstance(v, IntV):
                return convert_int(v, 64, False).term
            raise CUnsupported(f"comparison of an opaque pointer with {type(v).__name__}")
        if op not in ("==", "!="):
            raise CUnsupported(f"operation {op} on an opaque pointer")
        r = token(a) == token(b)
        return IntV(z3.If(r if op == "==" else z3.Not(r), z3.BitVecVal(1, 32), z3.BitVecVal(0, 32)), 32, True)

    def ptr_binop(self, op, a, b):
        if op in ("+", "-") and isinstance(a, PtrV) and isinstance(b, IntV):
            return self.ptr_add(a, b, op)
        if op == "+" and isinstance(b, PtrV) and isinstance(a, IntV):
            return self.ptr_add(b, a, op)
        if isinstance(a, IntV):
            a = self.coerce(a, CPtr(b.elem))
        if isinstance(b, IntV):
            b = self.coerce(b, CPtr(a.elem))
        if op == "-" and a.region == b.region:
            return IntV(a.off - b.off, 64, True)
        if op in ("==", "!="):
            if a.region is None and b.region is None:
                r = z3.BoolVal(True)
            elif a.region is None or b.region is None:
                r = (b if a.region is None else a).null
            else:
                same = z3.BoolVal(a.region == b.region)
                r = z3.Or(z3.And(a.null, b.null),
                          z3.And(z3.Not(a.null), z3.Not(b.null), same, a.off == b.off if a.region == b.region else z3.BoolVal(False)))
            if op == "!=":
                r = z3.Not(r)
            return IntV(z3.If(r, z3.BitVecVal(1, 32), z3.BitVecVal(0, 32)), 32, True)
        if op in ("<", "<=", ">", ">=") and a.region == b.region:
            x, y = a.off, b.off
            r = {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]
            return IntV(z3.If(r, z3.BitVecVal(1, 32), z3.BitVecVal(0, 32)), 32, True)
        raise CUnsupported(f"pointer operation {op}")


def describe_c_input(inputs: CInputs, name: str, model, post: dict | None = None):
    """Concrete description of C parameter `name` (pre-state, or post-state if `post` is
    given): ints, NULL, integer arrays, struct values, arrays of structs (list of dicts)."""
    t = dict(inputs.fn.params)[name]
    v = inputs.args[name]
    mem = post if post is not None else inputs.mem
    if isinstance(t, (CInt, CStruct)):
        return concretize(v, model)
    if isinstance(t, CPtr) and isinstance(t.elem, (CInt, CStruct)):
        if z3.is_true(model.eval(v.null, model_completion=True)):
            return "NULL"
        size = model.eval(region_size(inputs.regions, name), model_completion=True).as_long()
        if isinstance(t.elem, CInt):
            return [concretize(IntV(z3.Select(mem[name], i), t.elem.bits, t.elem.signed), model) for i in range(size)]
        out = []
        for i in range(size):
            def build(st, path):
                d = {"__struct__": st.name}
                for n, ft in st.fields:
                    if isinstance(ft, CStruct):
                        d[n] = build(ft, path + (n,))
                    else:
                        d[n] = concretize(IntV(z3.Select(mem[field_region(name, path + (n,))], i),
                                               ft.bits, ft.signed), model)
                return d
            out.append(build(t.elem, ()))
        return out
    if isinstance(t, CPtr) and isinstance(t.elem, CVoid):
        return f"ctx#{model.eval(v.term, model_completion=True).as_long()}"
    if isinstance(t, CFunPtr):
        interp = model[v.decl] if v.decl in model.decls() else None
        return str(interp) if interp is not None else "<any>"
    return repr(v)


def run_c(prog: CProgram, inputs: CInputs, ctx: PathCtx) -> Outcome:
    interp = CInterp(prog, ctx, inputs.mem, inputs.regions)
    try:
        v = interp.call(inputs.fn.name, [inputs.args[n] for n, _ in inputs.fn.params])
        out = Outcome("ret", v, post=interp.mem)
    except UBSignal as e:
        out = Outcome("ub", post=interp.mem, msg=str(e))
    out.trace = interp.trace
    out.calls = interp.calls
    return out
