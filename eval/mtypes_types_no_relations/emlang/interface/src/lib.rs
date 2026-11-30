#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct DataValue { _opaque: () }
pub struct Em { _opaque: () }
pub struct Env<'l0> { _opaque: core::marker::PhantomData<(&'l0 (),)> }
pub struct Parser<'l0> { _opaque: core::marker::PhantomData<(&'l0 (),)> }
pub struct ParserResult<'l0> { _opaque: core::marker::PhantomData<(&'l0 (),)> }
pub struct Program { _opaque: () }
pub struct RuntimeResult<'l0> { _opaque: core::marker::PhantomData<(&'l0 (),)> }
pub struct DataFlat {
    pub int_: i64,
    pub str: Option<std::rc::Rc<Vec<u8>>>,
}
pub struct Data {
    pub r#type: i32,
    pub r#as: DataValue,
}
pub struct PopFlat {
    pub status: i32,
    pub r#type: i32,
    pub int_: i64,
    pub str_tok: usize,
}
pub struct Popped {
    pub str: Option<std::rc::Rc<Vec<u8>>>,
    pub marked: bool,
}
pub struct StackFlat {
    pub types: Vec<i32>,
    pub ints: Vec<i64>,
    pub strs: Vec<usize>,
    pub cap: usize,
    pub size: usize,
    pub popped_strs: Vec<usize>,
    pub popped_marked: Vec<u8>,
    pub popped_cap: usize,
    pub popped_size: usize,
}
pub struct Stack {
    pub buf: Vec<Data>,
    pub cap: usize,
    pub size: usize,
    pub popped: Vec<Popped>,
    pub popped_cap: usize,
    pub popped_size: usize,
}
pub fn strcpy_to_heap(str: &[u8]) -> Option<std::rc::Rc<Vec<u8>>> { unimplemented!() }
pub fn data_type_to_cstr(r#type: i32) -> &'static str { unimplemented!() }
pub fn data_fprintf(data: &Data, file: &mut dyn std::io::Write) { unimplemented!() }
pub fn data_new(r#type: i32) -> Data { unimplemented!() }
pub fn data_new_int(val: i64) -> Data { unimplemented!() }
pub fn data_new_str(val: std::rc::Rc<Vec<u8>>) -> Data { unimplemented!() }
pub fn stack_new(cap: usize, popped_cap: usize) -> Stack { unimplemented!() }
pub fn stack_add_popped(stack: &mut Stack, str: Option<std::rc::Rc<Vec<u8>>>) { unimplemented!() }
pub fn stack_destroy(stack: &mut Stack) { unimplemented!() }
pub fn stack_push(stack: &mut Stack, data: Data) { unimplemented!() }
pub fn stack_pop(stack: &mut Stack, ret: Option<&mut Data>) -> i32 { unimplemented!() }
pub fn stack_dup(stack: &mut Stack, off: usize) -> i32 { unimplemented!() }
pub fn stack_swap(stack: &mut Stack, off: usize) -> i32 { unimplemented!() }
pub fn stack_shrink_to(stack: &mut Stack, size: usize) { unimplemented!() }
pub fn stack_clear(stack: &mut Stack) { unimplemented!() }
pub fn stack_gc(stack: &mut Stack) { unimplemented!() }
pub fn df_out(d: Data) -> DataFlat { unimplemented!() }
pub fn data_new_w(r#type: i32) -> DataFlat { unimplemented!() }
pub fn data_new_int_w(val: i64) -> DataFlat { unimplemented!() }
pub fn data_new_str_w(val: std::rc::Rc<Vec<u8>>) -> DataFlat { unimplemented!() }
pub fn sf_in(f: &StackFlat) -> Stack { unimplemented!() }
pub fn sf_out(f: &mut StackFlat, s: &Stack) { unimplemented!() }
pub fn stack_dup_w(f: &mut StackFlat, off: usize) -> i32 { unimplemented!() }
pub fn stack_swap_w(f: &mut StackFlat, off: usize) -> i32 { unimplemented!() }
pub fn stack_pop_w(f: &mut StackFlat) -> PopFlat { unimplemented!() }
pub fn em_type_to_cstr(r#type: i32) -> &'static str { unimplemented!() }
pub fn em_new(r#type: i32) -> Em { unimplemented!() }
pub fn em_new_with_data(r#type: i32, data: Data) -> Em { unimplemented!() }
pub fn em_fprintf(em: &Em, file: &mut dyn std::io::Write) { unimplemented!() }
pub fn program_new(cap: usize) -> Program { unimplemented!() }
pub fn program_destroy(prog: &mut Program) { unimplemented!() }
pub fn program_push(prog: &mut Program, em: Em) { unimplemented!() }
pub fn runtime_err_to_cstr(err: i32) -> &'static str { unimplemented!() }
pub fn runtime_result_ok<'a>(ex: i64) -> RuntimeResult<'a> { unimplemented!() }
pub fn runtime_result_err<'a>(err: i32, em: &'a Em) -> RuntimeResult<'a> { unimplemented!() }
pub fn env_new<'a>(stack_cap: usize, popped_cap: usize) -> Box<Env<'a>> { unimplemented!() }
pub fn env_destroy<'a>(e: Box<Env<'a>>) { unimplemented!() }
pub fn env_run<'a>(e: &mut Env<'a>, prog: &'a mut Program) -> RuntimeResult<'a> { unimplemented!() }
pub fn parser_err_to_cstr(err: i32) -> &'static str { unimplemented!() }
pub fn parser_ok<'a>() -> ParserResult<'a> { unimplemented!() }
pub fn parser_err<'a>(err: i32, path: Option<&'a str>, row: usize, col: usize) -> ParserResult<'a> { unimplemented!() }
pub fn parser_new<'a>(prog_cap: usize) -> Box<Parser<'a>> { unimplemented!() }
pub fn parser_destroy<'a>(p: Box<Parser<'a>>) { unimplemented!() }
pub fn parser_load_mem<'a>(p: &mut Parser<'a>, r#in: &'a [u8]) { unimplemented!() }
pub fn parser_load_file<'a>(p: &mut Parser<'a>, path: &'a str) -> i32 { unimplemented!() }
pub fn parser_parse<'a>(p: &mut Parser<'a>) -> ParserResult<'a> { unimplemented!() }
