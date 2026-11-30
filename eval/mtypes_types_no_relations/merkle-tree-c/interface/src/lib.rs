#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Blake2bParam {
    pub digest_length: u8,
    pub key_length: u8,
    pub fanout: u8,
    pub depth: u8,
    pub leaf_length: u32,
    pub node_offset: u32,
    pub xof_length: u32,
    pub node_depth: u8,
    pub inner_length: u8,
    pub reserved: [u8; 14],
    pub salt: [u8; 16],
    pub personal: [u8; 16],
}
pub struct Blake2bState {
    pub h: [u64; 8],
    pub t: [u64; 2],
    pub f: [u64; 2],
    pub buf: [u8; 128],
    pub buflen: usize,
    pub outlen: usize,
    pub last_node: u8,
}
pub struct Buffer<'a, T> {
    pub data: &'a mut [T],
    pub capacity: usize,
    pub _p: core::marker::PhantomData<(&'a (), T,)>,
}
pub struct Indices<'a> {
    pub values: &'a mut [u32],
    pub length: usize,
    pub capacity: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub struct Leaves<'a> {
    pub nodes: &'a mut [Node],
    pub length: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub struct Node {
    pub bytes: [u8; 32],
}
pub struct NodePair {
    pub index: u32,
    pub node: Node,
}
pub struct Proof<'a> {
    pub indices: Indices<'a>,
    pub lemmas: &'a mut [Node],
    pub lemmas_length: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub struct Queue<'a, T> {
    pub buffer: Buffer<'a, T>,
    pub length: usize,
    pub capacity: usize,
    pub tail: usize,
    pub head: usize,
    pub _p: core::marker::PhantomData<(&'a (), T,)>,
}
pub struct Tree<'a> {
    pub nodes: &'a mut [Node],
    pub length: usize,
    pub capacity: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn cbmt_node_copy(dest: &mut Node, src: &Node) { unimplemented!() }
