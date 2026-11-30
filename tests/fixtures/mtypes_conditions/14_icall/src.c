int twice(int v) { return 2 * v; }

int apply(int (*f)(int), int x) {
  return f(x);
}

int use(void) {
  return apply(twice, 21);
}
