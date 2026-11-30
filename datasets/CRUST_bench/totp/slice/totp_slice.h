/* Verbatim excerpt of c/totp.h: the static inline byte-order and rotation helpers.
 * Excluded: sha1, hmac_sha1, hotp, totp (80-round message schedules, 196-byte local
 * buffers), from_base32 (NUL-terminated string input). Only //@ requires are added. */

/* convert u32 to 4 bytes, big-endian */
//@ requires valid(a, 4)
static inline void
unpack32(uint32_t x, uint8_t a[4])
{
	a[0] = (uint8_t)(x >> 24);
	a[1] = (uint8_t)(x >> 16);
	a[2] = (uint8_t)(x >> 8);
	a[3] = (uint8_t)x;
}

/* convert u64 to 8 bytes, big-endian */
//@ requires valid(a, 8)
static inline void
unpack64(uint64_t x, uint8_t a[8])
{
	unpack32((uint32_t)(x >> 32), &a[0]);
	unpack32((uint32_t)x, &a[4]);
}

/* convert 4 bytes to u32, big-endian */
//@ requires valid(a, 4)
static inline uint32_t
pack32(const uint8_t a[4])
{
	return (a[0] << 24) | (a[1] << 16) | (a[2] << 8) | a[3];
}

/* FIPS 180-3 2.2.2 */
//@ requires n > 0 && n < 32
static inline uint32_t
rotl(uint32_t x, int n)
{
	return x << n | x >> (32-n);
}
