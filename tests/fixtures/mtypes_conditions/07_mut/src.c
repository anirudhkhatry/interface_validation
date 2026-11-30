void bump(int *p) {
  *p = *p + 1;
}

void g(int *q) {
  bump(q);
}
