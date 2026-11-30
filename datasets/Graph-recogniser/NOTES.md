# Graph-recogniser (CRUST-bench) — string hash tables (only `rehash` in scope)

Source: CBench/Graph-recogniser/src (`hash.h`, `openhash.c`, `cuckoohash.c`, `log.c`, ~29
functions); prescribed interface: RBench/Graph_recogniser/src/interfaces/{hash,openhash,cuckoohash,log}.rs.

## Slice (`slice/graph_slice.c`, verbatim)
`rehash` (`h + rehasher`, `hash_t` = `unsigned`) with the `hash_t` typedef and the three
`static const hash_t` constants. 1 function.

## Excluded
* `hash_by_power`, `hash`, `alternative_hash`: scan a NUL-terminated `const char *` key
  (`while (*p)`), Rust `Key = &'static str`; `compare_keys`: `strcmp`, Rust `-> Ordering`.
* `openhash.c` / `cuckoohash.c`: tables of `struct { const char *key; const char *data; }`
  (string pointers inside heap arrays), `float` load factors, `malloc`/`free` of the table and
  re-pointing `table->arr` to a new block on resize, infinite probing loops; Rust
  `Arc<RwLock<Self>>`, `Option<&'static str>`.
* `log.c`: mutable global priority table, variadic `insert_log(..., const char *format, ...)`.

## Prescribed interface
`fn rehash(h: Hash) -> Hash`, `Hash = u32` (written `u32`).

## Reference contracts (N = 2)
5 obligations, all valid; `rehash` **certified**.

## Faults
| fault | verdict |
|---|---|
| result narrowed to `u16` | **rejected A** (prescribed signature) |
| input passed as its low 16 bits | **rejected B** |
| result reported as the unhashed input `h` | accepted (`h + 718841` is a bijection on u32: information-preserving) |

## Findings
* C `h + rehasher` wraps (unsigned); a literal Rust `h + REHASHER` panics on overflow in debug
  builds — the contract (`Return`) fixes the wrapping meaning; an implementation must use
  `wrapping_add`.
* `query` in openhash.c probes without a bound (`for (h = hash(key); ; h = rehash(h))`); it
  terminates only because `open_insert` keeps the load factor <= 0.6 — an invariant across calls
  that a per-function contract cannot state (not checked).
* Tool gaps: strings (`const char *` keys), `float`, pointer fields re-pointed to new blocks.
