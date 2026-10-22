#![allow(non_snake_case, dead_code, unused_mut, unused_variables, unused_imports, non_upper_case_globals)]
#[derive(Debug)]
pub struct OggPackBuffer<'a> {
    pub endbyte: usize,
    pub endbit: i32,
    pub buffer: &'a mut [u8],
    pub ptr: usize,
    pub storage: usize,
}
const MASK_8B: [u8; 9] = [0x00, 0x80, 0xC0, 0xE0, 0xF0, 0xF8, 0xFC, 0xFE, 0xFF];
pub const MASK: [u32; 33] = [
    0x00000000, 0x00000001, 0x00000003, 0x00000007, 0x0000000f, 0x0000001f, 0x0000003f, 0x0000007f,
    0x000000ff, 0x000001ff, 0x000003ff, 0x000007ff, 0x00000fff, 0x00001fff, 0x00003fff, 0x00007fff,
    0x0000ffff, 0x0001ffff, 0x0003ffff, 0x0007ffff, 0x000fffff, 0x001fffff, 0x003fffff, 0x007fffff,
    0x00ffffff, 0x01ffffff, 0x03ffffff, 0x07ffffff, 0x0fffffff, 0x1fffffff, 0x3fffffff, 0x7fffffff,
    0xffffffff,
];
pub fn oggpack_adv1(b: &mut OggPackBuffer<'_>) {
    b.endbit += 1;
    if b.endbit > 7 {
        b.endbit = 0;
        b.ptr += 1;
        b.endbyte += 1;
    }
}
pub fn oggpack_adv(b: &mut OggPackBuffer<'_>, bits: i32) {
    fn invalidate(b: &mut OggPackBuffer<'_>) {
        b.ptr = b.storage;
        b.endbyte = b.storage;
        b.endbit = 1;
    }
    if bits < 0 {
        invalidate(b);
        return;
    }
    let bits_total = match b.endbit.checked_add(bits) {
        Some(v) => v,
        None => {
            invalidate(b);
            return;
        }
    };
    let needed_bytes = ((bits_total + 7) / 8) as usize;
    if needed_bytes > b.storage.saturating_sub(b.endbyte) {
        invalidate(b);
        return;
    }
    let byte_incr = (bits_total / 8) as usize;
    b.ptr += byte_incr;
    b.endbyte += byte_incr;
    b.endbit = bits_total & 7;
}
pub fn oggpackB_adv1(b: &mut OggPackBuffer<'_>) {
    oggpack_adv1(b);
}
pub fn oggpackB_adv(b: &mut OggPackBuffer<'_>, bits: i32) {
    oggpack_adv(b, bits);
}
pub fn oggpackB_bits(b: &OggPackBuffer<'_>) -> usize {
    oggpack_bits(b)
}
pub fn oggpackB_bytes(b: &OggPackBuffer<'_>) -> usize {
    oggpack_bytes(b)
}
pub fn oggpack_bits(b: &OggPackBuffer<'_>) -> usize {
    b.endbyte.wrapping_mul(8).wrapping_add(b.endbit as usize)
}
pub fn oggpackB_look1(b: &OggPackBuffer) -> Option<u8> {
    if b.endbyte >= b.storage {
        return None;
    }
    if !(0..=7).contains(&b.endbit) {
        return None;
    }
    let available = b.storage.min(b.buffer.len());
    if b.ptr >= available {
        return None;
    }
    let byte0 = b.buffer[b.ptr] as u32;
    let shift = (7 - b.endbit) as u32;
    let bit = ((byte0 >> shift) & 1) as u8;
    Some(bit)
}
pub fn oggpackB_look(b: &OggPackBuffer<'_>, bits: i32) -> i64 {
    let m = 32 - bits;
    if m < 0 || m > 32 {
        return -1;
    }
    if bits == 0 {
        return 0;
    }
    let bits_total = bits + b.endbit;
    if b.endbyte >= b.storage.saturating_sub(4) {
        let needed_bytes = ((bits_total + 7) >> 3) as usize;
        if b.endbyte > b.storage.saturating_sub(needed_bytes) {
            return -1;
        } else if bits_total == 0 {
            return 0;
        }
    }
    let base = b.ptr;
    let bytes_to_read = if bits_total <= 8 {
        1
    } else if bits_total <= 16 {
        2
    } else if bits_total <= 24 {
        3
    } else if bits_total <= 32 {
        4
    } else if b.endbit != 0 {
        5
    } else {
        4
    };
    let max_len = b.buffer.len().min(b.storage);
    if base + bytes_to_read > max_len {
        return -1;
    }
    let endbit_u = b.endbit as u32;
    let mut ret: u64 = (b.buffer[base] as u64) << (24 + endbit_u);
    if bits_total > 8 {
        ret |= (b.buffer[base + 1] as u64) << (16 + endbit_u);
        if bits_total > 16 {
            ret |= (b.buffer[base + 2] as u64) << (8 + endbit_u);
            if bits_total > 24 {
                ret |= (b.buffer[base + 3] as u64) << endbit_u;
                if bits_total > 32 && b.endbit != 0 {
                    ret |= (b.buffer[base + 4] as u64) >> (8 - endbit_u);
                }
            }
        }
    }
    let ret32 = ret & 0xffff_ffffu64;
    let sh1: u32 = (m >> 1) as u32;
    let sh2: u32 = ((m + 1) >> 1) as u32;
    ((ret32 >> sh1) >> sh2) as i64
}
pub fn oggpackB_read1(b: &mut OggPackBuffer<'_>) -> i32 {
    let storage = b.storage.min(b.buffer.len());
    if b.endbyte >= storage {
        b.ptr = storage;
        b.endbyte = storage;
        b.endbit = 1;
        return -1;
    }
    let byte = b.buffer[b.endbyte];
    let shift = (7 - b.endbit) as u32;
    let ret = ((byte as i32 >> shift) & 1) as i32;
    b.endbit += 1;
    if b.endbit > 7 {
        b.endbit = 0;
        b.endbyte += 1;
        b.ptr = b.endbyte;
    }
    ret
}
pub fn oggpackB_readinit<'a>(buf: &'a mut [u8]) -> OggPackBuffer<'a> {
    oggpack_readinit(buf)
}
pub fn oggpackB_read(b: &mut OggPackBuffer<'_>, mut bits: i32) -> i64 {
    fn set_error(b: &mut OggPackBuffer<'_>) {
        b.ptr = b.storage;
        b.endbyte = b.storage;
        b.endbit = 1;
    }
    let m_i32 = 32 - bits;
    if m_i32 < 0 || m_i32 > 32 {
        set_error(b);
        return -1;
    }
    bits += b.endbit;
    let bits_total = bits;
    let remaining = b.storage.saturating_sub(b.endbyte);
    if remaining <= 4 {
        let need_bytes = ((bits_total + 7) >> 3) as usize;
        if b.endbyte > b.storage.saturating_sub(need_bytes) {
            set_error(b);
            return -1;
        } else if bits_total == 0 {
            return 0;
        }
    }
    let p = b.ptr;
    let endbit_u32 = b.endbit as u32;
    let mut ret_u: u64 = (b.buffer[p] as u64) << (24u32 + endbit_u32);
    if bits_total > 8 {
        ret_u |= (b.buffer[p + 1] as u64) << (16u32 + endbit_u32);
        if bits_total > 16 {
            ret_u |= (b.buffer[p + 2] as u64) << (8u32 + endbit_u32);
            if bits_total > 24 {
                ret_u |= (b.buffer[p + 3] as u64) << endbit_u32;
                if bits_total > 32 && b.endbit != 0 {
                    ret_u |= (b.buffer[p + 4] as u64) >> (8u32 - endbit_u32);
                }
            }
        }
    }
    let m_u32 = m_i32 as u32;
    ret_u = ((ret_u & 0xffff_ffffu64) >> (m_u32 >> 1)) >> ((m_u32 + 1) >> 1);
    let advance_bytes = (bits_total >> 3) as usize;
    b.ptr = b.ptr.saturating_add(advance_bytes);
    b.endbyte = b.endbyte.saturating_add(advance_bytes);
    b.endbit = (bits_total & 7) as i32;
    ret_u as i64
}
pub fn oggpackB_reset(b: &mut OggPackBuffer<'_>) {
    oggpack_reset(b);
}
pub fn oggpackB_writecheck(b: &OggPackBuffer<'_>) -> i32 {
    oggpack_writecheck(b)
}
pub fn oggpackB_writeclear(b: &mut OggPackBuffer<'_>) {
    oggpack_writeclear(b);
}
pub fn oggpackB_writeinit(b: &mut OggPackBuffer<'static>) {
    oggpack_writeinit(b);
}
pub fn oggpackB_writetrunc(b: &mut OggPackBuffer<'_>, mut bits: usize) {
    let bytes = bits >> 3;
    bits -= bytes * 8;
    b.ptr = bytes;
    b.endbit = bits as i32;
    b.endbyte = bytes;
    if let Some(byte) = b.buffer.get_mut(b.ptr) {
        let mask = MASK_8B[bits as usize];
        *byte &= mask;
    }
}
pub fn oggpack_bytes(b: &OggPackBuffer<'_>) -> usize {
    debug_assert!((0..=7).contains(&b.endbit), "endbit should be in 0..=7");
    b.endbyte + ((b.endbit + 7) / 8) as usize
}
pub fn oggpack_get_buffer<'a>(b: &'a mut OggPackBuffer<'a>) -> &'a mut [u8] {
    &mut *b.buffer
}
pub fn oggpack_look1(b: &OggPackBuffer<'_>) -> i64 {
    if b.endbyte >= b.storage {
        return -1;
    }
    let byte = match b.buffer.get(b.ptr) {
        Some(&v) => v,
        None => return -1,
    };
    let shift = b.endbit as u32;
    match byte.checked_shr(shift) {
        Some(v) => (v & 1) as i64,
        None => -1,
    }
}
pub fn oggpack_look(b: &OggPackBuffer, bits: i32) -> i64 {
    if bits < 0 || bits > 32 {
        return -1;
    }
    let endbit_i = b.endbit;
    let mut bits_total = bits + endbit_i;
    if bits_total == 0 {
        return 0;
    }
    let needed_bytes = ((bits_total + 7) >> 3) as usize;
    let avail_len = b.storage.min(b.buffer.len());
    let base = b.ptr;
    if base > avail_len.saturating_sub(needed_bytes) {
        return -1;
    }
    let buf = &b.buffer;
    let ebit = endbit_i as u32;
    let mut ret: u64 = (buf[base] as u64) >> ebit;
    if bits_total > 8 {
        ret |= (buf[base + 1] as u64) << (8 - ebit);
        if bits_total > 16 {
            ret |= (buf[base + 2] as u64) << (16 - ebit);
            if bits_total > 24 {
                ret |= (buf[base + 3] as u64) << (24 - ebit);
                if bits_total > 32 && endbit_i != 0 {
                    ret |= (buf[base + 4] as u64) << (32 - ebit);
                }
            }
        }
    }
    let m = MASK[bits as usize] as u64;
    (ret & m) as i64
}
pub fn oggpack_read1(b: &mut OggPackBuffer<'_>) -> Option<u8> {
    let storage = b.storage.min(b.buffer.len());
    if b.endbyte >= storage {
        b.ptr = storage;
        b.endbyte = storage;
        b.endbit = 1;
        return None;
    }
    let byte = *b.buffer.get(b.endbyte)?;
    let bit = ((byte as u32) >> (b.endbit as u32)) & 1;
    b.endbit += 1;
    if b.endbit > 7 {
        b.endbit = 0;
        b.endbyte = (b.endbyte + 1).min(storage);
    }
    b.ptr = b.endbyte;
    Some(bit as u8)
}
pub fn oggpack_readinit<'a>(buf: &'a mut [u8]) -> OggPackBuffer<'a> {
    let storage_len = buf.len();
    OggPackBuffer {
        endbyte: 0,
        endbit: 0,
        buffer: buf,
        ptr: 0,
        storage: storage_len,
    }
}
pub fn oggpack_read(b: &mut OggPackBuffer<'_>, mut bits: i32) -> i64 {
    fn fail(b: &mut OggPackBuffer<'_>) -> i64 {
        b.ptr = b.storage;
        b.endbyte = b.storage;
        b.endbit = 1;
        -1
    }
    if bits < 0 || bits > 32 {
        return fail(b);
    }
    let m: u32 = MASK[bits as usize];
    bits += b.endbit;
    if b.endbyte >= b.storage.saturating_sub(4) {
        let need_bytes = ((bits + 7) >> 3) as usize;
        if b.endbyte > b.storage.saturating_sub(need_bytes) {
            return fail(b);
        } else if bits == 0 {
            return 0;
        }
    }
    let p = b.ptr;
    let buf = &b.buffer;
    let mut ret_u: u32 = (buf[p] as u32) >> (b.endbit as u32);
    if bits > 8 {
        let sh1 = (8 - b.endbit) as u32;
        ret_u |= (buf[p + 1] as u32) << sh1;
        if bits > 16 {
            let sh2 = (16 - b.endbit) as u32;
            ret_u |= (buf[p + 2] as u32) << sh2;
            if bits > 24 {
                let sh3 = (24 - b.endbit) as u32;
                ret_u |= (buf[p + 3] as u32) << sh3;
                if bits > 32 && b.endbit != 0 {
                    let sh4 = (32 - b.endbit) as u32;
                    ret_u |= (buf[p + 4] as u32) << sh4;
                }
            }
        }
    }
    ret_u &= m;
    let byte_advance = (bits / 8) as usize;
    b.ptr += byte_advance;
    b.endbyte += byte_advance;
    b.endbit = (bits & 7) as i32;
    ret_u as i64
}
pub fn oggpack_reset(b: &mut OggPackBuffer<'_>) {
    if b.buffer.is_empty() {
        return;
    }
    b.ptr = 0;
    b.buffer[0] = 0;
    b.endbyte = 0;
    b.endbit = b.endbyte as i32;
}
pub fn oggpack_writecheck(b: &OggPackBuffer<'_>) -> i32 {
    if b.storage == 0 || b.buffer.is_empty() {
        -1
    } else {
        0
    }
}
pub fn oggpack_writeclear(b: &mut OggPackBuffer<'_>) {
    b.buffer = &mut [];
    b.endbyte = 0;
    b.endbit = 0;
    b.ptr = 0;
    b.storage = 0;
}
pub fn oggpack_writeinit(b: &mut OggPackBuffer<'static>) {
    const DEFAULT_STORAGE: usize = 256;
    let buf: &'static mut [u8] = Box::leak(vec![0u8; DEFAULT_STORAGE].into_boxed_slice());
    b.endbyte = 0;
    b.endbit = 0;
    b.buffer = buf;
    b.ptr = 0;
    b.storage = DEFAULT_STORAGE;
    if !b.buffer.is_empty() {
        b.buffer[0] = 0;
    }
}
pub fn oggpack_writetrunc(b: &mut OggPackBuffer<'_>, bits: usize) {
    let bytes = bits >> 3;
    let rem_bits = (bits & 7) as i32;
    b.ptr = bytes;
    b.endbyte = bytes;
    b.endbit = rem_bits;
    if b.ptr < b.buffer.len() {
        let m = MASK[rem_bits as usize] as u8;
        b.buffer[b.ptr] &= m;
    }
}
mod drv; fn main(){ drv::run(); }
