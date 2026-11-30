/* Verbatim excerpt of c/circular_buffer.c / .h: struct s_circularBuffer, the CircularBuffer
 * typedef, CircularBufferReset, CircularBufferGetCapacity, CircularBufferGetSize,
 * CircularBufferGetDataSize. Excluded: CircularBufferCreate (struct and data in one malloc
 * block, `void *` arithmetic), CircularBufferFree, CircularBufferPush / Pop / Read /
 * inter_circularBuffer_read (memcpy through `void *buffer` with `&cBuf->buffer[i]` on a
 * void pointer), CircularBufferPrint (sprintf / printf). Only //@ requires are added. */
struct s_circularBuffer{
    
    size_t size; //capacity bytes size
    size_t dataSize; //occupied data size
    size_t tailOffset; //head offset, the oldest byte position offset
    size_t headOffset; //tail offset, the lastest byte position offset
    void *buffer;

};

typedef struct s_circularBuffer* CircularBuffer;

//@ requires valid(cBuf, 1)
void CircularBufferReset(CircularBuffer cBuf)
{
    cBuf->headOffset = -1;
    cBuf->tailOffset = -1;
    cBuf->dataSize = 0;
}

//@ requires valid(cBuf, 1)
size_t CircularBufferGetCapacity(CircularBuffer cBuf) {
    
    return cBuf->size;
}

//@ requires valid(cBuf, 1)
size_t CircularBufferGetSize(CircularBuffer cBuf)
{
    return cBuf->size;
}

//@ requires valid(cBuf, 1)
size_t CircularBufferGetDataSize(CircularBuffer cBuf)
{
    return cBuf->dataSize;
}
