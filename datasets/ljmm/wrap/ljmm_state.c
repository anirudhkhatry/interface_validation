/* Wave-3 CBMC wrappers (not CRUST-bench code): the hidden `static ljmm_t ljmm` of ljmm.c becomes an explicit
 * state parameter.  Each wrapper installs *st as the global, calls the unchanged C function, and copies the global
 * back.  Included after ljmm.c in one translation unit, so the static global is visible. */
#include <stdint.h>

void ljmm_let_OS_take_care_1G_2G_st(ljmm_t *st, int turn_on) {
    ljmm = *st;
    ljmm_let_OS_take_care_1G_2G(turn_on);
    *st = ljmm;
}

void ljmm_test_set_test_param_st(ljmm_t *st, const char *map_file, uintptr_t sbrk0, int page_size) {
    ljmm = *st;
    ljmm_test_set_test_param(map_file, (void *)sbrk0, page_size);
    *st = ljmm;
}

/* Environment models for the system calls the constructor `ljmm_init` (run by CBMC before main) makes. They only
 * shape the initial global, which every wrapper above overwrites with *st first, so they do not affect the checked
 * behaviour; without bodies CBMC reports every harness as undecided. */
void *sbrk(intptr_t increment) { (void)increment; return (void *)0x10000; }
void *__real_mmap64(void *addr, size_t length, int prot, int flags, int fd, off_t offset) {
    (void)addr; (void)length; (void)prot; (void)flags; (void)fd; (void)offset;
    return MAP_FAILED;
}
