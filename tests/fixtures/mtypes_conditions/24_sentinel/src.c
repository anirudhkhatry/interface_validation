int idx(int k) {
  if (k < 0) return -1;
  return k;
}

int use(int k) {
  int r = idx(k);
  if (r == -1) return 0;
  return r;
}
