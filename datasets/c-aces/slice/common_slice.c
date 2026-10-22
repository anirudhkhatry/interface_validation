/* Verbatim excerpt of c/src/Common.c: gcd, xgcd, are_coprime.
 * Excluded: normal_rand (double), randrange / randinverse (rand()).
 * Added: //@ requires annotations (gcd loops forever on 0; xgcd casts u64 -> i64). */

//@ requires x > 0 && y > 0
uint64_t gcd(uint64_t x, uint64_t y) {
  while (x != y) {
    if (x > y)
      x -= y;
    else
      y -= x;
  }

  return x;
}

//@ requires x < 4611686018427387904 && y < 4611686018427387904
Xgcd xgcd(uint64_t x, uint64_t y) {
  int64_t prev_a = 1;
  int64_t a = 0;
  int64_t prev_b = 0;
  int64_t b = 1;

  while (y != 0) {
    int64_t q = (int64_t)(x / y);
    int64_t temp = (int64_t)(x % y);
    x = y;
    y = (uint64_t)temp;

    temp = a;
    a = prev_a - (q * a);
    prev_a = temp;

    temp = b;
    b = prev_b - (q * b);
    prev_b = temp;
  }

  Xgcd result = {.gcd = x, .a = prev_a, .b = prev_b};
  return result;
}

//@ requires x > 0 && y > 0
int are_coprime(uint64_t x, uint64_t y) { return !(gcd(x, y) > 1); }
