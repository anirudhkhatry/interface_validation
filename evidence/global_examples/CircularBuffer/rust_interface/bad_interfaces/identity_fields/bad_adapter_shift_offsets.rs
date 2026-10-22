//! BAD ADAPTER: "new() uses 0 where C uses -1, so subtract 1 from both offsets" on entry to push.
//!
//! What it does: head -= 1; tail -= 1 (wrapping), every time push is called.
//!
//! Why it is bad: it was derived from ONE flow, new → push, and is right only there
//! (0 - 1 = usize::MAX). push also receives states from reset(), pop() and earlier
//! pushes. Those offsets are already MAX or are real positions, and shifting them corrupts
//! the buffer. An adapter must be checked against every flow into the consumer, not the
//! one that prompted it.
//!
//! Evidence: the first push passes; RBench's test then pops "134" instead of "234".
//! CBMC: checks/circular_buffer_empty.c -DADAPTER=1 → FAILS (out-of-bounds memcpy in push).
//!
//! Run: rustc --edition 2021 --test bad_adapter_shift_offsets.rs -o /tmp/t && /tmp/t

include!("../../common/faithful_core.rs");

pub fn shift(b: &mut CircularBuffer) {
    b.head_offset = b.head_offset.wrapping_sub(1);
    b.tail_offset = b.tail_offset.wrapping_sub(1);
}
fn push_with_adapter(b: &mut CircularBuffer, src: &[u8], len: usize) { shift(b); b.push_c(src, len) }

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_first_push_after_new() { // the edge it was written for: passes
        let mut cb = CircularBuffer::new(8); push_with_adapter(&mut cb, b"abc", 3);
        assert_eq!(cb.get_data_size(), 3); // C: 3
    }
    #[test]
    fn adapter_rbench_test() { // FAILS: the second push sees shifted real offsets
        let r = std::panic::catch_unwind(|| rbench_sequence(push_with_adapter));
        assert!(matches!(r, Ok(Ok(()))), "rbench sequence: {:?}", r.map_err(|_| "panicked (index out of bounds)"));
    }
}
