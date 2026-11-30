#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct BosNode<K, V> {
    pub left_child_count: u32,
    pub right_child_count: u32,
    pub depth: u32,
    pub left_child_node: Option<Rc<RefCell<BosNode<K, V>>>>,
    pub right_child_node: Option<Rc<RefCell<BosNode<K, V>>>>,
    pub parent_node: Option<Rc<RefCell<BosNode<K, V>>>>,
    pub key: K,
    pub data: Option<V>,
    pub weak_ref_count: u8,
    pub weak_ref_node_valid: u8,
    pub _p: core::marker::PhantomData<(K, V,)>,
}
pub struct BosTree<K, V> {
    pub root_node: Option<Rc<RefCell<BosNode<K, V>>>>,
    pub cmp_function: fn(&K, &K) -> i32,
    pub free_function: Option<fn(&mut BosNode<K, V>)>,
    pub _p: core::marker::PhantomData<(K, V,)>,
}
pub struct BwOpt {
    pub some: u8,
    pub key: i64,
}
pub fn _imax(i1: i32, i2: i32) -> i32 { unimplemented!() }
pub fn _bostree_balance<K, V>(node: Option<Rc<RefCell<BosNode<K, V>>>>) -> i32 { unimplemented!() }
pub fn _bostree_rotate_right<K, V>(tree: &mut BosTree<K, V>, P: Option<Rc<RefCell<BosNode<K, V>>>>) -> Option<Rc<RefCell<BosNode<K, V>>>> { unimplemented!() }
pub fn _bostree_rotate_left<K, V>(tree: &mut BosTree<K, V>, P: Option<Rc<RefCell<BosNode<K, V>>>>) -> Option<Rc<RefCell<BosNode<K, V>>>> { unimplemented!() }
pub fn bostree_new<K, V>(cmp_function: fn(&K, &K) -> i32, free_function: Option<fn(&mut BosNode<K, V>)>) -> Box<BosTree<K, V>> { unimplemented!() }
pub fn bostree_destroy<K, V>(tree: Box<BosTree<K, V>>) { unimplemented!() }
pub fn bostree_node_count<K, V>(tree: Box<BosTree<K, V>>) -> u32 { unimplemented!() }
pub fn bostree_insert<K, V>(tree: &mut BosTree<K, V>, key: K, data: Option<V>) -> Rc<RefCell<BosNode<K, V>>> { unimplemented!() }
pub fn bostree_remove<K, V>(tree: &mut BosTree<K, V>, node: Rc<RefCell<BosNode<K, V>>>) { unimplemented!() }
pub fn bostree_node_weak_ref<K, V>(node: Rc<RefCell<BosNode<K, V>>>) -> Rc<RefCell<BosNode<K, V>>> { unimplemented!() }
pub fn bostree_node_weak_unref<K, V>(tree: &BosTree<K, V>, node: Rc<RefCell<BosNode<K, V>>>) -> Option<Rc<RefCell<BosNode<K, V>>>> { unimplemented!() }
pub fn bostree_lookup<K, V>(tree: Box<BosTree<K, V>>, key: &K) -> Option<Rc<RefCell<BosNode<K, V>>>> { unimplemented!() }
pub fn bostree_select<K, V>(tree: Box<BosTree<K, V>>, index: u32) -> Option<Rc<RefCell<BosNode<K, V>>>> { unimplemented!() }
pub fn bostree_next_node<K, V>(node: Option<Rc<RefCell<BosNode<K, V>>>>) -> Option<Rc<RefCell<BosNode<K, V>>>> { unimplemented!() }
pub fn bostree_previous_node<K, V>(node: Option<Rc<RefCell<BosNode<K, V>>>>) -> Option<Rc<RefCell<BosNode<K, V>>>> { unimplemented!() }
pub fn bostree_rank<K, V>(node: Option<Rc<RefCell<BosNode<K, V>>>>) -> u32 { unimplemented!() }
pub fn _bostree_print_helper<K, V>(node: Option<Rc<RefCell<BosNode<K, V>>>>) { unimplemented!() }
pub fn bostree_print<K, V>(tree: &BosTree<K, V>) { unimplemented!() }
pub fn bw_cmp(a: &i64, b: &i64) -> i32 { unimplemented!() }
pub fn bw_build(keys: &[i64], n: usize, nodes: Option<&mut [Option<Rc<RefCell<BosNode<i64, ()>>>>]>) -> Box<BosTree<i64, ()>> { unimplemented!() }
pub fn bw_key(nd: Option<Rc<RefCell<BosNode<i64, ()>>>>) -> BwOpt { unimplemented!() }
pub fn bostree_node_count_w(keys: &[i64]) -> u32 { unimplemented!() }
pub fn bostree_select_w(keys: &[i64], index: u32) -> BwOpt { unimplemented!() }
pub fn bostree_lookup_w(keys: &[i64], key: i64) -> BwOpt { unimplemented!() }
pub fn bostree_rank_w(keys: &[i64], which: usize) -> u32 { unimplemented!() }
pub fn bostree_next_node_w(keys: &[i64], which: usize) -> BwOpt { unimplemented!() }
pub fn bostree_previous_node_w(keys: &[i64], which: usize) -> BwOpt { unimplemented!() }
