"""Fixed interfaces (B10): the rust_interface/ signature parser and C <-> Rust matching."""
from pathlib import Path

from semadapt.mtypes.fixed import (correspond, match_c_functions, name_tokens, parse_rust,
                                   rust_signatures, to_json, tokenize)
from semadapt.types import C_INT, C_SIZE, CPtr, CStruct, CInt

DS = Path(__file__).resolve().parent.parent / "datasets"


def fns(src):
    r = parse_rust(src, "t.rs", "t")
    assert r["problems"] == [], r["problems"]
    return {f.name: f for f in r["functions"]}


# ------------------------------------------------------------------ tokenizer / parser


def test_tokenizer_lifetimes_chars_comments_strings():
    toks = tokenize("""fn f<'a>(x: &'a str) -> char { /* a /* nested */ c */ let c = '{'; "}" // }
    let d = '\\''; r#"}"# }""")
    kinds = {(t.kind, t.text) for t in toks}
    assert ("lifetime", "'a") in kinds and ("lit", "'{'") in kinds and ("str", '"}"') in kinds
    assert ("lit", "'\\''") in kinds and ("str", 'r#"}"#') in kinds
    assert sum(t.text == "{" for t in toks) == sum(t.text == "}" for t in toks) == 1


def test_generics_with_commas_and_nested_options():
    f = fns("pub fn get<K: Eq + Hash, V>(map: &HashMap<K, Vec<V>>, k: &K) -> Option<Box<Node<V>>> {}")
    g = f["get"]
    assert g.generics == "<K: Eq + Hash, V>"
    assert g.params == [("map", "&HashMap<K, Vec<V>>"), ("k", "&K")]
    assert g.ret == "Option<Box<Node<V>>>"
    assert g.receiver == "none" and g.impl_type is None and g.is_pub


def test_lifetimes_and_closures():
    f = fns("""pub fn apply<'a, F>(s: &'a mut [u8], f: impl Fn(i32) -> i32, g: F,
                  h: Box<dyn FnMut(&str) -> Option<usize> + 'a>) -> impl Fn(i32) -> i32
               where F: Fn(u8, u8) -> bool { |x| x }""")["apply"]
    assert f.params == [("s", "&'a mut [u8]"), ("f", "impl Fn(i32) -> i32"), ("g", "F"),
                        ("h", "Box<dyn FnMut(&str) -> Option<usize> + 'a>")]
    assert f.ret == "impl Fn(i32) -> i32"
    assert f.where == "where F: Fn(u8, u8) -> bool"


def test_multiline_signature_with_attrs_comments_and_qualifiers():
    f = fns("""
    /// docs
    #[inline]
    #[allow(clippy::too_many_arguments)]
    pub unsafe extern "C" fn raw(
        p: *const u8, // the data
        /* its length */ n: usize,
        mut out: *mut i32,
    ) -> i32 { 0 }""")["raw"]
    assert f.params == [("p", "*const u8"), ("n", "usize"), ("out", "*mut i32")]
    assert f.qualifiers == ["pub", "unsafe", 'extern "C"']
    assert f.attrs == ["#[inline]", "#[allow(clippy::too_many_arguments)]"]
    assert "//" not in f.raw and "/*" not in f.raw
    assert f.raw.startswith('pub unsafe extern "C" fn raw(')


