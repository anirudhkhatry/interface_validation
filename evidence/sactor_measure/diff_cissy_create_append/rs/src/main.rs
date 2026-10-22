use std::fs::File; use std::io::{self, Write};
const STR_MEM_PAD: i32 = 10;
#[derive(Clone, Debug)]
pub struct CsvField {
    pub data: Vec<u8>,
}
pub fn csvfield_create() -> CsvField {
    let len = STR_MEM_PAD as usize;
    let data = vec![0u8; len];
    CsvField { data }
}
pub fn csvfield_append(p_field: &mut CsvField, buf: &[u8], offset: usize, buflen: usize) {
    let origflen = p_field.data.len();
    if origflen + buflen + 1 > p_field.data.capacity() {
        p_field.data.reserve(buflen + STR_MEM_PAD as usize);
    }
    p_field
        .data
        .extend_from_slice(&buf[offset..offset + buflen]);
    p_field.data.push(0);
}
pub fn csvfield_reset(field: &mut CsvField) {
    field.data.clear();
}
pub fn csvfield_print_to_file(p_field: &CsvField, file: &mut File) -> io::Result<()> {
    let data = &p_field.data;
    let len = data.len();
    writeln!(file, "[{:?}:{}]", String::from_utf8_lossy(data), len)?;
    Ok(())
}
fn main() {
    let mut out = File::create("/dev/stdout").unwrap();
    let mut f = csvfield_create();
    csvfield_append(&mut f, b"abc", 0, 3); csvfield_print_to_file(&f, &mut out).unwrap();
    csvfield_append(&mut f, b"def", 0, 3); csvfield_print_to_file(&f, &mut out).unwrap();
    let cstr: Vec<u8> = f.data.iter().take_while(|&&b| b != 0).cloned().collect();
    println!("c-view strlen={} data.len={} raw={:?}", cstr.len(), f.data.len(), f.data);
    csvfield_reset(&mut f); csvfield_print_to_file(&f, &mut out).unwrap();
}
