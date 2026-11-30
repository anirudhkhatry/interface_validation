#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Chtrie {
    pub etab: Vec<Option<std::rc::Rc<std::cell::RefCell<ChtrieEdge>>>>,
    pub idxpool: std::rc::Rc<std::cell::RefCell<Vec<i32>>>,
    pub idxptr: std::rc::Rc<std::cell::RefCell<Vec<i32>>>,
    pub idxmax: i32,
    pub maxn: i32,
    pub alphsz: i32,
    pub ecap: i32,
}
pub struct ChtrieEdge {
    pub next: Option<std::rc::Rc<std::cell::RefCell<ChtrieEdge>>>,
    pub from: i32,
    pub sym: i32,
    pub to: i32,
}
pub fn chtrie_alloc(n: usize, m: usize) -> Option<Box<Chtrie>> { unimplemented!() }
pub fn chtrie_walk(tr: &mut Chtrie, from: i32, sym: i32, creat: i32) -> i32 { unimplemented!() }
pub fn chtrie_del(tr: &mut Chtrie, from: i32, sym: i32) { unimplemented!() }
pub fn chtrie_free(tr: Box<Chtrie>) { unimplemented!() }
