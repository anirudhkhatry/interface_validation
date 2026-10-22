#include <stdio.h>
#include <string.h>
#include "csvfield.h"
int main(void){
  struct csvfield* f = csvfield_create();
  /* C: fresh malloc; force defined contents equivalent to Rust's zeroed vec */
  memset(f->data, 0, f->len);
  csvfield_append(f, "abc", 0, 3); csvfield_printToFile(f, stdout);
  csvfield_append(f, "def", 0, 3); csvfield_printToFile(f, stdout);
  printf("strlen=%zu len=%zu\n", strlen(f->data), f->len);
  csvfield_reset(f); csvfield_printToFile(f, stdout);
  return 0;
}
