"""Declarations of arbitrary C projects, for the CBMC back end (workstream W1-decls).

`extract(root, sources=None, include_dirs=()) -> Decls` returns every function signature, struct,
union, enum (with values), typedef and global of a C project. Function bodies are never
interpreted: they are cut out of the preprocessed text before parsing, so GNU statement
expressions, inline assembly, `typeof`, nested functions etc. inside bodies cannot break the
extraction.

Pipeline per translation unit (each `.c` and `.h` source is parsed on its own):

1. `gcc -E -nostdinc` with the project's include directories and a directory of *stub* system
   headers: every system header (`<stdio.h>`, `<pthread.h>`, `<openssl/sha.h>`, ...) is an empty
   file, and one force-included prelude (`FAKE_PRELUDE`) defines the standard typedef names
   (`size_t`, `FILE`, `va_list`, `pthread_mutex_t`, `__m128i`, ...) and constant macros
   (`INT_MAX`, `PATH_MAX`, ...). GNU extensions are neutralised by `-D` defines
   (`__attribute__(x)=`, `__asm__(...)=`, `__extension__=`, ...). A missing project header
   becomes an empty stub (reported), so one bad include does not lose the file.
2. Linemarkers are removed (a line map keeps every declaration's original file and line) and
   every function body is replaced by `{}` (newlines kept).
3. pycparser, with recovery: a parse error is located (pycparser's position, or a bisection over
   top-level declarations), and the failing declaration is repaired -- an unknown identifier in
   type position becomes an opaque typedef (`COpaque(name)`), an unknown decorator macro in front
   of a declaration (`API int f(void);`) is erased -- or else dropped and reported. A file only
   fails as a whole when preprocessing fails.
4. The AST is converted to `semadapt.types` (`CInt`, `CFloat`, `CPtr`, `CArray`, `CStruct`,
   `CUnion`, `CEnum`, `CFunPtr`, `CVoid`, `COpaque`) and the per-file results are merged.

Representation choices (see docs/milestones/CBMC_decls.md):
- typedefs of scalars are resolved (`uint32_t` -> `CInt(32, False)`); a struct keeps its tag
  (`struct node`) or, if anonymous, its typedef name (`CStruct(name=T, typedef=T)`).
- a struct/union reached *through a pointer* whose tag lies on a cycle of the type graph
  (`struct node { struct node *next; }`) is a shallow reference `CStruct(tag, ())`; its definition
  is `Decls.structs[tag]` and `Decls.resolve(t)` expands it. Everything else is fully expanded.
- an incomplete struct (declared, never defined: opaque handles, `FILE`) is `CStruct(tag, ())`
  and listed in `Decls.incomplete`.
- array parameters decay to pointers; array fields and globals are `CArray(elem, n)`
  (`n = None` for flexible array members and `extern T a[]`).
- anonymous struct/union members have field name `None`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from pycparser import c_ast, c_generator, c_parser
from pycparser.plyparser import ParseError

from ..types import (CArray, CEnum, CFloat, CFunPtr, CInt, COpaque, CPtr, CStruct, CUnion, CVoid,
                     Type, c_decl)

__all__ = ["extract", "extract_source", "Decls", "FuncDecl", "GlobalDecl", "FileReport", "c_decl",
           "c_type", "sizeof", "is_fully_typed", "project_sources", "coverage", "FAKE_PRELUDE"]

# --------------------------------------------------------------------------------- data model


@dataclass
class FuncDecl:
    name: str
    params: list            # [(name, Type)]; unnamed parameters are called `arg<i>`
    ret: Type
    variadic: bool = False
    static: bool = False
    inline: bool = False
    defined: bool = False   # a definition (body) was seen
    file: str = ""          # relative to the project root
    line: int = 0
    proto: str = ""         # the prototype as written (after preprocessing), e.g. `int f(const char *s)`
    prototyped: bool = True  # False for `T f()` and K&R definitions (printed as `T f()`)
    param_spellings: list = field(default_factory=list)   # each parameter's type as written
    ret_spelling: str = ""   # (`int8_t`, `uint64_t`, `cube_t`): exact with the project's headers

    @property
    def sig(self):
        from ..dsl import CSig
        return CSig(self.name, list(self.params), self.ret)

    def c_prototype(self) -> str:
        """The prototype printed from the extracted types (valid C), e.g. `int (*getf(void))(int)`."""
        ps = [c_decl(t, n) for n, t in self.params] + (["..."] if self.variadic else [])
        empty = "void" if self.prototyped else ""
        return ("static " if self.static else "") + c_decl(self.ret, f"{self.name}({', '.join(ps) or empty})")

    def __str__(self):
        return self.c_prototype()


@dataclass
class GlobalDecl:
    name: str
    type: Type
    static: bool = False
    extern: bool = False    # declaration only (`extern T x;`)
    file: str = ""
    line: int = 0


@dataclass
class FileReport:
    file: str
    status: str = "ok"              # "ok" | "partial" | "failed"
    error: str = ""                 # why the file failed (preprocessing)
    dropped: list = field(default_factory=list)       # [(line, reason, text)] declarations dropped
    opaque_names: list = field(default_factory=list)  # unknown names typed as opaque typedefs
    erased_names: list = field(default_factory=list)  # unknown decorator macros erased
    missing_headers: list = field(default_factory=list)  # project headers that were not found


@dataclass
class Decls:
    functions: dict = field(default_factory=dict)   # name -> FuncDecl
    structs: dict = field(default_factory=dict)     # tag (or typedef name if anonymous) -> CStruct
    unions: dict = field(default_factory=dict)      # tag -> CUnion
    enums: dict = field(default_factory=dict)       # tag -> CEnum
    enum_consts: dict = field(default_factory=dict) # constant -> int
    typedefs: dict = field(default_factory=dict)    # name -> Type
    globals: dict = field(default_factory=dict)     # name -> GlobalDecl
    incomplete: set = field(default_factory=set)    # "struct t" / "union t" declared, never defined
    files: dict = field(default_factory=dict)       # file -> FileReport
    conflicts: list = field(default_factory=list)   # [str] same name, different declarations
    shadowed: list = field(default_factory=list)    # [FuncDecl] static functions hidden by a
                                                    # same-named static function of another file
    bitfields: dict = field(default_factory=dict)   # (struct/union name, field) -> width
    locations: dict = field(default_factory=dict)   # "struct t" / "union t" / "enum t" /
                                                    # typedef name / global -> (file, line)

    def resolve(self, t: Type) -> Type:
        """The full definition of a shallow struct/union reference (identity otherwise)."""
        if isinstance(t, CStruct) and not t.fields and t.name in self.structs:
            return self.structs[t.name]
        if isinstance(t, CUnion) and not t.fields and t.name in self.unions:
            return self.unions[t.name]
        return t

    def fully_typed(self, f: FuncDecl | str) -> bool:
        f = self.functions[f] if isinstance(f, str) else f
        return all(is_fully_typed(t, self) for t in [f.ret] + [t for _, t in f.params])

    def to_json(self) -> dict:
        def fn(f):
            return {"params": [[n, c_type(t)] for n, t in f.params], "ret": c_type(f.ret),
                    "variadic": f.variadic, "static": f.static, "defined": f.defined,
                    "file": f.file, "line": f.line, "fully_typed": self.fully_typed(f)}

        def fields(t):
            return [[n, c_type(ft)] for n, ft in t.fields]
        return {
            "functions": {n: fn(f) for n, f in sorted(self.functions.items())},
            "structs": {n: fields(t) for n, t in sorted(self.structs.items())},
            "unions": {n: fields(t) for n, t in sorted(self.unions.items())},
            "enums": {n: [list(v) for v in t.values] for n, t in sorted(self.enums.items())},
            "typedefs": {n: c_type(t) for n, t in sorted(self.typedefs.items())},
            "globals": {n: c_type(g.type) for n, g in sorted(self.globals.items())},
            "incomplete": sorted(self.incomplete),
            "files": {n: {"status": r.status, "error": r.error, "dropped": r.dropped,
                          "opaque_names": r.opaque_names, "erased_names": r.erased_names,
                          "missing_headers": r.missing_headers}
                      for n, r in sorted(self.files.items())},
            "conflicts": self.conflicts,
        }


def c_type(t: Type) -> str:
    """The C type name of `t` (an abstract declarator: valid also for pointers to arrays and
    pointers to function pointers, where `str(CPtr(...))` is not)."""
    return c_decl(t, "")


def is_fully_typed(t: Type, decls: Decls | None = None, _seen=None) -> bool:
    """No `COpaque` anywhere in `t`, through struct/union fields (shallow references resolved)."""
    seen = set() if _seen is None else _seen
    if isinstance(t, COpaque):
        return False
    if isinstance(t, (CPtr, CArray)):
        return is_fully_typed(t.elem, decls, seen)
    if isinstance(t, CFunPtr):
        return all(is_fully_typed(x, decls, seen) for x in (t.ret, *t.params))
    if isinstance(t, (CStruct, CUnion)):
        key = (type(t).__name__, t.name)
        if key in seen:
            return True
        seen.add(key)
        if decls is not None:
            t = decls.resolve(t)
        return all(is_fully_typed(ft, decls, seen) for _, ft in t.fields)
    return True


def sizeof(t: Type) -> int:
    return _layout(t)[0]


def _layout(t: Type) -> tuple:
    """(size, alignment) on x86-64 (bit-fields counted as their declared type)."""
    if isinstance(t, CInt):
        b = max(1, t.bits // 8)
        return b, b
    if isinstance(t, CFloat):
        return {32: (4, 4), 64: (8, 8), 80: (16, 16), 128: (16, 16)}[t.bits]
    if isinstance(t, (CPtr, CFunPtr)):
        return 8, 8
    if isinstance(t, CEnum):
        b = t.int_type.bits // 8
        return b, b
    if isinstance(t, CArray):
        s, a = _layout(t.elem)
        return s * (t.n or 0), a
    if isinstance(t, CStruct):
        off, al = 0, 1
        for _, ft in t.fields:
            s, a = _layout(ft)
            off = (off + a - 1) // a * a + s
            al = max(al, a)
        return (off + al - 1) // al * al, al
    if isinstance(t, CUnion):
        s, al = 0, 1
        for _, ft in t.fields:
            fs, fa = _layout(ft)
            s, al = max(s, fs), max(al, fa)
        return (s + al - 1) // al * al, al
    if isinstance(t, CVoid):
        return 1, 1
    raise ValueError(f"no size for {t}")


# --------------------------------------------------------------------------- fake system headers

FAKE_PRELUDE = r"""
typedef unsigned long size_t;
typedef long ssize_t;
typedef long ptrdiff_t;
typedef int wchar_t;
typedef unsigned int wint_t;
typedef unsigned short char16_t;
typedef unsigned int char32_t;
typedef struct { long long __ll; long double __ld; } max_align_t;
typedef signed char int8_t;
typedef short int16_t;
typedef int int32_t;
typedef long int64_t;
typedef unsigned char uint8_t;
typedef unsigned short uint16_t;
typedef unsigned int uint32_t;
typedef unsigned long uint64_t;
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
typedef unsigned char u_int8_t;
typedef unsigned short u_int16_t;
typedef unsigned int u_int32_t;
typedef unsigned long u_int64_t;
typedef unsigned char u_char;
typedef unsigned short u_short;
typedef unsigned int u_int;
typedef unsigned long u_long;
typedef unsigned short ushort;
typedef unsigned int uint;
typedef unsigned long ulong;
typedef __int128 __int128_t;
typedef unsigned __int128 __uint128_t;
typedef long time_t;
typedef long clock_t;
typedef long suseconds_t;
typedef unsigned int useconds_t;
typedef int clockid_t;
typedef void *timer_t;
typedef long off_t;
typedef long off64_t;
typedef long loff_t;
typedef int pid_t;
typedef unsigned int uid_t;
typedef unsigned int gid_t;
typedef unsigned int id_t;
typedef unsigned int mode_t;
typedef unsigned long dev_t;
typedef unsigned long ino_t;
typedef unsigned long nlink_t;
typedef long blksize_t;
typedef long blkcnt_t;
typedef unsigned int socklen_t;
typedef unsigned short sa_family_t;
typedef unsigned short in_port_t;
typedef unsigned int in_addr_t;
typedef int key_t;
typedef int sig_atomic_t;
typedef unsigned long pthread_t;
typedef unsigned int pthread_key_t;
typedef int pthread_once_t;
typedef unsigned long nfds_t;
typedef unsigned int speed_t;
typedef unsigned char cc_t;
typedef unsigned int tcflag_t;
typedef float float_t;
typedef double double_t;
typedef unsigned long wctype_t;
typedef int errno_t;
typedef unsigned long rsize_t;
typedef struct _IO_FILE FILE;
typedef struct __dirstream DIR;
typedef struct { int quot; int rem; } div_t;
typedef struct { long quot; long rem; } ldiv_t;
typedef struct { long long quot; long long rem; } lldiv_t;
typedef struct { long long quot; long long rem; } imaxdiv_t;
struct tm { int tm_sec; int tm_min; int tm_hour; int tm_mday; int tm_mon; int tm_year; int tm_wday;
            int tm_yday; int tm_isdst; long tm_gmtoff; const char *tm_zone; };
