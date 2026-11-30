/* Verbatim excerpt of c/inversion-list.c and c/inversion-list.inc: struct _InversionList,
 * the global _counter (only read here: by the assert()s, which the front end treats as
 * no-ops), inversion_list_capacity, inversion_list_support, _in_list,
 * inversion_list_equal, inversion_list_not_equal. Only //@ requires annotations are added.
 * Excluded: see NOTES.md. */
typedef struct _InversionList InversionList;

struct _InversionList {
  unsigned int capacity;
  unsigned int support;
  size_t size; 
 /* union {
    uint8_t* uint8;
    uint16_t* uint16;
    uint32_t* uint32;
  } couples;*/
unsigned int couples[];
};

static int _counter = 0;

//@ requires valid(set, 1)
unsigned int inversion_list_capacity(const InversionList *set) {
  assert(_counter > 0);

  return set->capacity;
}

//@ requires valid(set, 1)
unsigned int inversion_list_support(const InversionList *set) {
  assert(_counter > 0);

  return set->support;
}
//@ requires valid(set1, 1) && valid(set2, 1)
bool _in_list(const InversionList *set1, const InversionList *set2) {
  unsigned int i;
  for (i = 0; i < set1->size; i++) {
    if (set2->couples[i] != set1->couples[i]) {
      return false;
    }
  }

  return true;
}

//@ requires valid(set1, 1) && valid(set2, 1)
bool inversion_list_equal(const InversionList *set1,
                          const InversionList *set2) {
  if (inversion_list_support(set1) != inversion_list_support(set2) ||
      set1->size != set2->size) {
    return false;
  }

  return _in_list(set1, set2);
}

//@ requires valid(set1, 1) && valid(set2, 1)
bool inversion_list_not_equal(const InversionList *set1,
                              const InversionList *set2) {
  return !inversion_list_equal(set1, set2);
}

