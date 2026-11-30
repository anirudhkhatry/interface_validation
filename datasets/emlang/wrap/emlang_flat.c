/* Wave-3 CBMC wrappers (not CRUST-bench code).  The C types `data_t` (a tagged union) and `stack_t` (an array of
 * them) cannot be inputs or outputs of a harness (unions; sequences of structs), so each wrapper converts a flat
 * representation into the real C values, calls the unchanged C function, and converts back:
 *   data_t   <->  struct data_flat { type, int_, str }      (only the member selected by `type` is read / written)
 *   stack_t  <->  struct stack_flat: parallel arrays types[cap], ints[cap], strs[cap] (string pointers carried as
 *                 uintptr_t tokens: dup / swap / pop only copy them, never dereference them), and the popped list
 *                 popped_strs[popped_cap], popped_marked[popped_cap].  */
#include <stdint.h>
#include <stdbool.h>

struct data_flat {
    int32_t type;
    int64_t int_;
    char   *str;
};

static struct data_flat df_out(data_t d) {
    struct data_flat f = {.type = (int32_t)d.type, .int_ = 0, .str = NULL};
    if (d.type == DATA_STR) f.str = d.as.str;
    else                    f.int_ = d.as.int_;
    return f;
}

struct data_flat data_new_w(int32_t type) { return df_out(data_new((data_type_t)type)); }
struct data_flat data_new_int_w(int64_t val) { return df_out(data_new_int(val)); }
struct data_flat data_new_str_w(char *val) { return df_out(data_new_str(val)); }

struct stack_flat {
    int32_t   *types;
    int64_t   *ints;
    uintptr_t *strs;
    size_t     cap, size;
    uintptr_t *popped_strs;
    uint8_t   *popped_marked;
    size_t     popped_cap, popped_size;
};

static stack_t sf_in(const struct stack_flat *f) {
    stack_t s;
    s.cap = f->cap; s.size = f->size;
    s.buf = (data_t *)malloc(f->cap * sizeof(data_t));
    for (size_t i = 0; i < f->cap; ++i) {
        s.buf[i].type = (data_type_t)f->types[i];
        if (f->types[i] == DATA_STR) s.buf[i].as.str = (char *)f->strs[i];
        else                         s.buf[i].as.int_ = f->ints[i];
    }
    s.popped_cap = f->popped_cap; s.popped_size = f->popped_size;
    s.popped = (popped_t *)malloc(f->popped_cap * sizeof(popped_t));
    for (size_t i = 0; i < f->popped_cap; ++i) {
        s.popped[i].str = (char *)f->popped_strs[i];
        s.popped[i].marked = f->popped_marked[i] != 0;
    }
    return s;
}

static void sf_out(struct stack_flat *f, stack_t *s) {
    if (s->cap != f->cap) {          /* the C grew the buffer: the flat arrays grow with it */
        f->types = (int32_t *)malloc(s->cap * sizeof(int32_t));
        f->ints = (int64_t *)malloc(s->cap * sizeof(int64_t));
        f->strs = (uintptr_t *)malloc(s->cap * sizeof(uintptr_t));
    }
    for (size_t i = 0; i < s->cap; ++i) {
        f->types[i] = (int32_t)s->buf[i].type;
        f->ints[i] = s->buf[i].type == DATA_STR ? 0 : s->buf[i].as.int_;
        f->strs[i] = s->buf[i].type == DATA_STR ? (uintptr_t)s->buf[i].as.str : 0;
    }
    f->cap = s->cap; f->size = s->size;
    if (s->popped_cap != f->popped_cap) {
        f->popped_strs = (uintptr_t *)malloc(s->popped_cap * sizeof(uintptr_t));
        f->popped_marked = (uint8_t *)malloc(s->popped_cap * sizeof(uint8_t));
    }
    for (size_t i = 0; i < s->popped_size; ++i) {
        f->popped_strs[i] = (uintptr_t)s->popped[i].str;
        f->popped_marked[i] = s->popped[i].marked;
    }
    f->popped_cap = s->popped_cap; f->popped_size = s->popped_size;
}

int stack_dup_w(struct stack_flat *f, size_t off) {
    stack_t s = sf_in(f);
    int r = stack_dup(&s, off);
    sf_out(f, &s);
    return r;
}

int stack_swap_w(struct stack_flat *f, size_t off) {
    stack_t s = sf_in(f);
    int r = stack_swap(&s, off);
    sf_out(f, &s);
    return r;
}

/* stack_pop(stack, &ret): the popped value is returned flat (its string as a token in `int_`'s place is not
 * needed: `str_tok` below); *ok = the C status. */
struct pop_flat { int32_t status; int32_t type; int64_t int_; uintptr_t str_tok; };

struct pop_flat stack_pop_w(struct stack_flat *f) {
    stack_t s = sf_in(f);
    data_t d = {.type = DATA_INT};
    d.as.int_ = 0;
    struct pop_flat out;
    out.status = stack_pop(&s, &d);
    out.type = (int32_t)d.type;
    out.int_ = d.type == DATA_STR ? 0 : d.as.int_;
    out.str_tok = d.type == DATA_STR ? (uintptr_t)d.as.str : 0;
    sf_out(f, &s);
    return out;
}
