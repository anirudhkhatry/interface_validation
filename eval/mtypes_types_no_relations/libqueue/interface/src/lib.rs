#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct queue_node_t<T0> { _opaque: core::marker::PhantomData<(T0,)> }
pub struct Queue<T> {
    pub size: u32,
    pub head: Option<Rc<RefCell<queue_node_t<T>>>>,
    pub tail: Option<Rc<RefCell<queue_node_t<T>>>>,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub fn queue_new<T>(queue: &mut Queue<T>) { unimplemented!() }
pub fn queue_empty<T>(queue: &Queue<T>) -> bool { unimplemented!() }
pub fn queue_push<T>(queue: &mut Queue<T>, value: Option<Box<T>>) { unimplemented!() }
pub fn queue_pop<T>(queue: Option<&mut Queue<T>>) -> Option<Box<T>> { unimplemented!() }
pub fn queue_front<'a, T>(queue: Option<&'a Queue<T>>) -> Option<&'a T> { unimplemented!() }
pub fn queue_back<'a, T>(queue: Option<&'a Queue<T>>) -> Option<&'a T> { unimplemented!() }
pub fn queue_free<T>(queue: &mut Queue<T>) { unimplemented!() }
