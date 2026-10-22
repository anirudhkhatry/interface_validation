#include <stdio.h>
#include "fs.h"
int main(void){ FILE *f=fopen("/tmp/sactor_measure/diff_fs_c_open_fnwrite/f","w"); fputs("xxxxxxxxx",f); fclose(f);
 FILE *fd = fs_open("/tmp/sactor_measure/diff_fs_c_open_fnwrite/f", FS_OPEN_READWRITE);
 int n = fs_fnwrite(fd, "abcdefghi", 9); int fl = fflush(fd); fclose(fd);
 char *b = fs_read("/tmp/sactor_measure/diff_fs_c_open_fnwrite/f"); printf("fnwrite=%d fflush=%d content=%s\n", n, fl, b); return 0; }
