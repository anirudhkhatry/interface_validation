/* Environment model for the CBMC back end (not part of CRUST-bench's C).
 * - CBMC's stdio model returns an arbitrary `long` from ftell, including LONG_MAX, which makes
 *   `file_len + 1` overflow (a file of LONG_MAX bytes cannot exist). Here ftell returns -1
 *   (error) or a file size of at most 6 bytes: files are bounded like every other input (N).
 * - CBMC's fread model divides by `size` (undefined for fread(buf, 0, 1, f), which file2strl does
 *   on an empty file; C defines it: nothing is read, 0 is returned). Here fread writes arbitrary
 *   bytes into the size * nmemb bytes and returns a count <= nmemb (0 when size == 0).
 * fopen / fseek / ferror / fclose / fprintf keep CBMC's models (nondet results). */
#include <stdio.h>
#include <stddef.h>
long ftell(FILE *stream)
{
    long r;
    (void)stream;
    __CPROVER_assume(r >= -1 && r <= 6);
    return r;
}

size_t fread(void *ptr, size_t size, size_t nmemb, FILE *stream)
{
    size_t r, i;
    unsigned char *p = (unsigned char *)ptr;
    (void)stream;
    if (size == 0 || nmemb == 0)
        return 0;
    for (i = 0; i < size * nmemb; i++) {
        unsigned char b;
        p[i] = b;
    }
    __CPROVER_assume(r <= nmemb);
    return r;
}
