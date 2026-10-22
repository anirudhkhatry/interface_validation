# geometry

Axis-aligned rectangles with nested structs (`struct rect { struct point lo, hi; }` ->
Rust `Rect { lo: Point, hi: Point }`), coordinates bounded by `requires` so that no signed
arithmetic overflows.

- `normalize` (struct in/out), `center` (C `/ 2` truncation), `quadrant` (sentinel 0 ->
  `Option<u8>` with a cast), `contains` (int -> `bool`), `translate` (struct pointer ->
  `&mut Rect`, nested field post-state).
- Entry point `classify` (prescribed `fn classify(r: &Rect, p: &Point) -> (i32, i32)`):
  return code and the `perimeter` out-parameter are observable.
- Data flow in `classify`: `normalize` result -> `contains`, `quadrant`; call depth
  `classify -> quadrant -> center`.
