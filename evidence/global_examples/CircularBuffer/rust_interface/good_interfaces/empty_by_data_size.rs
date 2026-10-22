//! GOOD INTERFACE: "empty" is decided by data_size, not by the offsets.
//!
//! What it says, for new, reset, push, pop and read:
//!   size, data_size, buffer == the C fields
//!   data_size == 0  →  the buffer is empty; the offsets carry no meaning (C: SIZE_MAX)
//!   otherwise       →  head_offset, tail_offset == the C fields
//!
//! Why it is good: RBench's fixed new() (offsets 0) and C's reset/pop (offsets SIZE_MAX)
//! now both mean "empty", so the two producers of the state agree. push, the only
//! consumer that reads the offsets, maps "empty" to C's encoding on entry
//! (rust_interface/bad_interfaces/identity_fields/good_adapter_normalize_empty.rs) and then runs C's logic unchanged.
//!
//! Evidence: RBench's test and the CBMC witness pass. CBMC:
//!   checks/circular_buffer_empty.c -DADAPTER=2 → SUCCESSFUL for every sequence of 3
//!   operations on a 4-byte buffer (unwinding assertions on).
//!
//! Run: rustc --edition 2021 --test empty_by_data_size.rs -o /tmp/t && /tmp/t

include!("../common/faithful_core.rs");

impl CircularBuffer {
    pub fn push(&mut self, src: &[u8], length: usize) {
        if self.data_size == 0 { self.head_offset = EMPTY; self.tail_offset = EMPTY; } // rule → C encoding
        self.push_c(src, length)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn composed_rbench_test() { assert_eq!(rbench_sequence(CircularBuffer::push), Ok(())); }
    #[test]
    fn composed_cbmc_witness() { // the CBMC witness for the bad plan: push 0, push 0, push 1
        let mut cb = CircularBuffer::new(4);
        cb.push(&[], 0); cb.push(&[], 0); cb.push(&[248], 1);
        assert_eq!(cb.get_data_size(), 1); // C: 1
    }
    #[test]
    fn composed_reset_then_push() {
        let mut cb = CircularBuffer::new(4); cb.push(b"ab", 2); cb.reset(); cb.push(b"c", 1);
        let mut out = [0u8; 4];
        assert_eq!(cb.pop(4, &mut out), 1); assert_eq!(out[0], b'c'); // C: "c"
    }
}
