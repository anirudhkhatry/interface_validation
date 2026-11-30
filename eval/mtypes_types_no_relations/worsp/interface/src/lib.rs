#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct ExpressionData { _opaque: () }
pub struct AllocatorContext {
    pub gc_less_mode: i32,
    pub stack: Box<ObjectStack>,
    pub memory_pool: Vec<Rc<RefCell<Object>>>,
    pub free_bitmap: [u8; 50],
}
pub struct Binding {
    pub symbol_name: Option<String>,
    pub value: Option<Rc<RefCell<Object>>>,
}
pub struct ConsCell {
    pub r#type: i32,
    pub car: Rc<RefCell<Object>>,
    pub cdr: Rc<RefCell<Object>>,
}
pub struct Env {
    pub bindings: [Binding; 10],
    pub parent: Option<Rc<RefCell<Env>>>,
}
pub struct ExpressionList {
    pub expression: Rc<RefCell<ExpressionNode>>,
    pub next: Option<Rc<RefCell<ExpressionList>>>,
}
pub struct ExpressionNode {
    pub r#type: i32,
    pub data: ExpressionData,
}
pub struct Function {
    pub param_symbol_names: Vec<String>,
    pub body: Rc<RefCell<ExpressionNode>>,
}
pub struct ListNode {
    pub expressions: Option<Rc<RefCell<ExpressionList>>>,
}
pub struct Object {
    pub marked: bool,
    pub r#type: i32,
}
pub struct ObjectStack {
    pub objects: [Rc<RefCell<Object>>; 50],
    pub top: i32,
}
pub struct ParseResult {
    pub program: Rc<RefCell<ProgramNode>>,
}
pub struct ParseState {
    pub token: Option<Rc<RefCell<Token>>>,
    pub pos: usize,
}
pub struct ProgramNode {
    pub expressions: Option<Rc<RefCell<ExpressionList>>>,
}
pub struct SymbolicExpNode {
    pub expressions: Option<Rc<RefCell<ExpressionList>>>,
}
pub struct Token {
    pub kind: i32,
    pub next: Option<Rc<RefCell<Token>>>,
    pub val: i32,
    pub str: String,
}
pub fn isop(ch: i32) -> i32 { unimplemented!() }
pub fn r#match(state: &ParseState, kind: i32) -> i32 { unimplemented!() }
pub fn next(source: &[i8], state: &mut ParseState) { unimplemented!() }
pub fn appendExpressionToListExpression(listNode: Rc<RefCell<ListNode>>, expression: Rc<RefCell<ExpressionNode>>) { unimplemented!() }
pub fn appendExpressionToSymbolicExpression(symbolicExpNode: Rc<RefCell<SymbolicExpNode>>, expression: Rc<RefCell<ExpressionNode>>) { unimplemented!() }
pub fn parseSymbolicExpression(source: &[i8], state: &mut ParseState, expression: Rc<RefCell<ExpressionNode>>) { unimplemented!() }
pub fn parseListExpression(source: &[i8], state: &mut ParseState, expression: Rc<RefCell<ExpressionNode>>) { unimplemented!() }
pub fn parseSymbolExpression(source: &[i8], state: &mut ParseState, expression: Rc<RefCell<ExpressionNode>>) { unimplemented!() }
pub fn parseLiteralExpression(source: &[i8], state: &mut ParseState, expression: Rc<RefCell<ExpressionNode>>) { unimplemented!() }
pub fn parseExpression(source: &[i8], state: &mut ParseState, expression: Rc<RefCell<ExpressionNode>>) { unimplemented!() }
pub fn appendExpressionToProgram(program: Rc<RefCell<ProgramNode>>, expression: Rc<RefCell<ExpressionNode>>) { unimplemented!() }
pub fn parseProgram(source: &[i8], state: &mut ParseState, result: &mut ParseResult) { unimplemented!() }
pub fn parse(source: &[i8], state: &mut ParseState, result: &mut ParseResult) { unimplemented!() }
pub fn initializeObjectStack(stack: &mut ObjectStack) { unimplemented!() }
pub fn isFullObjectStack(stack: &ObjectStack) -> i32 { unimplemented!() }
pub fn isEmptyObjectStack(stack: &ObjectStack) -> i32 { unimplemented!() }
pub fn pushObjectStack(stack: &mut ObjectStack, obj: Rc<RefCell<Object>>) { unimplemented!() }
pub fn popObjectStack(stack: &mut ObjectStack) -> Rc<RefCell<Object>> { unimplemented!() }
pub fn initAllocator() -> Box<AllocatorContext> { unimplemented!() }
pub fn freeObject(context: &mut AllocatorContext, object: Rc<RefCell<Object>>) { unimplemented!() }
pub fn sweep(context: &mut AllocatorContext) { unimplemented!() }
pub fn isLastConsCell(conscell: Rc<RefCell<ConsCell>>) -> i32 { unimplemented!() }
pub fn mark(obj: Option<Rc<RefCell<Object>>>) { unimplemented!() }
pub fn markAll(env: Rc<RefCell<Env>>, context: &AllocatorContext) { unimplemented!() }
pub fn gc(context: &mut AllocatorContext, env: Rc<RefCell<Env>>) { unimplemented!() }
pub fn allocate(context: &mut AllocatorContext, env: Rc<RefCell<Env>>) -> Rc<RefCell<Object>> { unimplemented!() }
pub fn boolVal(obj: Rc<RefCell<Object>>) -> bool { unimplemented!() }
pub fn eq(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>) -> i32 { unimplemented!() }
pub fn stringifyObject(obj: Rc<RefCell<Object>>) -> String { unimplemented!() }
pub fn definedFunctionAdd(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionSub(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionMul(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionDiv(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionMod(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionOr(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionAnd(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionLt(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionGt(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionEq(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionCar(op: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionCdr(op: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionCons(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>, env: Rc<RefCell<Env>>, context: &mut AllocatorContext) { unimplemented!() }
pub fn definedFunctionNot(op: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionSplit(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>, env: Rc<RefCell<Env>>, context: &mut AllocatorContext) { unimplemented!() }
pub fn definedFunctionListRef(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionRemoveWhitespaces(op1: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionPop(op: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionPush(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>, env: Rc<RefCell<Env>>, context: &mut AllocatorContext) { unimplemented!() }
pub fn definedFunctionLength(op: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionIsIntString(op: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionParseInt(op: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn definedFunctionStringRef(op1: Rc<RefCell<Object>>, op2: Rc<RefCell<Object>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn evaluateListExpression(expression: Rc<RefCell<ExpressionNode>>, evaluated: Rc<RefCell<Object>>, env: Rc<RefCell<Env>>, context: &mut AllocatorContext) { unimplemented!() }
pub fn setObjectToEnv(env: Rc<RefCell<Env>>, symbolName: String, obj: Rc<RefCell<Object>>) { unimplemented!() }
pub fn evaluateSymbolicExpression(expression: Rc<RefCell<ExpressionNode>>, evaluated: Rc<RefCell<Object>>, env: Rc<RefCell<Env>>, context: &mut AllocatorContext) { unimplemented!() }
pub fn evaluateLiteralExpression(expression: Rc<RefCell<ExpressionNode>>, evaluated: Rc<RefCell<Object>>) { unimplemented!() }
pub fn evaluateSymbolExpression(expression: Rc<RefCell<ExpressionNode>>, evaluated: Rc<RefCell<Object>>, env: Rc<RefCell<Env>>, context: &mut AllocatorContext) { unimplemented!() }
pub fn evaluateExpression(expression: Rc<RefCell<ExpressionNode>>, evaluated: Rc<RefCell<Object>>, env: Rc<RefCell<Env>>, context: &mut AllocatorContext) { unimplemented!() }
pub fn evaluateExpressionWithContext(expression: Rc<RefCell<ExpressionNode>>, evaluated: Rc<RefCell<Object>>, env: Rc<RefCell<Env>>) { unimplemented!() }
pub fn initEnv(env: Rc<RefCell<Env>>) { unimplemented!() }
pub fn evaluateProgram(program: Rc<RefCell<ProgramNode>>) { unimplemented!() }
pub fn evaluate(result: &ParseResult) { unimplemented!() }
