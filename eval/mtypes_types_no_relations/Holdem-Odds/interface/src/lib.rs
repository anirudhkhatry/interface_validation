#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Bucket { _opaque: () }
pub struct Card {
    pub rank: i32,
    pub suit: i32,
}
pub fn CardCompare(a: &Card, b: &Card) -> i32 { unimplemented!() }
pub fn CardEqual(a: &Card, b: &Card) -> bool { unimplemented!() }
pub fn CardIsValid(c: &Card) -> bool { unimplemented!() }
pub fn CardSwap(a: &mut Card, b: &mut Card) { unimplemented!() }
pub fn HandCompare(hand1: &[Card], hand2: &[Card]) -> i32 { unimplemented!() }
pub fn HandClassify(cards: &[Card]) -> i32 { unimplemented!() }
pub fn HandIsValid(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsStraightFlush(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsWheelFlush(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsFourOfAKind(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsFullHouse(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsFlush(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsStraight(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsWheel(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsThreeOfAKind(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsTwoPair(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsPair(cards: &[Card]) -> bool { unimplemented!() }
pub fn HandIsHighCard(cards: &[Card]) -> bool { unimplemented!() }
pub fn indexOf(arg1: i8, arg2: &[i8], arg3: usize) -> usize { unimplemented!() }
pub fn NewCard(arg1: i32, arg2: i32) -> Card { unimplemented!() }
pub fn NewCardFromChars(arg1: i8, arg2: i8) -> Card { unimplemented!() }
pub fn NewCardFromString(arg1: &str) -> Card { unimplemented!() }
pub fn CharToRank(arg1: i8) -> i32 { unimplemented!() }
pub fn CharToSuit(arg1: i8) -> i32 { unimplemented!() }
pub fn CardToString(arg1: &mut [i8], arg2: &Card) { unimplemented!() }
pub fn BucketAdd(arg1: &mut Bucket, arg2: &Card) { unimplemented!() }
pub fn DeckShuffle(arg1: &mut [Card], arg2: usize, arg3: usize) { unimplemented!() }
pub fn NewDeck(arg1: &mut [Card], arg2: &[Card], arg3: usize) { unimplemented!() }
pub fn HandSort(arg1: &mut [Card]) { unimplemented!() }
