/* Wave-3 CBMC wrappers (not CRUST-bench code): the three mutable globals of dht.c (`void **hash_table`,
 * `unsigned lower_bound, upper_bound`) become an explicit state `struct dht_st`, RBench's `HASHTABLE<T>`
 * (`&self` / `&mut self`).  Each wrapper installs *st as the globals, calls the unchanged C function and copies the
 * globals back.  Payloads (`void *`) are carried as `uintptr_t` tokens (the table as `uintptr_t *`: same size and
 * representation as `void *` on the targets considered; the harness cannot generate `void **` inputs). */
#include <stdint.h>
#include <stdbool.h>

struct dht_st {
    uintptr_t   *table;
    unsigned int lower_bound;
    unsigned int upper_bound;
};

static void dht_st_install(const struct dht_st *st) {
    hash_table = (void **)st->table;
    lower_bound = st->lower_bound;
    upper_bound = st->upper_bound;
}

static void dht_st_save(struct dht_st *st) {
    st->table = (uintptr_t *)hash_table;
    st->lower_bound = lower_bound;
    st->upper_bound = upper_bound;
}

struct dht_st dht_init_st(void) {
    struct dht_st out;
    dht_init();
    dht_st_save(&out);
    return out;
}

bool dht_is_initialised_st(const struct dht_st *st) { dht_st_install(st); return dht_is_initialised(); }
unsigned int dht_get_lower_bound_st(const struct dht_st *st) { dht_st_install(st); return dht_get_lower_bound(); }
unsigned int dht_get_upper_bound_st(const struct dht_st *st) { dht_st_install(st); return dht_get_upper_bound(); }
unsigned int dht_get_size_st(const struct dht_st *st) { dht_st_install(st); return dht_get_size(); }

uintptr_t dht_read_st(const struct dht_st *st, unsigned int location) {
    dht_st_install(st);
    return (uintptr_t)dht_read(location);
}

void dht_write_st(struct dht_st *st, unsigned int location, uintptr_t data) {
    dht_st_install(st);
    dht_write(location, (void *)data);
    dht_st_save(st);
}

bool dht_init_table_st(struct dht_st *st, unsigned int new_lower_bound, unsigned int new_upper_bound, bool migrate) {
    dht_st_install(st);
    bool r = dht_init_table(new_lower_bound, new_upper_bound, migrate);
    dht_st_save(st);
    return r;
}

/* Environment model: syslog(3) has no body in CBMC (an unmodelled call makes every harness undecided). Logging has
 * no effect on the table. */
void syslog(int priority, const char *format, ...) { (void)priority; (void)format; }
