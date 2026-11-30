/* Verbatim excerpt of c/gorilla.h and c/gorilla.c: the u8/u32/u64 typedefs, the de Bruijn
 * constant and the two read-only tables, bitslen, leading_zero64, trailing_zero64, and the
 * bit reader (bitreader_t, bit_readbuf, read_bits, read_bit, can_read_bitfast, read_bitfast).
 * Only //@ requires annotations are added. Excluded: bitwriter_t / float_encoder_t /
 * float_decoder_t and everything on them, bitread_reset, read_next, float_* (see NOTES.md). */
typedef unsigned char u8;
typedef unsigned int  u32;
typedef unsigned long u64;

typedef struct bitreader_s {
    u8* data;
    u32 len;

    u64 v;   // bit buffer
    u32 n;   // available bits

} bitreader_t;

const static u64 de_bruijn64 = 0x03f79d71b4ca8b09;

const static u8 de_bruijn64_tab[64] = {
	0, 1, 56, 2, 57, 49, 28, 3, 61, 58, 42, 50, 38, 29, 17, 4,
	62, 47, 59, 36, 45, 43, 51, 22, 53, 39, 33, 30, 24, 18, 12, 5,
	63, 55, 48, 27, 60, 41, 37, 16, 46, 35, 44, 21, 52, 32, 23, 11,
	54, 26, 40, 15, 34, 20, 31, 10, 25, 14, 19, 9, 13, 8, 7, 6,
};
const static u8 len8_tab[256] = {
	0x00, 0x01, 0x02, 0x02, 0x03, 0x03, 0x03, 0x03, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04,
	0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05, 0x05,
	0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06,
	0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06,
	0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07,
	0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07,
	0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07,
	0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07,
	0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
	0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
	0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
	0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
	0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
	0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
	0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
	0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
};

int bitslen(u64 x) 
{
    int n = 0;
    if (x >= ((u64)1<<32)) {
        x >>= 32;
        n = 32;
    }
    if (x >= 1<<16) {
        x >>= 16;
        n += 16;
    }
    if (x >= 1<<8) {
        x >>= 8;
        n += 8;
    }
    return n + len8_tab[x];   
}

int leading_zero64(u64 u)
{
    return 64 - bitslen(u);
}


int trailing_zero64(u64 u)
{
    if (u == 0)
        return 64;

    return de_bruijn64_tab[(u&-u)*de_bruijn64 >> (64 - 6)];
}



//@ requires valid(br, 1) && br->n == 0 && valid(br->data, br->len)
int bit_readbuf(bitreader_t* br)
{
    u32 i = 0;
    u32 byte_n = 8 - (br->n / 8);

    if (br->len && byte_n > br->len) {
        byte_n = br->len;
    }

    if (byte_n == 8) {
        br->v = (u64)(br->data[7]) | (u64)(br->data[6])<<8 |
                (u64)(br->data[5])<<16 | (u64)(br->data[4])<<24 |
                (u64)(br->data[3])<<32 | (u64)(br->data[2])<<40 |
                (u64)(br->data[1])<<48 | (u64)(br->data[0])<<56;
        br->n = 64;
        br->data = br->data + 8;
        br->len = br->len - 8;
        return 0;
    }

    for (i = 0; i < byte_n; i++) {
        br->n += 8;
        br->v |= (u64)(br->data[i]) << (64 - br->n);
    }

    br->data = br->data + byte_n;
    br->len = br->len - byte_n;
    return 0;
}

//@ requires valid(br, 1) && br->n <= 64 && valid(br->data, br->len) && nbits >= 1 && nbits <= 64
u64 read_bits(bitreader_t* br, u32 nbits)
{
    u64 v = 0, n = 0;
    if (br->n == 0) {
        return ~0;
    }

    if (nbits <= br->n) {
        if (nbits == 64) {
            v = br->v;
            br->n = 0;
            br->v = 0;
            bit_readbuf(br);
            return v;
        }

        v = br->v >> (64 - nbits);
        br->v = br->v << nbits;
        br->n = br->n - nbits;
        if (br->n == 0) {
            bit_readbuf(br);
        }
        return v;
    }

    //read all available bits in current buffer.
    v = br->v;
    n = br->n;

    br->v = 0;
    br->n = 0;
    bit_readbuf(br);

    // Append new buffer to previous buffer and shift to remove unnecessary bits.
    v |= (br->v >> n);
    v >>= 64 - nbits;

    // Remove used bits from new buffer.
    u32 buf_n = nbits - n;
    if (buf_n > br->n) {
        buf_n = br->n;
    }
    br->v <<= buf_n;
    br->n -= buf_n;

    if (br->n == 0) {
        bit_readbuf(br);
    }

    return v;
}

//@ requires valid(br, 1) && br->n <= 64 && valid(br->data, br->len)
u64  read_bit(bitreader_t* br)
{
    return read_bits(br, 1);
}

//@ requires valid(br, 1)
bool can_read_bitfast(bitreader_t* br)
{
    if (br->n > 1)
        return true;
    else
        return false;
}

//@ requires valid(br, 1)
bool read_bitfast(bitreader_t* br)
{
    bool v = ((br->v & ((u64)1<<63)) != 0);
    br->v <<= 1;
    br->n -= 1;
    return v;
}
