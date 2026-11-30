#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct ast_mmz_s { _opaque: () }
pub struct Ast<'a> {
    pub err_msg: Option<&'a str>,
    pub cur_rule: Option<&'a str>,
    pub cur_node: i32,
    pub fail: i8,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn chr_cmp(a: u32, b: u32, fold: i32) -> i32 { unimplemented!() }
pub fn is_blank(c: u32) -> i32 { unimplemented!() }
pub fn is_break(c: u32) -> i32 { unimplemented!() }
pub fn is_space(c: u32) -> i32 { unimplemented!() }
pub fn is_digit(c: u32) -> i32 { unimplemented!() }
pub fn is_xdigit(c: u32) -> i32 { unimplemented!() }
pub fn is_upper(c: u32) -> i32 { unimplemented!() }
pub fn is_lower(c: u32) -> i32 { unimplemented!() }
pub fn is_alpha(c: u32) -> i32 { unimplemented!() }
pub fn is_idchr(c: u32) -> i32 { unimplemented!() }
pub fn is_alnum(c: u32) -> i32 { unimplemented!() }
pub fn is_ctrl(c: u32) -> i32 { unimplemented!() }
pub fn get_close(open: u32) -> u32 { unimplemented!() }
pub fn get_qclose(open: u32) -> u32 { unimplemented!() }
pub fn skp_loop_len(start: &[u8], to: &[u8]) -> i32 { unimplemented!() }
pub fn astroot(ast: &Ast<'_>) -> i32 { unimplemented!() }
pub fn ast_cur_init<'a, 'b>(ast: &'b mut Ast<'a>) -> &'b mut Ast<'a> { unimplemented!() }
pub fn skp_seterrmsg<'a>(ast: &mut Ast<'a>, msg: Option<&'a str>) { unimplemented!() }
pub fn skp_<'a>(src: Option<&'a [u8]>, pat: Option<&[u8]>, end: Option<&mut Option<&'a [u8]>>, to: Option<&mut Option<&'a [u8]>>) -> i32 { unimplemented!() }
pub fn skp_debug2(ast: &mut Ast<'_>, d: u8) -> i32 { unimplemented!() }
pub fn asterrrule<'a>(ast: Option<&'a Ast<'a>>) -> &'a str { unimplemented!() }
pub fn asterrpos<'a>(ast: Option<&'a Ast<'a>>) -> &'a [u8] { unimplemented!() }
pub fn asterrline<'a>(ast: Option<&'a Ast<'a>>) -> &'a [u8] { unimplemented!() }
pub fn asterrcolnum(ast: Option<&Ast<'_>>) -> i32 { unimplemented!() }
pub fn ast_new<'a>() -> Option<Box<Ast<'a>>> { unimplemented!() }
pub fn astfree<'a>(ast: Option<Box<Ast<'a>>>) -> Option<Box<Ast<'a>>> { unimplemented!() }
pub fn ast_open<'a>(ast: &mut Ast<'a>, from: i32, rule: &'a str) -> i32 { unimplemented!() }
pub fn ast_close(ast: &mut Ast<'_>, to: i32, open: i32) -> i32 { unimplemented!() }
pub fn skp_parse<'a>(src: &'a [u8], rule: fn(&mut Ast<'a>, &mut i32), rulename: &'a str, debug: i32) -> Option<Box<Ast<'a>>> { unimplemented!() }
pub fn skp__abort<'a>(ast: &mut Ast<'a>, msg: Option<&'a str>, rule: &'a str) { unimplemented!() }
pub fn skp_memoize(ast: &mut Ast<'_>, mmz: &mut [Option<Box<ast_mmz_s>>; 4], rule: &str, old_pos: i32, start_par: i32) { unimplemented!() }
pub fn skp_dememoize(ast: &mut Ast<'_>, mmz: &mut [Option<Box<ast_mmz_s>>; 4], rule: &str) -> i32 { unimplemented!() }
pub fn ast_setinfo(ast: Option<&mut Ast<'_>>, info: i32, node: i32) { unimplemented!() }
pub fn astnewinfo(ast: &mut Ast<'_>, info: i32) { unimplemented!() }
pub fn astnodeinfo(ast: Option<&Ast<'_>>, node: i32) -> i32 { unimplemented!() }
pub fn ast_swap(ast: &mut Ast<'_>) { unimplemented!() }
pub fn ast_newpar(ast: &mut Ast<'_>) -> i32 { unimplemented!() }
pub fn ast_newnode(ast: &mut Ast<'_>) -> i32 { unimplemented!() }
pub fn ast_lower<'a>(astcur: Option<&mut Ast<'a>>, rule: &'a str, from: i32, to: i32) { unimplemented!() }
pub fn ast_lift(ast: &mut Ast<'_>) { unimplemented!() }
pub fn ast_lift_all(ast: &mut Ast<'_>) { unimplemented!() }
pub fn ast_noleaf(ast: &mut Ast<'_>) { unimplemented!() }
pub fn ast_noemptyleaf(ast: &mut Ast<'_>) { unimplemented!() }
pub fn ast_lastnode(ast: &Ast<'_>) -> i32 { unimplemented!() }
pub fn ast_lastnodeisempty(ast: &Ast<'_>) -> i32 { unimplemented!() }
pub fn ast_delete(ast: &mut Ast<'_>) { unimplemented!() }
pub fn astleft(ast: &Ast<'_>, node: i32) -> i32 { unimplemented!() }
pub fn astright(ast: &Ast<'_>, node: i32) -> i32 { unimplemented!() }
pub fn astup(ast: &Ast<'_>, node: i32) -> i32 { unimplemented!() }
pub fn astdown(ast: &Ast<'_>, node: i32) -> i32 { unimplemented!() }
pub fn astfirst(ast: &Ast<'_>, node: i32) -> i32 { unimplemented!() }
pub fn astlast(ast: &Ast<'_>, node: i32) -> i32 { unimplemented!() }
pub fn ast_isn(ast: Option<&Ast<'_>>, node: i32, r1: Option<&str>, r2: Option<&str>, r3: Option<&str>, r4: Option<&str>, r5: Option<&str>) -> i32 { unimplemented!() }
pub fn ast_is(ast: Option<&Ast<'_>>, node: i32, rulename: Option<&str>) -> i32 { unimplemented!() }
pub fn astisleaf(ast: Option<&Ast<'_>>, node: i32) -> i32 { unimplemented!() }
pub fn asthaserr(ast: Option<&Ast<'_>>) -> i32 { unimplemented!() }
pub fn astprintsexpr(ast: &Ast<'_>, f: &mut dyn std::io::Write) { unimplemented!() }
pub fn astprinttree(ast: &Ast<'_>, f: &mut dyn std::io::Write) { unimplemented!() }
pub fn astnextdf(ast: &Ast<'_>, ndx: i32) -> i32 { unimplemented!() }
pub fn astisnodeentry(ast: &Ast<'_>, ndx: i32) -> i32 { unimplemented!() }
pub fn astisnodeexit(ast: &Ast<'_>, ndx: i32) -> i32 { unimplemented!() }
pub fn astnoderule<'a>(ast: Option<&'a Ast<'a>>, node: i32) -> &'a str { unimplemented!() }
pub fn astnodefrom<'a>(ast: Option<&'a Ast<'a>>, node: i32) -> &'a [u8] { unimplemented!() }
pub fn astnodeto<'a>(ast: Option<&'a Ast<'a>>, node: i32) -> &'a [u8] { unimplemented!() }
pub fn astnodelen(ast: Option<&Ast<'_>>, node: i32) -> i32 { unimplemented!() }
