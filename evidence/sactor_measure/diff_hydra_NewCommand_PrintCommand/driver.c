#include <stdio.h>
#include "hydra.h"
int main(void){
  Command *a = NewCommand('k', NULL, NULL);
  Command *b = NewCommand('k', "", "");
  int la = PrintCommand(a); int lb = PrintCommand(b);
  fflush(stderr);
  int ra = CommandRun(a); int rb = CommandRun(b); fflush(stdout);
  printf("\nPrint(NULL name)=%d Print(\"\" name)=%d Run(NULL cmd)=%d Run(\"\" cmd)=%d\n", la, lb, ra, rb);
  return 0;
}
