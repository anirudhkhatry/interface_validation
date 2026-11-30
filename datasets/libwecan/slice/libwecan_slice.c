/* Verbatim excerpt of c/libwecan.c (+ the #defines of c/libwecan.h): compute_indexes,
 * frame_to_local, extract, insert. Excluded: encode_* / decode_* (double factor/offset,
 * floating-point arithmetic). VERBOSE_DEBUG_ printf blocks are compiled out as in the
 * default build. Only //@ requires annotations are added. */
#define FALSE     0
#define TRUE      1
#define UNSIGNED  2
#define SIGNED    3
#define INTEL     4
#define MOTOROLA  5

static void compute_indexes(const uint16_t startbit, const uint8_t len, 
                uint8_t endianness, uint16_t *offset_lsb, 
                uint16_t *byte_idx_lsb, uint16_t *byte_idx_msb)
{
        int i = 0;
        uint16_t msb = 0; 
        uint16_t lsb = 0;
        uint16_t current_bit_nr = 0;

        if (endianness == MOTOROLA) {
                /* 
                 * big-endian, compute lsb from msb using dbc bit numbering 
                 * definition from signal msb count down len-1 time, if bit 
                 * reachs bit_0 of current byte jump to bit_7 of next byte 
                 * (left to right bit numbering from msb to lsb)
                 */
                msb =  startbit;
                current_bit_nr = startbit;

                for (i = 0; i < len - 1; i++) {
                        if (current_bit_nr % 8 == 0) {
                                current_bit_nr = current_bit_nr + 15;

                        } else {
                                current_bit_nr--;
                        }
                }
                lsb = current_bit_nr;
                *byte_idx_lsb = lsb / 8;
                *byte_idx_msb = msb / 8;
                *offset_lsb = lsb % 8;

        } else { 
                /* little-endian, right to left bit numbering from lsb to msb */
                lsb = startbit;
                msb = lsb + len - 1;
                *byte_idx_msb = msb / 8;
                *byte_idx_lsb = lsb / 8;
                *offset_lsb = lsb % 8;
        }
}

static uint64_t frame_to_local(const uint8_t *frame, uint16_t byte_idx_lsb, 
                uint16_t byte_idx_msb, uint8_t endianness)
{
        int i = 0;
        uint64_t target = 0;
        uint8_t *dest = NULL;
        target = frame[byte_idx_lsb];
        dest = (uint8_t*) &target;

        /* big-endian => do a reverse copy of bytes (aka copy and swap) */
        if (endianness == MOTOROLA) {
                for (i = byte_idx_lsb - 1; i >= byte_idx_msb; i--) {
                        dest++;
                        *dest = frame[i];
                }

        } else {
                /* simple bytes copy little-endian -> little-endian */
                for (i = byte_idx_lsb + 1; i <= byte_idx_msb; i++) {
                        dest++;
                        *dest = frame[i];
                }
        }
        return target;
}

//@ requires valid(frame, 8) && len >= 1 && len <= 57 && startbit <= 63
//@ requires endianness != 5 || (startbit < 8 || (startbit >= 8 && startbit <= 15 && len <= startbit + 41) || (startbit >= 16 && startbit <= 23 && len <= startbit + 25) || (startbit >= 24 && startbit <= 31 && len <= startbit + 9) || (startbit >= 32 && startbit <= 39 && len + 7 <= startbit) || (startbit >= 40 && startbit <= 47 && len + 23 <= startbit) || (startbit >= 48 && startbit <= 55 && len + 39 <= startbit) || (startbit >= 56 && len + 55 <= startbit))
//@ requires endianness == 5 || startbit + len <= 64
uint64_t extract(const uint8_t *frame, const uint16_t startbit, 
                const uint8_t len, uint8_t signedness, uint8_t endianness)
{
        uint16_t byte_idx_msb = 0;
        uint16_t byte_idx_lsb = 0;
        uint16_t offset_lsb = 0;
        uint64_t target = 0;
        uint64_t mask = 0;
        uint64_t sign_ext_mask = 0;

        compute_indexes(startbit, len, endianness, &offset_lsb, 
                        &byte_idx_lsb, &byte_idx_msb);

        target = frame_to_local(frame, byte_idx_lsb, byte_idx_msb, 
                        endianness);

        /* remove lower bits not in signal (lower than offset lsb) */
        target = target >> offset_lsb;

        /* clear higher bits not in signal (higher than msb) */
        mask = ((uint64_t)1 << len) - 1;
        target = target & mask;

        /* sign extension */
        if (signedness == SIGNED) {
                /* 
                 * we test if msb has value 1 (negative number), do sign bit 
                 * extension all bits higher than msb set to 1, so that a cast 
                 * of target to int64 will provide a correct negative value
                 */
                if (((uint64_t)1 << (len - 1)) & target) {
                        sign_ext_mask = ~mask;
                        target = target | sign_ext_mask;
                }
        }
        return target;
}

//@ requires valid(frame, 8) && len >= 1 && len <= 57 && startbit <= 63
//@ requires endianness != 5 || (startbit < 8 || (startbit >= 8 && startbit <= 15 && len <= startbit + 41) || (startbit >= 16 && startbit <= 23 && len <= startbit + 25) || (startbit >= 24 && startbit <= 31 && len <= startbit + 9) || (startbit >= 32 && startbit <= 39 && len + 7 <= startbit) || (startbit >= 40 && startbit <= 47 && len + 23 <= startbit) || (startbit >= 48 && startbit <= 55 && len + 39 <= startbit) || (startbit >= 56 && len + 55 <= startbit))
//@ requires endianness == 5 || startbit + len <= 64
void insert(uint8_t *frame, uint16_t startbit, uint8_t len, 
                uint64_t can_value, uint8_t endianness)
{
        int i = 0;
        uint8_t *src = NULL;
        uint16_t byte_idx_msb = 0;
        uint16_t byte_idx_lsb = 0;
        uint16_t offset_lsb = 0;
        uint64_t target = 0;
        uint64_t mask = 0;
        uint64_t erase_mask = 0;

        compute_indexes(startbit, len, endianness, &offset_lsb, 
                        &byte_idx_lsb, &byte_idx_msb);

        target = frame_to_local(frame, byte_idx_lsb, byte_idx_msb, 
                        endianness);

        /* create mask to erase current signal value */
        mask = ((uint64_t)1 << len) - 1;
        erase_mask = ~(mask << offset_lsb);

        /* erase and insert signal value into local data chunk */
        target = (target & erase_mask) | (can_value << offset_lsb);

        /* 
         * copy back data chunk containing signal into CAN frame by taken into
         * account endianess
         */
        src = (uint8_t*)&target;
        if (endianness == MOTOROLA) {
                /* big-endian, reverse order copy (copy and swap) */
                for (i = byte_idx_lsb; i >= byte_idx_msb; i--) {
                        frame[i] = *src;
                        src++;
                }

        } else {
                /* little-endian, simple bytes copy */
                for (i = byte_idx_lsb; i <= byte_idx_msb; i++) {
                        frame[i] = *src;
                        src++;
                }
        }
}
