/* Verbatim excerpt of c/rect_pack.h (RECT_PACK_H_IMPL part): empty_rect_r and the struct it
 * returns.
 * Excluded: create_bnode_empty / create_bnode (malloc'd self-referential struct bnode:
 * "heap block used as struct bnode*" is outside the modelled subset; also no Rust counterpart
 * for create_bnode_empty, and BinNode::new returns a value with Option<Box<BinNode>> fields),
 * destroy_bnode (recursive free of a tree), compare_rect_r_max_side (qsort comparator
 * over const void*, no Rust counterpart), find_bin_tree / split_bin_tree / grow_* (walk and
 * extend a malloc'd tree through bnode* fields: only the first struct of a region has its
 * pointer fields modelled; Rust Option<Box<BinNode>> / Option<&BinNode> results),
 * pack_bin_tree, rect_pack (qsort with a callback over a struct array, tree building). */

typedef struct rect_out_info rect_out_info;
struct rect_out_info {
    int x, y;
    bool packed;
    int page;
};

rect_out_info empty_rect_r() {
    rect_out_info info = {.x = 0, .y = 0, .packed = false, .page = 0};
    return info;
}
