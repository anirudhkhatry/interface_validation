#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct kdtree { _opaque: () }
pub struct KdtreeIterator {
    pub data: Vec<usize>,
    pub capacity: usize,
    pub size: usize,
    pub current: usize,
}
pub fn kdtree_iterator_get_next(iter: &mut KdtreeIterator) -> usize { unimplemented!() }
pub fn kdtree_iterator_rewind(iter: &mut KdtreeIterator) { unimplemented!() }
pub fn _iterator_reset(iter: &mut KdtreeIterator) { unimplemented!() }
pub fn _iterator_push(iter: &mut KdtreeIterator, value: usize) { unimplemented!() }
pub fn kdtree_build(x: &[f64], y: &[f64], z: &[f64], count: usize, tree: &mut Option<Box<kdtree>>) { unimplemented!() }
pub fn kdtree_delete(tree_ptr: &mut Option<Box<kdtree>>) { unimplemented!() }
pub fn kdtree_search(tree: &kdtree, iter_ptr: &mut Option<Box<KdtreeIterator>>, x: f64, y: f64, z: f64, apothem: f64) { unimplemented!() }
pub fn kdtree_search_space(tree: &kdtree, iter_ptr: &mut Option<Box<KdtreeIterator>>, x_min: f64, x_max: f64, y_min: f64, y_max: f64, z_min: f64, z_max: f64) { unimplemented!() }
pub fn kdtree_iterator_sort(iter: &mut KdtreeIterator) { unimplemented!() }
pub fn kdtree_iterator_delete(iter_ptr: &mut Option<Box<KdtreeIterator>>) { unimplemented!() }
