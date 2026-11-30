/* Verbatim excerpt of c/2bit.c: byte2base, bytes2bases, getByteMaskFromOffset.
 * Excluded: everything taking a TwoBit* (FILE* / mmap'd data, uint32_t** index tables,
 * char** chromosome names, strcmp, realloc). Only //@ requires annotations are added. */
//@ requires offset >= 0 && offset <= 3
char byte2base(uint8_t byte, int offset) {
    int rev = 3 - offset;
    uint8_t mask = 3 << (2 * rev);
    int foo = (mask & byte) >> (2 * rev);
    char bases[4] = "TCAG";
    return bases[foo];
}

//@ requires offset >= 0 && offset <= 3 && sz >= 1 && sz <= 64 && valid(seq, sz) && valid(byte, sz)
void bytes2bases(char *seq, uint8_t *byte, uint32_t sz, int offset) {
    uint32_t pos = 0, remainder = 0, i = 0;
    char bases[4] = "TCAG";
    uint8_t foo = byte[0];

    // Deal with the first partial byte
    if(offset != 0) {
        while(offset < 4 && pos < sz) {
           seq[pos++] = byte2base(foo, offset++);
        }
        if(pos >= sz) return;
        foo = byte[++i];
    }

    // Deal with everything else, with the possible exception of the last fractional byte
    remainder = (sz - pos) % 4;
    while(pos < sz - remainder) {
        foo = byte[i++];
        seq[pos + 3] = bases[foo & 3];
        foo >>= 2;
        seq[pos + 2] = bases[foo & 3];
        foo >>= 2;
        seq[pos + 1] = bases[foo & 3];
        foo >>= 2;
        seq[pos] = bases[foo & 3];
        foo >>= 2;
        pos += 4;
    }

    // Deal with the last partial byte
    if(remainder > 0) foo = byte[i];
    for(offset=0; offset<remainder; offset++) {
        seq[pos++] = byte2base(foo, offset);
    }
}

uint8_t getByteMaskFromOffset(int offset) {
    switch(offset) {
        case 0:
            return (uint8_t) 15;
        case 1:
            return (uint8_t) 7;
        case 2:
            return (uint8_t) 3;
    }
    return 1;
}
