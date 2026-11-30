# c-blind-rsa-signatures (CRUST-bench) — nothing in scope

Source: CBench/c-blind-rsa-signatures/src (`blind_rsa.c`, `blind_rsa.h`, copied to `c/`); prescribed interface:
RBench/c_blind_rsa_signatures/src/interfaces/blind_rsa.rs (`rust_interface/`).

## Slice
None (0 of 39 C functions). No `migration.json` / `reference/`.

## Excluded (blocking constructs)
Every function calls OpenSSL (an external library with no model): `EVP_*`, `BN_*`, `RSA_*`, `SHA256_*`,
`OPENSSL_malloc` / `OPENSSL_clear_free`, `RAND_bytes`, DER/SPKI (de)serialisation.
| group | functions | blocking constructs |
|---|---|---|
| context (3) | `brsa_context_init_default/deterministic/custom` | `const EVP_MD*` struct field (opaque external pointer), `EVP_sha*()`, `EVP_MD_size`; C `enum` parameter -> Rust `enum BRSAHashFunction` (Rust enums not in the DSL) |
| buffer init/deinit (9) | `brsa_{blind_message,blinding_secret,blind_signature,signature}_{init,deinit}`, `brsa_serializedkey_deinit` | `OPENSSL_malloc` / `OPENSSL_clear_free` (not `malloc`/`free`); the simplest functions of the project, but not verbatim-sliceable |
| keys (14) | `brsa_keypair_generate`, `*_import`, `*_export`, `*_deinit`, `brsa_publickey_recover`, `_rsa_*`, `new_mont_domain`, `_rsa_parameters_check` | `EVP_PKEY*`, `BIGNUM*`, `BN_MONT_CTX*` |
| protocol (13) | `_hash`, `_blind`, `_check_cannonical`, `brsa_blind(_message_generate)`, `brsa_blind_sign`, `rsassa_pss_verify`, `_finalize`, `brsa_finalize`, `brsa_verify`, `brsa_publickey_*_spki`, `brsa_publickey_id` | bignum arithmetic, hashing, randomness, static byte template, `memcpy`/`memset` |

## Findings (from reading)
* **C bug** in `_hash`: when a message randomizer is given, it hashes `msg` twice
  (`prefix != NULL && EVP_DigestUpdate(hash_ctx, msg, msg_len)`) instead of the 32-byte `prefix->noise`;
  the randomizer is never hashed.
* **Interface problems**:
  - `brsa_*_init` return `int` (`-1` on allocation failure) in C, but RBench declares
    `fn brsa_blind_message_init(&mut self, modulus_bytes: usize)` etc. returning `()`: the status is dropped
    (a mapping would be rejected by D wherever the status is observed). RBench also misspells
    `brsa_blinding_secrete_init`.
  - The buffers are heap blocks the struct owns (`uint8_t *blind_message` + length), but RBench types them as
    borrowed slices (`blind_message: &'a [u8]`): `init` cannot allocate into a `&'a [u8]`, and the redundant
    `*_len` field can disagree with the slice length.
  - `BRSAContext::brsa_blind(self, ...)` takes `self` by value (consumes the context) where C takes
    `const BRSAContext *`; `msg: &[u8], msg_len: usize` duplicates the length.
  - `BRSA_DEFAULT_SALT_LENGTH` is `usize::MAX` in Rust and `(size_t) -1` in C — consistent.
* Tool gaps: external library calls (OpenSSL, 39/39 functions), opaque external pointers in structs, C enums ->
  Rust enums.

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists `c/openssl_model.h`, `c/blind_rsa.h`, `c/blind_rsa.c` (the real
sources), `"backend": "cbmc"`, `N = 2`, `"functions"`: `brsa_context_init_custom`,
`brsa_context_init_default`, `brsa_context_init_deterministic` (3 of 39 C functions).

`c/openssl_model.h` (not part of the project) is an **environment model** of the OpenSSL entry points
these functions reach, listed first so that both front ends see it:
* `struct evp_md_st { int sa_md_id; int sa_size; }` — OpenSSL keeps `EVP_MD` opaque (only forward
  declared in its headers, so defining it is legal); `EVP_sha256/384/512()` return one static
  descriptor each (function-local statics, see the globals gap below) with id 0/1/2 (the
  `BRSAHashFunction` order) and size 32/48/64; `EVP_MD_get_size` (= `EVP_MD_size` in OpenSSL 3)
  returns the size, as OpenSSL does.
