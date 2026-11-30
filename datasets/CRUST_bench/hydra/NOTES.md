# hydra (CRUST-bench) — keyboard command menu (nothing in scope)

Source: CBench/hydra/src/hydra.{h,c} (14 functions); prescribed interface:
RBench/hydra/src/interfaces/hydra.rs. No slice, no contracts.

## Blocking constructs
`Command { char key; char *name; char *command; Command *children; Command *next; }` is a tree
of heap nodes linked through `children` / `next` with string fields; Rust
`Command { key: char, name: String, command: String, children: Option<Box<Command>>, next: Option<Box<Command>> }`.

| function(s) | blocker |
|---|---|
| `NewCommand` | `calloc` of a node with `char *` fields; Rust `char` / `String` |
| `CommandAddChild`, `FindCommand`, `TreeAddCommand` | linked-list traversal through heap nodes (a struct pointer field re-pointed to other nodes), `char *keys` NUL-terminated walk, recursion over the key string; Rust `Option<&Command>` result |
| `CommandRun`, `PrintCommand`, `ClearLines` | `fprintf`, `strlen`, `ioctl` (terminal width) |
| `getch` | `termios`, `read` (the front end cannot even parse `struct termios old = {0}` usage here: `C parse error ... before: oldflags`, type `tcflag_t` unknown) |
| `ReadFile`, `LoadFile` | `fopen`/`fread`, strings |
| `ReadField`, `ReadUntilEOL`, `ReadLine` | `char **file` (pointer to pointer), in-place NUL insertion; Rust `&mut &[u8]` |

## Findings (by reading)
* `CommandAddChild` keeps children sorted by key with `<=`, so a duplicate key is inserted
  after the existing one, but `TreeAddCommand` updates an existing key first, so duplicates
  never arise from `LoadFile` — consistent.
* `PrintCommand`: `itemsPerRow = width / (maxLineWidth + 5)` is 0 when the terminal is narrower
  than 5 columns (or `ioctl` fails and leaves `terminal` uninitialised) → `currentItem % 0`,
  division by zero.
* `ReadFile` ignores `fread`'s result; `ReadField` calls `exit` on malformed lines.
* RBench: `read_field(file: &mut &[u8], field: &str) -> String` copies, while the C returns a
  pointer into the (mutated, NUL-split) file buffer; `find_command` returns `Option<&Command>`.
* Tool gaps: strings, linked heap structures, pointers to pointers, I/O, Rust `char`/`String`.

## CBMC back end (wave 3)

### Slice / functions
`slice/hydra_slice.c`: `ReadField`, `ReadUntilEOL` verbatim from `c/hydra.c` (the whole file cannot be a
source: the project loader, cfront/pycparser with system headers stripped, rejects `getch`'s
`tcflag_t` / `struct termios` and with it the translation unit). `"backend": "cbmc"`, `N = 4`.
2 of 14 C functions selected; the others are blocked (below).

### Prescribed interface normalisations
None: `read_until_eol(file: &mut &[u8]) -> String`, `read_field(file: &mut &[u8], field: &str) -> String`
written as prescribed. `&mut &[u8]` = the rest of the NUL-terminated buffer at the cursor:
`alpha.file = Slice(*file, Len(CStr(*file))) as &[u8]`, `beta_post.file = Post(same)`, result
`Post(CStr(Return))` (the C writes a NUL over the separator and returns a pointer into the buffer).
`ReadField` on a line without `,` before the newline calls `exit(EXIT_FAILURE)` (no Rust result).

### Reference contracts (`reference/contracts.json`)
Both type-check; every C obligation **unsupported**: "CBMC harness: parameter file: inputs of type `char**`
are not generated yet". Statuses: 2 inconclusive.

### Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `read_until_eol`: cursor not advanced (`beta_post` from `Pre`) | rejected by A (structural: beta_post must read Post) |
| `read_until_eol`: line read from the pre-state (whole rest of the buffer) | undecided (harness gap) |
| `read_field`: `field` mapped from the file | undecided (harness gap) |

### Findings
No new ones (the earlier findings by reading stand: `PrintCommand` division by zero when the terminal is
narrower than 5 columns or `ioctl` fails; `read_field` copies where the C returns a pointer into the
NUL-split buffer).

### Remaining blockers
* `char **` parameters (`ReadField`, `ReadUntilEOL`, `ReadLine`): no CBMC harness inputs.
* Recursive Rust types: `Command { children: Option<Box<Command>>, next: Option<Box<Command>> }` cannot be
  declared in `types` ("unknown type 'Command'" inside its own declaration) — blocks `CommandAddChild`,
  `FindCommand` (`Option<&Command>`), `TreeAddCommand`, `PrintCommand`, `CommandRun`, `NewCommand`.
* `termios`/`ioctl`/`read` (`getch`, `PrintCommand`), file I/O (`ReadFile`, `LoadFile`), the interactive `Start`.
