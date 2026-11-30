/* Verbatim excerpts: typedefs / SIG_SIZE_BYTES from c/trusted_utils.h; exit_oom (prototype
 * only: its body logs a string and exits; it is unreachable because allocation succeeds in
 * the model), trusted_utils_copy_bytes, trusted_utils_equal_signatures, trusted_utils_calloc
 * from c/trusted_utils.c; clause_init from c/lrat_check.c. Only //@ requires are added. */
typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned char u8;

#define SIG_SIZE_BYTES 16

void exit_oom();

//@ requires valid(to, nb_bytes) && valid(from, nb_bytes)
void trusted_utils_copy_bytes(u8* to, const u8* from, u64 nb_bytes) {
    for (u64 i = 0; i < nb_bytes; i++) to[i] = from[i];
}

//@ requires valid(left, 16) && valid(right, 16)
bool trusted_utils_equal_signatures(const u8* left, const u8* right) {
    for (u64 i = 0; i < SIG_SIZE_BYTES; i++)
        if (left[i] != right[i]) return false;
    return true;
}

void* trusted_utils_calloc(u64 nb_objs, u64 size_per_obj) {
    void* res = calloc(nb_objs, size_per_obj);
    if (!res) exit_oom();
    return res;
}

//@ requires nb_lits >= 0 && valid(data, nb_lits)
int* clause_init(const int* data, int nb_lits) {
    int* cls = trusted_utils_calloc(nb_lits+1, sizeof(int));
    for (int i = 0; i < nb_lits; i++) cls[i] = data[i];
    cls[nb_lits] = 0;
    return cls;
}
