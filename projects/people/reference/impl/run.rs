fn run(r: &Record) -> (bool, u32) {
    let p = extract(r);
    (eligible(&p), greet(&p))
}
