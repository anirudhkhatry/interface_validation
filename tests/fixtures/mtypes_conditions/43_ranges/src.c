int diff(unsigned char a, unsigned char b) {
  if (a >= b) return a - b;
  return 0;
}

int high(unsigned char x) {
  return (x >> 4) + 200;
}
