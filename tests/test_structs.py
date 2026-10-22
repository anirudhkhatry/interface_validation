"""C structs / Rust structs: interpretation, contracts with Field/StructLit, transport."""
import shutil

import pytest
import z3

from semadapt import dsl
from semadapt.cfront import describe_c_input, make_c_inputs, parse_c, run_c
from semadapt.checker import Problem
from semadapt.dsl import (Adapter, AdapterTypeError, Deref, Field, Post, Return, StructLit, Tuple, Unit,
                          ValidRegion, Var, lit, ne0, typecheck_adapter)
from semadapt.engine import explore
from semadapt.rustfront import parse_rust, parse_rust_items
from semadapt.transport import (oracle_agrees, render_rust_module, render_struct_defs, run_rust_tests,
                                transport)
from semadapt.types import CStruct, C_INT, R_I32, RStruct

C_SRC = """
struct record { int id; int age; int name; };
struct person { int age; int name; };

struct person extract(struct record r) { struct person p; p.age = r.age; p.name = r.name; return p; }
int eligible(struct person p) { return p.age >= 18; }
int greet(struct person p) { return 1000 + p.name; }
int run(struct record r, int *greeting) { struct person p = extract(r); *greeting = greet(p); return eligible(p); }
//@ requires valid(p, 1) && p->age < 1000
void birthday(struct person *p) { p->age = p->age + 1; }
struct person make(int a) {
    struct person q = {.name = 7, .age = a};
    struct person z = (struct person){a, 3};
    q.name = q.name + z.name;
    return q;
}
"""

RS_STRUCTS = """
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Record { id: i32, age: i32, name: i32 }
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Person { age: i32, name: i32 }
"""

RS_SRC = RS_STRUCTS + """
fn extract(r: &Record) -> Person { Person { age: r.age, name: r.name } }
fn eligible(p: &Person) -> bool { p.age >= 18 }
fn greet(p: &Person) -> i32 { 1000 + p.name }
fn run(r: &Record) -> (bool, i32) { let p = extract(r); (eligible(&p), greet(&p)) }
fn birthday(p: &mut Person) { p.age = p.age + 1; }
fn make(a: i32) -> Person { let mut q = Person { name: 7, age: a }; let z = Person { age: a, name: 3 }; q.name = q.name + z.name; q }
"""

WRONG = {
    "extract": "fn extract(r: &Record) -> Person { Person { age: r.name, name: r.age } }",
    "eligible": "fn eligible(p: &Person) -> bool { p.age > 18 }",
    "greet": "fn greet(p: &Person) -> i32 { 1000 + p.age }",
    "make": "fn make(a: i32) -> Person { Person { age: a, name: 7 } }",
}


def person_of(src):
    return StructLit("Person", (("age", Field(src, "age")), ("name", Field(src, "name"))))


RECORD = StructLit("Record", tuple((f, Field(Var("r"), f)) for f in ("id", "age", "name")))

CONTRACTS = {
    "extract": Adapter([], {"r": RECORD}, person_of(Return())),
    "eligible": Adapter([], {"p": person_of(Var("p"))}, ne0(Return())),
    "greet": Adapter([dsl.Cmp("<", Field(Var("p"), "name"), lit(1000))], {"p": person_of(Var("p"))}, Return()),
    "run": Adapter([ValidRegion(Var("greeting"), lit(1)), dsl.Cmp("<", Field(Var("r"), "name"), lit(1000))],
                   {"r": RECORD},
                   Tuple((ne0(Return()), Post(Deref(Var("greeting")))))),
    "birthday": Adapter([], {"p": person_of(Deref(Var("p")))}, Unit(),
                        {"p": Post(person_of(Deref(Var("p"))))}),
    "make": Adapter([], {"a": Var("a")}, person_of(Return())),
}


def problem(name, rust=RS_SRC, N=2):
    cprog = parse_c(C_SRC)
    p = Problem(cprog, name, parse_rust(rust), name, N=N)
    m = CONTRACTS[name]
    if not m.domain and cprog[name].requires:   # D from the `//@ requires` annotation
        m = m.replace(domain=list(cprog[name].requires))
    return p, m


def test_c_structs_parsed():
    prog = parse_c(C_SRC)
    assert prog.structs["person"] == CStruct("person", (("age", C_INT), ("name", C_INT)))
    assert str(prog["extract"].ret) == "struct person"
    assert [str(r) for r in prog["birthday"].requires] == ["ValidRegion(p, 1) && (*p).age < 1000"]


def test_c_struct_by_value_and_initializers():
    prog = parse_c(C_SRC)
    inp = make_c_inputs(prog["make"], 2)
    (path,) = explore(lambda ctx: run_c(prog, inp, ctx), inp.bounds)
    v = path.outcome.value
    assert v.name == "person"
    assert z3.simplify(v.fields["name"].term).as_long() == 10
    assert z3.eq(v.fields["age"].term, inp.args["a"].term)


def test_struct_pointer_memory_is_field_sensitive():
    prog = parse_c(C_SRC)
    inp = make_c_inputs(prog["birthday"], 2)
    assert set(inp.mem) == {"p.age", "p.name"}
    rets = [x for x in explore(lambda ctx: run_c(prog, inp, ctx), inp.bounds) if x.outcome.kind == "ret"]
    post = rets[0].outcome.post
    assert z3.eq(post["p.name"], inp.mem["p.name"])                    # name untouched
    assert not z3.eq(post["p.age"], inp.mem["p.age"])


