struct dp { int *id; };

int use(int *p) {
  return *p;
}

int guarded(struct dp *d) {
  if (d->id) return use(d->id);
  return 0;
}
