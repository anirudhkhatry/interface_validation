#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct SignalValue { _opaque: () }
pub struct ExprNode {
    pub tok: Token,
    pub is_float: i32,
    pub history_index: i32,
    pub vector_index: i32,
    pub next: Option<Box<ExprNode>>,
}
pub struct MapperExpr {
    pub node: Option<Box<ExprNode>>,
    pub vector_size: i32,
    pub history_size: i32,
    pub history_pos: i32,
    pub input_history: Vec<SignalValue>,
    pub output_history: Vec<SignalValue>,
}
pub struct StackObj {
    pub r#type: i32,
}
pub struct Token {
    pub r#type: i32,
}
pub fn minf(x: f32, y: f32) -> f32 { unimplemented!() }
pub fn maxf(x: f32, y: f32) -> f32 { unimplemented!() }
pub fn pif() -> f32 { unimplemented!() }
pub fn function_lookup(s: &str, len: i32) -> i32 { unimplemented!() }
pub fn expr_lex<'a>(str: &mut &'a str, tok: &mut Token) -> i32 { unimplemented!() }
pub fn exprnode_new(tok: &Token, is_float: i32) -> Box<ExprNode> { unimplemented!() }
pub fn exprnode_free(e: Option<Box<ExprNode>>) { unimplemented!() }
pub fn mapper_expr_free(expr: Box<MapperExpr>) { unimplemented!() }
pub fn collapse_expr_to_left(plhs: &mut Option<Box<ExprNode>>, rhs: Box<ExprNode>, constant_folding: i32) { unimplemented!() }
pub fn mapper_expr_new_from_string(str: Option<&str>, input_is_float: i32, output_is_float: i32, vector_size: i32) -> Option<Box<MapperExpr>> { unimplemented!() }
pub fn trace_eval(s: &str) { unimplemented!() }
pub fn mapper_expr_evaluate(expr: &mut MapperExpr, input_vector: Option<&[SignalValue]>, output_vector: &mut SignalValue) -> i32 { unimplemented!() }