def test_rust_structs_parsed():
    fns, structs = parse_rust_items(RS_STRUCTS)
    assert fns == {} and structs["Person"] == RStruct("Person", (("age", R_I32), ("name", R_I32)))
    prog = parse_rust(RS_SRC)
    assert str(prog["birthday"].sig) == "fn birthday(p: &mut Person) -> ()"


@pytest.mark.parametrize("name", list(CONTRACTS))
def test_struct_contract_typechecks_and_verifies(name):
    p, m = problem(name)
    typecheck_adapter(m, p.csig, p.rsig, p.rprog.structs)
    r = p.check(m)
    assert r.ok, str(r.cex)
    assert r.warnings == []


@pytest.mark.parametrize("name", list(WRONG))
def test_wrong_struct_implementation_is_refuted(name):
    p, m = problem(name, rust=RS_STRUCTS + WRONG[name])
    r = p.check(m)
    assert not r.ok and r.cex.kind == "mismatch"


def test_wrong_birthday_is_refuted():
    rust = RS_STRUCTS + "fn birthday(p: &mut Person) { p.age = p.age + 2; }"
    p, m = problem("birthday", rust=rust)
    r = p.check(m)
    assert not r.ok and r.cex.kind == "mismatch"
    assert r.cex.details["C inputs"]["p"][0]["__struct__"] == "person"


def test_typechecker_struct_errors():
    p, m = problem("extract")
    structs = p.rprog.structs
    missing = m.replace(gamma_ret=StructLit("Person", (("age", Field(Return(), "age")),)))
    with pytest.raises(AdapterTypeError, match="exactly the fields"):
        typecheck_adapter(missing, p.csig, p.rsig, structs)
    with pytest.raises(AdapterTypeError, match="no field"):
        typecheck_adapter(m.replace(gamma_ret=person_of(Return()).__class__(
            "Person", (("age", Field(Return(), "height")), ("name", Field(Return(), "name"))))),
            p.csig, p.rsig, structs)
    with pytest.raises(AdapterTypeError, match="unknown Rust struct"):
        typecheck_adapter(m, p.csig, p.rsig, {})
    pb, mb = problem("birthday")
    bad = mb.replace(gamma_post={"p": person_of(Deref(Var("p")))})   # memory read without Post
    with pytest.raises(AdapterTypeError, match="Pre"):
        typecheck_adapter(bad, pb.csig, pb.rsig, pb.rprog.structs)
    assert dsl.pretty(person_of(Deref(Var("p")))) == "Person { age: (*p).age, name: (*p).name }"


def _models(p, m, k=3):
    """A few concrete in-domain C inputs."""
    D = p.domain(m.domain)
    s = z3.Solver()
    s.add(D)
    out = []
    for i in range(k):
        if s.check() != z3.sat:
            break
        mod = s.model()
        out.append(mod)
        s.add(z3.Or([d() != mod[d] for d in mod.decls() if d.arity() == 0 and not str(d).endswith("!null")]))
    return out


needs_compilers = pytest.mark.skipif(not (shutil.which("rustc") and shutil.which("gcc")),
                                     reason="rustc/gcc not available")


@needs_compilers
@pytest.mark.parametrize("name", ["extract", "eligible", "run", "birthday", "make"])
def test_transported_struct_tests_run_and_oracle_agrees(name):
    p, m = problem(name)
    tests = [t for i, mod in enumerate(_models(p, m)) if (t := transport(p, m, mod, f"t_{i}")) is not None]
    assert tests
    res = run_rust_tests(RS_SRC, render_rust_module(p, tests))
    assert res and all(res.values()), res
    for t in tests:
        assert oracle_agrees(p, t.model)
    if name == "birthday":
        d = describe_c_input(p.inputs, "p", tests[0].model)
        assert set(d[0]) == {"__struct__", "age", "name"}


@needs_compilers
def test_transported_tests_fail_on_wrong_implementation():
    p, m = problem("greet")
    tests = [t for i, mod in enumerate(_models(p, m)) if (t := transport(p, m, mod, f"t_{i}")) is not None]
    res = run_rust_tests(RS_STRUCTS + WRONG["greet"], render_rust_module(p, tests))
    assert not all(res.values())


@needs_compilers
def test_render_struct_defs_compiles():
    _, structs = parse_rust_items(RS_STRUCTS)
    src = render_struct_defs(structs) + "\nfn f(p: &Person) -> i32 { p.age }\n"
    assert run_rust_tests(src, "") == {}


GET_OR_MUTANT = """
//@ requires p == NULL || valid(p, 1)
int get_or(const int *p, int dflt) {
    return p == NULL ? *p : dflt;
}
"""


def test_merging_keeps_world_opposite_to_ub():
    """Regression: a speculated side ending in UB must not drop the other side's inputs."""
    prog = parse_c(GET_OR_MUTANT)
    fn = prog["get_or"]
    inp = make_c_inputs(fn, 2)
    rust = parse_rust("fn get_or(p: Option<&i32>, dflt: i32) -> i32 { dflt }")
    D = Problem(prog, "get_or", rust, N=2).domain(fn.requires)
    for merge in (False, True):
        kinds = {x.outcome.kind for x in explore(lambda ctx: run_c(prog, inp, ctx), [D], merge=merge)}
        assert kinds == {"ub", "ret"}, (merge, kinds)
