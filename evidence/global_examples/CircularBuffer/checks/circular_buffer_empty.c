/* CircularBuffer: protocol new / reset / push / pop.  Real CRUST-bench C, unchanged.
 *
 * RBench FIXES the body of Rust new():  head_offset = tail_offset = 0, data_size = 0.
 * C's own "empty" is head = tail = SIZE_MAX (reset, and pop when the buffer drains),
 * and push relies on tail + 1 wrapping to 0.
 *
 * Model: the Rust buffer is translated faithfully (same field meanings, same push/pop
 * logic = the C functions), except that it starts from Rust new()'s state.  An ADAPTER
 * is the conversion applied to the state on entry to push.  We run the same arbitrary
 * sequence of K operations on (a) C from CircularBufferCreate and (b) the Rust model,
 * and compare everything a user observes: data size after each op and popped bytes.
 *
 *   -DADAPTER=0  identity (fields mean the same in both)        -> FAILURE
 *   -DADAPTER=1  "offsets 0 mean empty": always subtract 1 (bad) -> FAILURE
 *   -DADAPTER=2  "data_size == 0 means empty" (good)             -> SUCCESS
 *
 *   cbmc circular_buffer_empty.c -DADAPTER=n --unwind 8 --no-malloc-may-fail --trace
 */
#include "circular_buffer_charbuf.c"   /* real C; only change: void *buffer -> char *buffer (GNU void* arithmetic, same bytes) */
#ifndef ADAPTER
#define ADAPTER 0
#endif
#define CAP 4
#define K 3
#define MAXLEN 5
unsigned nondet_unsigned(void); unsigned char nondet_uchar(void);

static void adapter(struct s_circularBuffer *b) {
#if ADAPTER == 1
  b->headOffset -= 1; b->tailOffset -= 1;          /* BAD: assumes every state came from new() */
#elif ADAPTER == 2
  if (b->dataSize == 0) { b->headOffset = (size_t)-1; b->tailOffset = (size_t)-1; }  /* GOOD */
#endif
}

int main(void) {
  CircularBuffer c = CircularBufferCreate(CAP);              /* C reference */

  /* Rust new(CAP), as fixed by RBench (circular_buffer.rs:10-17) */
  struct s_circularBuffer *r = malloc(sizeof(struct s_circularBuffer) + CAP);
  r->buffer = (char *)r + sizeof(struct s_circularBuffer);
  r->size = CAP; r->dataSize = 0; r->tailOffset = 0; r->headOffset = 0;

  unsigned char src[MAXLEN], out_c[MAXLEN], out_r[MAXLEN];
  for (int step = 0; step < K; step++) {
    unsigned op = nondet_unsigned() % 3, len = nondet_unsigned() % (MAXLEN + 1);
    if (op == 0) {                                           /* push */
      __CPROVER_assume(len <= CAP);                          /* keep within the buffer */
      for (unsigned i = 0; i < len; i++) src[i] = nondet_uchar();
      CircularBufferPush(c, src, len);
      adapter(r); CircularBufferPush(r, src, len);
    } else if (op == 1) {                                    /* pop */
      size_t n1 = CircularBufferPop(c, len, out_c);
      size_t n2 = CircularBufferPop(r, len, out_r);
      __CPROVER_assert(n1 == n2, "pop returns the same length");
      for (size_t i = 0; i < n1 && i < MAXLEN; i++) __CPROVER_assert(out_c[i] == out_r[i], "pop returns the same bytes");
    } else {                                                 /* reset */
      CircularBufferReset(c); CircularBufferReset(r);
    }
    __CPROVER_assert(CircularBufferGetDataSize(c) == CircularBufferGetDataSize(r), "same data size");
  }
  return 0;
}