struct timeval { long tv_sec; long tv_usec; };
struct timespec { long tv_sec; long tv_nsec; };
struct timezone { int tz_minuteswest; int tz_dsttime; };
struct timeb { long time; unsigned short millitm; short timezone; short dstflag; };
typedef struct __sa_opaque__va_list va_list;
typedef struct __sa_opaque____builtin_va_list __builtin_va_list;
typedef struct __sa_opaque____gnuc_va_list __gnuc_va_list;
typedef struct __sa_opaque__fpos_t fpos_t;
typedef struct __sa_opaque__mbstate_t mbstate_t;
typedef struct __sa_opaque__jmp_buf jmp_buf;
typedef struct __sa_opaque__sigjmp_buf sigjmp_buf;
typedef struct __sa_opaque__sigset_t sigset_t;
typedef struct __sa_opaque__fd_set fd_set;
typedef struct __sa_opaque__locale_t locale_t;
typedef struct __sa_opaque__pthread_mutex_t pthread_mutex_t;
typedef struct __sa_opaque__pthread_mutexattr_t pthread_mutexattr_t;
typedef struct __sa_opaque__pthread_cond_t pthread_cond_t;
typedef struct __sa_opaque__pthread_condattr_t pthread_condattr_t;
typedef struct __sa_opaque__pthread_attr_t pthread_attr_t;
typedef struct __sa_opaque__pthread_rwlock_t pthread_rwlock_t;
typedef struct __sa_opaque__pthread_rwlockattr_t pthread_rwlockattr_t;
typedef struct __sa_opaque__pthread_spinlock_t pthread_spinlock_t;
typedef struct __sa_opaque__pthread_barrier_t pthread_barrier_t;
typedef struct __sa_opaque__sem_t sem_t;
typedef struct __sa_opaque__regex_t regex_t;
typedef struct __sa_opaque__regmatch_t regmatch_t;
typedef struct __sa_opaque__ucontext_t ucontext_t;
typedef struct __sa_opaque__glob_t glob_t;
typedef struct __sa_opaque__siginfo_t siginfo_t;
typedef struct __sa_opaque__stack_t stack_t;
typedef struct __sa_opaque__fenv_t fenv_t;
typedef struct __sa_opaque__fexcept_t fexcept_t;
typedef struct __sa_opaque__atomic_flag atomic_flag;
typedef struct __sa_opaque__thrd_t thrd_t;
typedef struct __sa_opaque__mtx_t mtx_t;
typedef struct __sa_opaque__cnd_t cnd_t;
typedef struct __sa_opaque____m64 __m64;
typedef struct __sa_opaque____m128 __m128;
typedef struct __sa_opaque____m128d __m128d;
typedef struct __sa_opaque____m128i __m128i;
typedef struct __sa_opaque____m256 __m256;
typedef struct __sa_opaque____m256d __m256d;
typedef struct __sa_opaque____m256i __m256i;
typedef struct __sa_opaque____m512 __m512;
typedef struct __sa_opaque____m512d __m512d;
typedef struct __sa_opaque____m512i __m512i;
typedef struct __sa_opaque___Float128 _Float128;
typedef struct __sa_opaque____float128 __float128;
typedef struct __sa_opaque___Float64x _Float64x;
typedef struct __sa_opaque___Float32x _Float32x;
typedef struct __sa_opaque___Float16 _Float16;
typedef double _Float64;
typedef float _Float32;
extern FILE *stdin, *stdout, *stderr;
extern int errno;
#define NULL ((void*)0)
#define EOF (-1)
#define BUFSIZ 8192
#define FILENAME_MAX 4096
#define PATH_MAX 4096
#define NAME_MAX 255
#define LINE_MAX 2048
#define PIPE_BUF 4096
#define HOST_NAME_MAX 64
#define L_tmpnam 20
#define TMP_MAX 238328
#define FOPEN_MAX 16
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2
#define RAND_MAX 2147483647
#define EXIT_SUCCESS 0
#define EXIT_FAILURE 1
#define CLOCKS_PER_SEC 1000000L
#define MB_LEN_MAX 16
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
#define LLONG_MAX 9223372036854775807LL
#define LLONG_MIN (-9223372036854775807LL-1)
#define ULLONG_MAX 18446744073709551615ULL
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
#define INTMAX_MAX 9223372036854775807L
#define UINTMAX_MAX 18446744073709551615UL
#define INTPTR_MAX 9223372036854775807L
#define UINTPTR_MAX 18446744073709551615UL
#define SIZE_MAX 18446744073709551615UL
#define SSIZE_MAX 9223372036854775807L
#define PTRDIFF_MAX 9223372036854775807L
#define INT8_C(c) c
#define INT16_C(c) c
#define INT32_C(c) c
#define INT64_C(c) c ## L
#define UINT8_C(c) c
#define UINT16_C(c) c
#define UINT32_C(c) c ## U
#define UINT64_C(c) c ## UL
#define INTMAX_C(c) c ## L
#define UINTMAX_C(c) c ## UL
#define FLT_MAX 3.40282347e+38F
#define FLT_MIN 1.17549435e-38F
#define FLT_EPSILON 1.19209290e-7F
#define DBL_MAX 1.7976931348623157e+308
#define DBL_MIN 2.2250738585072014e-308
#define DBL_EPSILON 2.2204460492503131e-16
#define FLT_DIG 6
#define DBL_DIG 15
#define DBL_MANT_DIG 53
#define FLT_MANT_DIG 24
#define M_E 2.7182818284590452354
#define M_PI 3.14159265358979323846
#define M_PI_2 1.57079632679489661923
#define M_PI_4 0.78539816339744830962
#define M_SQRT2 1.41421356237309504880
#define M_LN2 0.69314718055994530942
#define M_LN10 2.30258509299404568402
#define HUGE_VAL (1e308*10)
#define INFINITY (1e308*10)
#define NAN (0.0/0.0)
#define va_start(v, l) ((void)0)
#define va_end(v) ((void)0)
#define va_copy(d, s) ((void)0)
#define va_arg(v, T) (*(T *)0)
#define __builtin_va_start(v, l) ((void)0)
#define __builtin_va_end(v) ((void)0)
#define __builtin_va_arg(v, T) (*(T *)0)
#define __builtin_va_copy(d, s) ((void)0)
#define __builtin_offsetof(T, m) offsetof(T, m)
#define static_assert _Static_assert
#define SHA_DIGEST_LENGTH 20
#define SHA224_DIGEST_LENGTH 28
#define SHA256_DIGEST_LENGTH 32
#define SHA384_DIGEST_LENGTH 48
#define SHA512_DIGEST_LENGTH 64
#define MD5_DIGEST_LENGTH 16
#define EVP_MAX_MD_SIZE 64
"""

# headers whose macros change the meaning of identifiers: only active when included
_HEADER_MACROS = {
    "stdbool.h": "#define bool _Bool\n#define true 1\n#define false 0\n#define __bool_true_false_are_defined 1\n",
    "stdnoreturn.h": "#define noreturn _Noreturn\n",
    "stdalign.h": "#define alignas _Alignas\n#define alignof _Alignof\n",
    "iso646.h": "#define and &&\n#define or ||\n#define not !\n#define bitand &\n#define bitor |\n"
                "#define xor ^\n#define compl ~\n#define and_eq &=\n#define or_eq |=\n#define xor_eq ^=\n"
                "#define not_eq !=\n",
    "complex.h": "#define complex _Complex\n#define I (0.0)\n",
    "stdatomic.h": "#define atomic_int int\n#define atomic_uint unsigned\n#define atomic_bool _Bool\n"
                   "#define atomic_size_t size_t\n#define atomic_long long\n",
    "assert.h": "#define assert(x) ((void)(x))\n",
}

# GNU / C11 / MSVC extensions neutralised in the preprocessor
PP_DEFINES = [
    "-D__attribute__(x)=", "-D__attribute(x)=", "-D__declspec(x)=", "-D__asm__(...)=",
    "-D__asm(...)=", "-D__extension__=", "-D__restrict=restrict", "-D__restrict__=restrict",
    "-D__inline=inline", "-D__inline__=inline", "-D__forceinline=inline", "-D__volatile__=volatile",
    "-D__volatile=volatile", "-D__const=const", "-D__const__=const", "-D__signed__=signed",
    "-D__signed=signed", "-D__thread=_Thread_local", "-D__alignof__=_Alignof",
    "-D__alignof=_Alignof", "-D__cdecl=", "-D__stdcall=", "-D__fastcall=", "-D__w64=",
    "-D__ptr64=", "-D__unaligned=", "-D__nonnull=", "-D__THROW=", "-D__wur=",
    "-D__builtin_expect(x,y)=(x)", "-D_Nullable=", "-D_Nonnull=", "-D__nullable=", "-D__nonnull=",
]

_C_KEYWORDS = {
    "auto", "break", "case", "char", "const", "continue", "default", "do", "double", "else", "enum",
    "extern", "float", "for", "goto", "if", "inline", "int", "long", "register", "restrict",
    "return", "short", "signed", "sizeof", "static", "struct", "switch", "typedef", "union",
    "unsigned", "void", "volatile", "while", "_Bool", "_Complex", "_Noreturn", "_Thread_local",
    "_Static_assert", "_Atomic", "_Alignof", "_Alignas", "offsetof", "__int128",
}
_TYPE_START = {"char", "const", "double", "enum", "extern", "float", "int", "long", "short",
               "signed", "static", "struct", "union", "unsigned", "void", "volatile", "_Bool",
               "_Complex", "_Noreturn", "_Thread_local", "_Atomic", "inline", "register",
               "__int128", "typedef", "restrict"}
_QUALS_BEFORE_TYPE = {"const", "volatile", "static", "extern", "register", "inline", "typedef",
                      "_Noreturn", "_Thread_local", "restrict", "_Atomic"}


class _Stubs:
    """A directory of stub system headers: the prelude plus an empty file per missing header."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sa_decls_")
        self.dir = self._tmp.name
        self.sys = os.path.join(self.dir, "sys_include")
        self.deep = os.path.join(self.dir, "up", "up", "up", "up", "up")   # for "../x.h" includes
        os.makedirs(self.sys)
        os.makedirs(self.deep)
        self.prelude = os.path.join(self.dir, "sa_prelude.h")
        Path(self.prelude).write_text(FAKE_PRELUDE)
        for h, text in _HEADER_MACROS.items():
            Path(self.sys, h).write_text(text)

    def add(self, header: str, content: str = "") -> bool:
        base = self.deep if ".." in header.split("/") else self.sys
        p = os.path.normpath(os.path.join(base, header))
        if not p.startswith(self.dir + os.sep) or os.path.exists(p):
            return False
        os.makedirs(os.path.dirname(p), exist_ok=True)
        Path(p).write_text(content)
        return True

    def owns(self, path: str) -> bool:
        return path.startswith(self.dir) or path in ("<built-in>", "<command-line>")

    def close(self):
        self._tmp.cleanup()