def test_receivers_and_impls():
    src = """
    pub struct Queue<T> { items: Vec<T>, pub len: usize }
    impl<'a, T: Clone> Queue<T> where T: Default {
        pub fn new() -> Self { Self { items: vec![], len: 0 } }
        pub fn len(&self) -> usize { self.len }
        pub fn push(&mut self, x: T) { fn helper() {} }
        pub fn into_vec(self) -> Vec<T> { self.items }
        fn consume(mut self) {}
        pub fn peek<'b>(&'b self) -> Option<&'b T> { None }
        pub fn boxed(self: Box<Self>) {}
    }
    impl<T> fmt::Display for Queue<T> { fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { Ok(()) } }
    pub trait Shape { fn area(&self) -> f64; fn name(&self) -> String { String::new() } }
    """
    r = parse_rust(src, "q.rs", "q")
    assert r["problems"] == []
    by = {(f.impl_type, f.trait, f.name): f for f in r["functions"]}
    assert "helper" not in {f.name for f in r["functions"]}      # nested fn skipped
    assert by[("Queue", None, "new")].receiver == "none"
    assert by[("Queue", None, "len")].receiver == "&self"
    assert by[("Queue", None, "push")].receiver == "&mut self"
    assert by[("Queue", None, "push")].params == [("x", "T")]
    assert by[("Queue", None, "into_vec")].receiver == "self"
    assert by[("Queue", None, "consume")].receiver == "mut self"
    assert not by[("Queue", None, "consume")].is_pub
    assert by[("Queue", None, "peek")].receiver == "&self"
    assert by[("Queue", None, "peek")].receiver_text == "&'b self"
    assert by[("Queue", None, "boxed")].receiver == "typed"
    assert by[("Queue", None, "new")].impl_type_text == "Queue<T>"
    assert by[("Queue", "Display", "fmt")].params == [("f", "&mut fmt::Formatter<'_>")]
    assert by[(None, "Shape", "area")].has_body is False
    assert by[("Queue", None, "len")].arity == 1
    q = r["types"][0]
    assert (q.kind, q.name, q.generics) == ("struct", "Queue", "<T>")
    assert q.fields == [("items", "Vec<T>"), ("len", "usize")]


def test_types_consts_mods_and_robustness():
    src = """
    use std::fmt;
    #[derive(Debug)] pub enum E { A = 1, B(i32, String), C { x: u8 } }
    pub struct P(pub i32, u8);
    pub struct Unit;
    pub type Cmp = fn(&str, &str) -> i32;
    pub const N: usize = 3;
    static mut COUNT: i32 = 0;
    macro_rules! m { ($x:expr) => { fn not_me() {} }; }
    mod inner { pub fn deep((a, b): (u8, u8)) {} }
    #[cfg(test)] mod tests { #[test] fn t() {} }
    pub fn r#mod(&self) {}
    pub fn broken(x: i32) 42 {}
    pub fn after(x: i32) {}
    """
    r = parse_rust(src, "x.rs", "x")
    names = {f.name: f for f in r["functions"]}
    assert set(names) >= {"deep", "mod", "after"} and "not_me" not in names and "t" not in names
    assert names["deep"].module == "x::inner"
    assert r["problems"]                        # `broken` is reported, parsing goes on
    ty = {t.name: t for t in r["types"]}
    assert ty["E"].variants == [("A", "= 1"), ("B", "(i32, String)"), ("C", "{x: u8}")]
    assert ty["P"].kind == "tuple_struct" and ty["P"].fields == [(0, "i32"), (1, "u8")]
    assert ty["Unit"].kind == "unit_struct"
    assert ty["Cmp"].alias == "fn(&str, &str) -> i32"
    assert {c.name: c.type for c in r["consts"]} == {"N": "usize", "COUNT": "i32"}
    # never crashes, even on garbage
    for junk in ["fn", "impl {", "pub fn f(", "}}}", "'", '"abc', "/* x", "fn f<T(x: T) {}"]:
        parse_rust(junk)


def test_rust_signatures_on_every_dataset_without_crashing():
    total, problems = 0, 0
    for d in sorted(DS.iterdir()):
        if d.is_dir() and not d.name.startswith("_"):
            r = rust_signatures(d)
            total += len(r["functions"])
            problems += len(r["problems"])
            for q, f in r["functions"].items():
                assert f.qualname == q
    assert total > 2500 and problems == 0


# ------------------------------------------------------------------ matching


def test_name_tokens():
    assert name_tokens("CircularBufferGetCapacity") == ["circular", "buffer", "get", "capacity"]
    assert name_tokens("cb_bitset_count") == ["cb", "bitset", "count"]
    assert name_tokens("pack0_x") == ["pack0", "x"]


