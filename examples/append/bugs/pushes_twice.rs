// Seeded migration bug: duplicates the appended element.
fn append(a: &mut Vec<i32>, value: i32) {
    a.push(value);
    a.push(value);
}