_MISSING = re.compile(r"fatal error: (.+?): No such file or directory")


def _find_header(header: str, project_headers: dict):
    """The unique project header with the basename of a missing `header` (else None)."""
    cands = project_headers.get(os.path.basename(header), [])
    if len(cands) > 1:
        cands = [c for c in cands if c.endswith("/" + header)] or cands
    return cands[0] if len(cands) == 1 else None


def _preprocess(path: str, include_dirs, stubs: _Stubs, report: FileReport, defines=(),
                project_headers=None) -> str:
    project_headers = project_headers or {}
    cmd = ["gcc", "-E", "-std=gnu11", "-nostdinc", "-w", "-x", "c",
           *[f"-I{d}" for d in include_dirs], "-isystem", stubs.sys, "-isystem", stubs.deep, "-include", stubs.prelude,
           *PP_DEFINES, *defines, path]
    for _ in range(200):
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        m = _MISSING.search(r.stderr)
        if m:
            header = m.group(1).strip()
            line = next((l for l in r.stderr.splitlines() if "fatal error" in l), "")
            # `<gfc/gfc.h>` for the project's `src/gfc.h`: include the project file of that name
            target = None if _is_system_header(header) else _find_header(header, project_headers)
            if not stubs.add(header, f'#include "{target}"\n' if target else ""):
                raise RuntimeError(f"preprocessing: {line.strip()}")
            if not _is_system_header(header):
                report.missing_headers.append(header + (f" -> {target}" if target else ""))
            continue
        if r.returncode != 0 and not r.stdout.strip():
            raise RuntimeError("preprocessing failed: " + r.stderr.strip()[:400])
        if r.returncode != 0:
            errs = [l for l in r.stderr.splitlines() if "error" in l]
            report.dropped.append((0, "preprocessor error (output kept)", "; ".join(errs)[:300]))
        return r.stdout
    raise RuntimeError("preprocessing: too many missing headers")


