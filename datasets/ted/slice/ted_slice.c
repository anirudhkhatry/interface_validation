/* Verbatim excerpt of c/gap.h and c/gap.c (ted): MEM_ERROR, GapBuffer, GapBufferBackSpace,
 * GapBufferCharAt, GapBufferMoveGap. Only //@ requires annotations are added (the gap-buffer invariant of gap.h:
 * 0 <= gap_loc <= str_len, gap_len >= 0, buffer holds str_len + gap_len chars; and i >= 0 for
 * CharAt, whose Rust index is a usize). Excluded: see NOTES.md. */
#define MEM_ERROR 128

typedef struct GapBuffer {
    char* buffer;  // Buffer containing string and gap
    int str_len;    // Length of the string
    int gap_len;    // Length of the gap
    int gap_loc;    // Gap location as an offset from the start of the buffer
} GapBuffer;

//@ requires valid(instance, 1) && instance->gap_loc >= 0 && instance->gap_loc <= instance->str_len && instance->gap_len >= 0
//@ requires valid(instance->buffer, instance->str_len + instance->gap_len)
void GapBufferBackSpace(GapBuffer* instance){

    if (instance->gap_loc > 0){
        instance->gap_loc--;
        instance->gap_len++;
        instance->str_len--;
    }
}

//@ requires valid(instance, 1) && instance->gap_loc >= 0 && instance->gap_loc <= instance->str_len && instance->gap_len >= 0
//@ requires valid(instance->buffer, instance->str_len + instance->gap_len)
//@ requires i >= 0
char GapBufferCharAt(GapBuffer *instance, int i) {

    if ( instance == NULL ||
         instance->str_len == 0 ||
         i < 0 || i >= instance->str_len){
        return '\0';
    }

    if (i < instance->gap_loc){
        return instance->buffer[i];
    }
    else {
        return instance->buffer[i + instance->gap_len];
    }
}

//@ requires valid(instance, 1) && instance->gap_loc >= 0 && instance->gap_loc <= instance->str_len && instance->gap_len >= 0
//@ requires valid(instance->buffer, instance->str_len + instance->gap_len)
int GapBufferMoveGap(GapBuffer* instance, int location){
    if (location > instance->str_len){
        location = instance->str_len;
    }

    if (location < 0){
        location = 0;
    }

    int capacity = instance->gap_len + instance->str_len;
    char* new_buffer = malloc(sizeof(char) * capacity);

    if (new_buffer == NULL){
        return MEM_ERROR;
    }

    if (location < instance->gap_loc){

        // here the new location is before the current gap location
        // copy up to location
        memcpy(new_buffer, instance->buffer, sizeof(char) * (location));

        // then copy what remains up to instance.gap_loc, to the position after the gap in the new buffer
        memcpy(new_buffer + location + instance->gap_len,
               instance->buffer + location,
               sizeof(char) * (instance->gap_loc-location));

        // copy the rest of the string
        memcpy((new_buffer + location + instance->gap_len + (instance->gap_loc-location)),
                (instance->buffer + instance->gap_loc + instance->gap_len),
               sizeof(char) * instance->str_len - instance->gap_loc);  //  now we copy the remaining str_len - gap_loc characters
    } else {

        // here the new location is further after the current gap location
        // copy upto original gap
        memcpy(new_buffer, instance->buffer, sizeof(char) * (instance->gap_loc));

        // copy what's left before the new location
        memcpy(new_buffer+instance->gap_loc,
               instance->buffer + instance->gap_loc + instance->gap_len,
               sizeof(char) * (location - instance->gap_loc));

        // now copy the remaining string after the gap
        memcpy(new_buffer + location + instance->gap_len,
               instance->buffer + instance->gap_loc + instance->gap_len + (location - instance->gap_loc),
               sizeof(char) * instance->str_len - location);
    }

    free(instance->buffer);
    instance->buffer = new_buffer;
    instance->gap_loc = location;
    return 0;
}

