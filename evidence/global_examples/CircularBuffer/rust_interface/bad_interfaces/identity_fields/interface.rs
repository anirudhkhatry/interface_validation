//! BAD INTERFACE: "every Rust field means the same as the C field".
//!
//! What it says: size, data_size, head_offset, tail_offset, buffer == the C fields, for
//! new, reset, push, pop and read.
//!
//! Why it is bad: RBench FIXES new()'s body to offsets 0, but in C "empty" is head = tail
//! = SIZE_MAX (reset(), and pop() when it drains), and push relies on tail + 1 wrapping
//! to 0. Under this interface, new()'s state means "one byte stored at index 0", not
//! "empty". Every function is a faithful translation and passes its own tests, but the
//! first push after new() reports one byte too many. The mismatch lives in the protocol
//! new → push, which no per-function check looks at.
//!
//! Evidence: RBench's test fails at its first assertion (data size 4, C says 3).
//! CBMC on the real C: checks/circular_buffer_empty.c -DADAPTER=0 → FAILS on
//! push 0 bytes; push 0 bytes; push 1 byte.
//!
//! Run: rustc --edition 2021 --test interface.rs -o /tmp/t && /tmp/t

include!("../../common/faithful_core.rs");

impl CircularBuffer {
    pub fn push(&mut self, src: &[u8], length: usize) { self.push_c(src, length) } // no adapter
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn local_push_from_c_empty_state() {
        // push's own rule: input = C's state. C's empty state is reset(): offsets SIZE_MAX
        let mut cb = CircularBuffer::new(8); cb.reset();
        cb.push(b"abc", 3);
        assert_eq!(cb.get_data_size(), 3); // C: 3
    }
    #[test]
    fn local_pop() {
        let mut cb = CircularBuffer::new(8); cb.reset(); cb.push(b"abc", 3);
        let mut out = [0u8; 8];
        assert_eq!(cb.pop(2, &mut out), 2); assert_eq!(&out[..2], b"ab"); // C: "ab"
    }
    #[test]
    fn composed_rbench_test() {
        assert_eq!(rbench_sequence(CircularBuffer::push), Ok(())); // FAILS: push 3 gives data size 4
    }
}
