//! GOOD ADAPTER: on entry to push, if data_size == 0 set both offsets to C's empty (usize::MAX).
//!
//! What it does: normalize_empty(b) { if b.data_size == 0 { head = tail = usize::MAX } }
//!
//! Why it is good: it is right for EVERY state that can reach push: new()'s (offsets 0),
//! reset()'s and a drained pop()'s (offsets MAX), and every non-empty state (left as
//! is). It tests the one fact all encodings share (data_size == 0), not the offsets.
//!
//! Evidence: RBench's test passes. CBMC: checks/circular_buffer_empty.c -DADAPTER=2 → SUCCESSFUL.
//!
//! Run: rustc --edition 2021 --test good_adapter_normalize_empty.rs -o /tmp/t && /tmp/t

include!("../../common/faithful_core.rs");

pub fn normalize_empty(b: &mut CircularBuffer) {
    if b.data_size == 0 { b.head_offset = EMPTY; b.tail_offset = EMPTY; }
}
fn push_with_adapter(b: &mut CircularBuffer, src: &[u8], len: usize) { normalize_empty(b); b.push_c(src, len) }

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_rbench_test() { assert_eq!(rbench_sequence(push_with_adapter), Ok(())); }
    #[test]
    fn adapter_after_reset() {
        let mut cb = CircularBuffer::new(4); push_with_adapter(&mut cb, b"ab", 2); cb.reset();
        push_with_adapter(&mut cb, b"c", 1);
        assert_eq!(cb.get_data_size(), 1); // C: 1
    }
}
