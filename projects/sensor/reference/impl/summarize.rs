fn summarize(r: Option<i32>, c: &Calib, hist: &[i32]) -> (bool, i32, u32) {
    let level = clamp(mean(hist), -1000, 1000);
    let v = reading_value(r, level);
    let cal = calibrate(v, c);
    (r.is_some(), clamp(cal, -1000, 1000), checksum(hist))
}
