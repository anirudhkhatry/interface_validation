// bug: strict comparison, an 18-year-old is not eligible
// witness: eligible(person{age=18, name=0}) C returns 1, Rust returns false
fn eligible(p: &Person) -> bool {
    p.age > 18
}
