// bug: copies the record id into the person's name
// witness: extract(record{id=1, age=0, name=0}) C gives name 0, Rust gives name 1
fn extract(r: &Record) -> Person {
    Person { age: r.age, name: r.id }
}
