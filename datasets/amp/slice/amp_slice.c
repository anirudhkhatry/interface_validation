/* Verbatim excerpt of c/amp.c: the static helpers read_u32_be and write_u32_be (no RBench
 * counterpart: they are private helpers of amp_decode_arg / amp_encode; target signatures are
 * chosen here). Excluded: amp_decode (stores buf + 1 into msg->buf: retargets a pointer field;
 * Rust takes &str and stores a String), amp_decode_arg (malloc + memcpy of a length read from
 * the message; Rust returns &str), amp_encode (char **argv, strlen, VLA; Rust &[&str] -> String).
 * Only //@ requires annotations are added, plus the client `roundtrip` (not from amp: it stands
 * for amp_encode followed by amp_decode_arg on one length field). */

/*
 * Read u32be.
 */

//@ requires valid(buf, 4)
static uint32_t
read_u32_be(char *buf) {
  uint32_t n = 0;
  n |= buf[0] << 24;
  n |= buf[1] << 16;
  n |= buf[2] << 8;
  n |= buf[3];
  return n;
}

/*
 * Write u32be.
 */

//@ requires valid(buf, 4)
static void
write_u32_be(char *buf, uint32_t n) {
  buf[0] = n >> 24 & 0xff;
  buf[1] = n >> 16 & 0xff;
  buf[2] = n >> 8 & 0xff;
  buf[3] = n & 0xff;
}

/* ADDED client (outside world): encode one length field, decode it again. */
uint32_t roundtrip(uint32_t n) {
  char b[4];
  write_u32_be(b, n);
  return read_u32_be(b);
}
