#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct AstNodeUnion { _opaque: () }
pub struct AstNode {
    pub r#type: i32,
    pub node: AstNodeUnion,
}
pub struct LambdaExpression {
    pub parameter: String,
    pub r#type: Option<String>,
    pub body: Option<Box<AstNode>>,
}
pub struct Application {
    pub function: Option<Box<AstNode>>,
    pub argument: Option<Box<AstNode>>,
}
pub struct Variable {
    pub name: String,
    pub r#type: Option<String>,
}
pub struct HashNode {
    pub key: String,
    pub value: Option<Box<AstNode>>,
    pub next: Option<Box<HashNode>>,
}
pub struct HashTable {
    pub table: [Option<Box<HashNode>>; 2000],
}
pub fn parse_token(token: char) -> i32 { unimplemented!() }
pub fn is_variable(token: char) -> bool { unimplemented!() }
pub fn is_uppercase(c: char) -> bool { unimplemented!() }
pub fn set_verbose(verbose: bool) { unimplemented!() }
pub fn print_ast_verbose(n: Option<&AstNode>) { unimplemented!() }
pub fn print_verbose(format: &str) { unimplemented!() }
pub fn error(msg: &str, file: &str, line: i32, func: &str) { unimplemented!() }
pub fn format(fmt: &str) -> String { unimplemented!() }
pub fn append_to_buffer(buffer: &mut String, buffer_size: &mut usize, length: &mut usize, str: &str) { unimplemented!() }
pub fn append_ast_to_buffer(buffer: &mut String, buffer_size: &mut usize, length: &mut usize, node: Option<&AstNode>) { unimplemented!() }
pub fn ast_to_string(node: Option<&AstNode>) -> String { unimplemented!() }
pub fn hash(key: &str) -> u32 { unimplemented!() }
pub fn insert(hashTable: &mut HashTable, key: &str, value: Option<Box<AstNode>>) { unimplemented!() }
pub fn table_exists(hashTable: &HashTable, key: &str) -> bool { unimplemented!() }
pub fn search<'a>(hashTable: &'a HashTable, key: Option<&str>) -> Option<&'a AstNode> { unimplemented!() }
pub fn delete_c(hashTable: &mut HashTable, key: &str) { unimplemented!() }
pub fn createHashTable() -> Box<HashTable> { unimplemented!() }
pub fn destroyHashTable(hashTable: Box<HashTable>) { unimplemented!() }
pub fn p_print_token(token: i32) { unimplemented!() }
pub fn p_print_astNode_type(n: &AstNode) { unimplemented!() }
pub fn print_ast(node: Option<&AstNode>) { unimplemented!() }
pub fn peek(r#in: &mut std::io::BufReader<std::fs::File>) -> char { unimplemented!() }
pub fn peek_print(r#in: &mut std::io::BufReader<std::fs::File>, n: i32) { unimplemented!() }
pub fn consume(t: i32, r#in: &mut std::io::BufReader<std::fs::File>, expected: &str) { unimplemented!() }
pub fn create_variable(name: String, r#type: Option<String>) -> Box<AstNode> { unimplemented!() }
pub fn create_application(function: Option<Box<AstNode>>, argument: Option<Box<AstNode>>) -> Box<AstNode> { unimplemented!() }
pub fn create_lambda(variable: String, body: Option<Box<AstNode>>, r#type: Option<String>) -> Box<AstNode> { unimplemented!() }
pub fn alpha_convert(old: &str) -> String { unimplemented!() }
pub fn is_used(table: &HashTable, variable: &str) -> bool { unimplemented!() }
pub fn parse_space_chars(r#in: &mut std::io::BufReader<std::fs::File>) { unimplemented!() }
pub fn parse_lambda(table: &mut HashTable, r#in: &mut std::io::BufReader<std::fs::File>) -> Box<AstNode> { unimplemented!() }
pub fn parse_expression(table: &mut HashTable, r#in: &mut std::io::BufReader<std::fs::File>) -> Option<Box<AstNode>> { unimplemented!() }
pub fn parse_import(table: &mut HashTable, r#in: &mut std::io::BufReader<std::fs::File>) { unimplemented!() }
pub fn parse_definition(table: &mut HashTable, r#in: &mut std::io::BufReader<std::fs::File>) { unimplemented!() }
pub fn parse_type_definition(types_table: &mut HashTable, r#in: &mut std::io::BufReader<std::fs::File>) { unimplemented!() }
pub fn parse_type(types_table: &HashTable, r#in: &mut std::io::BufReader<std::fs::File>) -> String { unimplemented!() }
pub fn parse_variable(r#in: &mut std::io::BufReader<std::fs::File>) -> String { unimplemented!() }
pub fn expect(expected: &str, received: char) { unimplemented!() }
pub fn free_ast(node: Option<Box<AstNode>>) { unimplemented!() }
