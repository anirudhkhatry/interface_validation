/* Verbatim excerpt of c/vcd.c: get_signal_index (static helper; RBench `pub fn
 * get_signal_index(s: &str) -> Option<usize>`). Only //@ requires is added: the original
 * reads the first character of a NUL-terminated id; here one readable byte. Excluded:
 * everything else (FILE* / fscanf / strcmp / strncpy, char arrays inside structs,
 * vcd_t of ~8.4 MB, pointer-valued results). */
#define VCD_SIGNAL_COUNT 32

//@ requires valid(string, 1)
int get_signal_index(const char *string) {
    int id = *string - '!';
    if (id >= VCD_SIGNAL_COUNT)
        return -1;

    return id;
}
