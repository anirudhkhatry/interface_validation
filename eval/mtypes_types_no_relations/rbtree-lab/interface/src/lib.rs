#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Node {
    pub color: i32,
    pub key: i32,
    pub parent: Rc<RefCell<Node>>,
    pub left: Rc<RefCell<Node>>,
    pub right: Rc<RefCell<Node>>,
}
pub struct RbTree {
    pub root: Rc<RefCell<Node>>,
    pub nil: Rc<RefCell<Node>>,
}
pub fn new_rbtree() -> Box<RbTree> { unimplemented!() }
pub fn right_rotation(tree: &mut RbTree, x: Rc<RefCell<Node>>) { unimplemented!() }
pub fn left_rotation(tree: &mut RbTree, x: Rc<RefCell<Node>>) { unimplemented!() }
pub fn free_node(t: &RbTree, x: Rc<RefCell<Node>>) { unimplemented!() }
pub fn delete_rbtree(t: Box<RbTree>) { unimplemented!() }
pub fn rbtree_insert_fixup(t: &mut RbTree, z: Rc<RefCell<Node>>) { unimplemented!() }
pub fn rbtree_insert(t: &mut RbTree, key: i32) -> Rc<RefCell<Node>> { unimplemented!() }
pub fn rbtree_find(t: &RbTree, key: i32) -> Option<Rc<RefCell<Node>>> { unimplemented!() }
pub fn rbtree_min(t: &RbTree) -> Option<Rc<RefCell<Node>>> { unimplemented!() }
pub fn rbtree_max(t: &RbTree) -> Option<Rc<RefCell<Node>>> { unimplemented!() }
pub fn rbtree_transplant(t: &mut RbTree, u: Rc<RefCell<Node>>, v: Rc<RefCell<Node>>) { unimplemented!() }
pub fn rbtree_delete_fixup(t: &mut RbTree, x: Rc<RefCell<Node>>) { unimplemented!() }
pub fn rbtree_erase(t: &mut RbTree, p: Rc<RefCell<Node>>) -> i32 { unimplemented!() }
pub fn subtree_to_array(t: &RbTree, curr: Rc<RefCell<Node>>, arr: &mut [i32], n: usize, count: &mut usize) { unimplemented!() }
pub fn rbtree_to_array(t: &RbTree, arr: &mut [i32], n: usize) -> i32 { unimplemented!() }
