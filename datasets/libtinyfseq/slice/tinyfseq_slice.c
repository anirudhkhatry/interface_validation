/* Verbatim excerpt of c/tinyfseq.h (implementation part): TFError, TFChannelRange,
 * TFUint24_read, TFChannelRange_read. Only //@ requires annotations are added; the header's
 * include guard / TINYFSEQ_IMPLEMENTATION conditionals are dropped. TFChannelRange_read takes
 * the end pointer `uint8_t **ep` (pointer to pointer: outside the modelled subset; the checker
 * reports it unsupported). Excluded: see NOTES.md. */
#include <stdint.h>
typedef enum tf_err_t {
    TF_OK = 0,
    TF_EINVALID_MAGIC,
    TF_EINVALID_COMPRESSION_TYPE,
    TF_EINVALID_BUFFER_SIZE,
    TF_EINVALID_VAR_SIZE,
} TFError;

typedef struct tf_channel_range_t {
    uint32_t firstChannelNumber;
    uint32_t channelCount;
} TFChannelRange;

//@ requires valid(bd, 3)
static uint32_t TFUint24_read(const uint8_t *const bd) {
    return bd[0] | bd[1] << 8 | bd[2] << 16;
}

//@ requires bs >= 0 && valid(bd, bs) && valid(channelRange, 1)
TFError TFChannelRange_read(const uint8_t *const bd,
                            const int bs,
                            TFChannelRange *const channelRange,
                            uint8_t **const ep) {
    const int CHANNEL_RANGE_SIZE = 6;

    if (bs < CHANNEL_RANGE_SIZE) return TF_EINVALID_BUFFER_SIZE;

    channelRange->firstChannelNumber = TFUint24_read(&bd[0]);
    channelRange->channelCount       = TFUint24_read(&bd[3]);

    if (ep) *ep = (uint8_t *) bd + CHANNEL_RANGE_SIZE;

    return TF_OK;
}
