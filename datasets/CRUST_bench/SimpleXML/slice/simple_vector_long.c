/* VARIANT of c/simple_vector.c (NOT verbatim): the element type `void *` is replaced by `long`
 * (`void **_data` -> `long *_data`, `void *elem` -> `long elem`, `void *` results -> `long`,
 * `return NULL` -> `return 0`, `(void*)` cast -> `(long)`). The vector only stores, moves,
 * returns and compares (==) elements, so this substitution preserves its behaviour; the checker
 * has no pointer-to-pointer support. Bodies are otherwise verbatim. Excluded: vector_create
 * (malloc + calloc of the struct and the array; the Rust `new(capacity)` takes a capacity the C
 * ignores), vector_release (free only). Also: the static helper vector_validated(v) (a bare
 * assert) is inlined as assert(v != NULL), and the `&& "message"` string literals are removed
 * from the asserts (the front end rejects string literals; a literal is always true). Only //@ requires annotations are added; they keep the
 * object invariant 0 <= _size <= _capacity with _data valid for _capacity cells, and the C
 * asserts on index; the insert/push functions additionally require _size < _capacity (the
 * growth branch, size == capacity, retargets v->_data to a new calloc block, which the checker
 * does not model). */
#include <stdlib.h>
#include <assert.h>

typedef struct Vector {
  int _capacity;
  int _size; 
  long* _data;
} Vector;

// Return the size of vector v
//@ requires valid(v, 1) && v->_size >= 0 && v->_size <= v->_capacity && valid(v->_data, v->_capacity)
int vector_size(Vector *v) { 
  assert(v != NULL); /* was vector_validated(v) */

  return v->_size;
}

// Return element of vector `v` at  index `index`
// index must be in range [0..`size`]
//@ requires valid(v, 1) && v->_size >= 0 && v->_size <= v->_capacity && valid(v->_data, v->_capacity) && index >= 0 && index < v->_size
long vector_get_element_at(Vector *v, int index) { 
  assert(v != NULL); /* was vector_validated(v) */

  assert(index >= 0 && index < v->_size);
  return (long) v->_data[index];
}

// Add new element `elem` before `index`
//@ requires valid(v, 1) && v->_size >= 0 && v->_size < v->_capacity && valid(v->_data, v->_capacity) && index >= 0 && index <= v->_size
int vector_insert_at_index(Vector *v, long elem, int index) { 
  assert(v != NULL); /* was vector_validated(v) */
  assert(index >= 0 && index <= v->_size);
  
  int i;
  // re-allocate vector if needed
  if (v->_size == v->_capacity) {
    v->_capacity = v->_capacity * 2;
    long* old_data = v->_data;
    v->_data = calloc(v->_capacity, sizeof(long));
    for (i = 0; i < v->_size; ++i)
      v->_data[i] = old_data[i]; 
    free(old_data);
  }

  // insert element to vector
  v->_size++;
  for (i = v->_size; i > index; --i) {
    v->_data[i] = v->_data[i - 1];
  }
  v->_data[index] = elem;

  return 1;
}

// Remove element of vector `v` at index `index`
// Return element at `index`
//@ requires valid(v, 1) && v->_size >= 0 && v->_size <= v->_capacity && valid(v->_data, v->_capacity) && index >= 0 && index < v->_size
long vector_remove_element_at_index(Vector *v, int index) { 
  assert(v != NULL); /* was vector_validated(v) */
  assert(index >= 0 && index < v->_size);

  int i; 
  long elem;
  elem = v->_data[index];
  for (i = index; i < v->_size; ++i) {
    v->_data[i] = v->_data[i + 1]; 
  }
  v->_size--;

  return elem;
}

// Add new element `elem` at end of vector `v`
//@ requires valid(v, 1) && v->_size >= 0 && v->_size < v->_capacity && valid(v->_data, v->_capacity)
int vector_push_back(Vector *v, long elem) { 
  return vector_insert_at_index(v, elem, v->_size);
}

// Remove last element of vector `v`
//@ requires valid(v, 1) && v->_size >= 1 && v->_size <= v->_capacity && valid(v->_data, v->_capacity)
long vector_pop_back(Vector *v) { 
  return vector_remove_element_at_index(v, v->_size - 1);
}

// Return the last element of vector `v`
//@ requires valid(v, 1) && v->_size >= 0 && v->_size <= v->_capacity && valid(v->_data, v->_capacity)
long vector_top_back(Vector *v) {
  if (v->_size == 0)
    return 0;
  return vector_get_element_at(v, vector_size(v) - 1);
}

// Add new element `elem` at begin of vector `v`
//@ requires valid(v, 1) && v->_size >= 0 && v->_size < v->_capacity && valid(v->_data, v->_capacity)
int vector_push_front(Vector *v, long elem) { 
  return vector_insert_at_index(v, elem, 0);
}

// Remove first element of vector `v`
//@ requires valid(v, 1) && v->_size >= 1 && v->_size <= v->_capacity && valid(v->_data, v->_capacity)
long vector_pop_front(Vector *v) { 
  return vector_remove_element_at_index(v, 0);
}

// Return the first element of vector `v`
//@ requires valid(v, 1) && v->_size >= 0 && v->_size <= v->_capacity && valid(v->_data, v->_capacity)
long vector_top_front(Vector *v) {
  if (v->_size == 0)
    return 0;
  return vector_get_element_at(v, 0);
}

// Return first index which greater than equal `start_index`, 
// of element `elem` in vector `v` 
//@ requires valid(v, 1) && v->_size >= 0 && v->_size <= v->_capacity && valid(v->_data, v->_capacity) && start >= 0
int vector_index_of_with_start(Vector *v, long elem, int start) {
  assert(v != NULL); /* was vector_validated(v) */

  int i;
  for (i = start; i < v->_size; ++i) {
    if (v->_data[i] == elem) {
      return i;
    }
  }

  return -1;
}

// Return first index of element `elem` in vector `v` 
//@ requires valid(v, 1) && v->_size >= 0 && v->_size <= v->_capacity && valid(v->_data, v->_capacity)
int vector_index_of(Vector *v, long elem) {
  return vector_index_of_with_start(v, elem, 0);
}
