/* Verbatim excerpt of c/rubik_model.c: the four adjacent-face helpers, with the enum and the
 * macros they use (from c/rubik_model.h and c/helpers.h).
 * Not copied: helpers.h's `typedef enum {false, true} bool;` (clashes with <stdbool.h>; unused
 * here), the static tables `top` / `color_code` (unused here).
 * Excluded: every function on cube_t = color ** (pointer to pointer: populate_initial,
 * populate_specific, cube_free, cube_hash, ecube_init, cube_clone, new_cube_rotate_face,
 * rotate_face, print_cube, cube_compare_equal, find_entropy), test_adj_functions (printf of
 * strings). Only //@ requires are added: the enum range, and adjacent_cw / adjacent_ccw's
 * assert(around != REAR(rotating_face)). */

#include <assert.h>

#define IS_ODD(x)       (x % 2 == 1)
#define IS_EVEN(x)      (x % 2 == 0)

typedef enum { RED, GREEN, BLUE, ORANGE, YELLOW, WHITE } color;       // Also represents each face of the cube

#define REAR(x)         ((x + 3) % 6)
#define CYCLE_L(x)      ((x + 5) % 6)
#define CYCLE_R(x)      ((x + 1) % 6)

//@ requires rotating_face >= 0 && rotating_face <= 5 && around >= 0 && around <= 5
static color adjacent_left(color rotating_face, color around)
{
  color l_around = CYCLE_L(around);
  if(l_around == REAR(rotating_face) || l_around == rotating_face)
  {
    return CYCLE_L(l_around);
  }
  return l_around;
}

//@ requires rotating_face >= 0 && rotating_face <= 5 && around >= 0 && around <= 5
static color adjacent_right(color rotating_face, color around)
{
  color r_around = CYCLE_R(around);
  if(r_around == REAR(rotating_face) || r_around == rotating_face)
  {
    return CYCLE_R(r_around);
  }
  return r_around;
}

//@ requires rotating_face >= 0 && rotating_face <= 5 && around >= 0 && around <= 5
static color adjacent_cw(color rotating_face, color around)
{
  assert(around != REAR(rotating_face));
  if(IS_ODD(rotating_face))
  {
    return adjacent_right(rotating_face, around);
  }
  return adjacent_left(rotating_face, around);
}

//@ requires rotating_face >= 0 && rotating_face <= 5 && around >= 0 && around <= 5
static color adjacent_ccw(color rotating_face, color around)
{
  assert(around != REAR(rotating_face));
  if(IS_ODD(rotating_face))
  {
    return adjacent_left(rotating_face, around);
  }
  return adjacent_right(rotating_face, around);
}
