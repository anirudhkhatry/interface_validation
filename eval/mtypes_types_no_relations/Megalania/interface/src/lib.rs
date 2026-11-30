#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct LZMAProperties { _opaque: () }
pub struct MaxHeap<'l0, T0> { _opaque: core::marker::PhantomData<(&'l0 (), T0,)> }
pub struct PacketSlab { _opaque: () }
pub struct LZMAPacket {
    pub r#type: u8,
    pub dist: u32,
    pub len: u16,
}
pub struct LZMAState {
    pub ctx_state: u8,
    pub dists: [u32; 4],
}
pub fn lzma_packet_cmp(a: &LZMAPacket, b: &LZMAPacket) -> bool { unimplemented!() }
pub fn literal_packet() -> LZMAPacket { unimplemented!() }
pub fn match_packet(dist: u32, len: u32) -> LZMAPacket { unimplemented!() }
pub fn short_rep_packet() -> LZMAPacket { unimplemented!() }
pub fn long_rep_packet(dist_index: u32, len: u32) -> LZMAPacket { unimplemented!() }
pub fn lzma_state_update_ctx_state(lzma_state: &mut LZMAState, packet_type: u32) { unimplemented!() }
pub fn lzma_state_push_distance(lzma_state: &mut LZMAState, dist: u32) { unimplemented!() }
pub fn lzma_state_promote_distance_at(lzma_state: &mut LZMAState, dist_index: u32) { unimplemented!() }
pub fn packet_slab_memory_usage(data_size: usize) -> usize { unimplemented!() }
pub fn lzma_state_init(lzma_state: &mut LZMAState, data: &[u8], data_size: usize, properties: LZMAProperties) { unimplemented!() }
pub fn max_heap_new<'a, T>(size: usize, comparator: fn(&mut T, u32, u32) -> i32, comparator_data: &'a mut T) -> Option<Box<MaxHeap<'a, T>>> { unimplemented!() }
pub fn max_heap_free<'a, T>(heap: Option<Box<MaxHeap<'a, T>>>) { unimplemented!() }
pub fn max_heap_count<'a, T>(heap: &MaxHeap<'a, T>) -> usize { unimplemented!() }
pub fn max_heap_clear<'a, T>(heap: &mut MaxHeap<'a, T>) { unimplemented!() }
pub fn max_heap_insert<'a, T>(heap: &mut MaxHeap<'a, T>, value: u32) -> bool { unimplemented!() }
pub fn max_heap_maximum<'a, T>(heap: &mut MaxHeap<'a, T>, value: &mut u32) -> bool { unimplemented!() }
pub fn max_heap_remove_maximum<'a, T>(heap: &mut MaxHeap<'a, T>) -> bool { unimplemented!() }
pub fn max_heap_update_maximum<'a, T>(heap: &mut MaxHeap<'a, T>) -> bool { unimplemented!() }
pub fn packet_slab_new(data_size: usize) -> Option<Box<PacketSlab>> { unimplemented!() }
pub fn packet_slab_free(slab: Box<PacketSlab>) { unimplemented!() }
pub fn packet_slab_size(slab: &PacketSlab) -> usize { unimplemented!() }
pub fn packet_slab_count(slab: &PacketSlab) -> usize { unimplemented!() }
pub fn packet_slab_packets(slab: &mut PacketSlab) -> &mut [LZMAPacket] { unimplemented!() }