_SYSTEM_DIRS = ("sys/", "bits/", "linux/", "openssl/", "mach/", "avr/", "netinet/", "arpa/",
                "asm/", "gnu/", "net/")


def _is_system_header(h: str) -> bool:
    if h.startswith(_SYSTEM_DIRS):
        return True
    return h in _KNOWN_SYSTEM_HEADERS or h.endswith("intrin.h") or "." not in h


_KNOWN_SYSTEM_HEADERS = set("""assert.h complex.h ctype.h errno.h fenv.h float.h inttypes.h iso646.h
limits.h locale.h math.h setjmp.h signal.h stdalign.h stdarg.h stdatomic.h stdbool.h stddef.h stdint.h
stdio.h stdlib.h stdnoreturn.h string.h tgmath.h threads.h time.h uchar.h wchar.h wctype.h strings.h
unistd.h fcntl.h dirent.h pthread.h termios.h libgen.h malloc.h memory.h endian.h dlfcn.h execinfo.h
syslog.h features.h ucontext.h varargs.h glob.h regex.h poll.h sched.h semaphore.h spawn.h utime.h
pwd.h grp.h netdb.h search.h fnmatch.h getopt.h err.h alloca.h io.h windows.h basetsd.h
sdkddkver.h Arduino.h check.h unity.h byteswap.h stdckdint.h""".split())


# --------------------------------------------------------------------- text-level preparation


def _split_linemarkers(text: str):
    """Remove linemarkers / directives; returns (text, map line -> (file, line)) (1-based)."""
    out, linemap = [], [None]
    cur_file, cur_line = "<unknown>", 1
    mark = re.compile(r'#\s*(?:line\s+)?(\d+)\s+"((?:[^"\\]|\\.)*)"')
    for raw in text.split("\n"):
        s = raw.lstrip()
        if s.startswith("#"):
            m = mark.match(s)
            if m:
                cur_line, cur_file = int(m.group(1)), m.group(2).replace("\\\\", "\\")
                out.append("")
                linemap.append((cur_file, 0))
                continue
            out.append("")      # #pragma, #ident, ...
            linemap.append((cur_file, cur_line))
            cur_line += 1
            continue
        out.append(raw)
        linemap.append((cur_file, cur_line))
        cur_line += 1
    return "\n".join(out), linemap


def _scan(text: str):
    """Top-level structure: returns (decl spans [(start, end)], function body spans [(open, close)])."""
    n, i = len(text), 0
    brace = paren = 0
    last = ""          # last significant character at top level
    seen_eq = False    # inside an initializer of the current top-level declaration
    start = 0
    decls, bodies = [], []
    body_open = None
    while i < n:
        c = text[i]
        if c == '"' or c == "'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            if brace == 0:
                last = c
            continue
        if c in " \t\r\n":
            i += 1
            continue
        if c == "{":
            if brace == 0 and paren == 0 and not seen_eq and last in (")", ";") and body_open is None:
                body_open = i
                if last == ";":     # K&R definition: `int f(a, b) int a; char *b; {`
                    j = next((j for j in range(len(decls) - 1, -1, -1)
                              if re.search(r"\)\s*[A-Za-z_]", text[decls[j][0]:decls[j][1]])), None)
                    if j is not None:
                        start = decls[j][0]
                        del decls[j:]
            brace += 1
        elif c == "}":
            brace = max(0, brace - 1)
            if brace == 0 and body_open is not None:
                bodies.append((body_open, i))
                body_open = None
                decls.append((start, i + 1))
                start, last, seen_eq = i + 1, "", False
                i += 1
                continue
        elif c in "([":
            paren += 1
        elif c in ")]":
            paren = max(0, paren - 1)
        elif c == "=" and brace == 0 and paren == 0:
            nxt = text[i + 1] if i + 1 < n else ""
            prev = text[i - 1] if i else ""
            if nxt != "=" and prev not in "=!<>":
                seen_eq = True
        elif c == ";" and brace == 0 and paren == 0:
            if body_open is None:
                decls.append((start, i + 1))
                start, seen_eq = i + 1, False
        if brace == 0 or (c == "{" and brace == 1):
            last = c
        i += 1
    if text[start:].strip():
        decls.append((start, n))
    return decls, bodies


def _blank(text: str, a: int, b: int) -> str:
    """Replace text[a:b] by spaces, keeping newlines (and so line numbers)."""
    return text[:a] + re.sub(r"[^\n]", " ", text[a:b]) + text[b:]


def _strip_bodies(text: str) -> str:
    _, bodies = _scan(text)
    out, pos = [], 0
    for a, b in bodies:
        out.append(text[pos:a + 1])
        out.append("\n" * text.count("\n", a + 1, b))
        pos = b
    out.append(text[pos:])
    return "".join(out)


_TOKEN = re.compile(r"[A-Za-z_]\w*|\d[\w.]*|\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|\S")


# ---------------------------------------------------------------------------- tolerant parsing


def _parse(text: str):
    p = c_parser.CParser()
    try:
        return p, p.parse(text, filename="<tu>"), None
    except ParseError as e:
        return p, None, str(e)
    except (AssertionError, RecursionError, IndexError, TypeError) as e:   # pycparser internals
        return p, None, f"pycparser crash: {type(e).__name__}"


def _offset(text: str, line: int, col: int) -> int:
    pos = 0
    for _ in range(line - 1):
        pos = text.index("\n", pos) + 1
    return pos + max(0, col - 1)


def _parse_tolerant(text: str, max_rounds: int = 400):
    """Parse `text`; repair or drop failing top-level declarations. Returns (ast, opaque names,
    erased names, dropped [(offset, error, snippet)])."""
    opaque, erased, dropped = [], [], []
    header = ""     # injected opaque typedefs (all on line 1, which is kept empty for them)
    text = "\n" + text
    # decorator macros left undefined (`API int f(void);`, `EXPORT static int x;`)
    decls, _ = _scan(text)
    for a, b in decls:
        toks = _TOKEN.findall(text[a:min(b, a + 200)])
        if len(toks) > 2 and re.match(r"[A-Za-z_]\w*$", toks[0]) and toks[0] not in _C_KEYWORDS \
                and toks[1] in _TYPE_START - {"const", "volatile", "restrict"} and toks[0] not in erased:
            erased.append(toks[0])
    for name in erased:
        text = re.sub(rf"\b{re.escape(name)}\b", " " * len(name), text)
    for _ in range(max_rounds):
        parser, ast, err = _parse(header + text)
        if ast is not None:
            return ast, opaque, erased, dropped
        decls, _ = _scan(text)
        decls = [(a, b) for a, b in decls if text[a:b].strip()]
        m = re.search(r":(\d+):(\d+):", err)
        idx, fix = None, None
        if m and int(m.group(1)) > 1:
            off = _offset(text, int(m.group(1)), int(m.group(2)))
            idx = next((k for k, (a, b) in enumerate(decls) if off < b), len(decls) - 1)
            a, b = decls[idx]
            fix = _repair(text[a:b], parser, set(opaque) | set(erased))
        if fix is None:
            # pycparser's position can lie past the cause (`API int f(void);` parses as the start
            # of a K&R definition): find the first top-level declaration whose prefix fails
            idx, parser = _bisect(header, text, decls)
            if idx is None:
                return None, opaque, erased, dropped + [(0, err, "")]
            a, b = decls[idx]
            fix = _repair(text[a:b], parser, set(opaque) | set(erased))
        if os.environ.get("SA_DECLS_DEBUG"):
            print(f"[decls] {err} | chunk {' '.join(text[a:b].split())[:100]!r} -> {fix}", file=sys.stderr)
        if fix is not None:
            kind, name = fix
            if kind == "opaque":
                opaque.append(name)
                header += f"typedef struct __sa_unknown__{name} {name}; "
            else:
                erased.append(name)
                text = re.sub(rf"\b{re.escape(name)}\b", " " * len(name), text)
            continue
        a0 = a + len(text[a:b]) - len(text[a:b].lstrip())
        dropped.append((a0, err.split(": ", 1)[-1], " ".join(text[a:b].split())[:160]))
        text = _blank(text, a, b)
    return None, opaque, erased, dropped + [(0, "too many parse errors", "")]


