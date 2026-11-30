#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct QuadtreePoint {
    pub x: f64,
    pub y: f64,
}
pub struct QuadtreeBounds {
    pub nw: Option<Box<QuadtreePoint>>,
    pub se: Option<Box<QuadtreePoint>>,
    pub width: f64,
    pub height: f64,
}
pub struct QuadtreeNode<T> {
    pub ne: Option<Box<QuadtreeNode<T>>>,
    pub nw: Option<Box<QuadtreeNode<T>>>,
    pub se: Option<Box<QuadtreeNode<T>>>,
    pub sw: Option<Box<QuadtreeNode<T>>>,
    pub bounds: Option<Box<QuadtreeBounds>>,
    pub point: Option<Box<QuadtreePoint>>,
    pub key: Option<Box<T>>,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub struct Quadtree<T> {
    pub root: Option<Box<QuadtreeNode<T>>>,
    pub key_free: Option<fn(Option<Box<T>>)>,
    pub length: u32,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub fn quadtree_point_new(x: f64, y: f64) -> Option<Box<QuadtreePoint>> { unimplemented!() }
pub fn quadtree_point_free(point: Option<Box<QuadtreePoint>>) { unimplemented!() }
pub fn quadtree_bounds_extend(bounds: Option<&mut QuadtreeBounds>, x: f64, y: f64) { unimplemented!() }
pub fn quadtree_bounds_free(bounds: Option<Box<QuadtreeBounds>>) { unimplemented!() }
pub fn quadtree_bounds_new() -> Option<Box<QuadtreeBounds>> { unimplemented!() }
pub fn quadtree_node_ispointer<T>(node: Option<&QuadtreeNode<T>>) -> i32 { unimplemented!() }
pub fn quadtree_node_isempty<T>(node: Option<&QuadtreeNode<T>>) -> i32 { unimplemented!() }
pub fn quadtree_node_isleaf<T>(node: Option<&QuadtreeNode<T>>) -> i32 { unimplemented!() }
pub fn quadtree_node_reset<T>(node: Option<&mut QuadtreeNode<T>>, key_free: fn(Option<Box<T>>)) { unimplemented!() }
pub fn quadtree_node_new<T>() -> Option<Box<QuadtreeNode<T>>> { unimplemented!() }
pub fn quadtree_node_with_bounds<T>(minx: f64, miny: f64, maxx: f64, maxy: f64) -> Option<Box<QuadtreeNode<T>>> { unimplemented!() }
pub fn quadtree_node_free<T>(node: Option<Box<QuadtreeNode<T>>>, key_free: fn(Option<Box<T>>)) { unimplemented!() }
pub fn node_contains_<T>(outer: Option<&QuadtreeNode<T>>, it: Option<&QuadtreePoint>) -> i32 { unimplemented!() }
pub fn elision_<T>(key: Option<Box<T>>) { unimplemented!() }
pub fn reset_node_<T>(tree: &Quadtree<T>, node: Option<&mut QuadtreeNode<T>>) { unimplemented!() }
pub fn get_quadrant_<'a, T>(root: Option<&'a mut QuadtreeNode<T>>, point: Option<&QuadtreePoint>) -> Option<&'a mut QuadtreeNode<T>> { unimplemented!() }
pub fn split_node_<T>(tree: &Quadtree<T>, node: Option<&mut QuadtreeNode<T>>) -> i32 { unimplemented!() }
pub fn find_<'a, T>(node: Option<&'a mut QuadtreeNode<T>>, x: f64, y: f64) -> Option<&'a QuadtreePoint> { unimplemented!() }
pub fn insert_<T>(tree: &Quadtree<T>, root: Option<&mut QuadtreeNode<T>>, point: Option<Box<QuadtreePoint>>, key: Option<Box<T>>) -> i32 { unimplemented!() }
pub fn quadtree_new<T>(minx: f64, miny: f64, maxx: f64, maxy: f64) -> Option<Box<Quadtree<T>>> { unimplemented!() }
pub fn quadtree_insert<T>(tree: &mut Quadtree<T>, x: f64, y: f64, key: Option<Box<T>>) -> i32 { unimplemented!() }
pub fn quadtree_search<'a, T>(tree: &'a mut Quadtree<T>, x: f64, y: f64) -> Option<&'a QuadtreePoint> { unimplemented!() }
pub fn quadtree_free<T>(tree: Box<Quadtree<T>>) { unimplemented!() }
pub fn quadtree_walk<T>(root: &mut QuadtreeNode<T>, descent: &mut dyn FnMut(&mut QuadtreeNode<T>), ascent: &mut dyn FnMut(&mut QuadtreeNode<T>)) { unimplemented!() }
