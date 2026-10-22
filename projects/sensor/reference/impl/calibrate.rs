fn calibrate(value: i32, c: &Calib) -> i32 {
    (if c.doubled { 2 * value } else { value }) + c.offset
}