def _bisect(header, text, decls):
    """Index of the first top-level declaration whose prefix does not parse, and a parser holding
    the scope (typedef names) after the last good prefix; (None, None) if there is none."""
    if not decls:
        return None, None
    lo, hi = 0, len(decls)            # the prefix of `lo` decls parses; the prefix of `hi` does not
    while hi - lo > 1:
        mid = (lo + hi) // 2
        _, ast, _ = _parse(header + text[:decls[mid - 1][1]])
        if ast is not None:
            lo = mid
        else:
            hi = mid
    p = c_parser.CParser()
    if lo:
        try:
            p.parse(header + text[:decls[lo - 1][1]], filename="<tu>")
        except Exception:
            pass
    return hi - 1, p


def _repair(chunk: str, parser, tried: set):
    """An unknown name in a failing declaration: ('opaque', T) for `T x;` / `f(T *p)`, ('erase', M)
    for a decorator macro `M int f(void);`, or None."""
    def is_type(name):
        if name in _TYPE_START:
            return True
        try:
            return bool(parser._is_type_in_scope(name))
        except Exception:
            return False

    toks = _TOKEN.findall(chunk)
    for k, t in enumerate(toks):
        if not re.match(r"[A-Za-z_]\w*$", t) or t in _C_KEYWORDS or t in tried or is_type(t):
            continue
        prev = toks[k - 1] if k else ";"
        nxt = toks[k + 1] if k + 1 < len(toks) else ""
        if prev in ("struct", "union", "enum", ".", "->"):
            continue
        type_pos = prev in (";", "{", "(", ",", "}") or prev in _QUALS_BEFORE_TYPE or k == 0
        if not type_pos:
            continue
        if nxt in _TYPE_START or (re.match(r"[A-Za-z_]\w*$", nxt) and is_type(nxt)):
            return ("erase", t)
        if re.match(r"[A-Za-z_]\w*$", nxt) and nxt not in _C_KEYWORDS:
            return ("opaque", t)
        if nxt == "*" and (prev != "(" or k + 2 < len(toks) and re.match(r"[A-Za-z_*]", toks[k + 2])):
            return ("opaque", t)
        if nxt in (")", ",") and prev in ("(", ",") and _in_params(toks, k):
            return ("opaque", t)
    return None


def _in_params(toks, k):
    # `f(T)` / `f(int, T)`: an unnamed parameter of unknown type (only inside a declarator's parens)
    depth = 0
    for j in range(k - 1, -1, -1):
        if toks[j] == ")":
            depth += 1
        elif toks[j] == "(":
            if depth == 0:
                return j > 0 and re.match(r"[A-Za-z_]\w*$", toks[j - 1]) is not None \
                    and toks[j - 1] not in _C_KEYWORDS
            depth -= 1
    return False


# ------------------------------------------------------------------------- AST -> types


_GEN = c_generator.CGenerator()