* `CRYPTO_malloc` / `CRYPTO_free` / `CRYPTO_clear_free` (targets of the `OPENSSL_*` macros) as
  `malloc` / `free` / zero-then-free — OpenSSL's default allocator. (Not reached by the checked
  functions; prepared for the buffer `init`/`deinit` functions.)
* Under `#ifndef __GNUC__` (cfront only: it preprocesses with `-U__GNUC__` and strips `#include`): the
  OpenSSL type names the project uses (`EVP_PKEY`, `BIGNUM`, `BN_CTX`, `BN_MONT_CTX`, `RSA`,
  `X509_ALGOR`, `ASN1_STRING`, `EVP_MD_CTX`, `SHA256_CTX`) and `ASN1_ITEM_rptr(type)`, so that pycparser
  can parse `blind_rsa.c`. The first attempt guarded this with `__CPROVER__`, which `goto-cc` (used by
  the proof route) does not define: duplicate `SHA256_CTX`.

### Prescribed interface normalisations
* Methods `BRSAContext::brsa_context_init_*(&mut self, ...)` are written as free functions with the
  receiver as first parameter `context: &mut BRSAContext` (the C `BRSAContext *context`).
* `BRSAContext.evp_md: Option<EVP_MD>` (opaque `openssl_sys` handle) -> `Option<BRSAHashFunction>`:
  the digest the handle denotes (`NullOr(context.evp_md, EnumOf(BRSAHashFunction,
  context.evp_md.sa_md_id))` through the model's descriptor).
* `hash_function: BRSAHashFunction` (C `enum`) -> fieldless Rust enum via `EnumOf`; values outside the
  enum are excluded by `requires` (a Rust enum cannot hold them), so the C `default: return -1` branch is
  unreachable from Rust.

### Reference contracts (`reference/contracts.json`)
| function | status | notes |
|---|---|---|
| `brsa_context_init_custom` | **validated** | A (no UB, valid reads), B (**proved** for all input sizes: loop-free two-copy harness), D (ret) bounded |
| `brsa_context_init_default` | **validated** | A incl. obligations `salt_len == 48`, digest SHA-384; B proved; argument edge to `init_custom` identity |
| `brsa_context_init_deterministic` | **validated** | A incl. `salt_len == 0`, digest SHA-384; B proved; edge identity |
15 valid findings, 0 counterexamples. A stays bounded: the DFCC proof is rejected by `goto-instrument`
("symbol '__CPROVER_malloc_is_new_array' already has an initial value", the open issue of
`CBMC_proof.md`).

### Faults (`reference/faults.json`): 4 / 4 rejected
| fault | rejected by |
|---|---|
| `hash_function` mapped onto two variants (SHA-512 read as SHA-384) | B |
| `salt_len` through `u32` (`BRSA_DEFAULT_SALT_LENGTH` = `usize::MAX` truncated) | B |
| C enum accepted without range check (`hash_function = 3`) | A (`EnumOf` undefined) |
| `salt_len` argument taken from the receiver's old field | B |
(A first version of the fourth fault — dropping `ValidRegion(context.evp_md, 1)` from `requires` — was
not rejected: `requires` is read-safe, and the remaining clause reads the descriptor, so its validity is
assumed. Replaced.)

### Findings
* No C bug in the three context functions (under the OpenSSL model).
* Interface (by reading, unchanged): `brsa_*_init` drop the C status (`-1` on allocation failure) and
  type the owned heap buffers as borrowed `&'a [u8]` (an `init` cannot allocate into them, and the
  redundant `*_len` field can disagree with the slice); `brsa_blind(self, ...)` consumes the context;
  RBench misspells `brsa_blinding_secrete_init`. `_hash` hashes `msg` instead of the randomizer `prefix`
  (C bug, by reading).

### Remaining blockers
* The other 36 functions call OpenSSL bignum / RSA / hashing / DER code (`BN_*`, `EVP_PKEY_*`,
  `RSA_*`, `EVP_Digest*`, `RAND_bytes`): no models; the key / signature structs hold opaque handles
  (`EVP_PKEY *`, `BN_MONT_CTX *`: pointers to incomplete structs, `CPtr(void)`), which the harness
  cannot generate.
* Buffer `init` functions: C leaves the new buffer uninitialised, Rust types it `&'a [u8]` — no
  faithful β for its contents; `deinit` functions free a heap block (the harness's input blocks are
  heap blocks, so they would be checkable) but the Rust structs' borrowed slices make the post-state
  mapping meaningless. Not attempted.
* File-scope `static const struct` objects count as mutable globals (B/C/D refutations then
  inconclusive): the model uses function-local statics instead.
