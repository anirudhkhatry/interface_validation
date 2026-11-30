/* Verbatim excerpt of c/padding.c: RemovePadding (PKCS#7 padding check).
 * Excluded: PadBuffer (uint8_t **output, _mm_malloc), every function taking the AES state
 * `uint8_t state[4][Nb]` (2-D array parameter; Rust &mut [[u8; NB]; 4]) and/or SSE intrinsics
 * (g_mult, Sub, InvSub, Shift, InvShift, Columns, InvColumns, Add, Expansion, Cipher,
 * InvCipher), base64_encode (char* result, String). Only //@ requires are added. */

//@ requires valid(input, inputLen)
size_t RemovePadding(uint8_t *input, size_t inputLen) {
    if (inputLen == 0) return 0;
    uint8_t padValue = input[inputLen - 1];
    if (padValue < 1 || padValue > 16) {
        return inputLen;
    }
    for (size_t i = inputLen - padValue; i < inputLen; ++i) {
        if (input[i] != padValue) {
            return inputLen;
        }
    }
    return inputLen - padValue;
}
