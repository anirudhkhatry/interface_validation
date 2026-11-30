#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct EcubeStruct {
    pub cube: Vec<Vec<i32>>,
    pub entropy: i32,
    pub hash: i32,
}
pub fn adjacent_left(rotating_face: i32, around: i32) -> i32 { unimplemented!() }
pub fn adjacent_right(rotating_face: i32, around: i32) -> i32 { unimplemented!() }
pub fn adjacent_cw(rotating_face: i32, around: i32) -> i32 { unimplemented!() }
pub fn adjacent_ccw(rotating_face: i32, around: i32) -> i32 { unimplemented!() }
pub fn populate_initial() -> Vec<Vec<i32>> { unimplemented!() }
pub fn populate_specific(cube_data: &[[i32; 8]]) -> Vec<Vec<i32>> { unimplemented!() }
pub fn cube_hash(cube: &[Vec<i32>]) -> u32 { unimplemented!() }
pub fn ecube_init(cube: Vec<Vec<i32>>) -> Box<EcubeStruct> { unimplemented!() }
pub fn cube_clone(cube: &[Vec<i32>]) -> Vec<Vec<i32>> { unimplemented!() }
pub fn rotate_face(cube: &mut [Vec<i32>], face: i32, direction: i32) { unimplemented!() }
pub fn new_cube_rotate_face(cube: &[Vec<i32>], face: i32, direction: i32) -> Vec<Vec<i32>> { unimplemented!() }
pub fn cube_compare_equal(cube1: &[Vec<i32>], cube2: &[Vec<i32>]) -> bool { unimplemented!() }
pub fn print_cube(cube: &[Vec<i32>]) { unimplemented!() }
pub fn find_entropy(cube: &[Vec<i32>]) -> i32 { unimplemented!() }
pub fn test_adj_functions() { unimplemented!() }
pub fn cube_free(cube: Vec<Vec<i32>>) { unimplemented!() }
