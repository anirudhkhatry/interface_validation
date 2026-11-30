int deref(int *p) {
  return *p;
}

int safe_get(int *q) {
  if (q != 0) return deref(q);
  return -1;
}
