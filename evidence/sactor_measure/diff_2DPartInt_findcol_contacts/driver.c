#include <stdio.h>
#include <string.h>
#include "data.h"
#include "collisions.h"
static void run(const char *name, Particle *ps, size_t n, int xs, int ys, double L){
  Particle *grid[64]; Particle *lasts[64]; Contact contacts[64];
  memset(grid,0,sizeof grid); memset(lasts,0,sizeof lasts);
  fill_grid(n, xs, ys, L, ps, grid, lasts);
  size_t k = compute_contacts((Particle const* const*)grid, xs, ys, L, contacts);
  printf("%s: contacts=%zu", name, k);
  for (size_t i=0;i<k;i++) printf(" (%zu,%zu)", contacts[i].p1_idx, contacts[i].p2_idx);
  printf("\n");
}
int main(void){
  /* S1: two overlapping particles in adjacent columns; B's right extent beyond right boundary -> find_col returns -1 */
  Particle s1[2] = {{-0.05,1.5,0.35,NULL,0},{0.6,1.5,0.35,NULL,1}};
  run("S1 boundary(-1 sentinel)", s1, 2, 2, 3, 1.0);
  /* S2: two overlapping particles in the same square, interior */
  Particle s2[2] = {{-0.6,1.5,0.1,NULL,0},{-0.5,1.5,0.1,NULL,1}};
  run("S2 same-square list", s2, 2, 4, 3, 1.0);
  Particle s3[2] = {{0.0,0.95,0.35,NULL,0},{0.0,1.6,0.35,NULL,1}};
  run("S3 top boundary(find_row -1)", s3, 2, 3, 2, 1.0);
  return 0;
}
