/* Verbatim excerpt of c/string_t.h: the custom-type #defines, struct string_t, new_string,
 * string_len, string_substr. Excluded: the STRING_T_SPACE_CHARS string table and every
 * function using strlen / strcpy / strcmp / strcat (new_string_from_bytes, string_bytes,
 * string_eq, string_copy, string_concat, string_t_is_space_char, string_startswith,
 * string_endswith, string_find, string_strip, string_split[_by], string_join_arr),
 * string_free (Rust: drop). Only //@ requires annotations are added. */
#ifndef size_t
#define size_t unsigned long
#endif
#ifndef bool_t
#define bool_t int
#endif
#ifndef true
#define true 1
#endif
#ifndef false
#define false 0
#endif

/* C string implementation. */
typedef struct string_t {
    char *bytes;
    size_t size;
} string_t;

string_t *new_string(size_t size) {
    string_t *str = malloc(sizeof(string_t));
    str->size = size;
    str->bytes = calloc(size, sizeof(char));
    return str;
}

//@ requires valid(str, 1)
size_t string_len(const string_t *str) {
    return str->size;
}

//@ requires valid(str, 1) && valid(str->bytes, str->size) && pos <= str->size && len <= str->size - pos
string_t *string_substr(const string_t *str, size_t pos, size_t len) {
    string_t *sub_str = new_string(len);
    for (size_t idx = 0; idx < len; idx++) {
        sub_str->bytes[idx] = str->bytes[pos + idx];
    }

    return sub_str;
}
