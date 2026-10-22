fn discount(it: &Item) -> Option<u32> {
    if it.category == 3 {
        Some(line_value(it) / 10)
    } else {
        None
    }
}
