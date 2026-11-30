#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Buffer {
    pub data: Vec<i8>,
    pub rindex: usize,
    pub len: usize,
}
pub struct CompileProcess {
}
pub struct LexProcess<T> {
    pub _p: core::marker::PhantomData<(T,)>,
}
pub struct LexProcessFunctions<T> {
    pub _p: core::marker::PhantomData<(T,)>,
}
pub struct Token {
}
pub struct Node {
}
pub struct Vector<T> {
    pub _p: core::marker::PhantomData<(T,)>,
}
pub fn buffer_read(buffer: &mut Buffer) -> i8 { unimplemented!() }
pub fn buffer_peek(buffer: &Buffer) -> i8 { unimplemented!() }
pub fn compile_file(filename: &str, out_filename: Option<&str>, flags: i32) -> i32 { unimplemented!() }
pub fn compile_process_create(filename: &str, filename_out: Option<&str>, flags: i32) -> Option<Rc<RefCell<CompileProcess>>> { unimplemented!() }
pub fn compile_process_next_char<T>(lex_process: &mut LexProcess<T>) -> i8 { unimplemented!() }
pub fn compile_process_peek_char<T>(lex_process: &mut LexProcess<T>) -> i8 { unimplemented!() }
pub fn compile_process_push_char<T>(lex_process: &mut LexProcess<T>, c: i8) { unimplemented!() }
pub fn compiler_error(compiler: &CompileProcess, msg: &str) { unimplemented!() }
pub fn compiler_warning(compiler: &CompileProcess, msg: &str) { unimplemented!() }
pub fn lex_process_create<T>(compiler: Rc<RefCell<CompileProcess>>, functions: Rc<LexProcessFunctions<T>>, private: Option<Box<T>>) -> Box<LexProcess<T>> { unimplemented!() }
pub fn lex_process_free<T>(process: Box<LexProcess<T>>) { unimplemented!() }
pub fn lex_process_private<T>(process: &mut LexProcess<T>) -> Option<&mut T> { unimplemented!() }
pub fn lex_process_tokens<T>(process: &mut LexProcess<T>) -> &mut Vector<Token> { unimplemented!() }
pub fn lex<T>(process: &mut LexProcess<T>) -> i32 { unimplemented!() }
pub fn token_is_keyword(token: &mut Token, value: &str) -> bool { unimplemented!() }
pub fn tokens_build_for_string(compiler: Rc<RefCell<CompileProcess>>, str: &str) -> Option<Box<LexProcess<Buffer>>> { unimplemented!() }
pub fn parse(process: &mut CompileProcess) -> i32 { unimplemented!() }
pub fn token_is_symbol(token: &Token, c: i8) -> bool { unimplemented!() }
pub fn token_is_nl_or_comment_or_newline_separator(token: &Token) -> bool { unimplemented!() }
pub fn node_pop() -> Rc<RefCell<Node>> { unimplemented!() }
pub fn node_peek() -> Rc<RefCell<Node>> { unimplemented!() }
pub fn node_peek_or_null() -> Option<Rc<RefCell<Node>>> { unimplemented!() }
pub fn node_push(node: Rc<RefCell<Node>>) { unimplemented!() }
pub fn node_set_vector(vec: Rc<RefCell<Vector<Rc<RefCell<Node>>>>>, root_vec: Rc<RefCell<Vector<Rc<RefCell<Node>>>>>) { unimplemented!() }
pub fn node_create(_node: &Node) -> Rc<RefCell<Node>> { unimplemented!() }
pub fn buffer_create() -> Buffer { unimplemented!() }
pub fn buffer_extend(buffer: &mut Buffer, size: usize) { unimplemented!() }
pub fn buffer_printf(buffer: &mut Buffer, fmt: &str) { unimplemented!() }
pub fn buffer_printf_no_terminator(buffer: &mut Buffer, fmt: &str) { unimplemented!() }
pub fn buffer_write(buffer: &mut Buffer, c: i8) { unimplemented!() }
pub fn buffer_ptr(buffer: &mut Buffer) -> &mut [i8] { unimplemented!() }
pub fn buffer_free(buffer: Buffer) { unimplemented!() }
pub fn vector_create<T>() -> Vector<T> { unimplemented!() }
pub fn vector_free<T>(vector: Vector<T>) { unimplemented!() }
pub fn vector_at<T>(vector: &mut Vector<T>, index: usize) -> &mut T { unimplemented!() }
pub fn vector_peek_ptr_at<T>(vector: &Vector<Rc<RefCell<T>>>, index: i32) -> Option<Rc<RefCell<T>>> { unimplemented!() }
pub fn vector_peek_no_increment<T>(vector: &mut Vector<T>) -> Option<&mut T> { unimplemented!() }
pub fn vector_peek<T>(vector: &mut Vector<T>) -> Option<&mut T> { unimplemented!() }
pub fn vector_peek_at<T>(vector: &mut Vector<T>, index: i32) -> Option<&mut T> { unimplemented!() }
pub fn vector_set_flag<T>(vector: &mut Vector<T>, flag: i32) { unimplemented!() }
pub fn vector_unset_flag<T>(vector: &mut Vector<T>, flag: i32) { unimplemented!() }
pub fn vector_pop_last_peek<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_peek_ptr<T>(vector: &mut Vector<Rc<RefCell<T>>>) -> Option<Rc<RefCell<T>>> { unimplemented!() }
pub fn vector_set_peek_pointer<T>(vector: &mut Vector<T>, index: i32) { unimplemented!() }
pub fn vector_set_peek_pointer_end<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_push<T>(vector: &mut Vector<T>, elem: &T) { unimplemented!() }
pub fn vector_push_at<T>(vector: &mut Vector<T>, index: usize, ptr: &T) { unimplemented!() }
pub fn vector_pop<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_peek_pop<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_back<T>(vector: &mut Vector<T>) -> &mut T { unimplemented!() }
pub fn vector_back_or_null<T>(vector: &mut Vector<T>) -> Option<&mut T> { unimplemented!() }
pub fn vector_back_ptr<T>(vector: &Vector<Rc<RefCell<T>>>) -> Rc<RefCell<T>> { unimplemented!() }
pub fn vector_back_ptr_or_null<T>(vector: &Vector<Rc<RefCell<T>>>) -> Option<Rc<RefCell<T>>> { unimplemented!() }
pub fn vector_string(vec: &Vector<i8>) -> &[i8] { unimplemented!() }
pub fn vector_empty<T>(vector: &Vector<T>) -> bool { unimplemented!() }
pub fn vector_clear<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_count<T>(vector: &Vector<T>) -> usize { unimplemented!() }
pub fn vector_fread<T>(vector: &mut Vector<T>, amount: i32, fp: &mut std::fs::File) -> i32 { unimplemented!() }
pub fn vector_data_ptr<T>(vector: &mut Vector<T>) -> &mut [T] { unimplemented!() }
pub fn vector_insert<T>(vector_dst: &mut Vector<T>, vector_src: &Vector<T>, dst_index: usize) -> i32 { unimplemented!() }
pub fn vector_pop_at_data_address<T>(vector: &mut Vector<T>, address: &T) -> usize { unimplemented!() }
pub fn vector_pop_value<T>(vector: &mut Vector<Rc<RefCell<T>>>, val: Rc<RefCell<T>>) -> i32 { unimplemented!() }
pub fn vector_pop_at<T>(vector: &mut Vector<T>, index: usize) { unimplemented!() }
pub fn vector_peek_back<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_current_index<T>(vector: &Vector<T>) -> usize { unimplemented!() }
pub fn vector_save<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_restore<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_save_purge<T>(vector: &mut Vector<T>) { unimplemented!() }
pub fn vector_element_size<T>(vector: &Vector<T>) -> usize { unimplemented!() }
pub fn vector_clone<T>(vector: &Vector<T>) -> Vector<T> { unimplemented!() }
