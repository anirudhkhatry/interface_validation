#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct XoptOption<'a, T> {
    pub longArg: Option<&'a str>,
    pub shortArg: u8,
    pub offset: usize,
    pub callback: Option<fn(Option<&str>, &mut T, &XoptOption<'a, T>, bool, &mut Option<&'static str>)>,
    pub options: i64,
    pub argDescrip: Option<&'a str>,
    pub descrip: Option<&'a str>,
    pub _p: core::marker::PhantomData<(&'a (), T,)>,
}
pub struct XoptAutohelpOptions<'a> {
    pub usage: Option<&'a str>,
    pub prefix: Option<&'a str>,
    pub suffix: Option<&'a str>,
    pub spacer: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn getnumsep(digits: i32) -> i32 { unimplemented!() }
pub fn xopt_context<'a, C, T>(name: &'a str, options: &'a [XoptOption<'a, T>], flags: i64, err: &mut Option<&'static str>) -> Option<Box<C>> { unimplemented!() }
pub fn xopt_parse<'a, C, T>(ctx: &mut C, argc: i32, argv: &[&'a str], data: &mut T, extras: &mut Option<Vec<&'a str>>, err: &mut Option<&'static str>) -> i32 { unimplemented!() }
pub fn xopt_autohelp<C, W>(ctx: &mut C, stream: Option<&mut W>, options: Option<&XoptAutohelpOptions<'_>>, err: &mut Option<&'static str>) { unimplemented!() }
