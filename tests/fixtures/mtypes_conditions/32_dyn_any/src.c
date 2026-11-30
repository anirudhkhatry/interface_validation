struct dict { int n; };

void destroy(void *obj) {
}

void dict_free(struct dict *d) {
  destroy(d);
}
