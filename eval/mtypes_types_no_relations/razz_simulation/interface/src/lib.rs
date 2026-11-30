#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct decided_cards { _opaque: () }
pub struct CardImpl {
    pub card: u8,
}
pub fn write_card(csr: i32, c: &mut CardImpl) { unimplemented!() }
pub fn get_card_suit_rank(c: &CardImpl) -> i32 { unimplemented!() }
pub fn get_card_rank(c: &CardImpl) -> i32 { unimplemented!() }
pub fn get_card_suit(c: &CardImpl) -> i32 { unimplemented!() }
pub fn create_card(csr: i32) -> Option<Box<CardImpl>> { unimplemented!() }
pub fn sort_card_after(before: Option<&CardImpl>, new: &CardImpl, after: Option<&CardImpl>) -> i32 { unimplemented!() }
pub fn sort_card_by_rank(before: Option<&CardImpl>, new: &CardImpl, after: Option<&CardImpl>) -> i32 { unimplemented!() }
pub fn strtocard(str: &str) -> Option<Box<CardImpl>> { unimplemented!() }
pub fn cardtostr(c: i32) -> Option<&'static str> { unimplemented!() }
pub fn ranktostr(r: i32) -> Option<&'static str> { unimplemented!() }
pub fn destroy_card(c_ptr: &mut Option<Box<CardImpl>>) { unimplemented!() }
pub fn strtorank(str: &str) -> i32 { unimplemented!() }
pub fn create_hand<T>(max: u8, sorter: Option<fn(Option<&CardImpl>, &CardImpl, Option<&CardImpl>) -> i32>) -> Option<Box<T>> { unimplemented!() }
pub fn reset_hand<T>(h: &mut T) { unimplemented!() }
pub fn insert_into_hand<T>(h: &mut T, c: &CardImpl) { unimplemented!() }
pub fn count_cards_in_hand<T>(h: &T) -> usize { unimplemented!() }
pub fn get_max_of_hand<T>(h: &T) -> usize { unimplemented!() }
pub fn get_max_rank_of_hand<T>(h: &T) -> i32 { unimplemented!() }
pub fn iterate_hand<T>(h: &mut T, itr_fn: fn(usize, usize, &CardImpl) -> i32) { unimplemented!() }
pub fn remove_from_hand<T>(h: &mut T, c: i32) { unimplemented!() }
pub fn destroy_hand<T>(h_ptr: &mut Option<Box<T>>) { unimplemented!() }
pub fn is_card_in_deck<T>(c: i32, d: &T) -> i32 { unimplemented!() }
pub fn deal_from_deck<'a, T>(d: &'a mut T) -> Option<&'a CardImpl> { unimplemented!() }
pub fn strip_card_from_deck<T>(c: i32, d: &mut T) { unimplemented!() }
pub fn create_shuffled_deck<T>() -> Option<Box<T>> { unimplemented!() }
pub fn destroy_deck<T>(d_ptr: &mut Option<Box<T>>) { unimplemented!() }
pub fn simulate_razz_game<T>(decided_cards: &decided_cards, game_count: usize, arg: &mut T, listener: fn(&mut T, i32)) -> i32 { unimplemented!() }
