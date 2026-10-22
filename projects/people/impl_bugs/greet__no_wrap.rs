// bug: plain `+` where C's unsigned arithmetic wraps (panics in debug Rust)
// witness: greet(person{age=0, name=-1}) C returns 999, Rust panics with overflow
fn greet(p: &Person) -> u32 {
    1000 + p.name as u32
}
