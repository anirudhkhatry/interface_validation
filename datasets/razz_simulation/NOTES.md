# razz_simulation (CRUST-bench) — Razz poker Monte-Carlo simulation

Source: `c/card.{c,h}`, `c/razz_simulation.{c,h}`, `c/razz.c`; prescribed interface:
`rust_interface/{card,razz_simulation}.rs`.

**Slice** (`slice/card_slice.c`, verbatim excerpts of `card.h`/`card.c`; the two getter prototypes
from `card.h` are repeated because `get_card_suit_rank` calls them before their definitions):
the enums `card_suit_rank`, `card_rank`, `card_suit`, `struct card_impl` (one `uint8_t`: 3 suit
bits, 5 rank bits — the `#define`s live inside the struct body), `write_card`,
`get_card_suit_rank` (calls `get_card_suit`, `get_card_rank`), `get_card_rank`, `get_card_suit`,
`create_card` (malloc + `write_card` + free/NULL), `sort_card_after`, `sort_card_by_rank`
(calls `get_card_rank`). 7 of 45 C functions.

**Excluded**
- Collections, hands, decks: `insert_into_collection`, `iterate_collection`,
  `append_into_collection`, `detach_from_collection`, `remove_from_collection_under_itr`,
  `destroy_collection*`, `destroy_card_payload`, `create_hand`, `reset_hand`, `insert_into_hand`,
  `count_cards_in_hand`, `get_max_of_hand`, `get_max_rank_of_hand`, `iterate_hand`,
  `remove_from_hand*`, `destroy_hand`, `destroy_card`, `destroy_deck`: doubly linked lists of
  `struct card_collection` (pointer-to-struct fields), `T**` parameters, `void**` payloads,
  function-pointer fields/callbacks (`card_sorter`, `card_iterator`); Rust `Option<Box<..>>`.
- `is_card_in_deck`, `deal_from_deck`, `strip_card_from_deck`, `create_shuffled_deck`:
  `struct card_deck_impl { char card_count; card cards[CARD_COUNT]; }` (an inline array of
  structs; Rust `[Card; 52]` field), `lrand48`.
- `strtocard`, `cardtostr`, `ranktostr`, `strtorank`: strings.
- `razz_simulation.c`, `razz.c`: hands/decks, callbacks with `void*` args, `getopt`, I/O.

**Prescribed interface** (normalised)
- `CardSuitRank`, `CardRank`, `CardSuit` are field-less Rust enums declared in the C order
  (incl. `CardCount`/`InvalidCard`, `RankCount`/`InvalidRank`, `SuitCount`/`InvalidSuit`): written
  as their `i32` discriminant (as the C enum), C range as precondition.
- `struct Card { card: u8 }` as in RBench (the field is private there).
- Methods → free functions: `Card::write_card(csr) -> Self`, `get_card_*(&self)`,
  `Card::create_card(csr) -> Option<Self>`.
- `const card *` that may be NULL → `&Option<Card>`: `OptionIf(NonNull(p), Card { card: (*p).card })`,
  precondition `NonNull(p) => ValidRegion(p, 1)`.

**Idioms**: out-parameter → returned value (`write_card`), bit-packed byte ↔ enum getters,
`malloc`'d result or NULL → `Option<T>` by value, nullable pointers → `&Option<T>`.

## Reference contracts (N = 2)
46 obligations: 44 valid, **2 timeouts** at the default 30 s budget (check D-entry of
`write_card`: two copies of a 54-case `switch`; D-entry of `create_card`, which calls it).
Statuses: 5 certified, 2 inconclusive (`write_card`, `create_card`). With a 300 s budget
(`checks.CHECK_TIMEOUT_S = 300`, scratch run) both are decided: **all 7 certified**.

`create_card` contract is restricted to `0 <= csr <= 51` (the `Some` case). The faithful contract
`OptionIf(NonNull(Return), Card { card: Post((*Return).card) })` for all `csr` (NULL for
`CARD_COUNT`/`INVALID_CARD`) cannot be checked: see tool bugs below. Its observation list is
empty (`ret` is a pointer: "cannot compare PtrV with PtrV").

## Faults
| fault | result |
|---|---|
| `write_card`: returned card from `Pre` of the out-parameter | rejected by B and D (natively confirmed) |
| `sort_card_by_rank`: `before` always `None` | rejected by B (natively confirmed) |
| `sort_card_after`: `after` mapped from `before` | rejected by B (natively confirmed) |
| `get_card_rank`: 1-based rank (`Return + 1`) | **accepted** (intent gap: injective re-labelling) |
| `create_card`: `Option` dropped (`-> Card`) | rejected by A (prescribed signature) |

## Findings
- Prescribed interface adequate for the slice; `sort_card_*` take `&Option<Card>` where C takes
  nullable pointers, matching the C exactly. `create_card` returning `Option<Self>` by value
  drops the heap identity, which the C uses only to free it (fine).
- **Tool bugs**: (1) a guarded read through a returned pointer, `OptionIf(NonNull(Return),
  ... Post((*Return).card))` (also `If(NonNull(Return), Some(..), None)`), crashes the evaluator
  on the NULL path (`TypeError` in `field_region`: the NULL pointer has no region; reported as
  the counterexample "contract can be evaluated"): `If`/`OptionIf` evaluate both branches
  eagerly. (2) a pointer-valued `ret` observation cannot be compared (documented limitation), so
  a malloc-returning function needs an empty observation list.
- 30 s is too short for check D on a large `switch` (54 cases, two copies); 300 s suffices.
