/* fs_c slice for the CBMC back end: the functions of c/fs.c below are copied verbatim.
 * Why a slice: project loading still parses the sources with cfront (includes blanked, a fixed
 * prelude), which does not know uid_t / mode_t / struct stat, so c/fs.c itself does not load
 * (the chown / mkdir / stat wrappers). CBMC includes this file with the real system headers. */
#define _POSIX_C_SOURCE 200809L
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <unistd.h>

#define FS_OPEN_READ "r"
#define FS_OPEN_WRITE "w"

FILE *
fs_open (const char *path, const char *flags) {
  return fopen(path, flags);
}

int
fs_close (FILE *file) {
  return fclose(file);
}

size_t
fs_size (const char *path) {
  size_t size;
  FILE *file = fs_open(path, FS_OPEN_READ);
  if (NULL == file) return -1;
  fseek(file, 0, SEEK_END);
  size = ftell(file);
  fs_close(file);
  return size;
}

int
fs_fnwrite (FILE *file, const char *buffer, int len) {
  return (int) fwrite(buffer, 1, len, file);
}

int
fs_nwrite (const char *path, const char *buffer, int len) {
  FILE *file = fs_open(path, FS_OPEN_WRITE);
  if (NULL == file) return -1;
  int result = fs_fnwrite(file, buffer, len);
  fclose(file);
  return result;
}

int
fs_write (const char *path, const char *buffer) {
  return fs_nwrite(path, buffer, strlen(buffer));
}

int
fs_exists (const char *path) {
  struct stat b;
  return stat(path, &b);
}
