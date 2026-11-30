#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Utf8String {
    pub data: Vec<u8>,
    pub len: usize,
}
pub struct Utf8StringView<'a> {
    pub data: &'a [u8],
    pub len: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn utf8_length_from_latin1(data: &[u8], len: usize) -> usize { unimplemented!() }
pub fn utf8_length_from_utf32(data: &[u32], len: usize) -> usize { unimplemented!() }
pub fn utf16_length_from_utf8(data: &[u8], len: usize) -> usize { unimplemented!() }
pub fn utf16_length_from_utf32(data: &[u32], len: usize) -> usize { unimplemented!() }
pub fn utf16_length_from_latin1(data: &[u8], len: usize) -> usize { unimplemented!() }
pub fn utf32_length_from_utf8(data: &[u8], len: usize) -> usize { unimplemented!() }
pub fn utf32_length_from_latin1(data: &[u8], len: usize) -> usize { unimplemented!() }
pub fn latin1_length_from_utf8(data: &[u8], len: usize) -> usize { unimplemented!() }
pub fn latin1_length_from_utf32(data: &[u32], len: usize) -> usize { unimplemented!() }
pub fn utf32_validate(data: &[u32], len: usize) -> bool { unimplemented!() }
pub fn ascii_validate(data: &[u8], len: usize) -> bool { unimplemented!() }
pub fn utf8_validate(data: &[u32], len: usize) -> bool { unimplemented!() }
pub fn latin1_convert_to_utf32(data: &[u8], len: usize, result: &mut [u32]) -> usize { unimplemented!() }
pub fn utf32_convert_to_latin1(data: &[u32], len: usize, result: &mut [u8]) -> usize { unimplemented!() }
pub fn latin1_convert_to_utf8(data: &[u8], len: usize, result: &mut [u8]) -> usize { unimplemented!() }
pub fn utf8_convert_to_latin1(data: &[u8], len: usize, result: &mut [u8]) -> usize { unimplemented!() }
pub fn utf8_string_init(string: &mut Utf8String) { unimplemented!() }
pub fn utf8_string_view_init<'a>(data: &'a [u8], len: usize) -> Utf8StringView<'a> { unimplemented!() }
pub fn utf8_string_destroy(string: &mut Utf8String) { unimplemented!() }
pub fn utf8_string_reserve(string: &mut Utf8String, len: usize) -> i32 { unimplemented!() }
pub fn utf8_string_shrink_to_fit(string: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_view<'a>(string: &'a Utf8String) -> Utf8StringView<'a> { unimplemented!() }
pub fn utf8_string_clear(string: &mut Utf8String) { unimplemented!() }
pub fn utf8_string_empty(string: &Utf8String) -> bool { unimplemented!() }
pub fn utf8_string_view_empty(view: Utf8StringView<'_>) -> bool { unimplemented!() }
pub fn utf8_string_copy(string: &Utf8String, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_view_copy(view: Utf8StringView<'_>, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_append(string: &mut Utf8String, other: &Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_append_view(string: &mut Utf8String, view: Utf8StringView<'_>) -> i32 { unimplemented!() }
pub fn utf8_string_append_character(string: &mut Utf8String, c: u8) -> i32 { unimplemented!() }
pub fn utf8_string_append_literal(string: &mut Utf8String, literal: &[u8], n: usize) -> i32 { unimplemented!() }
pub fn utf8_string_prepend(string: &mut Utf8String, other: &Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_prepend_view(string: &mut Utf8String, view: Utf8StringView<'_>) -> i32 { unimplemented!() }
pub fn utf8_string_prepend_character(string: &mut Utf8String, c: u8) -> i32 { unimplemented!() }
pub fn utf8_string_prepend_literal(string: &mut Utf8String, literal: &[u8], n: usize) -> i32 { unimplemented!() }
pub fn utf8_string_insert(string: &mut Utf8String, pos: usize, other: &Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_insert_view(string: &mut Utf8String, pos: usize, other: Utf8StringView<'_>) -> i32 { unimplemented!() }
pub fn utf8_string_insert_character(string: &mut Utf8String, pos: usize, c: u8) -> i32 { unimplemented!() }
pub fn utf8_string_insert_literal(string: &mut Utf8String, pos: usize, literal: &[u8], n: usize) -> i32 { unimplemented!() }
pub fn utf8_string_replace(string: &mut Utf8String, pos: usize, len: usize, replacement: &Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_replace_view(string: &mut Utf8String, pos: usize, len: usize, replacement: Utf8StringView<'_>) -> i32 { unimplemented!() }
pub fn utf8_string_replace_character(string: &mut Utf8String, pos: usize, len: usize, c: u8) -> i32 { unimplemented!() }
pub fn utf8_string_replace_literal(string: &mut Utf8String, pos: usize, len: usize, literal: &[u8], n: usize) -> i32 { unimplemented!() }
pub fn utf8_string_erase(string: &mut Utf8String, pos: usize, len: usize) -> i32 { unimplemented!() }
pub fn utf8_string_concat(string: &Utf8String, other: &Utf8String, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_view_concat(view: Utf8StringView<'_>, other: &Utf8String, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_concat_view(string: &Utf8String, other: Utf8StringView<'_>, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_view_concat_view(view: Utf8StringView<'_>, other: Utf8StringView<'_>, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_concat_character(string: &Utf8String, c: u8, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_view_concat_character(view: Utf8StringView<'_>, c: u8, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_concat_literal(string: &Utf8String, literal: &[u8], n: usize, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_view_concat_literal(view: Utf8StringView<'_>, literal: &[u8], n: usize, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_compare(string: &Utf8String, other: &Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_view_compare(view: Utf8StringView<'_>, other: Utf8StringView<'_>) -> i32 { unimplemented!() }
pub fn utf8_string_compare_literal(string: &Utf8String, literal: &[u8], n: usize) -> i32 { unimplemented!() }
pub fn utf8_string_view_compare_literal(view: Utf8StringView<'_>, literal: &[u8], n: usize) -> i32 { unimplemented!() }
pub fn utf8_string_substring<'a>(string: &'a Utf8String, start: usize, end: usize) -> Utf8StringView<'a> { unimplemented!() }
pub fn utf8_string_view_substring<'a>(view: Utf8StringView<'a>, start: usize, end: usize) -> Utf8StringView<'a> { unimplemented!() }
pub fn utf8_string_substring_copy(string: &Utf8String, start: usize, end: usize, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_view_substring_copy(view: Utf8StringView<'_>, start: usize, end: usize, result: &mut Utf8String) -> i32 { unimplemented!() }
pub fn utf8_string_index_of_character(string: &Utf8String, pos: usize, c: u8) -> usize { unimplemented!() }
pub fn utf8_string_view_index_of_character(view: Utf8StringView<'_>, pos: usize, c: u8) -> usize { unimplemented!() }
pub fn utf8_string_last_index_of_character(string: &Utf8String, pos: usize, c: u8) -> usize { unimplemented!() }
pub fn utf8_string_view_last_index_of_character(view: Utf8StringView<'_>, pos: usize, c: u8) -> usize { unimplemented!() }
pub fn utf_endianness() -> i32 { unimplemented!() }
pub fn utf_is_le() -> bool { unimplemented!() }
pub fn utf_is_be() -> bool { unimplemented!() }
pub fn utf_swap_uint16(n: u16) -> u16 { unimplemented!() }
pub fn utf_swap_uint32(n: u32) -> u32 { unimplemented!() }
pub fn utf8_length_from_utf16le(data: &[u16], len: usize) -> usize { unimplemented!() }
pub fn utf8_convert_to_utf16le(data: &[u8], len: usize, result: &mut [u16]) -> usize { unimplemented!() }
pub fn utf8_convert_to_utf32(data: &[u8], len: usize, result: &mut [u32]) -> usize { unimplemented!() }
pub fn utf16le_validate(data: &[u16], len: usize) -> bool { unimplemented!() }
pub fn utf16le_convert_to_utf8(data: &[u16], len: usize, result: &mut [u8]) -> usize { unimplemented!() }
pub fn utf16le_convert_to_utf32(data: &[u16], len: usize, result: &mut [u32]) -> usize { unimplemented!() }
pub fn utf16le_convert_to_latin1(data: &[u16], len: usize, result: &mut [u8]) -> usize { unimplemented!() }
pub fn utf32_length_from_utf16le(data: &[u16], len: usize) -> usize { unimplemented!() }
pub fn utf32_convert_to_utf8(data: &[u32], len: usize, result: &mut [u8]) -> usize { unimplemented!() }
pub fn utf32_convert_to_utf16le(data: &[u32], len: usize, result: &mut [u16]) -> usize { unimplemented!() }
pub fn latin1_length_from_utf16le(data: &[u16], len: usize) -> usize { unimplemented!() }
pub fn latin1_convert_to_utf16le(data: &[u8], len: usize, result: &mut [u16]) -> usize { unimplemented!() }
