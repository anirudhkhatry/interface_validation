/* Verbatim excerpt of c/compactsize.c (+ the u8/u16/u32/u64 typedefs of c/common.h):
 * compactsize_peek_length, compactsize_length, serialize_u8/u16/u32/u64, compactsize_write.
 * Excluded: compactsize_read and deserialize_* (writes the mutable global psbt_errmsg,
 * memcpy of bytes into a scalar local). htole16/32/64 come from <endian.h>, which the
 * front end does not see (includes are stripped): they are inlined below as the identity
 * they are on a little-endian glibc host. Only //@ requires are added. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef uint64_t u64;
typedef unsigned int u32;

/* <endian.h> (glibc, little-endian host): htole16/32/64 are identities */
#define htole16(x) ((uint16_t) (x))
#define htole32(x) ((uint32_t) (x))
#define htole64(x) ((uint64_t) (x))

u32 compactsize_peek_length(u8 chsize) {
	if (chsize < 253)
		return sizeof(u8);
	else if (chsize == 253)
		return sizeof(u8) + sizeof(u16);
	else if (chsize == 254)
		return sizeof(u8) + sizeof(u32);
	else
		return sizeof(u8) + sizeof(u64);
}

u32 compactsize_length(u64 data) {
	if (data < 253)
		return sizeof(u8);
	else if (data <= USHRT_MAX)
		return sizeof(u8) + sizeof(u16);
	else if (data <= UINT_MAX)
		return sizeof(u8) + sizeof(u32);
	else
		return sizeof(u8) + sizeof(u64);
}

//@ requires valid(dest, 1)
inline static void serialize_u8(u8 *dest, u8 data) {
	*dest = data;
}

//@ requires valid(dest, 2)
inline static void serialize_u16(u8 *dest, u16 data) {
	data = htole16(data);
	memcpy(dest, &data, sizeof(data));
}

//@ requires valid(dest, 4)
inline static void serialize_u32(u8 *dest, u32 data) {
	data = htole32(data);
	memcpy(dest, &data, sizeof(data));
}

//@ requires valid(dest, 8)
inline static void serialize_u64(u8 *dest, u64 data) {
	data = htole64(data);
	memcpy(dest, &data, sizeof(data));
}

//@ requires valid(dest, 9)
void compactsize_write(u8 *dest, u64 size)
{
	if (size < 253) {
		serialize_u8(dest, size);
	}
	else if (size <= USHRT_MAX) {
		serialize_u8(dest, 253);
		serialize_u16(dest, size);
	}
	else if (size <= UINT_MAX) {
		serialize_u8(dest, 254);
		serialize_u32(dest, size);
	}
	else {
		serialize_u8(dest, 255);
		serialize_u64(dest, size);
	}
}
