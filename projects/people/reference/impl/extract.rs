fn extract(r: &Record) -> Person {
    Person { age: r.age, name: r.name }
}
