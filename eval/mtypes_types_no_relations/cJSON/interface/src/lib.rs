#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct CJson {
    pub next: Option<Rc<RefCell<CJson>>>,
    pub prev: Option<Weak<RefCell<CJson>>>,
    pub child: Option<Rc<RefCell<CJson>>>,
    pub r#type: i32,
    pub valuestring: Option<Vec<u8>>,
    pub valueint: i32,
    pub valuedouble: f64,
    pub string: Option<Vec<u8>>,
}
pub struct CJsonHooks<T> {
    pub malloc_fn: Option<fn(usize) -> Option<Box<T>>>,
    pub free_fn: Option<fn(Box<T>)>,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub struct PrintBuffer {
    pub buffer: Option<Vec<u8>>,
    pub length: usize,
    pub offset: usize,
}
pub fn cJSON_GetErrorPtr() -> Option<Rc<Vec<u8>>> { unimplemented!() }
pub fn cJSON_strcasecmp(s1: Option<&[u8]>, s2: Option<&[u8]>) -> i32 { unimplemented!() }
pub fn cJSON_strdup(str: Option<&[u8]>) -> Option<Vec<u8>> { unimplemented!() }
pub fn cJSON_InitHooks<T>(hooks: Option<&CJsonHooks<T>>) { unimplemented!() }
pub fn cJSON_New_Item() -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_Delete(c: Option<Rc<RefCell<CJson>>>) { unimplemented!() }
pub fn parse_number<'a>(item: Option<Rc<RefCell<CJson>>>, num: Option<&'a [u8]>) -> Option<&'a [u8]> { unimplemented!() }
pub fn pow2gt(x: usize) -> usize { unimplemented!() }
pub fn ensure(p: Option<&mut PrintBuffer>, needed: usize) -> Option<Vec<u8>> { unimplemented!() }
pub fn update(p: Option<&PrintBuffer>) -> usize { unimplemented!() }
pub fn print_number(item: &CJson, p: Option<&mut PrintBuffer>) -> Option<Vec<u8>> { unimplemented!() }
pub fn parse_hex4(str: Option<&[u8]>) -> u32 { unimplemented!() }
pub fn parse_string<'a>(item: Option<Rc<RefCell<CJson>>>, str: Option<&'a [u8]>) -> Option<&'a [u8]> { unimplemented!() }
pub fn print_string_ptr(str: Option<&[u8]>, p: Option<&mut PrintBuffer>) -> Option<Vec<u8>> { unimplemented!() }
pub fn print_string(item: &CJson, p: Option<&mut PrintBuffer>) -> Option<Vec<u8>> { unimplemented!() }
pub fn skip<'a>(r#in: Option<&'a [u8]>) -> Option<&'a [u8]> { unimplemented!() }
pub fn cJSON_ParseWithOpts<'a>(value: &'a [u8], return_parse_end: Option<&mut Option<&'a [u8]>>, require_null_terminated: i32) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_Parse(value: &[u8]) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_Print(item: &CJson) -> Option<Vec<u8>> { unimplemented!() }
pub fn cJSON_PrintUnformatted(item: &CJson) -> Option<Vec<u8>> { unimplemented!() }
pub fn cJSON_PrintBuffered(item: &CJson, prebuffer: usize, fmt: i32) -> Option<Vec<u8>> { unimplemented!() }
pub fn parse_value<'a>(item: Option<Rc<RefCell<CJson>>>, value: Option<&'a [u8]>) -> Option<&'a [u8]> { unimplemented!() }
pub fn print_value(item: Option<&CJson>, depth: usize, fmt: i32, p: Option<&mut PrintBuffer>) -> Option<Vec<u8>> { unimplemented!() }
pub fn parse_array<'a>(item: Option<Rc<RefCell<CJson>>>, value: Option<&'a [u8]>) -> Option<&'a [u8]> { unimplemented!() }
pub fn print_array(item: &CJson, depth: usize, fmt: i32, p: Option<&mut PrintBuffer>) -> Option<Vec<u8>> { unimplemented!() }
pub fn parse_object<'a>(item: Option<Rc<RefCell<CJson>>>, value: Option<&'a [u8]>) -> Option<&'a [u8]> { unimplemented!() }
pub fn print_object(item: &CJson, depth: usize, fmt: i32, p: Option<&mut PrintBuffer>) -> Option<Vec<u8>> { unimplemented!() }
pub fn cJSON_GetArraySize(array: &CJson) -> usize { unimplemented!() }
pub fn cJSON_GetArrayItem(array: &CJson, item: i32) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_GetObjectItem(object: &CJson, string: &[u8]) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn suffix_object(prev: Option<Rc<RefCell<CJson>>>, item: Option<Rc<RefCell<CJson>>>) { unimplemented!() }
pub fn create_reference(item: &CJson) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_AddItemToArray(array: &mut CJson, item: Option<Rc<RefCell<CJson>>>) { unimplemented!() }
pub fn cJSON_AddItemToObject(object: &mut CJson, string: &[u8], item: Option<Rc<RefCell<CJson>>>) { unimplemented!() }
pub fn cJSON_AddItemToObjectCS(object: &mut CJson, string: Rc<Vec<u8>>, item: Option<Rc<RefCell<CJson>>>) { unimplemented!() }
pub fn cJSON_AddItemReferenceToArray(array: &mut CJson, item: &CJson) { unimplemented!() }
pub fn cJSON_AddItemReferenceToObject(object: &mut CJson, string: &[u8], item: &CJson) { unimplemented!() }
pub fn cJSON_DetachItemFromArray(array: &mut CJson, which: i32) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_DeleteItemFromArray(array: &mut CJson, which: i32) { unimplemented!() }
pub fn cJSON_DetachItemFromObject(object: &mut CJson, string: &[u8]) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_DeleteItemFromObject(object: &mut CJson, string: &[u8]) { unimplemented!() }
pub fn cJSON_InsertItemInArray(array: &mut CJson, which: i32, newitem: Rc<RefCell<CJson>>) { unimplemented!() }
pub fn cJSON_ReplaceItemInArray(array: &mut CJson, which: i32, newitem: Rc<RefCell<CJson>>) { unimplemented!() }
pub fn cJSON_ReplaceItemInObject(object: &mut CJson, string: &[u8], newitem: Rc<RefCell<CJson>>) { unimplemented!() }
pub fn cJSON_CreateNull() -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateTrue() -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateFalse() -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateBool(b: i32) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateNumber(num: f64) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateString(string: &[u8]) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateArray() -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateObject() -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateIntArray(numbers: &[i32], count: usize) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateFloatArray(numbers: &[f32], count: usize) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateDoubleArray(numbers: &[f64], count: usize) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_CreateStringArray(strings: &[&[u8]], count: usize) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_Duplicate(item: Option<&CJson>, recurse: i32) -> Option<Rc<RefCell<CJson>>> { unimplemented!() }
pub fn cJSON_Minify(json: &mut [u8]) { unimplemented!() }
