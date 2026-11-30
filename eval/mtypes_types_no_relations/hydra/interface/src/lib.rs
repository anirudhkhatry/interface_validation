#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Command<'a> {
    pub key: u8,
    pub name: Option<&'a [u8]>,
    pub command: Option<&'a [u8]>,
    pub children: Option<Rc<RefCell<Command<'a>>>>,
    pub next: Option<Rc<RefCell<Command<'a>>>>,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn ReadField<'a>(file: &mut &'a mut [u8], field: &[u8]) -> &'a mut [u8] { unimplemented!() }
pub fn ReadUntilEOL<'a>(file: &mut &'a mut [u8]) -> &'a mut [u8] { unimplemented!() }
pub fn NewCommand<'a>(key: u8, name: Option<&'a [u8]>, command: Option<&'a [u8]>) -> Rc<RefCell<Command<'a>>> { unimplemented!() }
pub fn CommandRun<'a>(c: Option<Rc<RefCell<Command<'a>>>>) -> i32 { unimplemented!() }
pub fn CommandAddChild<'a>(c: Rc<RefCell<Command<'a>>>, child: Rc<RefCell<Command<'a>>>) { unimplemented!() }
pub fn FindCommand<'a>(c: Rc<RefCell<Command<'a>>>, key: u8) -> Option<Rc<RefCell<Command<'a>>>> { unimplemented!() }
pub fn TreeAddCommand<'a>(tree: Rc<RefCell<Command<'a>>>, keys: &[u8], name: Option<&'a [u8]>, command: Option<&'a [u8]>) { unimplemented!() }
pub fn PrintCommand<'a>(c: Rc<RefCell<Command<'a>>>) -> i32 { unimplemented!() }
pub fn getch() -> u8 { unimplemented!() }
pub fn ReadFile(file: &[u8]) -> Vec<u8> { unimplemented!() }
pub fn ReadLine<'a>(c: Rc<RefCell<Command<'a>>>, file: &mut &'a mut [u8]) { unimplemented!() }
pub fn ClearLines(count: i32) { unimplemented!() }
pub fn LoadFile<'a>(c: Rc<RefCell<Command<'a>>>, file: &[u8]) { unimplemented!() }
pub fn Start<'a>(c: Option<Rc<RefCell<Command<'a>>>>) { unimplemented!() }
