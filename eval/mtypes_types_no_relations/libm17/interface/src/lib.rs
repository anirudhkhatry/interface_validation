#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Lsf {
    pub dst: [u8; 6],
    pub src: [u8; 6],
    pub r#type: [u8; 2],
    pub meta: [u8; 14],
    pub crc: [u8; 2],
}
pub fn golay24_encode(data: u16) -> u32 { unimplemented!() }
pub fn s_popcount(r#in: &[u16], siz: usize) -> u32 { unimplemented!() }
pub fn q_abs_diff(v1: u16, v2: u16) -> u16 { unimplemented!() }
pub fn int_to_soft(out: &mut [u16], r#in: u16, len: usize) { unimplemented!() }
pub fn soft_to_int(r#in: &[u16], len: usize) -> u16 { unimplemented!() }
pub fn add16(a: u16, b: u16) -> u16 { unimplemented!() }
pub fn sub16(a: u16, b: u16) -> u16 { unimplemented!() }
pub fn div16(a: u16, b: u16) -> u16 { unimplemented!() }
pub fn mul16(a: u16, b: u16) -> u16 { unimplemented!() }
pub fn soft_bit_XOR(a: u16, b: u16) -> u16 { unimplemented!() }
pub fn soft_bit_NOT(a: u16) -> u16 { unimplemented!() }
pub fn soft_XOR(out: &mut [u16], a: &[u16], b: &[u16], len: usize) { unimplemented!() }
pub fn CRC_M17(r#in: &[u8], len: usize) -> u16 { unimplemented!() }
pub fn decode_callsign_bytes(outp: &mut [u8], inp: &[u8]) { unimplemented!() }
pub fn decode_callsign_value(outp: &mut [u8], inp: usize) { unimplemented!() }
pub fn encode_callsign_bytes(out: &mut [u8], inp: &[u8]) -> i8 { unimplemented!() }
pub fn encode_callsign_value(out: &mut usize, inp: &[u8]) -> i8 { unimplemented!() }
pub fn send_preamble(out: &mut [f32], cnt: &mut u32, r#type: i32) { unimplemented!() }
pub fn send_syncword(out: &mut [f32], cnt: &mut u32, syncword: u16) { unimplemented!() }
pub fn send_data(out: &mut [f32], cnt: &mut u32, r#in: &[u8]) { unimplemented!() }
pub fn send_eot(out: &mut [f32], cnt: &mut u32) { unimplemented!() }
pub fn send_frame(out: &mut [f32], data: &[u8], r#type: i32, lsf: &Lsf, lich_cnt: u8, r#fn: u16) { unimplemented!() }
pub fn conv_encode_stream_frame(out: &mut [u8], r#in: &[u8], r#fn: u16) { unimplemented!() }
pub fn conv_encode_packet_frame(out: &mut [u8], r#in: &[u8]) { unimplemented!() }
pub fn conv_encode_LSF(out: &mut [u8], r#in: &Lsf) { unimplemented!() }
pub fn LSF_CRC(r#in: &Lsf) -> u16 { unimplemented!() }
pub fn extract_LICH(outp: &mut [u8], cnt: u8, inp: &Lsf) { unimplemented!() }
pub fn unpack_LICH(out: &mut [u8], r#in: &[u8]) { unimplemented!() }
pub fn golay24_sdecode(codeword: &[u16]) -> u16 { unimplemented!() }
pub fn decode_LICH(outp: &mut [u8], inp: &[u16]) { unimplemented!() }
pub fn encode_LICH(outp: &mut [u8], inp: &[u8]) { unimplemented!() }
pub fn reorder_bits(outp: &mut [u8], inp: &[u8]) { unimplemented!() }
pub fn reorder_soft_bits(outp: &mut [u16], inp: &[u16]) { unimplemented!() }
pub fn eucl_norm(in1: &[f32], in2: &[i8], n: usize) -> f32 { unimplemented!() }
pub fn randomize_bits(inp: &mut [u8]) { unimplemented!() }
pub fn randomize_soft_bits(inp: &mut [u16]) { unimplemented!() }
pub fn slice_symbols(out: &mut [u16], inp: &[f32]) { unimplemented!() }
pub fn viterbi_decode(out: &mut [u8], r#in: &[u16], len: usize) -> u32 { unimplemented!() }
pub fn viterbi_decode_punctured(out: &mut [u8], r#in: &[u16], punct: &[u8], in_len: usize, p_len: usize) -> u32 { unimplemented!() }
pub fn viterbi_decode_bit(s0: u16, s1: u16, pos: usize) { unimplemented!() }
pub fn viterbi_chainback(out: &mut [u8], pos: usize, len: usize) -> u32 { unimplemented!() }
pub fn viterbi_reset() { unimplemented!() }
