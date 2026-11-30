#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct PgnBuffer {
    pub buf: Vec<u8>,
    pub length: usize,
    pub size: usize,
}
pub struct PgnComment {
    pub position: i32,
    pub value: Box<PgnBuffer>,
}
pub struct PgnComments {
    pub values: Vec<PgnComment>,
    pub length: usize,
    pub size: usize,
}
pub struct PgnCoordinate {
    pub file: u8,
    pub rank: i32,
}
pub struct PgnMetadataItem {
    pub key: Box<PgnBuffer>,
    pub value: Box<PgnBuffer>,
}
pub struct PgnMetadata {
    pub items: Vec<PgnMetadataItem>,
    pub length: usize,
    pub size: usize,
}
pub struct PgnAlternativeMoves {
    pub values: Vec<Box<PgnMoves>>,
    pub length: usize,
    pub size: usize,
}
pub struct PgnMove {
    pub piece: i32,
    pub promoted_to: i32,
    pub notation: [u8; 16],
    pub castles: i32,
    pub captures: bool,
    pub en_passant: bool,
    pub check: i32,
    pub from: PgnCoordinate,
    pub dest: PgnCoordinate,
    pub annotation: i32,
    pub comments: Option<Box<PgnComments>>,
    pub alternatives: Option<Box<PgnAlternativeMoves>>,
}
pub struct PgnMovesItem {
    pub white: PgnMove,
    pub black: PgnMove,
}
pub struct PgnMoves {
    pub values: Vec<PgnMovesItem>,
    pub length: usize,
    pub size: usize,
}
pub struct Pgn {
    pub metadata: Option<Box<PgnMetadata>>,
    pub moves: Option<Box<PgnMoves>>,
    pub score: i32,
}
pub fn __pgn_check_from_string(str: &[u8], consumed: &mut usize) -> i32 { unimplemented!() }
pub fn pgn_check_from_string(str: &[u8]) -> i32 { unimplemented!() }
pub fn __pgn_annotation_nag_from_string(str: &[u8], consumed: &mut usize) -> i32 { unimplemented!() }
pub fn __pgn_annotation_from_string(str: &[u8], consumed: &mut usize) -> i32 { unimplemented!() }
pub fn pgn_annotation_from_string(str: &[u8]) -> i32 { unimplemented!() }
pub fn pgn_annotation_to_string(annotation: i32, dest: &mut [u8]) -> usize { unimplemented!() }
pub fn pgn_buffer_init() -> Box<PgnBuffer> { unimplemented!() }
pub fn pgn_buffer_grow(buf: &mut PgnBuffer) { unimplemented!() }
pub fn pgn_buffer_reset(buf: &mut PgnBuffer) { unimplemented!() }
pub fn pgn_buffer_equal(buf: &PgnBuffer, str: &[u8]) -> bool { unimplemented!() }
pub fn pgn_buffer_append(buf: &mut PgnBuffer, ch: u8) { unimplemented!() }
pub fn pgn_buffer_append_null_terminator(buf: &mut PgnBuffer) { unimplemented!() }
pub fn pgn_buffer_concat(buf: &mut PgnBuffer, str: &[u8]) { unimplemented!() }
pub fn pgn_buffer_detach(buf: Box<PgnBuffer>) -> Vec<u8> { unimplemented!() }
pub fn pgn_buffer_cleanup(buf: Box<PgnBuffer>) { unimplemented!() }
pub fn pgn_comment_init(comment: &mut PgnComment) { unimplemented!() }
pub fn pgn_comment_value(comment: &PgnComment) -> &[u8] { unimplemented!() }
pub fn __pgn_comment_from_string(str: &[u8], consumed: &mut usize) -> PgnComment { unimplemented!() }
pub fn pgn_comment_cleanup(comment: &mut PgnComment) { unimplemented!() }
pub fn pgn_comments_init() -> Box<PgnComments> { unimplemented!() }
pub fn pgn_comments_push(comments: &mut PgnComments, comment: PgnComment) { unimplemented!() }
pub fn pgn_comments_poll(comments: &mut Option<Box<PgnComments>>, pos: i32, str: &[u8]) -> usize { unimplemented!() }
pub fn pgn_comments_get_first_after_alternative_index(comments: &PgnComments) -> i32 { unimplemented!() }
pub fn pgn_comments_cleanup(comments: Box<PgnComments>) { unimplemented!() }
pub fn pgn_coordinate_file_as_index(file: u8) -> i32 { unimplemented!() }
pub fn pgn_cursor_skip_whitespace(str: &[u8], cursor: &mut usize) -> bool { unimplemented!() }
pub fn pgn_cursor_revisit_whitespace(str: &[u8], cursor: &mut usize) -> bool { unimplemented!() }
pub fn pgn_cursor_skip_comment(str: &[u8], cursor: &mut usize) -> bool { unimplemented!() }
pub fn pgn_cursor_skip_newline(str: &[u8], cursor: &mut usize) -> bool { unimplemented!() }
pub fn __pgn_export() { unimplemented!() }
pub fn pgn_piece_from_char(ch: u8) -> i32 { unimplemented!() }
pub fn pgn_piece_to_string(piece: i32) -> Option<&'static [u8]> { unimplemented!() }
pub fn __pgn_metadata_item_init(item: &mut PgnMetadataItem) { unimplemented!() }
pub fn __pgn_metadata_item_cleanup(item: &mut PgnMetadataItem) { unimplemented!() }
pub fn pgn_metadata_init() -> Box<PgnMetadata> { unimplemented!() }
pub fn __pgn_metadata_from_string(str: &[u8], consumed: &mut usize) -> Option<Box<PgnMetadata>> { unimplemented!() }
pub fn pgn_metadata_from_string(str: &[u8]) -> Option<Box<PgnMetadata>> { unimplemented!() }
pub fn pgn_metadata_insert(metadata: &mut PgnMetadata, key: &[u8], value: &[u8]) { unimplemented!() }
pub fn pgn_metadata_get<'a>(metadata: &'a PgnMetadata, key: &[u8]) -> Option<&'a [u8]> { unimplemented!() }
pub fn pgn_metadata_delete(metadata: &mut PgnMetadata, key: &[u8]) { unimplemented!() }
pub fn pgn_metadata_cleanup(metadata: Box<PgnMetadata>) { unimplemented!() }
pub fn __pgn_move_from_string(str: &[u8], consumed: &mut usize) -> PgnMove { unimplemented!() }
pub fn pgn_move_from_string(str: &[u8]) -> PgnMove { unimplemented!() }
pub fn pgn_move_to_string(r#move: &PgnMove, dest: &mut [u8]) -> usize { unimplemented!() }
pub fn __pgn_moves_from_string(str: &[u8], consumed: &mut usize) -> Box<PgnMoves> { unimplemented!() }
pub fn pgn_moves_from_string(str: &[u8]) -> Box<PgnMoves> { unimplemented!() }
pub fn pgn_alternative_moves_init() -> Box<PgnAlternativeMoves> { unimplemented!() }
pub fn pgn_alternative_moves_poll(alt: &mut Option<Box<PgnAlternativeMoves>>, placeholder: &mut Option<Box<PgnComments>>, str: &[u8], expect: i32) -> usize { unimplemented!() }
pub fn pgn_alternative_moves_push(alt: &mut PgnAlternativeMoves, moves: Box<PgnMoves>) { unimplemented!() }
pub fn pgn_alternative_moves_cleanup(alt: Box<PgnAlternativeMoves>) { unimplemented!() }
pub fn pgn_moves_init() -> Box<PgnMoves> { unimplemented!() }
pub fn pgn_moves_push(moves: &mut PgnMoves, __moves: PgnMovesItem) { unimplemented!() }
pub fn pgn_moves_cleanup(moves: Box<PgnMoves>) { unimplemented!() }
pub fn __pgn_score_from_string(str: &[u8], consumed: &mut usize) -> i32 { unimplemented!() }
pub fn pgn_score_from_string(str: &[u8]) -> i32 { unimplemented!() }
pub fn pgn_score_to_string(score: i32) -> &'static [u8] { unimplemented!() }
pub fn pgn_init() -> Box<Pgn> { unimplemented!() }
pub fn pgn_cleanup(pgn: Box<Pgn>) { unimplemented!() }
pub fn pgn_parse_metadata(str: &[u8]) -> Option<Box<PgnMetadata>> { unimplemented!() }
pub fn pgn_parse_move(str: &[u8]) -> PgnMove { unimplemented!() }
pub fn pgn_parse_moves(str: &[u8]) -> Box<PgnMoves> { unimplemented!() }
pub fn pgn_parse_score(str: &[u8]) -> i32 { unimplemented!() }
pub fn pgn_parse(pgn: &mut Pgn, str: &[u8]) -> usize { unimplemented!() }
pub fn fmt_print(pgn: &Pgn) { unimplemented!() }
