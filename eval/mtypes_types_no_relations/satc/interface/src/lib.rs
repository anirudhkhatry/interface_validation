#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct SatcBox {
    pub r#type: i32,
    pub pos: Option<[f64; 2]>,
    pub w: f64,
    pub h: f64,
}
pub struct SatcCircle {
    pub r#type: i32,
    pub pos: Option<[f64; 2]>,
    pub r: f64,
}
pub struct SatcPolygon {
    pub r#type: i32,
    pub pos: Option<[f64; 2]>,
    pub num_points: usize,
    pub points: Vec<[f64; 2]>,
    pub angle: f64,
    pub offset: Option<[f64; 2]>,
    pub num_calc_points: usize,
    pub calc_points: Vec<[f64; 2]>,
    pub num_edges: usize,
    pub edges: Vec<[f64; 2]>,
    pub num_normals: usize,
    pub normals: Vec<[f64; 2]>,
}
pub struct SatcResponse<'a> {
    pub a: Option<&'a dyn std::any::Any>,
    pub b: Option<&'a dyn std::any::Any>,
    pub overlap: f64,
    pub overlap_n: Option<[f64; 2]>,
    pub overlap_v: Option<[f64; 2]>,
    pub a_in_b: bool,
    pub b_in_a: bool,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn satc_point_copy<'a>(p: Option<&'a mut [f64; 2]>, q: Option<&[f64; 2]>) -> Option<&'a mut [f64; 2]> { unimplemented!() }
