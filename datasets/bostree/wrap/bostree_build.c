/* Wave-3 CBMC wrappers (not CRUST-bench code).  A harness cannot generate `BOSTree` / `BOSNode` inputs (function
 * pointer fields, `void *` keys, self-referential node pointers), so each wrapper *builds* the tree with the
 * unchanged C API: bostree_new(cmp, NULL) and bostree_insert of keys[0..n) in order, then calls the function under
 * check.  Keys are integer tokens carried in the `void *key` (RBench's String keys normalised to i64) and compared
 * with a strcmp-like comparator (negative if the first is smaller), the convention under which bostree's in-order
 * traversal is ascending.  A node argument is given as the index `which` of the key whose insertion created it; a
 * returned node is reported by its key.  The tree always holds BW_N = 2 keys: with a symbolic key count (0..N) CBMC
 * ran out of memory / time on every harness (merged heap shapes); a fixed count of 2 is decided in seconds (3 keys, which reach the AVL rotations, still run out of memory at 6 GB). */
#include <stdint.h>
#include <stddef.h>

#define BW_MAX 8
#define BW_N 2

static int bw_cmp(const void *a, const void *b) {
    intptr_t x = (intptr_t)a, y = (intptr_t)b;
    return x < y ? -1 : (x > y ? 1 : 0);
}

static BOSTree *bw_build(const int64_t *keys, size_t n, BOSNode **nodes) {
    BOSTree *t = bostree_new(bw_cmp, NULL);
    for (size_t i = 0; i < n; ++i) {
        BOSNode *nd = bostree_insert(t, (void *)(intptr_t)keys[i], NULL);
        if (nodes && i < BW_MAX) nodes[i] = nd;
    }
    return t;
}

struct bw_opt { uint8_t some; int64_t key; };

static struct bw_opt bw_key(const BOSNode *nd) {
    struct bw_opt o = {0, 0};
    if (nd) { o.some = 1; o.key = (int64_t)(intptr_t)nd->key; }
    return o;
}

unsigned int bostree_node_count_w(const int64_t *keys) {
    return bostree_node_count(bw_build(keys, BW_N, NULL));
}

struct bw_opt bostree_select_w(const int64_t *keys, unsigned int index) {
    return bw_key(bostree_select(bw_build(keys, BW_N, NULL), index));
}

struct bw_opt bostree_lookup_w(const int64_t *keys, int64_t key) {
    return bw_key(bostree_lookup(bw_build(keys, BW_N, NULL), (const void *)(intptr_t)key));
}

unsigned int bostree_rank_w(const int64_t *keys, size_t which) {
    BOSNode *nodes[BW_MAX];
    bw_build(keys, BW_N, nodes);
    return bostree_rank(nodes[which]);
}

struct bw_opt bostree_next_node_w(const int64_t *keys, size_t which) {
    BOSNode *nodes[BW_MAX];
    bw_build(keys, BW_N, nodes);
    return bw_key(bostree_next_node(nodes[which]));
}

struct bw_opt bostree_previous_node_w(const int64_t *keys, size_t which) {
    BOSNode *nodes[BW_MAX];
    bw_build(keys, BW_N, nodes);
    return bw_key(bostree_previous_node(nodes[which]));
}
