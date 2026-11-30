struct timer { double seconds; };

void tick(struct timer *t, double dt) {
  t->seconds += dt;
}
