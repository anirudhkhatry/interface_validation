#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Command {
    pub args: Option<Vec<Option<String>>>,
    pub pipe_args: Option<Vec<Option<String>>>,
    pub redirect_file_name: Option<String>,
}
pub struct Str {
    pub items: Option<Vec<u8>>,
    pub position: usize,
    pub bufsize: usize,
}
pub struct ArgList {
    pub items: Option<Vec<Option<String>>>,
    pub position: usize,
    pub bufsize: usize,
}
pub fn xmalloc(size: usize) -> Vec<u8> { unimplemented!() }
pub fn bhshell_read_line() -> String { unimplemented!() }
pub fn bhshell_parse(line: &str) -> Option<Box<Command>> { unimplemented!() }
pub fn destroy_command(cmd: Box<Command>) { unimplemented!() }
pub fn new_command() -> Box<Command> { unimplemented!() }
pub fn bhshell_loop() { unimplemented!() }
pub fn bhshell_execute(cmd: &Command) -> i32 { unimplemented!() }
pub fn bhshell_launch(cmd: &Command) -> i32 { unimplemented!() }
pub fn bhshell_cd(args: &[Option<String>]) -> i32 { unimplemented!() }
pub fn bhshell_help(args: &[Option<String>]) -> i32 { unimplemented!() }
pub fn bhshell_exit(args: &[Option<String>]) -> i32 { unimplemented!() }
pub fn bhshell_num_builtins() -> i32 { unimplemented!() }
pub fn write_to_redirect(redirect_fd: &[i32], cmd: &Command) { unimplemented!() }
pub fn xrealloc(ptr: Option<Vec<u8>>, size: usize) -> Vec<u8> { unimplemented!() }
pub fn get_string(s: &mut Str) -> String { unimplemented!() }
pub fn get_args(l: &mut ArgList) -> Option<Vec<Option<String>>> { unimplemented!() }
pub fn destroy_args(args: Option<Vec<Option<String>>>) { unimplemented!() }
