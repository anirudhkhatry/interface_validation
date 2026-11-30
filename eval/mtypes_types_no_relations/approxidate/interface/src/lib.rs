#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Atm {
    pub tm_sec: i32,
    pub tm_min: i32,
    pub tm_hour: i32,
    pub tm_mday: i32,
    pub tm_mon: i32,
    pub tm_year: i32,
}
pub struct Tm {
    pub tm_sec: i32,
    pub tm_min: i32,
    pub tm_hour: i32,
    pub tm_mday: i32,
    pub tm_mon: i32,
    pub tm_year: i32,
}
pub fn tm_to_time_t(tm: &Atm) -> i64 { unimplemented!() }
pub fn is_date(year: i32, month: i32, day: i32, now_tm: Option<&Atm>, now: i64, tm: &mut Atm) -> i32 { unimplemented!() }
pub fn nodate(tm: &Tm) -> i32 { unimplemented!() }
pub fn date_pm(tm: &mut Atm, now: Option<&Atm>, num: &mut i32) { unimplemented!() }
pub fn date_am(tm: &mut Atm, now: Option<&Atm>, num: &mut i32) { unimplemented!() }
pub fn pending_number(tm: &mut Atm, num: &mut i32) { unimplemented!() }
pub fn approxidate<T>(date: &str, tv: &mut T) -> i32 { unimplemented!() }
pub fn approxidate_relative<T>(date: &str, tv: &mut T, relative_to: Option<&T>) -> i32 { unimplemented!() }
