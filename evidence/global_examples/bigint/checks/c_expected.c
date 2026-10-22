/* Prints C's answers for the inputs used in the Rust tests (gcc c_expected.c && ./a.out). */
#include "../c_src/bigint.h"
static void show(const char *what, bigint v) {
  printf("%-28s size=%zu digits=[", what, v.size);
  for (size_t i = 0; i < v.size; i++) printf("%s%lld", i ? "," : "", (long long)v.digits[i]);
  printf("] to_int=%lld is_64_bit=%d\n", (long long)bigint_to_int(v), bigint_is_64_bit(v));
}
int main(void) {
  show("from_string(\"12\")", bigint_from_string("12"));
  show("from_string(\"903\")", bigint_from_string("903"));
  show("from_int(12)", bigint_from_int(12));
  show("from_string(\"0000000001\")", bigint_from_string("0000000001"));
  show("from_string(\"1\")", bigint_from_string("1"));
  show("add(from_string 12, from_string 9)", bigint_add(bigint_from_string("12"), bigint_from_string("9")));
  show("add(from_int 12, from_string 9)", bigint_add(bigint_from_int(12), bigint_from_string("9")));
  printf("eq(from_int(100), from_string(\"100\")) = %d\n", bigint_eq(bigint_from_int(100), bigint_from_string("100")));
  return 0;
}
