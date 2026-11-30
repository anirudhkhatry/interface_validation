#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Point {
    pub x: f64,
    pub y: f64,
}
pub fn lat2y_m(lat: f64) -> f64 { unimplemented!() }
pub fn lon2x_m(lon: f64) -> f64 { unimplemented!() }
pub fn is_position_in_geofence(p_ptr: &Point, vertices: &[Point], number_of_vertices: usize) -> bool { unimplemented!() }
pub fn is_point_in_polygon(p_ptr: &Point, vertices: &[Point], number_of_vertices: usize) -> bool { unimplemented!() }