def test_correspond_slice_absorbs_length_and_receiver():
    rf = fns("""impl Buf { pub fn push(&mut self, data: &[u8]) {} }""")["push"]
    st = CPtr(CStruct("buf_s", ()))
    pairs, unmapped, shape = correspond(
        [("b", st), ("data", CPtr(CInt(8, False))), ("len", C_SIZE)], rf)
    assert pairs == [("self", ["b"]), ("data", ["data", "len"])]
    assert unmapped == [] and shape == "regrouped"
    rf = fns("pub fn sum(xs: &[i32]) -> i64 {}")["sum"]
    assert correspond([("n", C_INT), ("a", CPtr(C_INT))], rf)[0] == [("xs", ["n", "a"])]


def test_match_bitset():
    m = match_c_functions(DS / "bitset")
    assert m["errors"] == []
    cm = m["c_functions"]
    assert len(cm) == 14 and all(x.rust for x in cm.values())
    x = cm["cb_bitset_count"]
    assert x.rust == "bitset::Bitset::count" and x.confidence == "high"
    assert x.params == [("self", ["bs"])] and x.shape == "positional"
    assert cm["cb_bitset_set"].params == [("self", ["bs"]), ("idx", ["idx"]), ("value", ["value"])]
    assert cm["cb_bitset_new"].rust == "bitset::Bitset::new"
    assert cm["cb_bitset_new"].params == [("nb_bits", ["nb_bits"])]
    assert cm["cb_bitset_read"].rust == "bitset::Bitset::read"
    assert "bitset::Bitset::to_string" == cm["cb_bitset_to_string"].rust
    assert m["unmatched_rust"] == []
    assert "cb_bitset" in m["prefixes"]
    to_json(m)                                  # JSON-able


def test_match_circular_buffer():
    m = match_c_functions(DS / "CircularBuffer")
    cm = m["c_functions"]
    for c, r in [("CircularBufferReset", "reset"), ("CircularBufferGetCapacity", "get_capacity"),
                 ("CircularBufferGetSize", "get_size"), ("CircularBufferGetDataSize", "get_data_size"),
                 ("CircularBufferPush", "push"), ("CircularBufferPop", "pop"),
                 ("CircularBufferFree", "free"), ("CircularBufferCreate", "new")]:
        assert cm[c].rust == f"circular_buffer::CircularBuffer::{r}", c
    assert cm["CircularBufferGetCapacity"].confidence == "high"
    assert cm["CircularBufferGetCapacity"].params == [("self", ["cBuf"])]
    assert cm["CircularBufferPop"].params == [("self", ["cBuf"]), ("length", ["length"]),
                                              ("data_out", ["dataOut"])]
    assert "synonym" in cm["CircularBufferCreate"].reason
    assert m["unmatched_rust"] == ["circular_buffer::CircularBuffer::inter_read"]


def test_match_libfor():
    m = match_c_functions(DS / "libfor")
    cm = m["c_functions"]
    assert all(x.rust and x.confidence == "high" for x in cm.values())
    assert cm["unpack0_8"].rust == "for_gen::unpack0_8"
    assert cm["unpack0_8"].params == [("base", ["base"]), ("input", ["in"]), ("output", ["out"])]
    assert cm["linsearch0_x"].shape == "positional"
    assert cm["for_compressed_size_sorted"].rust == "forLib::for_compressed_size_sorted"
    assert cm["for_compressed_size_sorted"].params == [("input", ["in"]), ("length", ["length"])]


def test_match_regroups_pointer_length_pairs():
    m = match_c_functions(DS / "libutf")
    x = m["c_functions"]["utf8_validate"]
    assert x.rust == "libutf_utf::utf8_validate"
    assert x.params == [("data", ["data", "len"])] and x.shape == "regrouped"
    x = m["c_functions"]["utf8_string_append_literal"]
    assert x.rust == "libutf_string::Utf8String::append_literal"
    assert x.params == [("self", ["string"]), ("literal", ["literal", "n"])]
    x = m["c_functions"]["utf8_string_append_view"]      # C: (utf8_string_t *string, view)
    assert x.params == [("self", ["string"]), ("view", ["view"])] and x.shape == "positional"
