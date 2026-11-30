/* Verbatim excerpt of c/castom_math.c: castom_abs, the only function of the library
 * without floating point. Everything else takes or returns double / long double.
 * castom_factorial is declared in castom_math.h (and in the RBench interface) but has no
 * definition in the C sources. No annotations added. */
int castom_abs(int x) { return x > 0 ? x : -x; }
