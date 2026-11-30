/* Verbatim excerpt of c/merkle_tree.h: the comparators. NOT in migration.json sources: their
 * const void* parameters cannot be dereferenced in alpha ("Deref of non-pointer (or void*)"),
 * so no contract can be written for the prescribed fn(left: &u32, right: &u32) -> i32 etc. */
#define CBMT_NODE_SIZE 32

typedef struct {
  uint8_t bytes[CBMT_NODE_SIZE];
} cbmt_node;

typedef struct {
  uint32_t index;
  cbmt_node node;
} cbmt_node_pair;

int cbmt_uint32_reverse_cmp(const void *void_left, const void *void_right) {
  const uint32_t left = *((const uint32_t *)void_left);
  const uint32_t right = *((const uint32_t *)void_right);
  /* reverse order */
  return right - left;
}

int cbmt_node_cmp(const void *void_left, const void *void_right) {
  const cbmt_node *left = (const cbmt_node *)void_left;
  const cbmt_node *right = (const cbmt_node *)void_right;
  for (int i = 0; i < CBMT_NODE_SIZE; i++) {
    int cmp_result = left->bytes[i] - right->bytes[i];
    if (cmp_result != 0) {
      return cmp_result;
    }
  }
  return 0;
}

int cbmt_node_pair_reverse_cmp(const void *void_left, const void *void_right) {
  const cbmt_node_pair *left = (const cbmt_node_pair *)void_left;
  const cbmt_node_pair *right = (const cbmt_node_pair *)void_right;
  /* reverse order */
  return right->index - left->index;
}
