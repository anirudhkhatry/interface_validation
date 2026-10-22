#include <stdio.h>
#include <string.h>
char **beaufort_tableau(const char *alpha);
static void dump(const char *alpha){
  char **m = beaufort_tableau(alpha); int rows=0;
  printf("alpha=%s\n", alpha);
  for (; m[rows]; rows++){ printf(" row%d:", rows); for (size_t i=0;i<strlen(alpha)+1;i++) printf(" %02x",(unsigned char)m[rows][i]); printf("\n"); }
  printf(" rows=%d\n", rows);
}
int main(void){ dump("abc"); dump("a\xc3\xa9"); return 0; }
