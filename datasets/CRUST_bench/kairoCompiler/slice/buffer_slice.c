/* Verbatim excerpt of c/helpers/buffer.{h,c}: struct buffer, buffer_read, buffer_peek.
 * Excluded: buffer_create (fine, but returns a struct pointer to two fresh heap blocks; Rust
 * returns the empty Buffer), buffer_extend / buffer_need / buffer_write (realloc),
 * buffer_printf* (varargs, vsnprintf), buffer_ptr (returns the raw data pointer; Rust &[u8]
 * of unknown length), buffer_free. Only //@ requires annotations are added. */
#define BUFFER_REALLOC_AMOUNT 2000
struct buffer
{
    char* data;
    // Read index
    int rindex;
    int len;
    int msize;
};

//@ requires valid(buffer, 1) && buffer->rindex >= 0 && buffer->len >= 0 && valid(buffer->data, buffer->len)
char buffer_read(struct buffer* buffer)
{
    if (buffer->rindex >= buffer->len)
    {
        return -1;
    }
    char c = buffer->data[buffer->rindex];
    buffer->rindex++;
    return c;
}

//@ requires valid(buffer, 1) && buffer->rindex >= 0 && buffer->len >= 0 && valid(buffer->data, buffer->len)
char buffer_peek(struct buffer* buffer)
{
    if (buffer->rindex >= buffer->len)
    {
        return -1;
    }
    char c = buffer->data[buffer->rindex];
    return c;
}
