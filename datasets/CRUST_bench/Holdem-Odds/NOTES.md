# Holdem-Odds (CRUST-bench) — Texas hold'em hand evaluation

Source: `c/cards.{c,h}`, `c/hands.{c,h}`, `c/bucket.{c,h}`, `c/deck.{c,h}`, `c/holdemodds.c`;
prescribed interface: `rust_interface/{cards,hands,bucket,deck,holdemodds}.rs`.

**Slice** (`slice/holdem_slice.c`, verbatim + the needed enum/struct/`#define` lines;
preconditions are in `reference/contracts.json`): `CardCompare`, `CardEqual`, `CardIsValid`,
`CardSwap`, `HandCompare` (calls `HandClassify` twice and `CardCompare`), `HandClassify`
(calls the helpers), `HandIsValid` (calls `CardIsValid`), and the 11 static helpers
`HandIsStraightFlush`, `HandIsWheelFlush`, `HandIsFourOfAKind`, `HandIsFullHouse`, `HandIsFlush`,
`HandIsStraight`, `HandIsWheel`, `HandIsThreeOfAKind`, `HandIsTwoPair`, `HandIsPair`,
`HandIsHighCard`. 18 of 29 C functions (without `main`/`usage`).

**Excluded**
- `NewCard`: reads the file-scope `Card INVALID_CARD` (not `const`, never written) →
  `unsupported: mutable global variable INVALID_CARD is not modelled` (tried; it also made
  `CardIsValid` inconclusive through the D-cut in `NewCard`).
- `indexOf`, `CharToRank`, `CharToSuit`, `NewCardFromChars`, `NewCardFromString`, `CardToString`:
  string literals `RANK_CHARS`/`SUIT_CHARS`, `strlen`; Rust `char`/`&str`/`String`.
- `HandSort`: local array of `Bucket` structs → `unsupported: local array of Bucket` (tried in a
  scratch copy); `memcpy` from a struct-array field.
- `BucketAdd`: Rust `Bucket { cards: [Option<Card>; 4], count }`; tried in a scratch copy: the
  front end models the *inline array field* `Card cards[4]` as a pointer field (input value
  `'cards': 'NULL'`) and reports a spurious "NULL write" for `bucket->cards[bucket->count] = *card`
  (tool bug).
- `DeckShuffle` (`rand()`), `NewDeck` (Rust `new_deck() -> Vec<Card>`, calls `NewCard`),
  `main`/`usage` (I/O).

**Prescribed interface** (normalised)
- `Rank`, `Suit`, `HandType` are field-less Rust enums; the DSL has no enum types, so each is written
  as its discriminant (`i32`, like the C enum), with the C enum range as precondition. `Card` is
  `struct Card { rank: i32, suit: i32 }`.
- `&[Card; 5]` is written as a 5-tuple `&(Card, Card, Card, Card, Card)`: the DSL's `Slice`
  needs integer elements ("Slice needs a pointer to integers"), so arrays of structs are mapped
  element-wise with `Offset(cards, i)`.
- Methods `Card::is_valid(&self)` → free function `is_valid(c: &Card)`.
- **`HandType` order differs**: C declares `... Wheel, Straight, ... WheelFlush, StraightFlush`,
  RBench `... Straight, Wheel, ... StraightFlush, WheelFlush`. The faithful `hand_classify`
  mapping permutes the discriminant: `If(Return == 5, 6, If(Return == 6, 5, If(Return == 10, 11,
  If(Return == 11, 10, Return))))`.

**Idioms**: C enums ↔ Rust enums (incl. a permuted one); struct pointers → `&Card`/`&mut Card`;
fixed-size struct arrays; boolean predicates over sorted hands; comparator returning a difference.

## Reference contracts (N = 5, 30 s budget)
124 obligations: 117 valid, **7 timeouts** (all in `HandCompare`: its A/B/D checks and the D-cuts
of `HandClassify`×2 and `CardCompare` inside it; ~5 min per run). Statuses: 13 certified,
2 validated (`CardIsValid`, `HandIsFlush`), 3 inconclusive (`HandCompare`; `HandClassify` and
`CardCompare` only through their D-cuts in `HandCompare` — their own A/B/D obligations are valid).

## Faults
| fault | result |
|---|---|
| `hand_classify` passes the C discriminant through (`beta = Return`), ignoring RBench's Straight/Wheel order | **accepted** (intent gap: a permutation of enum values is information-preserving) |
| `card_equal`: second card's suit taken from the first card | rejected by B (natively confirmed) |
| `card_swap`: card1 expected from `Pre` | rejected by A (post-state correspondence) |
| `card_compare` normalised to -1/0/1 | rejected by D (natively confirmed: ret 3 vs 1 both map to 1). The C returns a rank *difference* and RBench keeps `i32`, so a Rust `Ordering`-style port is not faithful to the C's observable result |

## Findings
- **Interface problem (RBench)**: RBench's `HandType` swaps `Straight`/`Wheel` and
  `StraightFlush`/`WheelFlush` relative to C and derives `Ord`. A Rust `hand_classify` that returns
  the same *named* variant as C is the faithful port, but then any Rust code comparing `HandType`s
  with `Ord` (e.g. a `hand_compare` written as `hand1_type.cmp(&hand2_type)` or `as i32`
  differences) ranks a wheel above a straight (and a wheel flush above a straight flush) —
  the opposite of the C (and of poker). `hand_compare` must therefore return the C difference of
  the *C* values, which the reference contract states (`beta = Return`). The checker cannot tell
  the faithful permuted mapping from the identity (fault 1 is accepted): enum *names* are not part
  of the normalised interface.
- `HandClassify` relies on sorted input (comment: "must be sorted"); this is not a precondition of
  memory safety, so the contract has none, and the classification of unsorted hands is simply
  whatever the C computes.
- Tool gaps: slices of structs, enum types, mutable-but-never-written globals of struct type, local
  struct arrays, inline array fields in structs (spurious NULL write), solver timeouts on
  `HandCompare` (two classifications of 5 symbolic cards plus a 5-step tie-break loop).
