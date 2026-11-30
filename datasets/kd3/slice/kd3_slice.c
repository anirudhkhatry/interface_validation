/* Verbatim excerpt of c/kdtree.c / c/kdtree.h: the integer-only iterator API
 * (kdtree_iterator, kdtree_iterator_get_next, kdtree_iterator_rewind, _iterator_reset,
 * _iterator_push). `inline static` qualifiers are kept (neutralised by the front end).
 * Excluded: everything on kdtree / tree_node / data_point (double fields, kdtree**),
 * _iterator_new (malloc'd iterator returned by pointer), kdtree_iterator_sort (qsort with a
 * function pointer to cmp_size_t), kdtree_iterator_delete (kdtree_iterator**).
 * Only //@ requires annotations are added. */
#define KDTREE_END ((size_t)-1)
#define KDTREE_ITERATOR_GROWTH_RATIO 2

typedef struct {
  size_t *data;
  size_t capacity;
  size_t size;
  size_t current;
} kdtree_iterator;

/* returns the next entry in the iteration, or KDTREE_END if the
 * end is reached */
//@ requires valid(iter, 1) && iter->current <= iter->size && iter->size <= iter->capacity && valid(iter->data, iter->capacity)
size_t kdtree_iterator_get_next(kdtree_iterator *iter) {
  if (iter->current == iter->size) return KDTREE_END;
  return iter->data[iter->current++];
}

/* rewind the iterator */
//@ requires valid(iter, 1) && iter->current <= iter->size && iter->size <= iter->capacity && valid(iter->data, iter->capacity)
void kdtree_iterator_rewind(kdtree_iterator *iter) {
  assert(iter != NULL);
  iter->current = 0;
}

/* resets and iterator so its memory can be reused */
//@ requires valid(iter, 1) && iter->current <= iter->size && iter->size <= iter->capacity && valid(iter->data, iter->capacity)
inline static void _iterator_reset(kdtree_iterator *iter) {
  assert(iter != NULL);
  iter->size = 0;
  iter->current = 0;
}

/* add a new value into the iterator. Resize memory if full */
//@ requires valid(iter, 1) && iter->current <= iter->size && iter->size < iter->capacity && valid(iter->data, iter->capacity)
inline static void _iterator_push(kdtree_iterator *iter, size_t value) {
  if (iter->size == iter->capacity) { /* full. need to grow capacity */
    assert(KDTREE_ITERATOR_GROWTH_RATIO > 1.0);
    iter->capacity *= KDTREE_ITERATOR_GROWTH_RATIO;
    iter->data = realloc(iter->data, sizeof(size_t) * iter->capacity);
  }
  iter->data[iter->size++] = value;
}
