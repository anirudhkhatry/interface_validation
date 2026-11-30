/* Verbatim excerpt of c/xalloc.c: xmalloc (allocation that exits on failure).
 * Only //@ requires are added; includes are stripped by the front end. */
#include <stdlib.h>
#include <stdio.h>

//@ requires size <= 8
void* xmalloc(size_t size) {
	void* ptr = malloc(size);
	if (!ptr) {
		fprintf(stderr, "bhshell: allocation error\n");
		exit(EXIT_FAILURE);
	}
	return ptr;
}
