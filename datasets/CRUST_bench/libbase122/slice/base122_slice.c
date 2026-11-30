/* Verbatim excerpt of c/base122.c: the illegal-character table and its two lookups.
 * Excluded: base122_encode / base122_decode / write_last_7 and util.h's bitreader /
 * bitwriter (structs holding run-time pointers `const unsigned char *in`, error message
 * strings), strncpy_safe (strings). Only //@ requires annotations are added. */

static unsigned char illegals[] = {
    0 /* null */,          10 /* newline */,   13 /* carriage return */,
    34 /* double quote */, 38 /* ampersand */, 92 /* backslash */
};

static int is_illegal(unsigned char val) {
  size_t i;
  for (i = 0; i < sizeof(illegals) / sizeof(illegals[0]); i++) {
    if (illegals[i] == val) {
      return 1;
    }
  }
  return 0;
}

//@ requires val == 0 || val == 10 || val == 13 || val == 34 || val == 38 || val == 92
static unsigned char get_illegal_index(unsigned char val) {
  unsigned char i;
  for (i = 0; i < sizeof(illegals) / sizeof(illegals[0]); i++) {
    if (illegals[i] == val) {
      return i;
    }
  }
  assert(0 && "unreachable");
  return 255;
}
