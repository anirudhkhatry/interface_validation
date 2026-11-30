#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct InversionList {
    pub capacity: u32,
    pub support: u32,
    pub size: usize,
    pub couples: Vec<u32>,
}
pub fn inversion_list_capacity(set: &InversionList) -> u32 { unimplemented!() }
pub fn inversion_list_support(set: &InversionList) -> u32 { unimplemented!() }
pub fn _in_list(set1: &InversionList, set2: &InversionList) -> bool { unimplemented!() }
pub fn inversion_list_equal(set1: &InversionList, set2: &InversionList) -> bool { unimplemented!() }
pub fn inversion_list_not_equal(set1: &InversionList, set2: &InversionList) -> bool { unimplemented!() }
pub fn inversion_list_init() -> bool { unimplemented!() }
pub fn inversion_list_finish() -> bool { unimplemented!() }
pub fn inversion_list_create(capacity: u32, count: usize, values: &[u32]) -> Option<Box<InversionList>> { unimplemented!() }
pub fn inversion_list_destroy(set: Option<Box<InversionList>>) { unimplemented!() }
pub fn inversion_list_member(set: &InversionList, value: u32) -> bool { unimplemented!() }
pub fn inversion_list_clone(set: &InversionList) -> Option<Box<InversionList>> { unimplemented!() }
pub fn inversion_list_complement(set: &InversionList) -> Option<Box<InversionList>> { unimplemented!() }
pub fn inversion_list_to_string(set: Option<&InversionList>) -> Option<String> { unimplemented!() }
pub fn inversion_list_less(set1: &InversionList, set2: &InversionList) -> bool { unimplemented!() }
pub fn inversion_list_less_equal(set1: &InversionList, set2: &InversionList) -> bool { unimplemented!() }
pub fn inversion_list_greater(set1: &InversionList, set2: &InversionList) -> bool { unimplemented!() }
pub fn inversion_list_greater_equal(set1: &InversionList, set2: &InversionList) -> bool { unimplemented!() }
pub fn inversion_list_disjoint(set1: &InversionList, set2: &InversionList) -> bool { unimplemented!() }
pub fn inversion_list_symmetric_difference(set1: &InversionList, set2: &InversionList) -> Option<Box<InversionList>> { unimplemented!() }
pub fn inversion_list_union(set: &InversionList) -> Option<Box<InversionList>> { unimplemented!() }
pub fn inversion_list_intersection(set: &InversionList) -> Option<Box<InversionList>> { unimplemented!() }
pub fn inversion_list_difference(set1: &InversionList) -> Option<Box<InversionList>> { unimplemented!() }
pub fn inversion_list_iterator_create<T>(set: &InversionList) -> Option<Box<T>> { unimplemented!() }
pub fn inversion_list_iterator_destroy<T>(iterator: Option<Box<T>>) { unimplemented!() }
pub fn inversion_list_iterator_next<T>(iterator: &mut T) -> &mut T { unimplemented!() }
pub fn inversion_list_iterator_rewind<T>(iterator: &mut T) -> &mut T { unimplemented!() }
pub fn inversion_list_iterator_valid<T>(iterator: &T) -> bool { unimplemented!() }
pub fn inversion_list_iterator_get<T>(iterator: &mut T) -> u32 { unimplemented!() }
pub fn inversion_list_couple_iterator_create<T>(set: &InversionList) -> Option<Box<T>> { unimplemented!() }
pub fn inversion_list_couple_iterator_destroy<T>(iterator: Option<Box<T>>) { unimplemented!() }
pub fn inversion_list_couple_iterator_next<T>(iterator: &mut T) -> &mut T { unimplemented!() }
pub fn inversion_list_couple_iterator_rewind<T>(iterator: &mut T) -> &mut T { unimplemented!() }
pub fn inversion_list_iterator_couple_valid<T>(iterator: &T) -> bool { unimplemented!() }
pub fn inversion_list_couple_iterator_get_inf<T>(iterator: &T) -> u32 { unimplemented!() }
pub fn inversion_list_couple_iterator_get_sup<T>(iterator: &T) -> u32 { unimplemented!() }
