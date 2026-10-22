# Evidence: cross-function representation mismatches in SACTOR's outputs

Measured 2026-10-21. Backs slides 35–36 of `docs/slides/index.html`.

SACTOR (arXiv 2503.12511, ACL 2026) translates C to Rust one function at a time, first to
"unidiomatic" Rust with the C interface, then to "idiomatic" Rust. This folder records a
measurement of how often two of its idiomatic functions that pass data to each other disagree
on what the data means, so that each passes its own verification but calling one after the
other gives a different result from C.

Only SACTOR's released outputs were analysed. SACTOR was not run and no LLM API was called.

## Sources (exact commits)

Clone these to the paths below; the scripts use these absolute paths.

| path | repository | commit |
|---|---|---|
| `/tmp/sactor` | https://github.com/qsdrqs/sactor | `577c3d2b8074d5fed7c47b988c0acd175e498f98` |
| `/tmp/sactor-datasets` | https://github.com/qsdrqs/sactor-datasets (libogg outputs, GPT-4o and GPT-5) | `1060b3b27d151e2d4919dd2db69abcfa91153399` |
| `/tmp/crust-sactor` | https://github.com/qsdrqs/CRUST-bench (SACTOR's CRUST-bench outputs, GPT-4o) | `69970f9c9a583290f943145eada5e8948b1b91ff` |

```
git clone https://github.com/qsdrqs/sactor /tmp/sactor && git -C /tmp/sactor checkout 577c3d2
git clone https://github.com/qsdrqs/sactor-datasets /tmp/sactor-datasets && git -C /tmp/sactor-datasets checkout 1060b3b
git clone https://github.com/qsdrqs/CRUST-bench /tmp/crust-sactor && git -C /tmp/crust-sactor checkout 69970f9
```

The paper text is not included; see https://arxiv.org/abs/2503.12511 (v3).

## Facts about SACTOR verified in its code

- A caller's translation prompt includes only its callees' signatures:
  `sactor/translator/idiomatic_translator.py` lines 1225–1269 and 1412–1417.
- The combined idiomatic library is not end-to-end tested:
  `sactor/combiner/program_combiner.py` line 119, `skip_test = True`.

## Method

1. `enumerate_edges.py` lists producer→consumer links between idiomatic functions (direct calls,
   values passed between calls in the C tests, shared struct fields) → `edges.json`, `edges_*.txt`.
2. Each link was classified by reading the C and Rust code (`REVIEW_PROTOCOL.txt`;
   results in `review_A.tsv`, `review_B.tsv`, `review_C.tsv`, `review_D_framing.tsv`).
3. A suspected mismatch counts as **confirmed** only if a C driver (built from the original C)
   and a Rust crate (SACTOR's idiomatic code copied verbatim) give different results on the same
   call sequence (`diff_*` folders).

## Results

| SACTOR outputs | idiomatic functions | links checked | confirmed causes | per 100 links |
|---|---|---|---|---|
| CRUST-bench, GPT-4o | 246 | 305 | 6, in 4 projects | ≈ 2–3 |
| libogg, GPT-4o | 41 | 101 | 4 | ≈ 7 |
| libogg, GPT-5 | 60 | 536 | 6 | ≈ 6 |

Kinds of the 16 confirmed causes: NULL/sentinel 9, length/count 5, index 1, ownership 1.
GPT-4o and GPT-5 encode 6 of 15 convention-carrying libogg fields differently.

## Reproducing

- **libogg framing:** `cd diff_ogg_framing && bash run.sh`. It compiles the C driver against
  `/tmp/sactor-datasets/ogg/ogg/src/framing.c` and runs both Rust crates. Expected output:
  `c_out.txt`, `rs_gpt-5_out.txt`, `rs_gpt-4o_out.txt`.
- **CRUST-bench tests:** `bash build_c_drivers.sh` builds each `diff_*/cdrv`. Then run
  `./cdrv` (for `diff_carrays_circa`: `./cdrv 1`, `2`, `3`) and, in each `rs/`,
  `cargo run --offline`. Pipe the output through `cat`: the cissy crate opens `/dev/stdout`
  as a file, which truncates a redirected capture. Expected output: `c_out.txt`, `rs_out.txt`.
  The build commands were reconstructed after the fact; each was checked to reproduce `c_out.txt`.
- **libogg bitwise:** `diff_ogg_bitwise_c/` (C drivers) and `diff_ogg_bitwise_gpt-*_multi/`
  (Rust crates, `cargo run --offline`).

Rust `target/` directories, `Cargo.lock` files and compiled binaries were not kept.

## Confirmed examples (C vs Rust)

- **libogg GPT-5, after `ogg_stream_clear`:** check/eos/reset/reset_serialno/pagein/packetin
  give −1/1/−1/−1/−1/−1 in C and 0/0/0/0/0/0 in Rust (`diff_ogg_framing`, scenario S1).
- **2DPartInt:** `find_col` returns −1 for "beyond the grid"; C's `compute_contacts` maps it to
  the last column, Rust keeps −1: 2 contacts vs 1 (`diff_2DPartInt_findcol_contacts`).
- **cissy:** create → append → print gives `[abcdef:10]` in C and a NUL-filled string of
  length 18 in Rust (`diff_cissy_create_append`).

`diff_carrays_circa`, `diff_fs_c_open_fnwrite` and `diff_Linear-Algebra-C_compose` are controls
and single-function bugs, not cross-function mismatches.

## Caveats

- CRUST-bench outputs exist for GPT-4o only, and only 29 of 50 projects have idiomatic output.
  The model comparison rests on libogg alone.
- The per-100 rates depend on how links are counted; some CRUST-bench rows bundle identical
  links, so the true CRUST-bench rate is closer to 2.
- Some confirming inputs are ones the C tests never use.
- In each mismatch, at least one function also disagrees with C on that input by itself. The
  cross-function view explains why SACTOR's per-function verification missed it.
- The classification was done partly by AI agents. Confirmations were spot-checked by
  re-running the drivers (libogg framing, 2DPartInt, cissy), not fully re-audited.
