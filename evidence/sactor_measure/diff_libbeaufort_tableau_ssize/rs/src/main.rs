pub fn tableau_ssize(s: &str) -> usize {
    s.len()
}
pub fn beaufort_tableau(alpha: &str) -> Vec<Option<String>> {
    let size = tableau_ssize(alpha);
    let mut mat: Vec<Option<String>> = Vec::with_capacity(size + 1);
    for y in 0..size {
        let mut row = String::with_capacity(size);
        let mut j = size;
        for x in 0..size {
            let index = ((j + y) % size) as usize;
            row.push(alpha.chars().nth(index).unwrap_or('\0'));
            j -= 1;
        }
        mat.push(Some(row));
    }
    mat.push(None);
    mat
}
fn dump(alpha: &str) {
    let m = beaufort_tableau(alpha);
    println!("alpha={}", alpha);
    let mut rows = 0;
    for r in m.iter() { match r { Some(s) => { print!(" row{}:", rows); for b in s.as_bytes() { print!(" {:02x}", b); } println!(); rows += 1; } None => break } }
    println!(" rows={}", rows);
}
fn main() { dump("abc"); dump("a\u{e9}"); }
