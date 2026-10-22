fn greet(p: &Person) -> u32 {
    // C: 1000u + (unsigned)p.name -- unsigned arithmetic wraps modulo 2^32
    1000u32.wrapping_add(p.name as u32)
}
