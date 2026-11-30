#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Val {
}
pub struct Rec {
}
pub struct Tsp {
}
pub fn frac_reduce(num: &mut i32, den: &mut i32) { unimplemented!() }
pub fn esc_char(c: i8) -> i8 { unimplemented!() }
pub fn tsp_type_str(t: i32) -> Option<String> { unimplemented!() }
pub fn tsp_lstlen(v: Option<Rc<RefCell<Val>>>) -> i32 { unimplemented!() }
pub fn mk_int(i: i32) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_dec(d: f64) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_rat(num: i32, den: i32) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_str(st: Option<Rc<RefCell<Tsp>>>, s: Option<String>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_sym(st: Option<Rc<RefCell<Tsp>>>, s: Option<String>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_prim(t: i32, prim: Option<fn(Option<Rc<RefCell<Tsp>>>, Option<Rc<RefCell<Rec>>>, Option<Rc<RefCell<Val>>>) -> Option<Rc<RefCell<Val>>>>, name: Option<String>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_func(t: i32, name: Option<String>, args: Option<Rc<RefCell<Val>>>, body: Option<Rc<RefCell<Val>>>, env: Option<Rc<RefCell<Rec>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_rec(st: Option<Rc<RefCell<Tsp>>>, env: Option<Rc<RefCell<Rec>>>, assoc: Option<Rc<RefCell<Val>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_pair(a: Option<Rc<RefCell<Val>>>, b: Option<Rc<RefCell<Val>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn mk_list(st: Option<Rc<RefCell<Tsp>>>, n: i32) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn read_pair(st: Option<Rc<RefCell<Tsp>>>, endchar: i8) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn tisp_read_sexpr(st: Option<Rc<RefCell<Tsp>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn tisp_read(st: Option<Rc<RefCell<Tsp>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn tisp_read_sugar(st: Option<Rc<RefCell<Tsp>>>, v: Option<Rc<RefCell<Val>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn tisp_read_line(st: Option<Rc<RefCell<Tsp>>>, level: i32) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn tisp_eval_list(st: Option<Rc<RefCell<Tsp>>>, env: Option<Rc<RefCell<Rec>>>, v: Option<Rc<RefCell<Val>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn tisp_eval_body(st: Option<Rc<RefCell<Tsp>>>, env: Option<Rc<RefCell<Rec>>>, v: Option<Rc<RefCell<Val>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn tisp_eval(st: Option<Rc<RefCell<Tsp>>>, env: Option<Rc<RefCell<Rec>>>, v: Option<Rc<RefCell<Val>>>) -> Option<Rc<RefCell<Val>>> { unimplemented!() }
pub fn tisp_print<T>(f: Option<&mut T>, v: Option<Rc<RefCell<Val>>>) { unimplemented!() }
pub fn tisp_env_add(st: Option<Rc<RefCell<Tsp>>>, key: Option<String>, v: Option<Rc<RefCell<Val>>>) { unimplemented!() }
pub fn tisp_env_init(cap: usize) -> Option<Rc<RefCell<Tsp>>> { unimplemented!() }
pub fn tisp_env_lib(st: Option<Rc<RefCell<Tsp>>>, lib: Option<String>) { unimplemented!() }
pub fn tib_env_core(arg1: Option<Rc<RefCell<Tsp>>>) { unimplemented!() }
pub fn tib_env_string(arg1: Option<Rc<RefCell<Tsp>>>) { unimplemented!() }
pub fn tib_env_math(arg1: Option<Rc<RefCell<Tsp>>>) { unimplemented!() }
pub fn tib_env_io(arg1: Option<Rc<RefCell<Tsp>>>) { unimplemented!() }
pub fn tib_env_os(arg1: Option<Rc<RefCell<Tsp>>>) { unimplemented!() }
