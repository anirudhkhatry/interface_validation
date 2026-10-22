#![allow(non_snake_case, dead_code, unused_mut, unused_variables, unused_imports, non_upper_case_globals)]
use std::sync::{Arc, Mutex};
#[derive(Debug)]
pub struct OggpackBuffer {
    pub endbyte: i64,
    pub endbit: i32,
    pub buffer: Arc<Mutex<Vec<u8>>>,
    pub ptr: Arc<Mutex<Vec<u8>>>,
    pub storage: i64,
}
impl Clone for OggpackBuffer {
    fn clone(&self) -> Self {
        OggpackBuffer {
            endbyte: self.endbyte,
            endbit: self.endbit,
            buffer: Arc::clone(&self.buffer),
            ptr: Arc::clone(&self.ptr),
            storage: self.storage,
        }
    }
}
const MASK8B: [u32; 9] = [0x00, 0x80, 0xc0, 0xe0, 0xf0, 0xf8, 0xfc, 0xfe, 0xff];
const MASK: &[u32; 33] = &[
    0x00000000, 0x00000001, 0x00000003, 0x00000007, 0x0000000f, 0x0000001f, 0x0000003f, 0x0000007f,
    0x000000ff, 0x000001ff, 0x000003ff, 0x000007ff, 0x00000fff, 0x00001fff, 0x00003fff, 0x00007fff,
    0x0000ffff, 0x0001ffff, 0x0003ffff, 0x0007ffff, 0x000fffff, 0x001fffff, 0x003fffff, 0x007fffff,
    0x00ffffff, 0x01ffffff, 0x03ffffff, 0x07ffffff, 0x0fffffff, 0x1fffffff, 0x3fffffff, 0x7fffffff,
    0xffffffff,
];
pub fn oggpack_adv1(b: &mut OggpackBuffer) {
    let mut ptr_guard = b.ptr.lock().unwrap();
    if b.endbit < 7 {
        b.endbit += 1;
    } else {
        b.endbit = 0;
        if b.endbyte < b.storage {
            b.endbyte += 1;
            if b.endbyte < ptr_guard.len() as i64 {
                ptr_guard[b.endbyte as usize] = 0;
            }
        }
    }
}
pub fn oggpack_adv(b: &mut OggpackBuffer, bits: i32) {
    let mut bits = bits + b.endbit;
    let storage_bytes = b.storage as usize;
    let mut ptr_guard = b.ptr.lock().unwrap();
    let ptr_len = ptr_guard.len();
    if b.endbyte > b.storage - (((bits + 7) >> 3) as i64) {
        ptr_guard.clear();
        b.endbyte = b.storage;
        b.endbit = 1;
        return;
    }
    let byte_offset = (bits / 8) as usize;
    if byte_offset < ptr_len {
        ptr_guard.drain(..byte_offset);
    } else {
        ptr_guard.clear();
    }
    b.endbyte += byte_offset as i64;
    b.endbit = bits & 7;
}
pub fn oggpackB_adv1(b: &mut OggpackBuffer) {
    oggpack_adv1(b);
}
pub fn oggpackB_adv(b: &mut OggpackBuffer, bits: i32) {
    oggpack_adv(b, bits);
}
pub fn oggpackB_bits(b: &OggpackBuffer) -> i64 {
    oggpack_bits(b)
}
pub fn oggpackB_bytes(b: &OggpackBuffer) -> i64 {
    oggpack_bytes(b)
}
pub fn oggpackB_get_buffer(b: &OggpackBuffer) -> Arc<Mutex<Vec<u8>>> {
    oggpack_get_buffer(b)
}
pub fn oggpack_bits(b: &OggpackBuffer) -> i64 {
    b.endbyte * 8 + b.endbit as i64
}
pub fn oggpackB_look(b: &OggpackBuffer, bits: i32) -> i64 {
    let m = 32 - bits;
    if m < 0 || m > 32 {
        return -1;
    }
    let bits = bits + b.endbit;
    let storage = b.storage;
    let endbyte = b.endbyte;
    let ptr_guard = b.ptr.lock().unwrap();
    let ptr = &*ptr_guard;
    if endbyte >= storage - 4 {
        if endbyte > storage - ((bits as i64 + 7) >> 3) {
            return -1;
        } else if bits == 0 {
            return 0;
        }
    }
    let mut ret: u64 = (ptr[0] as u64) << (24 + b.endbit);
    if bits > 8 {
        ret |= (ptr[1] as u64) << (16 + b.endbit);
        if bits > 16 {
            ret |= (ptr[2] as u64) << (8 + b.endbit);
            if bits > 24 {
                ret |= (ptr[3] as u64) << b.endbit;
                if bits > 32 && b.endbit != 0 {
                    ret |= (ptr[4] as u64) >> (8 - b.endbit);
                }
            }
        }
    }
    (((ret & 0xffffffff) >> (m >> 1)) >> ((m + 1) >> 1)) as i64
}
pub fn oggpackB_writecheck(b: &OggpackBuffer) -> i32 {
    oggpack_writecheck(b)
}
pub fn oggpackB_writeclear(b: &mut OggpackBuffer) {
    oggpack_writeclear(b);
}
pub fn oggpackB_writetrunc(b: &mut OggpackBuffer, bits: i64) {
    let bytes = bits >> 3;
    let mut buffer_lock = b.buffer.lock().unwrap();
    let mut ptr_lock = b.ptr.lock().unwrap();
    if !ptr_lock.is_empty() {
        let bits = bits - bytes * 8;
        *ptr_lock = buffer_lock.split_off(bytes as usize);
        b.endbit = bits as i32;
        b.endbyte = bytes;
        if let Some(first_byte) = ptr_lock.first_mut() {
            *first_byte &= MASK8B[bits as usize] as u8;
        }
    }
}
pub fn oggpack_bytes(b: &OggpackBuffer) -> i64 {
    b.endbyte + ((b.endbit as i64) + 7) / 8
}
pub fn oggpack_get_buffer(b: &OggpackBuffer) -> Arc<Mutex<Vec<u8>>> {
    Arc::clone(&b.buffer)
}
pub fn oggpack_look(b: &OggpackBuffer, bits: i32) -> i64 {
    if bits < 0 || bits > 32 {
        return -1;
    }
    let m = MASK[bits as usize] as u64;
    let bits = bits + b.endbit;
    let storage = b.storage as usize;
    let endbyte = b.endbyte as usize;
    let ptr = b.ptr.lock().unwrap();
    if endbyte >= storage - 4 {
        if endbyte > storage - ((bits + 7) as usize >> 3) {
            return -1;
        } else if bits == 0 {
            return 0;
        }
    }
    let mut ret = (ptr[0] as u64) >> b.endbit;
    if bits > 8 {
        ret |= (ptr[1] as u64) << (8 - b.endbit);
        if bits > 16 {
            ret |= (ptr[2] as u64) << (16 - b.endbit);
            if bits > 24 {
                ret |= (ptr[3] as u64) << (24 - b.endbit);
                if bits > 32 && b.endbit != 0 {
                    ret |= (ptr[4] as u64) << (32 - b.endbit);
                }
            }
        }
    }
    (m & ret) as i64
}
pub fn oggpack_writecheck(b: &OggpackBuffer) -> i32 {
    if b.storage == 0 {
        return -1;
    }
    0
}
pub fn oggpack_writeclear(b: &mut OggpackBuffer) {
    if !b.buffer.lock().unwrap().is_empty() {
        b.buffer.lock().unwrap().clear();
    }
    b.endbyte = 0;
    b.endbit = 0;
    b.ptr.lock().unwrap().clear();
    b.storage = 0;
}
pub fn oggpack_writetrunc(b: &mut OggpackBuffer, bits: i64) {
    let bytes = bits >> 3;
    let mut buffer_guard = b.buffer.lock().unwrap();
    let mut ptr_guard = b.ptr.lock().unwrap();
    if !ptr_guard.is_empty() {
        let bits = bits - bytes * 8;
        *ptr_guard = buffer_guard.split_off(bytes as usize);
        b.endbit = bits as i32;
        b.endbyte = bytes;
        if let Some(first_byte) = ptr_guard.first_mut() {
            *first_byte &= MASK[bits as usize] as u8;
        }
    }
}
mod drv; fn main(){ drv::run(); }
