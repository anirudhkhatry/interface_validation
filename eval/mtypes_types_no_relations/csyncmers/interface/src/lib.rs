#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct MinimizerResult {
    pub minimizer_hash: u128,
    pub kmer_position: usize,
    pub smer_position: usize,
}
pub fn base_to_bits(base: u8) -> u8 { unimplemented!() }
pub fn complement_base(base: u8) -> u8 { unimplemented!() }
pub fn add_minimizer(results: &mut [MinimizerResult], size: &mut usize, minimizer_hash: u128, kmer_position: usize, smer_position: usize) { unimplemented!() }
pub fn compute_closed_syncmers(sequence_input: &[u8], len: usize, K: usize, S: usize, results: &mut [MinimizerResult], num_results: &mut usize) { unimplemented!() }
pub fn compute_closed_syncmers_naive(sequence: &[u8], seq_len: usize, K: usize, S: usize, results: &mut [MinimizerResult], num_results: &mut usize) { unimplemented!() }
