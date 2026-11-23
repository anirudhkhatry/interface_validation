"""Fixed interfaces (status B10): the target Rust interface of a CRUST-bench project.

Every dataset has a `rust_interface/` directory of .rs files (RBench) giving the signatures the
migration must implement. This module

* `rust_signatures(project_dir)` extracts them with a small hand-written tokenizer and bracket
  matcher (stdlib only; never raises on a file, parse problems go to `problems`): every `fn` at
  file / `mod` / `impl` / `trait` / `extern {}` level (functions nested in bodies are skipped),
  and every struct / enum / union / type alias / const / static;
* `match_c_functions(project_dir)` matches them to the project's C functions (as lowered by
  `lower_source(load(project_dir))`) by name (exact, snake/camel normalised, impl type or library
  prefix stripped), with arity compatibility as a tie-breaker, and gives a best-effort parameter
  correspondence (receiver <- C struct pointer, `&[T]` <- C (pointer, length), ...).

Results are dataclasses (`RustFn`, `RustType`, `CMatch`); `to_json(x)` turns any result into
plain JSON-able data.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, is_dataclass
from pathlib import Path

# ------------------------------------------------------------------ tokenizer


@dataclass(frozen=True)
class Tok:
    kind: str       # ident | lifetime | lit | str | punct
    text: str
    line: int
    start: int      # char offsets into the file text
    end: int


_PUNCT3 = ("..=", "...", "<<=", ">>=")
_PUNCT2 = ("->", "=>", "::", "..", "==", "!=", "<=", ">=", "&&", "||", "+=", "-=", "*=", "/=",
           "%=", "^=", "&=", "|=", "<<")       # not ">>": it closes two generic lists
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUM = re.compile(r"[0-9][0-9A-Za-z_]*(\.[0-9][0-9A-Za-z_]*)?")


class RustSyntaxError(Exception):
    pass


def tokenize(text: str) -> list:
    """Tokens of Rust source; comments (nested block comments too) and whitespace are dropped.
    Lifetimes `'a` are told from char literals `'a'`. Raises RustSyntaxError on an unterminated
    comment / string only."""
    toks, i, n, line = [], 0, len(text), 1
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c.isspace():
            i += 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if text.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif text.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            if depth:
                raise RustSyntaxError(f"line {line}: unterminated block comment")
            line += text.count("\n", i, j)
            i = j
            continue
        start, sline = i, line
        # raw strings r"..", r#".."#, br#".."#
        m = re.match(r"b?r(#*)\"", text[i:i + 300])
        if m:
            close = '"' + m.group(1)
            j = text.find(close, i + m.end())
            if j < 0:
                raise RustSyntaxError(f"line {line}: unterminated raw string")
            j += len(close)
            line += text.count("\n", i, j)
            toks.append(Tok("str", text[i:j], sline, i, j))
            i = j
            continue
        if c == '"' or (c == "b" and text.startswith('b"', i)):
            j = i + (2 if c == "b" else 1)
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                raise RustSyntaxError(f"line {line}: unterminated string")
            j += 1
            line += text.count("\n", i, j)
            toks.append(Tok("str", text[i:j], sline, i, j))
            i = j
            continue
        if c == "'" or (c == "b" and text.startswith("b'", i)):
            k = i + (1 if c == "'" else 2)
            # char literal: 'x', '\n', '\u{..}', '\''
            if k < n and text[k] == "\\":
                j = text.find("'", k + 2)
                if j >= 0 and j - k < 12:
                    toks.append(Tok("lit", text[i:j + 1], sline, i, j + 1))
                    i = j + 1
                    continue
            elif k + 1 < n and text[k + 1] == "'":
                toks.append(Tok("lit", text[i:k + 2], sline, i, k + 2))
                i = k + 2
                continue
            m = _IDENT.match(text, k)
            if c == "'" and m:                     # lifetime / label
                toks.append(Tok("lifetime", text[i:m.end()], sline, i, m.end()))
                i = m.end()
                continue
            toks.append(Tok("punct", c, sline, i, i + 1))
            i += 1
            continue
        if text.startswith("r#", i):                  # raw identifier r#mod
            m = _IDENT.match(text, i + 2)
            if m:
                toks.append(Tok("ident", m.group(), sline, i, m.end()))
                i = m.end()
                continue
        m = _IDENT.match(text, i)
        if m:
            j = m.end()
            toks.append(Tok("ident", m.group(), sline, i, j))
            i = j
            continue
        m = _NUM.match(text, i)
        if m:
            j = m.end()
            if text.startswith("..", m.start(1) if m.group(1) else j):   # 0..n
                j = m.start(1) if m.group(1) else j
            toks.append(Tok("lit", text[i:j], sline, i, j))
            i = j
            continue
        for p in _PUNCT3 + _PUNCT2:
            if text.startswith(p, i):
                toks.append(Tok("punct", p, sline, i, i + len(p)))
                i += len(p)
                break
        else:
            toks.append(Tok("punct", c, sline, i, i + 1))
            i += 1
    return toks


_OPEN = {"(": ")", "[": "]", "{": "}"}
_CLOSE = {")", "]", "}"}


def match_close(toks: list, i: int) -> int:
    """Index of the bracket closing toks[i] ( ( [ { ), skipping nested ones; len(toks) if none."""
    stack = [_OPEN[toks[i].text]]
    j = i + 1
    while j < len(toks):
        t = toks[j].text if toks[j].kind == "punct" else None
        if t in _OPEN:
            stack.append(_OPEN[t])
        elif t in _CLOSE:
            if t != stack[-1]:
                raise RustSyntaxError(f"line {toks[j].line}: mismatched {t!r}")
            stack.pop()
            if not stack:
                return j
        j += 1
    raise RustSyntaxError(f"line {toks[i].line}: unclosed {toks[i].text!r}")


def match_angle(toks: list, i: int) -> int:
    """Index of the `>` closing the generic list opened by toks[i] == '<'."""
    depth, j = 0, i
    while j < len(toks):
        t = toks[j]
        if t.kind == "punct":
            if t.text == "<":
                depth += 1
            elif t.text == ">":
                depth -= 1
                if depth == 0:
                    return j
            elif t.text in _OPEN:
                j = match_close(toks, j)
            elif t.text in (";", "{", "}"):
                break
        j += 1
    raise RustSyntaxError(f"line {toks[i].line}: unclosed '<'")


def split_top(toks: list, sep: str = ",") -> list:
    """Split a token list at top-level `sep` (outside (), [], {}, <>); empty parts dropped."""
    parts, cur, depth, angle = [], [], 0, 0
    for t in toks:
        if t.kind == "punct":
            if t.text in _OPEN:
                depth += 1
            elif t.text in _CLOSE:
                depth -= 1
            elif t.text == "<":
                angle += 1
            elif t.text == ">" and angle:
                angle -= 1
            elif t.text == sep and depth == 0 and angle == 0:
                if cur:
                    parts.append(cur)
                cur = []
                continue
        cur.append(t)
    if cur:
        parts.append(cur)
    return parts


_WORD = {"ident", "lifetime", "lit", "str"}
_SPACE_AFTER = {",", ":", "->", "=", "+", ";", "=>", "|", "==", "!="}
_KW_SPACE = {"mut", "dyn", "impl", "const", "as", "where", "for", "unsafe", "extern", "move"}
_SPACE_BEFORE = {"->", "=", "+", "=>", "{", "==", "!="}


def render(toks: list) -> str:
    """Canonical text of a token list: `Option<Box<Node<T>>>`, `&'a mut [u8]`, `impl Fn(i32) -> i32`."""
    out, prev = [], None
    for t in toks:
        if prev is not None:
            if ((prev.kind in _WORD and t.kind in _WORD)
                    or (prev.kind == "punct" and prev.text in _SPACE_AFTER)
                    or (t.kind == "punct" and t.text in _SPACE_BEFORE)
                    or (prev.kind == "punct" and prev.text == ">" and t.kind in _WORD)
                    or (prev.kind == "ident" and prev.text in _KW_SPACE and t.kind == "punct"
                        and t.text in ("[", "(", "&", "*", "<", "!"))):
                out.append(" ")
        out.append(t.text)
        prev = t
    return "".join(out)


# ------------------------------------------------------------------ items


@dataclass
class RustFn:
    name: str
    file: str                       # path relative to rust_interface/
    module: str                     # e.g. "bitset" or "parser::inner"
    impl_type: str | None           # "Bitset" for `impl Bitset` / `impl<T> Queue<T>` -> "Queue"
    impl_type_text: str | None      # full self type text: "Queue<T>"
    trait: str | None               # `impl Display for X` -> "Display"; trait definition -> its name
    receiver: str                   # "none" | "self" | "mut self" | "&self" | "&mut self" | "typed"
    receiver_text: str | None       # raw receiver text ("&'a mut self", "self: Box<Self>")
    params: list                    # [(name, rust type text)] -- the receiver excluded
    ret: str                        # "()" if none
    generics: str | None            # "<T: Clone, 'a>"
    where: str | None               # "where T: Clone"
    qualifiers: list                # ["pub", "const", "async", "unsafe", "extern \"C\""]
    attrs: list                     # ["#[inline]", ...]
    is_pub: bool
    has_body: bool
    line: int
    raw: str                        # the signature as written, whitespace collapsed
    qualname: str = ""              # unique key: "module::Type::name" / "module::<X as Tr>::name"

    @property
    def arity(self) -> int:
        return len(self.params) + (self.receiver != "none")


@dataclass
class RustType:
    kind: str                       # struct | tuple_struct | unit_struct | enum | union | type | trait
    name: str
    file: str
    module: str
    generics: str | None
    is_pub: bool
    line: int
    raw: str                        # whole item text, whitespace collapsed
    fields: list = field(default_factory=list)      # struct: [(name, type)]; tuple: [(i, type)]
    variants: list = field(default_factory=list)    # enum: [(name, raw payload or None)]
    alias: str | None = None        # type alias: right-hand side


@dataclass
class RustConst:
    kind: str                       # const | static
    name: str
    type: str
    file: str
    module: str
    line: int
    raw: str


_RECEIVERS = {("self",): "self", ("mut", "self"): "mut self", ("&", "self"): "&self",
              ("&", "mut", "self"): "&mut self"}
_QUALS = {"const", "async", "unsafe", "default", "extern"}
_TYPE_KW = {"struct", "enum", "union", "type", "trait"}


def _collapse(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


class _FileParser:
    def __init__(self, text: str, rel: str, module: str, out: dict):
        self.text, self.rel, self.module, self.out = text, rel, module, out
        self.toks = tokenize(text)

    def problem(self, line, msg):
        self.out["problems"].append({"file": self.rel, "line": line, "msg": msg})

    def raw(self, a: int, b: int) -> str:
        """Source text of toks[a:b] (inclusive start, exclusive end), whitespace collapsed."""
        if a >= b:
            return ""
        out = [self.toks[a].text]
        for k in range(a + 1, b):          # gaps (whitespace, comments) become one space
            if self.toks[k].start > self.toks[k - 1].end:
                out.append(" ")
            out.append(self.toks[k].text)
        return _collapse("".join(out))

    def skip_item(self, i: int, end: int) -> int:
        """Skip to after the next top-level `;` or `{...}` block."""
        toks = self.toks
        while i < end:
            t = toks[i]
            if t.kind == "punct":
                if t.text == ";":
                    return i + 1
                if t.text == "{":
                    return match_close(toks, i) + 1
                if t.text in ("(", "["):
                    i = match_close(toks, i) + 1
                    continue
            i += 1
        return end

    def items(self, i: int, end: int, module: str, ctx: dict):
        """Parse items in toks[i:end]; ctx: {'impl': (type, text, trait) | None, 'trait': name}."""
        toks = self.toks
        while i < end:
            start = i
            try:
                i = self.item(i, end, module, ctx)
            except RustSyntaxError as e:
                self.problem(toks[start].line, str(e))
                try:
                    i = self.skip_item(start + 1, end)
                except RustSyntaxError:
                    return
            if i <= start:
                i = start + 1

    def item(self, i: int, end: int, module: str, ctx: dict) -> int:
        toks = self.toks
        attrs, item_start = [], i
        # attributes
        while i < end and toks[i].text == "#":
            j = i + 1
            if j < end and toks[j].text == "!":
                j += 1
            if j < end and toks[j].text == "[":
                k = match_close(toks, j)
                attrs.append(self.raw(i, k + 1))
                i = k + 1
            else:
                return i + 1
        if i >= end:
            return end
        if toks[i].text == ";":
            return i + 1
        sig_start = i
        is_pub = False
        quals = []
        if toks[i].text == "pub":
            is_pub = True
            quals.append("pub")
            i += 1
            if i < end and toks[i].text == "(":
                k = match_close(toks, i)
                quals[-1] = self.raw(i - 1, k + 1)
                i = k + 1
        # macro invocations / macro_rules!
        if i + 1 < end and toks[i].kind == "ident" and toks[i + 1].text == "!":
            j = i + 2
            if j < end and toks[j].kind == "ident":
                j += 1
            if j < end and toks[j].text in _OPEN:
                k = match_close(toks, j) + 1
                if k < end and toks[k].text == ";":
                    k += 1
                return k
            return self.skip_item(i, end)
        while i < end and toks[i].kind == "ident" and toks[i].text in _QUALS:
            kw = toks[i].text
            nxt = toks[i + 1] if i + 1 < end else None
            if kw == "const" and nxt is not None and nxt.kind == "ident" and nxt.text not in (
                    "fn", "unsafe", "async", "extern"):
                return self.const_item(i, end, module, "const")
            if kw == "extern":
                if nxt is not None and nxt.text == "crate":
                    return self.skip_item(i, end)
                q = "extern"
                if nxt is not None and nxt.kind == "str":
                    q = f"extern {nxt.text}"
                    i += 1
                if i + 1 < end and toks[i + 1].text == "{":          # extern block
                    k = match_close(toks, i + 1)
                    self.items(i + 2, k, module, {"impl": None, "trait": None, "extern": True})
                    return k + 1
                quals.append(q)
                i += 1
                continue
            if kw == "unsafe" and nxt is not None and nxt.text in ("impl", "trait"):
                i += 1
                continue
            if kw == "default" and (nxt is None or nxt.text not in ("fn", "unsafe", "const", "async", "type")):
                break
            quals.append(kw)
            i += 1
        if i >= end:
            return end
        t = toks[i]
        if t.kind != "ident":
            if t.text == "{":
                return match_close(toks, i) + 1
            return self.skip_item(i, end)
        kw = t.text
        if kw == "fn":
            if any("cfg(test)" in a or a.startswith("#[test") for a in attrs):
                return self.skip_item(i, end)
            return self.fn_item(sig_start, i, end, module, ctx, attrs, quals, is_pub)
        if any("cfg(test)" in a for a in attrs):
            return self.skip_item(i, end)
        if kw == "mod":
            name = toks[i + 1].text if i + 1 < end else "?"
            j = i + 2
            if j < end and toks[j].text == "{":
                k = match_close(toks, j)
                self.items(j + 1, k, f"{module}::{name}" if module else name, {"impl": None, "trait": None})
                return k + 1
            return self.skip_item(i, end)
        if kw == "impl":
            return self.impl_item(i, end, module)
        if kw == "static":
            return self.const_item(i, end, module, "static")
        if kw in _TYPE_KW:
            return self.type_item(sig_start, i, end, module, ctx, is_pub, kw)
        return self.skip_item(i, end)

    # ---- impl blocks

    def impl_item(self, i: int, end: int, module: str) -> int:
        toks = self.toks
        j = i + 1
        if j < end and toks[j].text == "<":
            j = match_angle(toks, j) + 1
        # header up to the body `{` (skipping a where clause)
        k = j
        while k < end and toks[k].text != "{":
            if toks[k].text == "<":
                k = match_angle(toks, k) + 1
                continue
            if toks[k].text in ("(", "["):
                k = match_close(toks, k) + 1
                continue
            if toks[k].text == ";":
                return k + 1
            k += 1
        if k >= end:
            raise RustSyntaxError(f"line {toks[i].line}: impl without body")
        head = toks[j:k]
        for w, t in enumerate(head):
            if t.text == "where":
                head = head[:w]
                break
        trait, self_ty = None, head
        depth = 0
        for w, t in enumerate(head):
            if t.text == "<":
                depth += 1
            elif t.text == ">":
                depth -= 1
            elif t.text == "for" and depth == 0:
                trait, self_ty = head[:w], head[w + 1:]
                break
        if trait is not None and trait and trait[0].text == "!":
            trait = trait[1:]
        trait_name = _base_name(trait) if trait else None
        body_end = match_close(toks, k)
        ctx = {"impl": (_base_name(self_ty), render(self_ty), trait_name), "trait": None}
        self.items(k + 1, body_end, module, ctx)
        return body_end + 1

    # ---- functions

    def fn_item(self, sig_start, i, end, module, ctx, attrs, quals, is_pub) -> int:
        toks = self.toks
        line = toks[sig_start].line
        name = toks[i + 1].text
        j = i + 2
        generics = None
        if j < end and toks[j].text == "<":
            g = match_angle(toks, j)
            generics = render(toks[j:g + 1])
            j = g + 1
        if j >= end or toks[j].text != "(":
            raise RustSyntaxError(f"line {toks[i].line}: fn {name}: expected '('")
        pclose = match_close(toks, j)
        params_toks = split_top(toks[j + 1:pclose])
        k = pclose + 1
        ret_toks, where_toks, mode = [], [], None
        while k < end:
            t = toks[k]
            if t.kind == "punct" and t.text in ("{", ";") and mode != "angle":
                break
            if t.text == "->" and mode is None:
                mode = "ret"
                k += 1
                continue
            if t.text == "where" and t.kind == "ident":
                mode = "where"
            if t.kind == "punct" and t.text in ("(", "["):
                c = match_close(toks, k)
                (ret_toks if mode == "ret" else where_toks).extend(toks[k:c + 1])
                k = c + 1
                continue
            if t.kind == "punct" and t.text == "<":
                c = match_angle(toks, k)
                (ret_toks if mode == "ret" else where_toks).extend(toks[k:c + 1])
                k = c + 1
                continue
            if mode == "ret":
                ret_toks.append(t)
            elif mode == "where":
                where_toks.append(t)
            else:
                raise RustSyntaxError(f"line {t.line}: fn {name}: unexpected {t.text!r} after parameters")
            k += 1
        if k >= end:
            raise RustSyntaxError(f"line {toks[i].line}: fn {name}: no body or ';'")
        has_body = toks[k].text == "{"
        sig_end = k
        nxt = match_close(toks, k) + 1 if has_body else k + 1
        receiver, receiver_text, params = "none", None, []
        for n, p in enumerate(params_toks):
            # drop parameter attributes
            while p and p[0].text == "#" and len(p) > 1 and p[1].text == "[":
                c = match_close(p, 1)
                p = p[c + 1:]
            if not p:
                continue
            if n == 0 and any(t.text == "self" for t in p[:4]) and _is_receiver(p):
                receiver_text = render(p)
                rk = tuple(t.text for t in p if t.kind != "lifetime")
                receiver = _RECEIVERS.get(rk, "typed")
                continue
            colon = next((w for w, t in enumerate(p) if t.text == ":" and t.kind == "punct"), None)
            if colon is None:              # `fn(i32)` style in a trait (2015 edition) / extern
                params.append((f"_{n}", render(p)))
                continue
            pat = p[:colon]
            pname = render(pat)
            if pat and pat[0].text in ("mut", "ref") and len(pat) == 2:
                pname = pat[1].text
            params.append((pname, render(p[colon + 1:])))
        impl = ctx.get("impl")
        trait = impl[2] if impl else ctx.get("trait")
        f = RustFn(
            name=name, file=self.rel, module=module,
            impl_type=impl[0] if impl else None, impl_type_text=impl[1] if impl else None,
            trait=trait, receiver=receiver, receiver_text=receiver_text, params=params,
            ret=render(ret_toks) if ret_toks else "()", generics=generics,
            where=render(where_toks) if where_toks else None, qualifiers=quals, attrs=attrs,
            is_pub=is_pub or bool(ctx.get("trait")) or bool(impl and impl[2]),
            has_body=has_body, line=line, raw=self.raw(sig_start, sig_end))
        self.out["fns"].append(f)
        return nxt

    # ---- types

    def type_item(self, sig_start, i, end, module, ctx, is_pub, kw) -> int:
        toks = self.toks
        if ctx.get("impl") or ctx.get("trait"):            # associated type: skip
            return self.skip_item(i, end)
        name = toks[i + 1].text
        line = toks[sig_start].line
        j = i + 2
        generics = None
        if j < end and toks[j].text == "<":
            g = match_angle(toks, j)
            generics = render(toks[j:g + 1])
            j = g + 1
        if kw == "trait":
            k = j
            while k < end and toks[k].text not in ("{", ";"):
                k += 1
            if k < end and toks[k].text == "{":
                c = match_close(toks, k)
                self.out["types"].append(RustType("trait", name, self.rel, module, generics, is_pub,
                                                  line, self.raw(sig_start, k) + " { ... }"))
                self.items(k + 1, c, module, {"impl": None, "trait": name})
                return c + 1
            return k + 1
        if kw == "type":
            k = j
            while k < end and toks[k].text != ";":
                if toks[k].text in _OPEN:
                    k = match_close(toks, k)
                k += 1
            eq = next((w for w in range(j, k) if toks[w].text == "="), None)
            rt = RustType("type", name, self.rel, module, generics, is_pub, line,
                          self.raw(sig_start, min(k + 1, end)),
                          alias=render(toks[eq + 1:k]) if eq is not None else None)
            self.out["types"].append(rt)
            return k + 1
        # struct / enum / union: header, then { } or ( ) ; or ;
        k = j
        while k < end and toks[k].text not in ("{", "(", ";"):
            if toks[k].text == "<":
                k = match_angle(toks, k) + 1
                continue
            k += 1
        if k >= end:
            raise RustSyntaxError(f"line {line}: {kw} {name}: no body")
        t = toks[k].text
        if t == ";":
            self.out["types"].append(RustType("unit_struct", name, self.rel, module, generics,
                                              is_pub, line, self.raw(sig_start, k + 1)))
            return k + 1
        c = match_close(toks, k)
        nxt = c + 1
        if t == "(":                      # tuple struct, maybe followed by where and ';'
            while nxt < end and toks[nxt].text != ";":
                nxt += 1
            nxt += 1
        rt = RustType("tuple_struct" if t == "(" else kw, name, self.rel, module, generics, is_pub,
                      line, self.raw(sig_start, min(nxt, end)))
        inner = toks[k + 1:c]
        if t == "(":
            rt.fields = [(n, render(_strip_vis(_strip_attrs(p)))) for n, p in enumerate(split_top(inner))]
        elif kw in ("struct", "union"):
            for p in split_top(inner):
                p = _strip_vis(_strip_attrs(p))
                colon = next((w for w, x in enumerate(p) if x.text == ":"), None)
                if colon is not None:
                    rt.fields.append((render(p[:colon]), render(p[colon + 1:])))
        else:                             # enum
            for p in split_top(inner):
                p = _strip_attrs(p)
                if not p:
                    continue
                rt.variants.append((p[0].text, render(p[1:]) if len(p) > 1 else None))
        self.out["types"].append(rt)
        return nxt

    def const_item(self, i, end, module, kind) -> int:
        toks = self.toks
        j = i + 1
        if j < end and toks[j].text == "mut":
            j += 1
        name = toks[j].text
        k = j
        while k < end and toks[k].text != ";":
            if toks[k].text in _OPEN:
                k = match_close(toks, k)
            k += 1
        colon = j + 1 if j + 1 < end and toks[j + 1].text == ":" else None
        eq = next((w for w in range(j, k) if toks[w].text == "="), k)
        ty = render(toks[colon + 1:eq]) if colon else ""
        self.out["consts"].append(RustConst(kind, name, ty, self.rel, module, toks[i].line,
                                            self.raw(i, min(k + 1, end))))
        return k + 1


def _strip_attrs(p: list) -> list:
    while len(p) > 1 and p[0].text == "#" and p[1].text == "[":
        p = p[match_close(p, 1) + 1:]
    return p


def _strip_vis(p: list) -> list:
    if p and p[0].text == "pub":
        p = p[1:]
        if p and p[0].text == "(":
            p = p[match_close(p, 0) + 1:]
    return p


def _is_receiver(p: list) -> bool:
    texts = [t.text for t in p if t.kind != "lifetime"]
    if texts in (["self"], ["mut", "self"], ["&", "self"], ["&", "mut", "self"]):
        return True
    return len(texts) >= 3 and texts[0] in ("self", "mut") and ":" in texts[:3]


def _base_name(toks: list) -> str | None:
    """`Queue<T>` -> Queue; `fmt::Display` -> Display; `&'a mut Foo` -> Foo; `dyn Tr` -> Tr."""
    name, depth = None, 0
    for t in toks:
        if t.text == "<":
            depth += 1
        elif t.text == ">":
            depth -= 1
        elif depth == 0 and t.kind == "ident" and t.text not in ("mut", "dyn", "const", "impl"):
            name = t.text
    return name


def _module_of(rel: Path) -> str:
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] in ("mod", "lib", "main") and len(parts) > 1:
        parts = parts[:-1]
    return "::".join(parts)


def parse_rust(text: str, rel: str = "<text>", module: str = "") -> dict:
    """Parse one Rust source text: {'functions': [RustFn], 'types': [RustType],
    'consts': [RustConst], 'problems': [{'file', 'line', 'msg'}]}."""
    out = {"fns": [], "types": [], "consts": [], "problems": []}
    try:
        p = _FileParser(text, rel, module, out)
        p.items(0, len(p.toks), module, {"impl": None, "trait": None})
    except RustSyntaxError as e:
        out["problems"].append({"file": rel, "line": 0, "msg": str(e)})
    except Exception as e:                                   # never crash on a file
        out["problems"].append({"file": rel, "line": 0, "msg": f"internal: {type(e).__name__}: {e}"})
    return {"functions": out["fns"], "types": out["types"], "consts": out["consts"],
            "problems": out["problems"]}


def rust_signatures(project_dir) -> dict:
    """Every function and type of `project_dir/rust_interface/**/*.rs`:

        {'functions': {qualname: RustFn},       # qualname "mod::Type::name", "mod::<T as Tr>::name"
         'by_name':   {name: [qualname]},
         'types':     {name: RustType},         # first definition of each name
         'all_types': [RustType],
         'consts':    {name: RustConst},
         'files':     [relative path],
         'problems':  [{'file', 'line', 'msg'}]}
    """
    root = Path(project_dir) / "rust_interface"
    res = {"functions": {}, "by_name": {}, "types": {}, "all_types": [], "consts": {}, "files": [],
           "problems": []}
    if not root.is_dir():
        res["problems"].append({"file": str(root), "line": 0, "msg": "no rust_interface/ directory"})
        return res
    for path in sorted(root.rglob("*.rs")):
        rel = path.relative_to(root)
        res["files"].append(str(rel))
        try:
            text = path.read_text(errors="replace")
        except OSError as e:
            res["problems"].append({"file": str(rel), "line": 0, "msg": str(e)})
            continue
        one = parse_rust(text, str(rel), _module_of(rel))
        res["problems"] += one["problems"]
        for f in one["functions"]:
            owner = f.impl_type
            if f.trait and f.impl_type:
                owner = f"<{f.impl_type} as {f.trait}>"
            elif f.trait:
                owner = f.trait
            q = "::".join(x for x in (f.module, owner, f.name) if x)
            base, n = q, 2
            while q in res["functions"]:
                q, n = f"{base}#{n}", n + 1
            f.qualname = q
            res["functions"][q] = f
            res["by_name"].setdefault(f.name, []).append(q)
        for t in one["types"]:
            res["all_types"].append(t)
            res["types"].setdefault(t.name, t)
        for c in one["consts"]:
            res["consts"].setdefault(c.name, c)
    return res


# ------------------------------------------------------------------ C <-> Rust matching


def name_tokens(name: str) -> list:
    """`CircularBufferGetCapacity` -> [circular, buffer, get, capacity]; `cb_bitset_count` ->
    [cb, bitset, count]; `HTTPServer2` -> [http, server2]."""
    out = []
    for part in re.split(r"[_\W]+", name):
        for w in re.findall(r"[A-Z]+(?![a-z])\d*|[A-Z]?[a-z]+\d*|\d+", part):
            out.append(w.lower())
    return out


def _norm(name: str) -> str:
    return "_".join(name_tokens(name))


_TYPE_AFFIX = re.compile(r"^(s_|t_|st_|struct_)|(_t|_s|_st|_struct|_type|_obj)$")


def _type_key(name: str) -> str:
    """C struct / Rust type name -> comparable key: `struct s_circularBuffer` / `bitset_t` /
    `CircularBuffer` -> 'circularbuffer' / 'bitset'."""
    n = name.split()[-1] if name else ""
    prev = None
    while prev != n:
        prev, n = n, _TYPE_AFFIX.sub("", n)
    return n.replace("_", "").lower()


def _c_struct_names(t) -> list:
    """Names (struct tag, typedef) of the struct a C pointer param points to, or []."""
    from ..types import CPtr, CStruct
    while isinstance(t, CPtr):
        t = t.elem
    if isinstance(t, CStruct):
        return [x for x in (t.name, t.typedef) if x]
    return []


def _c_kind(t) -> str:
    from ..types import CFunPtr, CInt, CPtr, CStruct
    if isinstance(t, CPtr):
        e = t.elem
        if isinstance(e, CStruct):
            return "struct_ptr"
        if isinstance(e, CPtr):
            return "ptr_ptr"
        return "ptr"
    if isinstance(t, CFunPtr):
        return "fnptr"
    if isinstance(t, CInt):
        return "bool" if t.boolean else "int"
    if isinstance(t, CStruct):
        return "struct"
    name = type(t).__name__
    return "float" if "Float" in name or "Double" in name else "other"


_LEN_NAME = re.compile(r"(^|_)(n|len|length|size|sz|count|cnt|num|nb|nmemb|nbytes|bytes|"
                       r"capacity|cap|elems|items|max)(_|$)|^n(elts|elems|items|bytes|chars|bits|words)$|(len|size|sz|count|cap|capacity)$", re.I)


def _is_len_name(n: str) -> bool:
    return bool(_LEN_NAME.search(_norm(n))) or bool(_LEN_NAME.search(n))


_SEQ = re.compile(r"^&\s*('\w+\s+)?(mut\s+)?(\[|str\b|String\b|Vec<|CStr\b)|^(Vec<|String\b|Box<\[|"
                  r"Option<\s*&\s*('\w+\s+)?(mut\s+)?(\[|str\b|Vec<|String\b)|Option<(Vec<|String\b)|"
                  r"&\s*('\w+\s+)?(mut\s+)?(dyn\s+)?(AsRef<\[|AsRef<str|Iterator)|impl\s+(AsRef<|Iterator|IntoIterator))")


def _rust_seq(ty: str) -> bool:
    """Rust types that carry their own length (so may absorb a C (pointer, length) pair)."""
    return bool(_SEQ.search(ty.replace(" ", " ")))


@dataclass
class CMatch:
    c_name: str
    rust: str | None                 # qualname of the matched Rust function
    rust_name: str | None
    impl_type: str | None
    confidence: str | None           # high | medium | low | None
    reason: str                      # "exact name", "impl type + method", "prefix 'cb_bitset' stripped", ...
    shape: str | None                # positional | reordered | regrouped | returned | partial | None
    params: list                     # [(rust param ("self" for the receiver), [C param names])]
    unmapped_c: list                 # C params no Rust param covers (moved to return? dropped?)
    c_arity: int
    rust_arity: int | None
    c_has_body: bool
    c_public: bool
    alternatives: list = field(default_factory=list)   # other candidate qualnames, same score


def correspond(c_params: list, rf: RustFn) -> tuple:
    """Best-effort map of Rust params to C params: ([(rust param, [C names])], unmapped C names,
    shape). Steps: Rust params with an equal (normalised) C name take it; the receiver ("self")
    takes the C struct pointer of the impl type (else the first struct pointer, else a leading
    pointer, else a struct by value); the rest go left to right. A Rust sequence type (`&[T]`,
    `&str`, `Vec<T>`, ...) covering a C pointer also absorbs the C length-like ints (or int
    pointers, for a `Vec`'s length/capacity) next to it while C has more params than Rust.

    shape: positional (1-1, in order, every C param covered), reordered (1-1, not in order),
    regrouped (some Rust param covers several C params, every C param covered), returned (the
    only uncovered C params are pointers and Rust returns a value: out-params), partial (some
    C param uncovered, or some Rust param other than a global-state receiver covers nothing)."""
    cnames = [n for n, _ in c_params]
    kinds = [_c_kind(t) for _, t in c_params]
    has_recv = rf.receiver != "none"
    rparams = ([("self", "Self")] if has_recv else []) + list(rf.params)
    start = 1 if has_recv else 0
    cover = {i: [] for i in range(len(rparams))}
    used = set()
    seq = {r for r in range(start, len(rparams)) if _rust_seq(rparams[r][1])}
    vecish = {r for r in seq if re.search(r"\bVec<|\bString\b", rparams[r][1])}

    def surplus():
        return (len(cnames) - len(used)) - sum(1 for r in cover if not cover[r])

    def absorbable(i, r):
        if i in used or not 0 <= i < len(cnames):
            return False
        if kinds[i] in ("int",):
            return True
        return r in vecish and kinds[i] == "ptr" and _is_len_name(cnames[i]) and \
            _c_ptr_to_int(c_params[i][1])

    def absorb(r):
        """Seq param r covers a pointer: take the length-like neighbours after (then before) it."""
        ptrs = [j for j in cover[r] if kinds[j] in ("ptr", "ptr_ptr", "struct_ptr")]
        if not ptrs:
            return
        j = ptrs[0] + 1
        while surplus() > 0 and absorbable(j, r) and (_is_len_name(cnames[j]) or j == ptrs[0] + 1):
            cover[r].append(j)
            used.add(j)
            j += 1
            if r not in vecish:
                return
        j = ptrs[0] - 1
        if surplus() > 0 and absorbable(j, r) and _is_len_name(cnames[j]) and \
                not (r - 1 >= start and _norm(rparams[r - 1][0]) == _norm(cnames[j])):
            cover[r].append(j)
            used.add(j)

    # 1. equal names
    cn = {}
    for i, n in enumerate(cnames):
        cn.setdefault(_norm(n).replace("_", ""), i)
    for r in range(start, len(rparams)):
        i = cn.get(_norm(rparams[r][0]).replace("_", ""))
        if i is not None and i not in used:
            cover[r].append(i)
            used.add(i)
    # 2. receiver
    if has_recv:
        own = rf.impl_type and _type_key(rf.impl_type)
        free = [i for i in range(len(cnames)) if i not in used]
        cand = [i for i in free if kinds[i] in ("struct_ptr", "struct") and own
                and any(_type_key(s) == own for s in _c_struct_names(c_params[i][1]))]
        cand = cand or [i for i in free if kinds[i] == "struct_ptr"][:1]
        cand = cand or [i for i in free[:1] if kinds[i] in ("ptr", "ptr_ptr")]
        cand = cand or [i for i in free if kinds[i] == "struct"][:1]
        if cand:
            cover[0].append(cand[0])
            used.add(cand[0])
    # 3. sequences matched by name absorb their lengths
    for r in sorted(seq):
        if cover[r]:
            absorb(r)
    # 4. left to right
    for r in range(start, len(rparams)):
        if cover[r]:
            continue
        free = [i for i in range(len(cnames)) if i not in used]
        if not free:
            break
        lo = max([i for q in range(r) for i in cover[q]] or [-1])
        nxt = [i for i in free if i > lo] or free
        if r in seq and kinds[nxt[0]] == "int" and len(nxt) > 1 and \
                kinds[nxt[1]] in ("ptr", "ptr_ptr", "struct_ptr"):
            nxt = nxt[1:]                       # (n, ptr) order: take the pointer, absorb n
        cover[r].append(nxt[0])
        used.add(nxt[0])
        if r in seq:
            absorb(r)
    # 5. leftover length-like ints join the nearest sequence param covering a pointer
    for i in range(len(cnames)):
        if i in used or kinds[i] != "int":
            continue
        best = None
        for r in seq:
            ptrs = [j for j in cover[r] if kinds[j] in ("ptr", "ptr_ptr", "struct_ptr")]
            if not ptrs or (len(cover[r]) > 1 and r not in vecish):
                continue
            d = abs(ptrs[0] - i)
            if best is None or d < best[0]:
                best = (d, r)
        if best and (best[0] == 1 or _is_len_name(cnames[i])):
            cover[best[1]].append(i)
            used.add(i)
    unmapped = [cnames[i] for i in range(len(cnames)) if i not in used]
    pairs = [(rparams[r][0], [cnames[i] for i in sorted(cover[r])]) for r in range(len(rparams))]
    flat = [i for r in range(len(rparams)) for i in cover[r]]
    empty = [r for r in cover if not cover[r] and not (has_recv and r == 0)]
    if unmapped and not empty and rf.ret != "()" and all(
            kinds[cnames.index(n)] in ("ptr", "ptr_ptr", "struct_ptr") for n in unmapped):
        shape = "returned"
    elif unmapped or empty:
        shape = "partial"
    elif any(len(v) > 1 for v in cover.values()):
        shape = "regrouped"
    elif flat == sorted(flat):
        shape = "positional"
    else:
        shape = "reordered"
    return pairs, unmapped, shape


def _c_ptr_to_int(t) -> bool:
    from ..types import CInt, CPtr
    return isinstance(t, CPtr) and isinstance(t.elem, CInt)


def _prefixes(cnames: list) -> set:
    """Library prefixes (token tuples) shared by >= 2 C function names, or by >= 1/3 of them."""
    count = {}
    for n in cnames:
        toks = tuple(name_tokens(n))
        for k in range(1, len(toks)):
            count[toks[:k]] = count.get(toks[:k], 0) + 1
    return {p for p, c in count.items() if c >= 2}


_RANK = {"exact": 7, "normalized": 6, "impl": 6, "impl_prefix": 5, "prefix": 4, "synonym": 3,
         "affix": 2, "squashed": 5}
_REASON = {"exact": "exact name", "normalized": "same name up to snake/camel case",
           "impl": "impl type + method name", "impl_prefix": "library prefix + impl type + method",
           "prefix": "library prefix stripped", "synonym": "synonymous method name",
           "affix": "C name contains the Rust name", "squashed": "same letters ignoring separators"}

# method-name synonyms (last word(s)), tried only with an impl type / library prefix agreeing
_SYN = {"create": "new", "init": "new", "alloc": "new", "make": "new", "new": "new",
        "construct": "new", "destroy": "free", "delete": "free", "dealloc": "free",
        "free": "free", "release": "free", "dispose": "free", "member": "contains",
        "has": "contains", "contains": "contains", "equal": "eq", "equals": "eq", "eq": "eq",
        "str": "to_string", "tostring": "to_string", "len": "length", "length": "length",
        "size": "length", "dup": "clone", "clone": "clone", "copy": "clone"}


def _canon(toks: list) -> list:
    if len(toks) >= 2 and toks[-2] == "to" and toks[-1] in ("str", "string"):
        return toks[:-2] + ["to_string"]
    if toks and toks[-1] in _SYN:
        return toks[:-1] + [_SYN[toks[-1]]]
    return toks


def _suffix_level(ctoks, rtoks, rf, itoks, prefixes, ckeys):
    n = len(rtoks)
    if not (len(ctoks) > n and ctoks[-n:] == rtoks):
        return None
    pre = ctoks[:-n]
    if itoks:
        ikey = "".join(itoks)
        own = _type_key(rf.impl_type)
        # the prefix is the impl type (CircularBuffer|Get|Capacity) or ends with it
        for k in range(len(pre)):
            if "".join(pre[k:]) == ikey or _type_key("_".join(pre[k:])) == own:
                return ("impl", "") if k == 0 else ("impl_prefix", "_".join(pre[:k]))
        if "".join(pre) in ckeys:               # the prefix names another C struct type
            return None
    if tuple(pre) in prefixes:
        return "prefix", "_".join(pre)
    return None


def _name_level(c: str, ctoks: list, rf: RustFn, prefixes: set, ckeys: set):
    """(level, detail) of C name `c` against Rust fn `rf`, or None."""
    if c == rf.name:
        return "exact", ""
    rtoks = name_tokens(rf.name)
    if not rtoks:
        return None
    itoks = name_tokens(rf.impl_type) if rf.impl_type else []
    if ctoks == rtoks:
        return "normalized", ""
    lvl = _suffix_level(ctoks, rtoks, rf, itoks, prefixes, ckeys)
    if lvl:
        return lvl
    if "".join(ctoks) == "".join(rtoks):
        return "squashed", ""
    if itoks and "".join(ctoks) == "".join(itoks + rtoks):
        return "impl", ""
    cc, rc = _canon(ctoks), _canon(rtoks)
    if (cc, rc) != (ctoks, rtoks):
        lvl = _suffix_level(cc, rc, rf, itoks, prefixes, ckeys)
        if lvl and lvl[0] in ("impl", "impl_prefix"):
            return "synonym", f"{ctoks[-1]}~{rtoks[-1]}"
    if len(rtoks) >= 2 and len(ctoks) > len(rtoks):
        s = "_".join(ctoks)
        if f"_{'_'.join(rtoks)}_" in f"_{s}_":
            return "affix", ""
    return None


def _arity_rank(shape: str | None, c_arity: int, rf: RustFn) -> int:
    return {"positional": 3, "regrouped": 3, "reordered": 2, "returned": 2}.get(shape, 0) + \
        (c_arity == rf.arity)


def match_functions(funcs: dict, rust: dict) -> dict:
    """Match lowered C functions `funcs` (name -> LFunction) against `rust_signatures(...)`."""
    rfns = rust["functions"]
    cnames = list(funcs)
    prefixes = _prefixes(cnames)
    ckeys = set()
    for lf in funcs.values():
        for _, t in lf.params:
            ckeys |= {_type_key(s) for s in _c_struct_names(t)}
        ckeys |= {_type_key(s) for s in _c_struct_names(lf.ret)}
    cands = []                      # (score, c, qualname, level, detail, pairs, unmapped, shape)
    for c in cnames:
        lf = funcs[c]
        ctoks = name_tokens(c)
        for q, rf in rfns.items():
            if rf.trait and rf.impl_type is None and not rf.has_body:
                pass                                    # trait declarations still count
            lvl = _name_level(c, ctoks, rf, prefixes, ckeys)
            if lvl is None:
                continue
            level, detail = lvl
            pairs, unmapped, shape = correspond(lf.params, rf)
            recv_ok = 0
            if rf.receiver != "none" and rf.impl_type and lf.params:
                own = _type_key(rf.impl_type)
                recv_ok = int(any(_type_key(s) == own for _, t in lf.params
                                  for s in _c_struct_names(t)))
            # words of the C name shared with the Rust fn's impl type / module (cuckoo_insert
            # prefers CuckooHashTable::insert to OpenHashTable::insert)
            ctx_words = set(name_tokens(rf.impl_type or "")) | set(name_tokens(rf.module))
            overlap = len(set(ctoks[:-len(name_tokens(rf.name)) or None]) & ctx_words)
            score = (_RANK[level], overlap, _arity_rank(shape, len(lf.params), rf), recv_ok,
                     int(rf.is_pub), -len(q))
            cands.append((score, c, q, level, detail, pairs, unmapped, shape))
    cands.sort(key=lambda x: x[0], reverse=True)
    taken_c, taken_r, chosen = set(), set(), {}
    for cand in cands:
        score, c, q = cand[:3]
        if c in taken_c or q in taken_r:
            continue
        taken_c.add(c)
        taken_r.add(q)
        chosen[c] = cand
    out = {}
    for c in cnames:
        lf = funcs[c]
        base = dict(c_arity=len(lf.params), c_has_body=lf.has_body, c_public=lf.public)
        if c not in chosen:
            out[c] = CMatch(c, None, None, None, None, "no Rust function with a matching name", None,
                            [], [n for n, _ in lf.params], rust_arity=None, **base)
            continue
        score, _, q, level, detail, pairs, unmapped, shape = chosen[c]
        rf = rfns[q]
        conf = ("high" if score[0] >= _RANK["impl_prefix"] and shape != "partial" else
                "medium" if score[0] >= _RANK["prefix"] or shape != "partial" else "low")
        if score[0] <= _RANK["affix"] and shape == "partial":
            conf = "low"
        reason = _REASON[level] + (f" ({detail!r})" if detail else "")
        if shape:
            reason += f"; params {shape}"
        alts = [x[2] for x in cands if x[1] == c and x[2] != q and x[0][:3] == score[:3]]
        out[c] = CMatch(c, q, rf.name, rf.impl_type, conf, reason, shape, pairs, unmapped,
                        rust_arity=rf.arity, alternatives=alts, **base)
    return {"c_functions": out,
            "unmatched_rust": [q for q in rfns if q not in taken_r],
            "prefixes": sorted("_".join(p) for p in prefixes)}


def match_c_functions(project_dir, funcs: dict | None = None, rust: dict | None = None) -> dict:
    """Match the project's C functions to its rust_interface/ functions:

        {'c_functions':    {c name: CMatch},     # every C function, matched or not
         'unmatched_rust': [qualname],           # Rust functions no C function took
         'rust':           rust_signatures(project_dir),
         'prefixes':       [common C name prefixes, e.g. 'cb_bitset'],
         'errors':         [str]}                # C side failed to load/lower

    One-to-one: candidates are ranked by (name level, arity compatibility, receiver type agrees
    with the impl type, Rust fn is pub) and taken greedily. `funcs` / `rust` may be passed in to
    avoid recomputation."""
    errors = []
    rust = rust if rust is not None else rust_signatures(project_dir)
    if funcs is None:
        try:
            from . import load, lower_source
            funcs = lower_source(load(project_dir))
        except Exception as e:
            errors.append(f"C side: {type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
            funcs = {}
    res = match_functions(funcs, rust)
    res["rust"] = rust
    res["errors"] = errors
    return res


def to_json(x):
    """Plain JSON-able data of any result of this module."""
    if is_dataclass(x):
        d = asdict(x)
        if isinstance(x, RustFn):
            d["arity"] = x.arity
        return d
    if isinstance(x, dict):
        return {k: to_json(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [to_json(v) for v in x]
    return x
