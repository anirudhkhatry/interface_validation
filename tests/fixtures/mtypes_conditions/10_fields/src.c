struct counter { int n; };

void set(struct counter *c, int v) {
  c->n = v;
}

int get(const struct counter *c) {
  return c->n;
}
