// Shared by the CircularBuffer plans and adapters (pulled in with `include!`).
//
// A FAITHFUL translation of c_src/circular_buffer.c: same fields with the same meaning as
// in C, and the same push / inter_read logic. C's size_t arithmetic wraps, so every
// offset operation is `wrapping_*` (C's `-1` is usize::MAX). The struct and new() are
// RBench's (rust_interface/given_crustbench/circular_buffer.rs:2-18); RBench FIXES new()'s body.

pub struct CircularBuffer {
    size: usize,
    data_size: usize,
    tail_offset: usize,
    head_offset: usize,
    buffer: Vec<u8>,
}

const EMPTY: usize = usize::MAX; // C: (size_t)-1

impl CircularBuffer {
    /// GIVEN by RBench, cannot be changed: offsets 0 (C's reset uses -1).
    pub fn new(size: usize) -> Self {
        CircularBuffer { size, data_size: 0, tail_offset: 0, head_offset: 0, buffer: vec![0; size] }
    }
    pub fn reset(&mut self) { self.head_offset = EMPTY; self.tail_offset = EMPTY; self.data_size = 0; }
    pub fn get_data_size(&self) -> usize { self.data_size }

    /// C's CircularBufferPush, line by line.
    fn push_c(&mut self, src: &[u8], length: usize) {
        if length == 0 { return; }
        let (mut writable, mut p) = (length, 0usize);
        if writable > self.size { p = writable - self.size; writable = self.size; }
        let mut reset_head = false;
        if self.tail_offset.wrapping_add(writable) < self.size {
            let at = self.tail_offset.wrapping_add(1);
            self.buffer[at..at + writable].copy_from_slice(&src[p..p + writable]);
            if self.tail_offset < self.head_offset && self.tail_offset.wrapping_add(writable) >= self.head_offset { reset_head = true; }
            self.tail_offset = self.tail_offset.wrapping_add(writable);
        } else {
            let remain = self.size.wrapping_sub(self.tail_offset).wrapping_sub(1);
            let at = self.tail_offset.wrapping_add(1);
            self.buffer[at..at + remain].copy_from_slice(&src[p..p + remain]);
            let cover = writable - remain;
            self.buffer[..cover].copy_from_slice(&src[p + remain..p + remain + cover]);
            if self.tail_offset < self.head_offset { reset_head = true; } else if cover > self.head_offset { reset_head = true; }
            self.tail_offset = cover.wrapping_sub(1);
        }
        if self.head_offset == EMPTY { self.head_offset = 0; }
        if reset_head {
            self.head_offset = if self.tail_offset.wrapping_add(1) < self.size { self.tail_offset + 1 } else { 0 };
            self.data_size = self.size;
        } else if self.tail_offset >= self.head_offset {
            self.data_size = self.tail_offset - self.head_offset + 1;
        } else {
            self.data_size = self.size - (self.head_offset - self.tail_offset - 1);
        }
    }

    /// C's inter_circularBuffer_read, line by line.
    pub fn inter_read(&mut self, length: usize, out: &mut [u8], reset: bool) -> usize {
        if self.data_size == 0 || length == 0 { return 0; }
        let rd = length.min(self.data_size);
        let h = self.head_offset;
        if h <= self.tail_offset {
            out[..rd].copy_from_slice(&self.buffer[h..h + rd]);
            if reset {
                self.head_offset += rd;
                if self.head_offset > self.tail_offset { self.head_offset = EMPTY; self.tail_offset = EMPTY; }
            }
        } else if h + rd <= self.size {
            out[..rd].copy_from_slice(&self.buffer[h..h + rd]);
            if reset { self.head_offset += rd; if self.head_offset == self.size { self.head_offset = 0; } }
        } else {
            let f1 = self.size - h;
            out[..f1].copy_from_slice(&self.buffer[h..]);
            let f2 = rd - f1;
            out[f1..rd].copy_from_slice(&self.buffer[..f2]);
            if reset {
                self.head_offset = f2;
                if self.head_offset > self.tail_offset { self.head_offset = EMPTY; self.tail_offset = EMPTY; }
            }
        }
        if reset { self.data_size -= rd; }
        rd
    }
    pub fn pop(&mut self, length: usize, out: &mut [u8]) -> usize { self.inter_read(length, out, true) }
}

/// RBench's test (rust_interface/given_crustbench/test_circular_buffer.rs), up to the first failing assertion.
/// Expected values are RBench's, which agree with C. Returns the first mismatch, if any.
pub fn rbench_sequence(push: fn(&mut CircularBuffer, &[u8], usize)) -> Result<(), String> {
    let mut cb = CircularBuffer::new(8);
    let a = b"0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
    let mut b = [0u8; 128];
    let mut off = 0;
    let mut step = |cb: &mut CircularBuffer, len: usize, want: usize, what: &str| -> Result<(), String> {
        push(cb, &a[off..off + len], len); off += len;
        if cb.get_data_size() != want { return Err(format!("{what}: data size {} (C: {want})", cb.get_data_size())); }
        Ok(())
    };
    step(&mut cb, 3, 3, "push 3")?;
    step(&mut cb, 7, 8, "push 7")?;
    let n = cb.pop(3, &mut b);
    if &b[..n] != b"234" { return Err(format!("pop 3: {:?} (C: \"234\")", String::from_utf8_lossy(&b[..n]))); }
    step(&mut cb, 10, 8, "push 10")?;
    let n = cb.pop(3, &mut b);
    if &b[..n] != b"cde" { return Err(format!("pop 3: {:?} (C: \"cde\")", String::from_utf8_lossy(&b[..n]))); }
    Ok(())
}