pub fn satc_point_perp(p: &mut [f64; 2]) -> &mut [f64; 2] { unimplemented!() }
pub fn satc_point_reverse(p: Option<&mut [f64; 2]>) -> Option<&mut [f64; 2]> { unimplemented!() }
pub fn satc_point_add<'a>(p: Option<&'a mut [f64; 2]>, q: Option<&[f64; 2]>) -> Option<&'a mut [f64; 2]> { unimplemented!() }
pub fn satc_point_sub<'a>(p: &'a mut [f64; 2], q: Option<&[f64; 2]>) -> &'a mut [f64; 2] { unimplemented!() }
pub fn satc_point_scale_xy(p: Option<&mut [f64; 2]>, x: f64, y: f64) -> Option<&mut [f64; 2]> { unimplemented!() }
pub fn satc_point_scale_x(p: Option<&mut [f64; 2]>, x: f64) -> Option<&mut [f64; 2]> { unimplemented!() }
pub fn satc_point_create(x: f64, y: f64) -> [f64; 2] { unimplemented!() }
pub fn satc_point_destroy(point: Option<[f64; 2]>) { unimplemented!() }
pub fn satc_point_rotate(p: Option<&mut [f64; 2]>, angle: f64) -> Option<&mut [f64; 2]> { unimplemented!() }
pub fn satc_point_normalize(p: &mut [f64; 2]) -> &mut [f64; 2] { unimplemented!() }
pub fn satc_point_project<'a>(p: &'a mut [f64; 2], q: &[f64; 2]) -> &'a mut [f64; 2] { unimplemented!() }
pub fn satc_point_project_n<'a>(p: &'a mut [f64; 2], q: &[f64; 2]) -> &'a mut [f64; 2] { unimplemented!() }
pub fn satc_point_reflect<'a>(p: &'a mut [f64; 2], axis: &[f64; 2]) -> &'a mut [f64; 2] { unimplemented!() }
pub fn satc_point_reflect_n<'a>(p: &'a mut [f64; 2], axis: &[f64; 2]) -> &'a mut [f64; 2] { unimplemented!() }
pub fn satc_circle_create(pos: &[f64; 2], r: f64) -> Box<SatcCircle> { unimplemented!() }
pub fn satc_circle_destroy(circle: Box<SatcCircle>) { unimplemented!() }
pub fn satc_circle_get_aabb(circle: &SatcCircle) -> Box<SatcPolygon> { unimplemented!() }
pub fn satc_polygon_create(pos: Option<&[f64; 2]>, num_points: usize, points: &[[f64; 2]]) -> Box<SatcPolygon> { unimplemented!() }
pub fn satc_polygon_destroy(polygon: Box<SatcPolygon>) { unimplemented!() }
pub fn _satc_polygon_copy_points(polygon: &mut SatcPolygon, num_points: usize, points: &[[f64; 2]]) { unimplemented!() }
pub fn _satc_polygon_reset_calc_points(polygon: &mut SatcPolygon, num_calc_points: usize) { unimplemented!() }
pub fn _satc_polygon_reset_edges(polygon: &mut SatcPolygon, num_edges: usize) { unimplemented!() }
pub fn _satc_polygon_reset_normals(polygon: &mut SatcPolygon, num_normals: usize) { unimplemented!() }
pub fn satc_polygon_set_points<'a>(polygon: &'a mut SatcPolygon, num_points: usize, points: &[[f64; 2]]) -> &'a mut SatcPolygon { unimplemented!() }
pub fn satc_polygon_set_angle(polygon: &mut SatcPolygon, angle: f64) -> &mut SatcPolygon { unimplemented!() }
pub fn satc_polygon_set_offset<'a>(polygon: &'a mut SatcPolygon, offset: &[f64; 2]) -> &'a mut SatcPolygon { unimplemented!() }
pub fn satc_polygon_rotate(polygon: &mut SatcPolygon, angle: f64) -> &mut SatcPolygon { unimplemented!() }
pub fn satc_polygon_translate(polygon: &mut SatcPolygon, x: f64, y: f64) -> &mut SatcPolygon { unimplemented!() }
pub fn _satc_polygon_recalc(polygon: &mut SatcPolygon) -> &mut SatcPolygon { unimplemented!() }
pub fn satc_polygon_get_aabb(polygon: &SatcPolygon) -> Box<SatcPolygon> { unimplemented!() }
pub fn satc_polygon_get_centroid(polygon: &SatcPolygon) -> [f64; 2] { unimplemented!() }
pub fn satc_box_create(pos: &[f64; 2], w: f64, h: f64) -> Box<SatcBox> { unimplemented!() }
pub fn satc_box_destroy(r#box: Box<SatcBox>) { unimplemented!() }
pub fn satc_box_to_polygon(r#box: &SatcBox) -> Box<SatcPolygon> { unimplemented!() }
pub fn satc_response_create<'a>() -> Box<SatcResponse<'a>> { unimplemented!() }
pub fn satc_response_destroy<'a>(response: Box<SatcResponse<'a>>) { unimplemented!() }
pub fn satc_flatten_points_on(len: usize, points: &[[f64; 2]], normal: &[f64; 2], result: &mut [f64; 2]) { unimplemented!() }
pub fn satc_is_separating_axis<'a>(a_pos: Option<&[f64; 2]>, b_pos: Option<&[f64; 2]>, a_len: usize, a_points: &[[f64; 2]], b_len: usize, b_points: &[[f64; 2]], axis: &[f64; 2], response: Option<&mut SatcResponse<'a>>) -> bool { unimplemented!() }
pub fn satc_voronoi_region(line: &[f64; 2], point: &[f64; 2]) -> i32 { unimplemented!() }
pub fn satc_point_in_circle(point: &[f64; 2], circle: &SatcCircle) -> bool { unimplemented!() }
pub fn _satc_test_point_create() -> Box<SatcPolygon> { unimplemented!() }
pub fn satc_point_in_polygon(point: &[f64; 2], polygon: &SatcPolygon) -> bool { unimplemented!() }
pub fn satc_test_circle_circle<'a>(a: &'a SatcCircle, b: &'a SatcCircle, response: Option<&mut SatcResponse<'a>>) -> bool { unimplemented!() }
pub fn satc_test_polygon_circle<'a>(polygon: &'a SatcPolygon, circle: &'a SatcCircle, response: Option<&mut SatcResponse<'a>>) -> bool { unimplemented!() }
pub fn satc_test_circle_polygon<'a>(circle: &'a SatcCircle, polygon: &'a SatcPolygon, response: Option<&mut SatcResponse<'a>>) -> bool { unimplemented!() }
pub fn satc_test_polygon_polygon<'a>(a: &'a SatcPolygon, b: &'a SatcPolygon, response: Option<&mut SatcResponse<'a>>) -> bool { unimplemented!() }
