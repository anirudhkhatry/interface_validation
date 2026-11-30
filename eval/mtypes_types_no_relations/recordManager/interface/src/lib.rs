#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct BM_BufferPool { _opaque: () }
pub struct BM_PageHandle { _opaque: () }
pub struct DataType { _opaque: () }
pub struct Expr { _opaque: () }
pub struct RID { _opaque: () }
pub struct RM_ScanHandle { _opaque: () }
pub struct RM_TableData { _opaque: () }
pub struct Record { _opaque: () }
pub struct ReplacementStrategy { _opaque: () }
pub struct Schema { _opaque: () }
pub struct Value { _opaque: () }
pub struct SM_FileHandle<'a> {
    pub fileName: &'a str,
    pub totalNumPages: i32,
    pub curPagePos: i32,
    pub mgmtInfo: Option<std::fs::File>,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn printError(error: i32) { unimplemented!() }
pub fn errorMessage(error: i32) -> String { unimplemented!() }
pub fn initStorageManager() { unimplemented!() }
pub fn createPageFile(fileName: &str) -> i32 { unimplemented!() }
pub fn openPageFile<'a>(fileName: &'a str, fHandle: &mut SM_FileHandle<'a>) -> i32 { unimplemented!() }
pub fn closePageFile(fHandle: &mut SM_FileHandle<'_>) -> i32 { unimplemented!() }
pub fn destroyPageFile(fileName: &str) -> i32 { unimplemented!() }
pub fn readBlock(pageNum: i32, fHandle: &mut SM_FileHandle<'_>, memPage: &mut [u8]) -> i32 { unimplemented!() }
pub fn readFirstBlock(fHandle: &mut SM_FileHandle<'_>, memPage: &mut [u8]) -> i32 { unimplemented!() }
pub fn readLastBlock(fHandle: &mut SM_FileHandle<'_>, memPage: &mut [u8]) -> i32 { unimplemented!() }
pub fn readPreviousBlock(fHandle: &mut SM_FileHandle<'_>, memPage: &mut [u8]) -> i32 { unimplemented!() }
pub fn readCurrentBlock(fHandle: Option<&mut SM_FileHandle<'_>>, memPage: &mut [u8]) -> i32 { unimplemented!() }
pub fn readNextBlock(fHandle: &mut SM_FileHandle<'_>, memPage: &mut [u8]) -> i32 { unimplemented!() }
pub fn writeBlock(pageNum: i32, fHandle: &mut SM_FileHandle<'_>, memPage: &[u8]) -> i32 { unimplemented!() }
pub fn writeCurrentBlock(fHandle: &mut SM_FileHandle<'_>, memPage: &[u8]) -> i32 { unimplemented!() }
pub fn appendEmptyBlock(fHandle: &mut SM_FileHandle<'_>) -> i32 { unimplemented!() }
pub fn ensureCapacity(allPagesCount: i32, fHandle: Option<&mut SM_FileHandle<'_>>) -> i32 { unimplemented!() }
pub fn getBlockPos(fHandle: &SM_FileHandle<'_>) -> i32 { unimplemented!() }
pub fn initBufferPool<T>(bm: Option<&mut BM_BufferPool>, pageFileName: Option<&str>, numPages: i32, strategy: ReplacementStrategy, stratData: Option<&mut T>) -> i32 { unimplemented!() }
pub fn shutdownBufferPool(bm: &mut BM_BufferPool) -> i32 { unimplemented!() }
pub fn forceFlushPool(bm: &mut BM_BufferPool) -> i32 { unimplemented!() }
pub fn markDirty(bm: &mut BM_BufferPool, page: &BM_PageHandle) -> i32 { unimplemented!() }
pub fn unpinPage(bm: &mut BM_BufferPool, page: &BM_PageHandle) -> i32 { unimplemented!() }
pub fn forcePage(bm: &mut BM_BufferPool, page: &BM_PageHandle) -> i32 { unimplemented!() }
pub fn pinPage(bm: &mut BM_BufferPool, page: &mut BM_PageHandle, pageNum: i32) -> i32 { unimplemented!() }
pub fn getFrameContents(bm: &BM_BufferPool) -> Option<&[i32]> { unimplemented!() }
pub fn getDirtyFlags(bm: Option<&BM_BufferPool>) -> Option<&[i16]> { unimplemented!() }
pub fn getFixCounts(bm: Option<&BM_BufferPool>) -> Option<&[i32]> { unimplemented!() }
pub fn getNumReadIO(bm: Option<&BM_BufferPool>) -> i32 { unimplemented!() }
pub fn getNumWriteIO(bm: Option<&BM_BufferPool>) -> i32 { unimplemented!() }
pub fn printPoolContent(bm: &BM_BufferPool) { unimplemented!() }
pub fn printPageContent(page: &BM_PageHandle) { unimplemented!() }
pub fn sprintPoolContent(bm: &BM_BufferPool) -> String { unimplemented!() }
pub fn sprintPageContent(page: &BM_PageHandle) -> String { unimplemented!() }
pub fn stringToValue(value: &str) -> Box<Value> { unimplemented!() }
pub fn serializeTableInfo(rel: &RM_TableData) -> String { unimplemented!() }
pub fn serializeTableContent(rel: &mut RM_TableData) -> String { unimplemented!() }
pub fn serializeSchema(schema: &Schema) -> String { unimplemented!() }
pub fn serializeRecord(record: &Record, schema: &Schema) -> String { unimplemented!() }
pub fn serializeAttr(record: &Record, schema: &Schema, attrNum: usize) -> String { unimplemented!() }
pub fn serializeValue(val: &Value) -> String { unimplemented!() }
pub fn valueEquals(left: &Value, right: &Value, result: &mut Value) -> i32 { unimplemented!() }
pub fn valueSmaller(left: &Value, right: &Value, result: &mut Value) -> i32 { unimplemented!() }
pub fn boolNot(input: &Value, result: &mut Value) -> i32 { unimplemented!() }
pub fn boolAnd(left: &Value, right: &Value, result: &mut Value) -> i32 { unimplemented!() }
pub fn boolOr(left: &Value, right: &Value, result: &mut Value) -> i32 { unimplemented!() }
pub fn evalExpr(record: Option<&Record>, schema: Option<&Schema>, expr: &Expr, result: &mut Option<Box<Value>>) -> i32 { unimplemented!() }
pub fn freeExpr(expr: Box<Expr>) -> i32 { unimplemented!() }
pub fn freeVal(val: Box<Value>) { unimplemented!() }
pub fn initRecordManager<T>(mgmtData: Option<&mut T>) -> i32 { unimplemented!() }
pub fn shutdownRecordManager() -> i32 { unimplemented!() }
pub fn createTable(name: Option<&str>, schema: Option<&Schema>) -> i32 { unimplemented!() }
pub fn openTable(rel: &mut RM_TableData, name: &str) -> i32 { unimplemented!() }
pub fn closeTable(rel: &mut RM_TableData) -> i32 { unimplemented!() }
pub fn deleteTable(name: Option<&str>) -> i32 { unimplemented!() }
pub fn getNumTuples(rel: &RM_TableData) -> i32 { unimplemented!() }
pub fn insertRecord(rel: &mut RM_TableData, record: &mut Record) -> i32 { unimplemented!() }
pub fn deleteRecord(rel: &mut RM_TableData, id: RID) -> i32 { unimplemented!() }
pub fn updateRecord(rel: &mut RM_TableData, record: &Record) -> i32 { unimplemented!() }
pub fn getRecord(rel: &mut RM_TableData, id: RID, record: &mut Record) -> i32 { unimplemented!() }
pub fn startScan(rel: Rc<RefCell<RM_TableData>>, scan: &mut RM_ScanHandle, cond: Option<Rc<Expr>>) -> i32 { unimplemented!() }
pub fn next(scan: &mut RM_ScanHandle, record: &mut Record) -> i32 { unimplemented!() }
pub fn closeScan(scan: Option<&mut RM_ScanHandle>) -> i32 { unimplemented!() }
pub fn getRecordSize(schema: &Schema) -> i32 { unimplemented!() }
pub fn createSchema(numAttr: usize, attrNames: &[&str], dataTypes: &[DataType], typeLength: &[i32], keySize: usize, keys: &[i32]) -> Option<Box<Schema>> { unimplemented!() }
pub fn freeSchema(schema: Option<Box<Schema>>) -> i32 { unimplemented!() }
pub fn createRecord(record: &mut Option<Box<Record>>, schema: &Schema) -> i32 { unimplemented!() }
pub fn freeRecord(record: Option<Box<Record>>) -> i32 { unimplemented!() }
pub fn getAttr(record: &Record, schema: &Schema, attrNum: usize, value: &mut Option<Box<Value>>) -> i32 { unimplemented!() }
pub fn setAttr(record: &mut Record, schema: &Schema, attrNum: usize, value: &Value) -> i32 { unimplemented!() }
