#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Leaf<T> {
    pub crit: i16,
    pub data: Option<Rc<RefCell<T>>>,
    pub key: Vec<u8>,
    pub prev: Option<Rc<RefCell<Leaf<T>>>>,
    pub next: Option<Rc<RefCell<Leaf<T>>>>,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub struct Node<T> {
    pub crit: i16,
    pub left: Option<Rc<RefCell<Node<T>>>>,
    pub right: Option<Rc<RefCell<Node<T>>>>,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub struct Cbt<T> {
    pub count: i32,
    pub root: Option<Rc<RefCell<Node<T>>>>,
    pub first: Option<Rc<RefCell<Leaf<T>>>>,
    pub last: Option<Rc<RefCell<Leaf<T>>>>,
    pub dup: fn(Option<&Cbt<T>>, &[u8]) -> Vec<u8>,
    pub getlen: fn(Option<&Cbt<T>>, &[u8]) -> i32,
    pub cmp: fn(Option<&Cbt<T>>, &[u8], &[u8]) -> i32,
    pub getcrit: fn(Option<&Cbt<T>>, &[u8], &[u8]) -> i32,
    pub len: i32,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub fn cbt_node_free<T>(t: Option<Rc<RefCell<Node<T>>>>) { unimplemented!() }
pub fn cbt_init<T>(cbt: &mut Cbt<T>) { unimplemented!() }
pub fn getcrit<T>(unused: Option<&Cbt<T>>, key0: &[u8], key1: &[u8]) -> i32 { unimplemented!() }
pub fn cmp<T>(unused: Option<&Cbt<T>>, key0: &[u8], key1: &[u8]) -> i32 { unimplemented!() }
pub fn getlen<T>(unused: Option<&Cbt<T>>, key: &[u8]) -> i32 { unimplemented!() }
pub fn dup<T>(unused: Option<&Cbt<T>>, key: &[u8]) -> Vec<u8> { unimplemented!() }
pub fn cbt_new<T>() -> Box<Cbt<T>> { unimplemented!() }
pub fn getcrit_u<T>(cbt: Option<&Cbt<T>>, key0: &[u8], key1: &[u8]) -> i32 { unimplemented!() }
pub fn cmp_u<T>(cbt: Option<&Cbt<T>>, key0: &[u8], key1: &[u8]) -> i32 { unimplemented!() }
pub fn dup_u<T>(cbt: Option<&Cbt<T>>, key: &[u8]) -> Vec<u8> { unimplemented!() }
pub fn getlen_u<T>(cbt: Option<&Cbt<T>>, unused: &[u8]) -> i32 { unimplemented!() }
pub fn cbt_new_u<T>(len: i32) -> Box<Cbt<T>> { unimplemented!() }
pub fn getlen_enc<T>(unused: Option<&Cbt<T>>, key: &[u8]) -> i32 { unimplemented!() }
pub fn cmp_enc<T>(cbt: Option<&Cbt<T>>, key0: &[u8], key1: &[u8]) -> i32 { unimplemented!() }
pub fn dup_enc<T>(cbt: Option<&Cbt<T>>, key: &[u8]) -> Vec<u8> { unimplemented!() }
pub fn getcrit_enc<T>(cbt: Option<&Cbt<T>>, key0: &[u8], key1: &[u8]) -> i32 { unimplemented!() }
pub fn cbt_new_enc<T>() -> Box<Cbt<T>> { unimplemented!() }
pub fn cbt_clear<T>(cbt: &mut Cbt<T>) { unimplemented!() }
pub fn cbt_delete<T>(cbt: Box<Cbt<T>>) { unimplemented!() }
pub fn cbt_size<T>(cbt: &Cbt<T>) -> i32 { unimplemented!() }
pub fn cbt_first<T>(cbt: &Cbt<T>) -> Option<Rc<RefCell<Leaf<T>>>> { unimplemented!() }
pub fn cbt_last<T>(cbt: &Cbt<T>) -> Option<Rc<RefCell<Leaf<T>>>> { unimplemented!() }
pub fn cbt_next<T>(it: &Leaf<T>) -> Option<Rc<RefCell<Leaf<T>>>> { unimplemented!() }
pub fn cbt_put<T>(it: &mut Leaf<T>, data: Option<Rc<RefCell<T>>>) { unimplemented!() }
pub fn cbt_get<T>(it: &Leaf<T>) -> Option<Rc<RefCell<T>>> { unimplemented!() }
pub fn cbt_key<T>(it: &Leaf<T>) -> &[u8] { unimplemented!() }
pub fn testbit(key: &[u8], bit: i32) -> i32 { unimplemented!() }
pub fn cbt_at<T>(cbt: &Cbt<T>, key: &[u8]) -> Option<Rc<RefCell<Leaf<T>>>> { unimplemented!() }
pub fn cbt_has<T>(cbt: &Cbt<T>, key: &[u8]) -> i32 { unimplemented!() }
pub fn cbt_get_at<T>(cbt: &Cbt<T>, key: &[u8]) -> Option<Rc<RefCell<T>>> { unimplemented!() }
pub fn cbt_insert_with<T>(it: &mut Option<Rc<RefCell<Leaf<T>>>>, cbt: &mut Cbt<T>, r#fn: &mut dyn FnMut(Option<Rc<RefCell<T>>>) -> Option<Rc<RefCell<T>>>, key: &[u8]) -> i32 { unimplemented!() }
pub fn cbt_put_with<T>(cbt: &mut Cbt<T>, r#fn: &mut dyn FnMut(Option<Rc<RefCell<T>>>) -> Option<Rc<RefCell<T>>>, key: &[u8]) -> Option<Rc<RefCell<Leaf<T>>>> { unimplemented!() }
pub fn cbt_remove<T>(cbt: &mut Cbt<T>, key: &[u8]) -> Option<Rc<RefCell<T>>> { unimplemented!() }
pub fn clear_recurse<T>(t: Option<Rc<RefCell<Node<T>>>>, r#fn: Option<&mut dyn FnMut(Option<Rc<RefCell<T>>>, &[u8])>) { unimplemented!() }
pub fn cbt_remove_all_with<T>(cbt: &mut Cbt<T>, r#fn: Option<&mut dyn FnMut(Option<Rc<RefCell<T>>>, &[u8])>) { unimplemented!() }
pub fn cbt_remove_all<T>(cbt: &mut Cbt<T>) { unimplemented!() }
pub fn cbt_forall<T>(cbt: &Cbt<T>, r#fn: &mut dyn FnMut(Rc<RefCell<Leaf<T>>>)) { unimplemented!() }
pub fn cbt_forall_at<T>(cbt: &Cbt<T>, r#fn: &mut dyn FnMut(Option<Rc<RefCell<T>>>, &[u8])) { unimplemented!() }
pub fn bm_init() { unimplemented!() }
pub fn bm_report(msg: &str) { unimplemented!() }
pub fn bm_read_keys(cb: &mut dyn FnMut(&mut [Vec<u8>], i32)) { unimplemented!() }
