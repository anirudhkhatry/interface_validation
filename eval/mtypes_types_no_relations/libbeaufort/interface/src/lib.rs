#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn ssize_tableau(str: &[u8]) -> usize { unimplemented!() }
pub fn beaufort_tableau(alpha: &[u8]) -> Option<Vec<Vec<u8>>> { unimplemented!() }
pub fn ssize_encrypt(str: &[u8]) -> usize { unimplemented!() }
pub fn beaufort_encrypt(src: &[u8], key: &[u8], mat: Option<&[&[u8]]>) -> Option<Vec<u8>> { unimplemented!() }
pub fn ssize_decrypt(str: &[u8]) -> usize { unimplemented!() }
pub fn beaufort_decrypt(src: &[u8], key: &[u8], mat: Option<&[&[u8]]>) -> Option<Vec<u8>> { unimplemented!() }
pub fn beaufort_encrypt_default(src: &[u8], key: &[u8]) -> Option<Vec<u8>> { unimplemented!() }
pub fn beaufort_decrypt_default(src: &[u8], key: &[u8]) -> Option<Vec<u8>> { unimplemented!() }
