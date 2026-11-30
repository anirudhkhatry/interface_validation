void *id(void *p) {
  return p;
}

unsigned *id_u(unsigned *x) {
  return id(x);
}

long *id_l(long *y) {
  return id(y);
}