class _Conv:
    """Converts one translation unit's AST."""

    def __init__(self, ast, linemap, root: str, stubs: _Stubs, report: FileReport):
        self.ast, self.linemap, self.root, self.stubs, self.report = ast, linemap, root, stubs, report
        self.typedef_nodes = {}   # name -> declarator node (latest)
        self.tag_defs = {}        # "struct t" -> c_ast.Struct/Union/Enum with a body
        self.anon_names = {}      # id(node) -> generated name
        self.anon_typedef = {}    # id(node) -> typedef name of an anonymous struct/union/enum
        self.consts = {}          # enum constant -> int
        self.memo = {}            # "struct t" -> Type
        self.typedef_memo = {}
        self.cyclic = set()
        self.stub_typedefs = set()
        self.anon_count = {}
        self.out = Decls()

    # -- locations
    def loc(self, node):
        if node is None or node.coord is None:
            return ("", 0)
        line = node.coord.line - 1       # line 1 of the parsed text holds injected typedefs
        if 0 < line < len(self.linemap) and self.linemap[line]:
            f, l = self.linemap[line]
            return f, l
        return ("", 0)

    def is_project(self, node) -> bool:
        f, _ = self.loc(node)
        return bool(f) and not self.stubs.owns(f)

    def rel(self, f: str) -> str:
        try:
            return os.path.relpath(f, self.root)
        except ValueError:
            return f

    # -- pass 1: collect tags and typedef nodes
    def collect(self):
        for ext in self.ast.ext:
            if isinstance(ext, c_ast.Typedef):
                self.typedef_nodes[ext.name] = ext.type
                if not self.is_project(ext):
                    self.stub_typedefs.add(ext.name)
                inner = ext.type.type if isinstance(ext.type, c_ast.TypeDecl) else None
                if isinstance(inner, (c_ast.Struct, c_ast.Union, c_ast.Enum)) and inner.name is None:
                    self.anon_typedef.setdefault(id(inner), ext.name)
            self._collect_tags(ext)

    def _collect_tags(self, node):
        if isinstance(node, (c_ast.Struct, c_ast.Union, c_ast.Enum)):
            body = node.values if isinstance(node, c_ast.Enum) else node.decls
            if body is not None:
                key = self.key(node)
                if key not in self.tag_defs or node.name is None:
                    self.tag_defs[key] = node
        for _, c in node.children():
            self._collect_tags(c)

    def key(self, node) -> str:
        kw = {c_ast.Struct: "struct", c_ast.Union: "union", c_ast.Enum: "enum"}[type(node)]
        return f"{kw} {self.tag_name(node)}"

    def tag_name(self, node) -> str:
        if node.name:
            return node.name
        if id(node) in self.anon_typedef:
            return self.anon_typedef[id(node)]
        if id(node) not in self.anon_names:
            f, l = self.loc(node)
            stem = re.sub(r"\W", "_", os.path.basename(f) or "tu")
            k = self.anon_count.get((f, l), 0)      # traversal order: the same in every TU
            self.anon_count[(f, l)] = k + 1
            self.anon_names[id(node)] = f"__anon_{stem}_{l}" + (f"_{k}" if k else "")
        return self.anon_names[id(node)]

    # -- cycles in the struct graph
    def compute_cycles(self):
        edges = {k: set().union(*[self._refs(c, set()) for _, c in n.children()] or [set()])
                 for k, n in self.tag_defs.items() if not k.startswith("enum")}
        for k in edges:                      # cyclic: the tag reaches itself
            stack, seen = list(edges[k]), set()
            while stack:
                x = stack.pop()
                if x == k:
                    self.cyclic.add(k)
                    break
                if x not in seen:
                    seen.add(x)
                    stack.extend(edges.get(x, ()))

    def _refs(self, node, seen) -> set:
        """Struct/union tags mentioned by a declarator (through typedefs)."""
        out = set()
        if isinstance(node, (c_ast.Struct, c_ast.Union)):
            out.add(self.key(node))
            if node.decls is None:
                return out
        if isinstance(node, c_ast.IdentifierType) and len(node.names) == 1 \
                and node.names[0] in self.typedef_nodes and node.names[0] not in seen:
            seen.add(node.names[0])
            out |= self._refs(self.typedef_nodes[node.names[0]], seen)
        for _, c in node.children():
            out |= self._refs(c, seen)
        return out

    # -- constants
    def enum_values(self, node: c_ast.Enum) -> tuple:
        vals, nxt = [], 0
        for e in node.values.enumerators:
            if e.value is not None:
                v = self.const(e.value)
                nxt = v if v is not None else nxt
            vals.append((e.name, nxt))
            self.consts[e.name] = nxt
            nxt += 1
        return tuple(vals)

    def const(self, n):
        try:
            return self._const(n)
        except Exception:
            return None

    def _const(self, n):
        if isinstance(n, c_ast.Constant):
            if n.type == "char":
                return _char_value(n.value)
            if n.type == "string":
                raise ValueError
            v = n.value.rstrip("uUlL")
            if re.match(r"0[xX]", v):
                return int(v, 16)
            if re.match(r"0[bB]", v):
                return int(v[2:], 2)
            if re.match(r"0\d", v):
                return int(v, 8)
            if re.match(r"\d+$", v):
                return int(v)
            raise ValueError(v)
        if isinstance(n, c_ast.ID):
            return self.consts[n.name]
        if isinstance(n, c_ast.UnaryOp):
            if n.op == "sizeof":
                t = self.type_of(n.expr) if isinstance(n.expr, c_ast.Typename) else None
                if t is None:
                    raise ValueError
                return sizeof(t)
            v = self._const(n.expr)
            return {"-": -v, "+": v, "~": ~v, "!": int(not v)}[n.op]
        if isinstance(n, c_ast.BinaryOp):
            a, b = self._const(n.left), self._const(n.right)
            ops = {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
                   "/": lambda: int(a / b), "%": lambda: a - int(a / b) * b, "<<": lambda: a << b,
                   ">>": lambda: a >> b, "&": lambda: a & b, "|": lambda: a | b,
                   "^": lambda: a ^ b, "&&": lambda: int(bool(a and b)),
                   "||": lambda: int(bool(a or b)), "==": lambda: int(a == b),
                   "!=": lambda: int(a != b), "<": lambda: int(a < b), ">": lambda: int(a > b),
                   "<=": lambda: int(a <= b), ">=": lambda: int(a >= b)}
            return ops[n.op]()
        if isinstance(n, c_ast.TernaryOp):
            return self._const(n.iftrue) if self._const(n.cond) else self._const(n.iffalse)
        if isinstance(n, c_ast.Cast):
            v = self._const(n.expr)
            t = self.type_of(n.to_type)
            if isinstance(t, CInt) and not t.boolean:
                v &= (1 << t.bits) - 1
                if t.signed and v >= 1 << (t.bits - 1):
                    v -= 1 << t.bits
            return v
        raise ValueError(type(n).__name__)

    # -- types
    def type_of(self, node, param=False) -> Type:
        try:
            return self._type(node, param)
        except _Opaque as e:
            return COpaque(e.text or _text(node))
        except RecursionError:
            return COpaque(_text(node))

    def _type(self, node, param=False, via_ptr=False) -> Type:
        if isinstance(node, (c_ast.Typename, c_ast.Decl)):
            return self._type(node.type, param, via_ptr)
        if isinstance(node, c_ast.TypeDecl):
            return self._base(node.type, via_ptr)
        if isinstance(node, (c_ast.Struct, c_ast.Union, c_ast.Enum)):     # anonymous member
            return self._base(node, via_ptr)
        if isinstance(node, c_ast.PtrDecl):
            inner = node.type
            if isinstance(inner, c_ast.FuncDecl):
                return self._funptr(inner)
            if isinstance(inner, c_ast.TypeDecl) and isinstance(inner.type, c_ast.IdentifierType):
                fn = self._func_typedef(inner.type.names)
                if fn is not None:
                    return fn
            return CPtr(self._type(inner, False, True), _const_elem(inner))
        if isinstance(node, c_ast.ArrayDecl):
            elem = self._type(node.type, False, via_ptr)
            if param:
                return CPtr(elem, _const_elem(node.type))
            if node.dim is None:
                return CArray(elem, None)
            n = self.const(node.dim)
            if n is None:
                raise _Opaque(_text(node))
            return CArray(elem, n)
        if isinstance(node, c_ast.FuncDecl):
            if param:          # a parameter of function type is a function pointer
                return self._funptr(node)
            raise _Opaque(_text(node))
        raise _Opaque(_text(node))

    def _funptr(self, fd: c_ast.FuncDecl) -> CFunPtr:
        params, _, _ = self.params(fd)
        return CFunPtr(self._type(fd.type), tuple(t for _, t in params))

    def _func_typedef(self, names):
        """`fn *p` where `typedef int fn(int)`: the function pointer type (else None)."""
        if len(names) != 1 or names[0] not in self.typedef_nodes:
            return None
        td = self.typedef_nodes[names[0]]
        seen = set()
        while isinstance(td, c_ast.TypeDecl) and isinstance(td.type, c_ast.IdentifierType) \
                and len(td.type.names) == 1 and td.type.names[0] in self.typedef_nodes \
                and td.type.names[0] not in seen:
            seen.add(td.type.names[0])
            td = self.typedef_nodes[td.type.names[0]]
        if isinstance(td, c_ast.FuncDecl):
            return self._funptr(td)
        return None

    def params(self, fd: c_ast.FuncDecl, kr_decls=None):
        """([(name, Type)], variadic, prototyped)"""
        out, variadic = [], False
        if fd.args is None:
            return out, False, False
        kr = {d.name: d for d in (kr_decls or [])}
        for i, p in enumerate(fd.args.params):
            if isinstance(p, c_ast.EllipsisParam):
                variadic = True
                continue
            if isinstance(p, c_ast.ID):            # K&R identifier list
                t = self.type_of(kr[p.name], param=True) if p.name in kr else CInt(32, True)
                out.append((p.name, t))
                continue
            t = self.type_of(p, param=True)
            if isinstance(t, CVoid) and len(fd.args.params) == 1 and not p.name:
                return [], False, True
            out.append((p.name or f"arg{i}", t))
        kr_style = any(isinstance(p, c_ast.ID) for p in fd.args.params)
        return out, variadic, not kr_style

    def _base(self, inner, via_ptr) -> Type:
        if isinstance(inner, c_ast.IdentifierType):
            return self._ident_type(inner.names, via_ptr)
        if isinstance(inner, c_ast.Enum):
            return self.enum(inner)
        if isinstance(inner, (c_ast.Struct, c_ast.Union)):
            return self.record(inner, via_ptr)
        raise _Opaque("")

    def _ident_type(self, names, via_ptr=False) -> Type:
        names = [n for n in names if n not in ("register", "auto")]
        if len(names) == 1 and names[0] not in _SCALAR_WORDS:
            return self.typedef(names[0], via_ptr)
        t = _scalar(names)
        if t is None:
            raise _Opaque(" ".join(names))
        return t

    def typedef(self, name, via_ptr=False) -> Type:
        node = self.typedef_nodes.get(name)
        if isinstance(node, c_ast.TypeDecl) and isinstance(node.type, (c_ast.Struct, c_ast.Union)) \
                and not (node.type.name or "").startswith(("__sa_opaque__", "__sa_unknown__")) \
                and not (name in self.stub_typedefs and node.type.decls is None):
            # `typedef struct t {...} T`: no memo here, the struct memo handles recursion
            return self._base(node.type, via_ptr)
        if name in self.typedef_memo:
            t = self.typedef_memo[name]
            if t is None:
                raise _Opaque(name)        # typedef cycle
            return t
        if node is None:
            return COpaque(name)
        if isinstance(node, c_ast.TypeDecl) and isinstance(node.type, c_ast.Struct) \
                and node.type.name and node.type.decls is None:
            tag = node.type.name
            if tag.startswith("__sa_opaque__") or tag.startswith("__sa_unknown__"):
                return COpaque(name)
            if name in self.stub_typedefs and f"struct {tag}" not in self.tag_defs:
                return CStruct(tag, (), name)       # FILE, DIR: incomplete, spelled by typedef
        self.typedef_memo[name] = None
        try:
            if isinstance(node, c_ast.FuncDecl):
                t = self._funptr(node)     # a function type: represented by its pointer type
            else:
                t = self._type(node)
            if isinstance(t, (CStruct, CUnion, CEnum)) and t.typedef is None \
                    and t.name.startswith("__anon"):
                t = type(t)(t.name, t.fields if not isinstance(t, CEnum) else t.values, name)
        except _Opaque:
            del self.typedef_memo[name]
            raise
        self.typedef_memo[name] = t
        return t

    def enum(self, node: c_ast.Enum) -> CEnum:
        key = self.key(node)
        if key in self.memo:
            return self.memo[key]
        d = self.tag_defs.get(key)
        name = self.tag_name(node)
        if d is None:
            t = CEnum(name, (), None)        # forward-declared enum (GNU)
        else:
            td = self.anon_typedef.get(id(d)) if d.name is None else None
            t = CEnum(name, self.enum_values(d), td)
        self.memo[key] = t
        return t

    def record(self, node, via_ptr) -> Type:
        cls = CStruct if isinstance(node, c_ast.Struct) else CUnion
        key = self.key(node)
        name = self.tag_name(node)
        d = self.tag_defs.get(key) if node.decls is None else node
        td = self.anon_typedef.get(id(d)) if d is not None and d.name is None else None
        if d is None:
            self.out.incomplete.add(key)
            return cls(name, (), None)
        if key in self.memo:
            t = self.memo[key]
            if t is None or (via_ptr and key in self.cyclic):
                return cls(name, (), td)          # shallow reference (see module doc)
            return t
        if via_ptr and key in self.cyclic:
            return cls(name, (), td)              # shallow reference (see module doc)
        return self._define(cls, key, name, d, td)

    def _define(self, cls, key, name, d, td):
        if self.memo.get(key) is not None:
            return self.memo[key]
        self.memo[key] = None                     # in progress
        fields = []
        for f in d.decls or []:
            if isinstance(f, c_ast.StaticAssert):
                continue
            ft = self.type_of(f.type)
            fields.append((f.name, ft))
            if f.bitsize is not None:
                self.out.bitfields[(name, f.name)] = self.const(f.bitsize)
        t = cls(name, tuple(fields), td)
        self.memo[key] = t
        return t

    # -- pass 2: declarations
    def run(self) -> Decls:
        self.collect()
        self.compute_cycles()
        for key, node in self.tag_defs.items():
            if key.startswith("enum "):
                self.enum_values(node)
        out = self.out
        for key, node in self.tag_defs.items():
            if not self.is_project(node):
                continue
            kw, _ = key.split(" ", 1)
            f, l = self.loc(node)
            out.locations[f"{kw} {self.tag_name(node)}"] = (self.rel(f), l)
            if kw == "enum":
                t = self.enum(node)
                out.enums[t.name] = t
                for c, v in t.values:
                    out.enum_consts[c] = v
            else:
                t = self._define(CStruct if kw == "struct" else CUnion, key, self.tag_name(node),
                                 node, self.anon_typedef.get(id(node)) if node.name is None else None)
                (out.structs if kw == "struct" else out.unions)[t.name] = t
        for ext in self.ast.ext:
            if not self.is_project(ext):
                continue
            try:
                self.declaration(ext)
            except Exception as e:      # one declaration never takes the file down
                f, l = self.loc(ext)
                self.report.dropped.append((f"{self.rel(f)}:{l}", f"conversion: {type(e).__name__}: {e}"[:200],
                                            _text(ext)[:160]))
        out.incomplete = {k for k in out.incomplete if k not in self.tag_defs
                          and not k.split(" ", 1)[1].startswith(("__sa_opaque__", "__sa_unknown__",
                                                                 "_IO_FILE", "__dirstream"))}
        return out

    def declaration(self, ext):
        out = self.out
        if isinstance(ext, (c_ast.Typedef, c_ast.Decl)) and ext.name:
            f, l = self.loc(ext)
            out.locations.setdefault(ext.name, (self.rel(f), l))
        if isinstance(ext, c_ast.Typedef):
            out.typedefs[ext.name] = self.type_of(ext.type) \
                if not isinstance(ext.type, c_ast.FuncDecl) else self.typedef(ext.name)
        elif isinstance(ext, c_ast.FuncDef) and isinstance(ext.decl.type, c_ast.FuncDecl):
            self.function(ext.decl, True, ext.param_decls)
        elif isinstance(ext, c_ast.Decl) and isinstance(ext.type, c_ast.FuncDecl):
            self.function(ext, False)
        elif isinstance(ext, c_ast.Decl) and ext.name is not None:
            self.global_var(ext)

    def function(self, decl: c_ast.Decl, defined: bool, kr=None):
        fd = decl.type
        f, line = self.loc(decl)
        params, variadic, prototyped = self.params(fd, kr)
        ret = self.type_of(fd.type)
        storage = decl.storage or []
        proto = _text(c_ast.Decl(decl.name, [], [], [], decl.funcspec, fd, None, None))
        spell = [_text(p.type) for p in (fd.args.params if fd.args else [])
                 if isinstance(p, (c_ast.Decl, c_ast.Typename))]
        if not params:
            spell = []
        fn = FuncDecl(decl.name, params, ret, variadic, "static" in storage,
                      "inline" in (decl.funcspec or []), defined, self.rel(f), line, proto,
                      prototyped, spell if len(spell) == len(params) else [], _text(fd.type))
        old = self.out.functions.get(decl.name)
        if old is None or (defined and not old.defined):
            self.out.functions[decl.name] = fn
        elif defined and old.defined and old.static and fn.static and old.file != fn.file:
            self.out.shadowed.append(fn)

    def global_var(self, decl: c_ast.Decl):
        f, line = self.loc(decl)
        t = self.type_of(decl.type)
        if isinstance(t, CArray) and t.n is None and decl.init is not None:
            if isinstance(decl.init, c_ast.InitList):
                t = CArray(t.elem, _initlist_len(decl.init, self))
            elif isinstance(decl.init, c_ast.Constant) and decl.init.type == "string":
                t = CArray(t.elem, _string_len(decl.init.value) + 1)
        storage = decl.storage or []
        g = GlobalDecl(decl.name, t, "static" in storage, "extern" in storage and decl.init is None,
                       self.rel(f), line)
        old = self.out.globals.get(decl.name)
        if old is None or (old.extern and not g.extern):
            self.out.globals[decl.name] = g