pub fn load64(src: Option<&[u8]>) -> u64 { unimplemented!() }
pub fn store32(dst: &mut u32, w: u32) { unimplemented!() }
pub fn store64(dst: &mut [u8], w: u64) { unimplemented!() }
pub fn rotr64(w: u64, c: u32) -> u64 { unimplemented!() }
pub fn secure_zero_memory(v: &mut [u8], n: usize) { unimplemented!() }
pub fn blake2b_set_lastnode(S: &mut Blake2bState) { unimplemented!() }
pub fn blake2b_is_lastblock(S: &Blake2bState) -> i32 { unimplemented!() }
pub fn blake2b_set_lastblock(S: &mut Blake2bState) { unimplemented!() }
pub fn blake2b_increment_counter(S: &mut Blake2bState, inc: u64) { unimplemented!() }
pub fn blake2b_init0(S: &mut Blake2bState) { unimplemented!() }
pub fn blake2b_init_param(S: &mut Blake2bState, P: &Blake2bParam) -> i32 { unimplemented!() }
pub fn blake2b_init(S: &mut Blake2bState, outlen: usize) -> i32 { unimplemented!() }
pub fn blake2b_init_key(S: &mut Blake2bState, outlen: usize, key: Option<&[u8]>, keylen: usize) -> i32 { unimplemented!() }
pub fn blake2b_compress(S: &mut Blake2bState, block: Option<&[u8]>) { unimplemented!() }
pub fn blake2b_update(S: &mut Blake2bState, pin: Option<&[u8]>, inlen: usize) -> i32 { unimplemented!() }
pub fn blake2b_final(S: &mut Blake2bState, out: Option<&mut [u8]>, outlen: usize) -> i32 { unimplemented!() }
pub fn blake2b(out: Option<&mut [u8]>, outlen: usize, r#in: Option<&[u8]>, inlen: usize, key: Option<&[u8]>, keylen: usize) -> i32 { unimplemented!() }
pub fn blake2(out: Option<&mut [u8]>, outlen: usize, r#in: Option<&[u8]>, inlen: usize, key: Option<&[u8]>, keylen: usize) -> i32 { unimplemented!() }
pub fn cbmt_universal_swap<T>(left: &mut T, right: &mut T) { unimplemented!() }
pub fn cbmt_simple_bubble_sort<T>(base: &mut [T], length: usize, cmp: fn(&T, &T) -> i32) { unimplemented!() }
pub fn cbmt_uint32_reverse_cmp(void_left: &u32, void_right: &u32) -> i32 { unimplemented!() }
pub fn cbmt_buffer_init<'a, T>(buffer: &mut Buffer<'a, T>, data: &'a mut [T], capacity: usize) { unimplemented!() }
pub fn cbmt_leaves_init<'a>(leaves: &mut Leaves<'a>, nodes: &'a mut [Node], length: usize) { unimplemented!() }
pub fn cbmt_indices_init<'a>(indices: &mut Indices<'a>, values: &'a mut [u32], length: usize, capacity: usize) { unimplemented!() }
pub fn cbmt_queue_init<'a, T>(queue: &mut Queue<'a, T>, buffer: Buffer<'a, T>, capacity: usize) -> i32 { unimplemented!() }
pub fn cbmt_queue_push_back<T>(queue: &mut Queue<'_, T>, item: &T) -> i32 { unimplemented!() }
pub fn cbmt_queue_push_front<T>(queue: &mut Queue<'_, T>, item: &T) -> i32 { unimplemented!() }
pub fn cbmt_queue_pop_front<T>(queue: &mut Queue<'_, T>, item: &mut T) -> i32 { unimplemented!() }
pub fn cbmt_queue_front<'a, 'q, T>(queue: &'q mut Queue<'a, T>) -> Option<&'q mut T> { unimplemented!() }
pub fn cbmt_node_cmp(void_left: &Node, void_right: &Node) -> i32 { unimplemented!() }
pub fn cbmt_node_pair_reverse_cmp(void_left: &NodePair, void_right: &NodePair) -> i32 { unimplemented!() }
pub fn cbmt_tree_build_proof<'a>(proof: &mut Proof<'a>, tree: &Tree<'_>, leaf_indices: &Indices<'_>, indices_buffer: Buffer<'a, u32>, lemmas_buffer: Buffer<'a, Node>) -> i32 { unimplemented!() }
pub fn cbmt_tree_root(tree: &Tree<'_>) -> Node { unimplemented!() }
pub fn cbmt_proof_root<C>(proof: &mut Proof<'_>, root: &mut Node, leaves: &Leaves<'_>, merge: fn(&mut C, &mut Node, &mut Node) -> Node, merge_ctx: &mut C, nodes_buffer: Buffer<'_, Node>, pairs_buffer: Buffer<'_, NodePair>) -> i32 { unimplemented!() }
pub fn cbmt_proof_verify<C>(proof: &mut Proof<'_>, root: &Node, leaves: &Leaves<'_>, merge: fn(&mut C, &mut Node, &mut Node) -> Node, merge_ctx: &mut C, nodes_buffer: Buffer<'_, Node>, pairs_buffer: Buffer<'_, NodePair>) -> i32 { unimplemented!() }
pub fn cbmt_build_merkle_root<C>(root: &mut Node, leaves: &mut Leaves<'_>, merge: fn(&mut C, &mut Node, &mut Node) -> Node, merge_ctx: &mut C, nodes_buffer: Buffer<'_, Node>) -> i32 { unimplemented!() }
pub fn cbmt_build_merkle_tree<'a, C>(tree: &mut Tree<'a>, leaves: &Leaves<'_>, merge: fn(&mut C, &mut Node, &mut Node) -> Node, merge_ctx: &mut C, nodes_buffer: Buffer<'a, Node>) -> i32 { unimplemented!() }
pub fn cbmt_build_merkle_proof<'a, C>(proof: &mut Proof<'a>, leaves: &Leaves<'_>, leaf_indices: &Indices<'_>, merge: fn(&mut C, &mut Node, &mut Node) -> Node, merge_ctx: &mut C, nodes_buffer: Buffer<'_, Node>, indices_buffer: Buffer<'a, u32>, lemmas_buffer: Buffer<'a, Node>) -> i32 { unimplemented!() }
