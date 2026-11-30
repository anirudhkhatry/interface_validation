#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn fs_open(path: &str, flags: &str) -> Option<std::fs::File> { unimplemented!() }
pub fn fs_close(file: std::fs::File) -> i32 { unimplemented!() }
pub fn fs_size(path: &str) -> usize { unimplemented!() }
pub fn fs_fnwrite(file: &mut std::fs::File, buffer: &[u8], len: usize) -> i32 { unimplemented!() }
pub fn fs_nwrite(path: &str, buffer: &[u8], len: usize) -> i32 { unimplemented!() }
pub fn fs_write(path: &str, buffer: &str) -> i32 { unimplemented!() }
pub fn fs_exists(path: &str) -> i32 { unimplemented!() }
pub fn fs_error(prefix: &str) { unimplemented!() }
pub fn fs_rename(from: &str, to: &str) -> i32 { unimplemented!() }
pub fn fs_stat(path: &str) -> Option<Box<std::fs::Metadata>> { unimplemented!() }
pub fn fs_fstat(file: Option<&std::fs::File>) -> Option<Box<std::fs::Metadata>> { unimplemented!() }
pub fn fs_lstat(path: &str) -> Option<Box<std::fs::Metadata>> { unimplemented!() }
pub fn fs_ftruncate(file: &std::fs::File, len: i32) -> i32 { unimplemented!() }
pub fn fs_truncate(path: &str, len: i32) -> i32 { unimplemented!() }
pub fn fs_chown(path: &str, uid: i32, gid: i32) -> i32 { unimplemented!() }
pub fn fs_fchown(file: &std::fs::File, uid: i32, gid: i32) -> i32 { unimplemented!() }
pub fn fs_fsize(file: &mut std::fs::File) -> usize { unimplemented!() }
pub fn fs_lchown(path: &str, uid: i32, gid: i32) -> i32 { unimplemented!() }
pub fn fs_read(path: &str) -> Option<Vec<u8>> { unimplemented!() }
pub fn fs_nread(path: &str, len: usize) -> Option<Vec<u8>> { unimplemented!() }
pub fn fs_fread(file: &mut std::fs::File) -> Vec<u8> { unimplemented!() }
pub fn fs_fnread(file: &mut std::fs::File, len: usize) -> Vec<u8> { unimplemented!() }
pub fn fs_fwrite(file: &mut std::fs::File, buffer: &str) -> i32 { unimplemented!() }
pub fn fs_mkdir(path: &str, mode: i32) -> i32 { unimplemented!() }
pub fn fs_rmdir(path: &str) -> i32 { unimplemented!() }