class _Opaque(Exception):
    def __init__(self, text):
        super().__init__(text)
        self.text = text


def _const_elem(node) -> bool:
    """Is the element type of an array declarator const (through nested arrays)?"""
    while isinstance(node, c_ast.ArrayDecl):
        node = node.type
    return "const" in (getattr(node, "quals", None) or [])


def _text(node) -> str:
    try:
        if isinstance(node, (c_ast.TypeDecl, c_ast.PtrDecl, c_ast.ArrayDecl, c_ast.FuncDecl)):
            node = c_ast.Typename(None, [], None, _strip_names(node))
        return " ".join(_GEN.visit(node).split())
    except Exception:
        return "?"


def _strip_names(node):
    import copy
    node = copy.deepcopy(node)
    n = node
    while n is not None and not isinstance(n, c_ast.TypeDecl):
        n = getattr(n, "type", None)
    if isinstance(n, c_ast.TypeDecl):
        n.declname = None
    return node


def _initlist_len(init: c_ast.InitList, conv) -> int:
    n = k = 0
    for e in init.exprs:
        if isinstance(e, c_ast.NamedInitializer) and isinstance(e.name[0], c_ast.Constant):
            k = conv.const(e.name[0]) or k
        k += 1
        n = max(n, k)
    return n


def _string_len(lit: str) -> int:
    body = lit[lit.index('"') + 1:-1]
    return len(re.findall(r"\\x[0-9a-fA-F]+|\\[0-7]{1,3}|\\.|.", body))


def _char_value(lit: str) -> int:
    body = lit[lit.index("'") + 1:-1]
    esc = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, "'": 39, '"': 34, "a": 7, "b": 8, "f": 12,
           "v": 11, "?": 63, "e": 27}
    if body.startswith("\\x"):
        return int(body[2:], 16)
    if re.match(r"\\[0-7]+$", body):
        return int(body[1:], 8)
    if body.startswith("\\"):
        return esc[body[1]]
    v = ord(body[0])
    return v - 256 if v >= 128 else v


_SCALAR_WORDS = {"void", "char", "short", "int", "long", "float", "double", "signed", "unsigned",
                 "_Bool", "__int128", "_Complex"}


def _scalar(names) -> Type | None:
    ws = list(names)
    if any(w not in _SCALAR_WORDS for w in ws):
        return None
    if "_Complex" in ws:
        return COpaque(" ".join(ws))
    if ws == ["void"]:
        return CVoid()
    if ws == ["_Bool"]:
        return CInt(8, False, True)
    if "__int128" in ws:
        return COpaque("unsigned __int128" if "unsigned" in ws else "__int128")
    if "float" in ws:
        return CFloat(32)
    if "double" in ws:
        return CFloat(80 if "long" in ws else 64)
    signed = "unsigned" not in ws
    if "char" in ws:
        return CInt(8, signed)
    if "short" in ws:
        return CInt(16, signed)
    if "long" in ws:
        return CInt(64, signed)
    return CInt(32, signed)


