/* Verbatim excerpt of c/merkle_tree.h (default configuration: CBMT_NODE_I32 undefined, so
 * CBMT_NODE_SIZE is 32): cbmt_node_copy. Only //@ requires are added.
 * Not included (see NOTES.md): the qsort-style comparators cbmt_uint32_reverse_cmp,
 * cbmt_node_cmp, cbmt_node_pair_reverse_cmp (const void* parameters cannot be read in the
 * contract language), queues/buffers (void* struct fields, void* arithmetic), proofs/trees
 * (callbacks over struct pointers, local struct arrays), blake2b (type punning, static tables). */
#define CBMT_NODE_SIZE 32

typedef struct {
  uint8_t bytes[CBMT_NODE_SIZE];
} cbmt_node;

//@ requires valid(dest, 1) && valid(src, 1)
void cbmt_node_copy(cbmt_node *dest, cbmt_node *src) {
  memcpy(dest->bytes, src->bytes, CBMT_NODE_SIZE);
}
