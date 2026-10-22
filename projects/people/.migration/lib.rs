#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Record { id: i32, age: i32, name: i32 }
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Person { age: i32, name: i32 }

fn extract(r: &Record) -> Person {
    Person { age: r.age, name: r.name }
}

fn eligible(p: &Person) -> bool {
    p.age >= 18
}

fn greet(p: &Person) -> u32 {
    // C: 1000u + (unsigned)p.name -- unsigned arithmetic wraps modulo 2^32
    1000u32.wrapping_add(p.name as u32)
}

fn run(r: &Record) -> (bool, u32) {
    // unchanged: the failing tests panicked inside greet
    let p = extract(r);
    (eligible(&p), greet(&p))
}
