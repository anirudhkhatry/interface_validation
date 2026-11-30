#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct mdb_options_t { _opaque: () }
pub struct MdbStatus<'a> {
    pub code: u8,
    pub desc: Option<&'a i8>,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn mdb_status<'a>(code: u8, desc: Option<&'a i8>) -> MdbStatus<'a> { unimplemented!() }
pub fn mdb_hash(key: &[i8]) -> u32 { unimplemented!() }
pub fn mdb_open<T>(handle: &mut Option<Box<T>>, db_path: &[i8]) -> MdbStatus<'static> { unimplemented!() }
pub fn mdb_create<T>(handle: &mut Option<Box<T>>, options: mdb_options_t) -> MdbStatus<'static> { unimplemented!() }
pub fn mdb_close<T>(handle: Box<T>) { unimplemented!() }
pub fn mdb_read<T>(handle: &mut T, key: &[i8], buf: &mut [i8], bufsiz: usize) -> MdbStatus<'static> { unimplemented!() }
pub fn mdb_write<T>(handle: &mut T, key: &[i8], value: &[i8]) -> MdbStatus<'static> { unimplemented!() }
pub fn mdb_delete<T>(handle: &mut T, key: &[i8]) -> MdbStatus<'static> { unimplemented!() }
pub fn mdb_get_options<T>(handle: &T) -> mdb_options_t { unimplemented!() }
pub fn mdb_index_size<T>(handle: &mut Option<Box<T>>) -> usize { unimplemented!() }
pub fn mdb_data_size<T>(handle: &mut Option<Box<T>>) -> usize { unimplemented!() }
