#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct XMLElement { _opaque: () }
pub struct Vector {
    pub _capacity: i32,
    pub _size: i32,
    pub _data: Vec<i64>,
}
pub fn vector_size(v: &Vector) -> i32 { unimplemented!() }
pub fn vector_get_element_at(v: &Vector, index: i32) -> i64 { unimplemented!() }
pub fn vector_insert_at_index(v: &mut Vector, elem: i64, index: i32) -> i32 { unimplemented!() }
pub fn vector_remove_element_at_index(v: &mut Vector, index: i32) -> i64 { unimplemented!() }
pub fn vector_push_back(v: &mut Vector, elem: i64) -> i32 { unimplemented!() }
pub fn vector_pop_back(v: &mut Vector) -> i64 { unimplemented!() }
pub fn vector_top_back(v: &Vector) -> i64 { unimplemented!() }
pub fn vector_push_front(v: &mut Vector, elem: i64) -> i32 { unimplemented!() }
pub fn vector_pop_front(v: &mut Vector) -> i64 { unimplemented!() }
pub fn vector_top_front(v: &Vector) -> i64 { unimplemented!() }
pub fn vector_index_of_with_start(v: &Vector, elem: i64, start: i32) -> i32 { unimplemented!() }
pub fn vector_index_of(v: &Vector, elem: i64) -> i32 { unimplemented!() }
pub fn vector_create() -> Box<Vector> { unimplemented!() }
pub fn vector_release(v: Box<Vector>) { unimplemented!() }
pub fn XMLElement_create(e: Option<Box<XMLElement>>, tag_name: String, value: Option<String>) -> Box<XMLElement> { unimplemented!() }
pub fn XMLElement_release(e: Box<XMLElement>) { unimplemented!() }
pub fn parse_xml(text: &str) -> Box<XMLElement> { unimplemented!() }
