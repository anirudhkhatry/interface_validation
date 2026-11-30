#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct CircBuf<T> {
    pub start: usize,
    pub n: usize,
    pub size: usize,
    pub mask: usize,
    pub b: Vec<T>,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub fn gca_roundup32(x: u32) -> u32 { unimplemented!() }
pub fn gca_roundup64(x: usize) -> usize { unimplemented!() }
pub fn gca_calc_GCD(a: u32, b: u32) -> u32 { unimplemented!() }
pub fn gca_capacity<T>(ptr: Option<Vec<T>>, size: &mut usize, new_size: usize) -> Option<Vec<T>> { unimplemented!() }
pub fn gca_cmp_char(aa: &i8, bb: &i8) -> i32 { unimplemented!() }
pub fn gca_cmp2_char<A>(aa: &i8, bb: &i8, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_int(aa: &i32, bb: &i32) -> i32 { unimplemented!() }
pub fn gca_cmp2_int<A>(aa: &i32, bb: &i32, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_long(aa: &i64, bb: &i64) -> i32 { unimplemented!() }
pub fn gca_cmp2_long<A>(aa: &i64, bb: &i64, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_float(aa: &f32, bb: &f32) -> i32 { unimplemented!() }
pub fn gca_cmp2_float<A>(aa: &f32, bb: &f32, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_double(aa: &f64, bb: &f64) -> i32 { unimplemented!() }
pub fn gca_cmp2_double<A>(aa: &f64, bb: &f64, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_int8(aa: &i8, bb: &i8) -> i32 { unimplemented!() }
pub fn gca_cmp2_int8<A>(aa: &i8, bb: &i8, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_int16(aa: &i16, bb: &i16) -> i32 { unimplemented!() }
pub fn gca_cmp2_int16<A>(aa: &i16, bb: &i16, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_int32(aa: &i32, bb: &i32) -> i32 { unimplemented!() }
pub fn gca_cmp2_int32<A>(aa: &i32, bb: &i32, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_int64(aa: &i64, bb: &i64) -> i32 { unimplemented!() }
pub fn gca_cmp2_int64<A>(aa: &i64, bb: &i64, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_uint8(aa: &u8, bb: &u8) -> i32 { unimplemented!() }
pub fn gca_cmp2_uint8<A>(aa: &u8, bb: &u8, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_uint16(aa: &u16, bb: &u16) -> i32 { unimplemented!() }
pub fn gca_cmp2_uint16<A>(aa: &u16, bb: &u16, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_uint32(aa: &u32, bb: &u32) -> i32 { unimplemented!() }
pub fn gca_cmp2_uint32<A>(aa: &u32, bb: &u32, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_uint64(aa: &usize, bb: &usize) -> i32 { unimplemented!() }
pub fn gca_cmp2_uint64<A>(aa: &usize, bb: &usize, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_size(aa: &usize, bb: &usize) -> i32 { unimplemented!() }
pub fn gca_cmp2_size<A>(aa: &usize, bb: &usize, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_ptr<T>(aa: &Option<&T>, bb: &Option<&T>) -> i32 { unimplemented!() }
pub fn gca_cmp2_ptr<T, A>(aa: &Option<&T>, bb: &Option<&T>, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_cmp_charptr(aa: &&std::ffi::CStr, bb: &&std::ffi::CStr) -> i32 { unimplemented!() }
pub fn gca_cmp2_charptr<A>(aa: &&std::ffi::CStr, bb: &&std::ffi::CStr, p: Option<&mut A>) -> i32 { unimplemented!() }
pub fn gca_search_char(aa: &i8, bb: &i8) -> i32 { unimplemented!() }
pub fn gca_search_int(aa: &i32, bb: &i32) -> i32 { unimplemented!() }
pub fn gca_search_long(aa: &i64, bb: &i64) -> i32 { unimplemented!() }
pub fn gca_search_float(aa: &f32, bb: &f32) -> i32 { unimplemented!() }
pub fn gca_search_double(aa: &f64, bb: &f64) -> i32 { unimplemented!() }
pub fn gca_search_int8(aa: &i8, bb: &i8) -> i32 { unimplemented!() }
pub fn gca_search_int16(aa: &i16, bb: &i16) -> i32 { unimplemented!() }
pub fn gca_search_int32(aa: &i32, bb: &i32) -> i32 { unimplemented!() }
pub fn gca_search_int64(aa: &i64, bb: &i64) -> i32 { unimplemented!() }
pub fn gca_search_uint8(aa: &u8, bb: &u8) -> i32 { unimplemented!() }
pub fn gca_search_uint16(aa: &u16, bb: &u16) -> i32 { unimplemented!() }
pub fn gca_search_uint32(aa: &u32, bb: &u32) -> i32 { unimplemented!() }
pub fn gca_search_uint64(aa: &usize, bb: &usize) -> i32 { unimplemented!() }
pub fn gca_search_size(aa: &usize, bb: &usize) -> i32 { unimplemented!() }
pub fn gca_search_ptr<T>(aa: &Option<&T>, bb: &Option<&T>) -> i32 { unimplemented!() }
pub fn gca_search_charptr(aa: &&std::ffi::CStr, bb: &&std::ffi::CStr) -> i32 { unimplemented!() }
pub fn gca_swapm<T>(aa: &mut [T], bb: &mut [T]) { unimplemented!() }
pub fn gca_isortr<T, A>(_ptr: &mut [T], n: usize, m: usize, compar: fn(&[T], &[T], Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
pub fn gca_isortf<T, A>(_ptr: &mut [T], n: usize, m: usize, compar: fn(&[T], &[T], Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
pub fn gca_imerge<T, A>(_ptr: &mut [T], n: usize, m: usize, compar: fn(&[T], &[T], Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
pub fn gca_is_sorted<T, A>(base: &[T], nel: usize, compar: fn(&[T], &[T], Option<&mut A>) -> i32, arg: Option<&mut A>) -> bool { unimplemented!() }
pub fn gca_is_rsorted<T, A>(base: &[T], nel: usize, compar: fn(&[T], &[T], Option<&mut A>) -> i32, arg: Option<&mut A>) -> bool { unimplemented!() }
pub fn gca_max<'a, T, A>(base: &'a [T], nel: usize, compar: fn(&[T], &[T], Option<&mut A>) -> i32, arg: Option<&mut A>) -> &'a [T] { unimplemented!() }
pub fn gca_min<'a, T, A>(base: &'a [T], nel: usize, compar: fn(&[T], &[T], Option<&mut A>) -> i32, arg: Option<&mut A>) -> &'a [T] { unimplemented!() }
pub fn roundup64(x: usize) -> usize { unimplemented!() }
pub fn circa_alloc<T>(l: &mut CircBuf<T>, size: usize) { unimplemented!() }
pub fn circa_dealloc<T>(l: &mut CircBuf<T>) { unimplemented!() }
pub fn circa_resize<T>(l: &mut CircBuf<T>, size: usize) { unimplemented!() }
pub fn circa_capacity<T>(l: &mut CircBuf<T>, size: usize) { unimplemented!() }
pub fn circa_push<T>(l: &mut CircBuf<T>) -> &mut T { unimplemented!() }
pub fn circa_pop<T>(l: &mut CircBuf<T>) -> &mut T { unimplemented!() }
pub fn circa_unshift<T>(l: &mut CircBuf<T>) -> &mut T { unimplemented!() }
pub fn circa_shift<T>(l: &mut CircBuf<T>) -> &mut T { unimplemented!() }
pub fn circa_norm<T>(l: &mut CircBuf<T>) { unimplemented!() }
pub fn gca_cycle_left<T>(_ptr: &mut [T], n: usize, shift: usize) { unimplemented!() }
pub fn gca_cycle_right<T>(_ptr: &mut [T], n: usize, shift: usize) { unimplemented!() }
pub fn gca_reverse<T>(_ptr: &mut [T], n: usize) { unimplemented!() }
pub fn gca_shuffle<T>(_ptr: &mut [T], n: usize) { unimplemented!() }
pub fn gca_sample<T>(base: &mut [T], n: usize, m: usize) { unimplemented!() }
pub fn gca_itr_reset(p: Option<Vec<usize>>, n: usize) -> Option<Vec<usize>> { unimplemented!() }
pub fn gca_itr_next<'a>(pp: &'a mut Option<Vec<usize>>, n: usize, init: Option<&[usize]>) -> Option<&'a mut [usize]> { unimplemented!() }
pub fn gca_bsearch<'a, T, A>(_ptr: &'a mut [T], n: usize, searchf: fn(&T, Option<&mut A>) -> i32, arg: Option<&mut A>) -> Option<&'a mut T> { unimplemented!() }
pub fn gca_lsearch<'a, T, A>(_ptr: &'a mut [T], n: usize, searchf: fn(&T, Option<&mut A>) -> i32, arg: Option<&mut A>) -> Option<&'a mut T> { unimplemented!() }
pub fn gca_qpart<T, A>(base: &mut [T], nel: usize, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) -> usize { unimplemented!() }
pub fn gca_qsort<T, A>(base: &mut [T], nel: usize, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
pub fn gca_qselect<'a, T, A>(base: &'a mut [T], nel: usize, kidx: usize, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) -> &'a mut T { unimplemented!() }
pub fn gca_heap_pushup<T, A>(heap: &mut [T], nel: usize, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
pub fn gca_heap_pushdwn<T, A>(heap: &mut [T], nel: usize, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
pub fn gca_heap_make<T, A>(base: &mut [T], nel: usize, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
pub fn gca_heap_sort<T, A>(heap: &mut [T], nel: usize, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
pub fn gca_median3<'a, T, A>(p0: &'a T, p1: &'a T, p2: &'a T, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) -> &'a T { unimplemented!() }
pub fn gca_median5<'a, T, A>(p0: &'a T, p1: &'a T, p2: &'a T, p3: &'a T, p4: &'a T, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) -> &'a T { unimplemented!() }
pub fn gca_merge<T, A>(_dst: &mut [T], ndst: usize, nsrc: usize, compar: fn(&T, &T, Option<&mut A>) -> i32, arg: Option<&mut A>) { unimplemented!() }