# ----------------------------------------------------------------------------- top level


def _default_sources(root: Path) -> list:
    mj = root / "migration.json"
    if mj.exists():
        try:
            srcs = json.loads(mj.read_text()).get("sources")
            if srcs:
                return [root / s for s in srcs]
        except (OSError, ValueError):
            pass
    return sorted(p for p in root.rglob("*") if p.suffix in (".c", ".h") and p.is_file())


def _default_include_dirs(root: Path, sources) -> list:
    dirs = {root}
    for p in root.rglob("*"):
        if p.is_dir() and not any(part.startswith(".") for part in p.relative_to(root).parts):
            dirs.add(p)
    return sorted(dirs, key=lambda d: (len(d.parts), str(d)))


def extract(root, sources=None, include_dirs=(), defines=()) -> Decls:
    """Declarations of the C project at `root`.

    `sources`: the files to parse (each `.c`/`.h` on its own); default: `migration.json`'s
    `sources`, else every `.c`/`.h` under `root`. `include_dirs`: extra `-I` directories (searched
    before every directory under `root`). `defines`: extra `-D` flags. Declarations from system
    headers are not reported; a file that fails is reported in `Decls.files` and does not affect
    the others."""
    root = Path(root).resolve()
    srcs = [Path(s) if Path(s).is_absolute() else root / s for s in (sources or _default_sources(root))]
    incs = [str(Path(d).resolve()) for d in include_dirs] + \
        [str(d) for d in _default_include_dirs(root, srcs)]
    headers = {}
    for h in root.rglob("*.h"):
        headers.setdefault(h.name, []).append(str(h))
    stubs = _Stubs()
    out = Decls()
    try:
        # .c files first: their definitions (and complete struct types) take precedence
        for src in sorted(srcs, key=lambda p: (p.suffix != ".c", str(p))):
            rel = os.path.relpath(src, root)
            rep = FileReport(rel)
            out.files[rel] = rep
            try:
                d = _extract_file(str(src), incs, stubs, str(root), rep, defines, headers)
            except Exception as e:      # a file never takes the others down
                rep.status, rep.error = "failed", f"{type(e).__name__}: {e}"[:500]
                continue
            if rep.dropped and rep.status == "ok":
                rep.status = "partial"
            _merge(out, d)
    finally:
        stubs.close()
    return out


def extract_source(source: str, name: str = "src.c", include_dirs=(), defines=()) -> Decls:
    """Declarations of a C snippet (tests, quick checks)."""
    with tempfile.TemporaryDirectory() as d:
        Path(d, name).write_text(source)
        return extract(d, [name], include_dirs, defines)


def _extract_file(path, incs, stubs, root, rep: FileReport, defines, headers=None) -> Decls:
    pre = _preprocess(path, incs, stubs, rep, defines, headers)
    text, linemap = _split_linemarkers(pre)
    text = _strip_bodies(text)
    ast, opaque, erased, dropped = _parse_tolerant(text)
    rep.opaque_names, rep.erased_names = opaque, erased
    textn = "\n" + text
    for off, err, snippet in dropped:
        line = textn.count("\n", 0, off) if off else 0
        f, l = linemap[line] if 0 < line < len(linemap) and linemap[line] else ("", 0)
        rep.dropped.append((f"{os.path.relpath(f, root) if f else '?'}:{l}", err, snippet))
    if ast is None:
        rep.status = "failed"
        rep.error = "parse failed: " + (dropped[-1][1] if dropped else "?")
        return Decls()
    return _Conv(ast, linemap, root, stubs, rep).run()


def _opaque_count(f: FuncDecl) -> int:
    return sum(not is_fully_typed(t) for t in [f.ret] + [t for _, t in f.params])


def _merge(out: Decls, d: Decls):
    for name, f in d.functions.items():
        old = out.functions.get(name)
        if old is None or (f.defined and not old.defined):
            out.functions[name] = f
        elif f.defined == old.defined and (old.file, old.line) == (f.file, f.line):
            # the same declaration seen from another translation unit (a header, a unity build):
            # keep the better typed reading
            if _opaque_count(f) < _opaque_count(old) or \
                    (_opaque_count(f) == _opaque_count(old) and _has_shallow_incomplete(old)
                     and not _has_shallow_incomplete(f)):
                out.functions[name] = f
        elif f.defined and old.defined:
            out.conflicts.append(f"function {name}: defined in {old.file}:{old.line} and {f.file}:{f.line}")
            if f.static and f not in out.shadowed:
                out.shadowed.append(f)
        elif not f.defined and _opaque_count(f) < _opaque_count(old):
            out.functions[name] = f
    for attr in ("structs", "unions", "enums"):
        mine, theirs = getattr(out, attr), getattr(d, attr)
        for k, t in theirs.items():
            if k not in mine:
                mine[k] = t
            elif mine[k] != t:
                out.conflicts.append(f"{attr[:-1]} {k}: differing definitions")
    for k, t in d.typedefs.items():
        out.typedefs.setdefault(k, t)
    out.enum_consts.update({k: v for k, v in d.enum_consts.items() if k not in out.enum_consts})
    for k, g in d.globals.items():
        old = out.globals.get(k)
        if old is None or (old.extern and not g.extern):
            out.globals[k] = g
    out.incomplete |= d.incomplete
    out.shadowed += [f for f in d.shadowed if f not in out.shadowed]
    for k, v in d.bitfields.items():
        out.bitfields.setdefault(k, v)
    for k, v in d.locations.items():
        out.locations.setdefault(k, v)
    defined = {f"struct {k}" for k in out.structs} | {f"union {k}" for k in out.unions}
    out.incomplete -= defined


def _has_shallow_incomplete(f: FuncDecl) -> bool:
    return any(isinstance(t, CPtr) and isinstance(t.elem, (CStruct, CUnion)) and not t.elem.fields
               for _, t in f.params)


# --------------------------------------------------------------------------- coverage report


def project_sources(proj: Path) -> list:
    """CRUST-bench layout: the library sources under `src/` (else everything outside test, build
    and hidden directories)."""
    src = proj / "src"
    base = src if src.is_dir() else proj
    skip = {"test", "tests", "build", "cmakefiles"}
    return sorted(p for p in base.rglob("*") if p.suffix in (".c", ".h") and p.is_file()
                  and not any(part.lower() in skip or part.startswith(".")
                              for part in p.relative_to(proj).parts[:-1]))


def coverage(bench_dir, projects=None) -> dict:
    bench = Path(bench_dir)
    rows = {}
    for proj in sorted(p for p in bench.iterdir() if p.is_dir()):
        if projects and proj.name not in projects:
            continue
        srcs = project_sources(proj)
        d = extract(proj, srcs)
        fns = d.functions
        typed = [n for n in fns if d.fully_typed(n)]
        rows[proj.name] = {
            "files": len(srcs),
            "functions": len(fns),
            "defined": sum(f.defined for f in fns.values()),
            "fully_typed": len(typed),
            "not_fully_typed": {n: str(fns[n]) for n in fns if n not in typed},
            "structs": len(d.structs), "unions": len(d.unions), "enums": len(d.enums),
            "typedefs": len(d.typedefs), "globals": len(d.globals),
            "failed_files": {f: r.error for f, r in d.files.items() if r.status == "failed"},
            "partial_files": {f: r.dropped for f, r in d.files.items() if r.status == "partial"},
            "opaque_names": sorted({n for r in d.files.values() for n in r.opaque_names}),
            "erased_names": sorted({n for r in d.files.values() for n in r.erased_names}),
            "missing_headers": sorted({n for r in d.files.values() for n in r.missing_headers}),
        }
        print(f"{proj.name}: {len(fns)} functions, {len(typed)} fully typed", file=sys.stderr)
    return rows


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="C declarations of a project (or a coverage report)")
    ap.add_argument("root")
    ap.add_argument("--coverage", action="store_true", help="root is a directory of projects")
    ap.add_argument("--json")
    args = ap.parse_args(argv)
    if args.coverage:
        res = coverage(args.root)
    else:
        res = extract(args.root).to_json()
    text = json.dumps(res, indent=1)
    if args.json:
        Path(args.json).write_text(text)
    else:
        print(text)


if __name__ == "__main__":
    main()
