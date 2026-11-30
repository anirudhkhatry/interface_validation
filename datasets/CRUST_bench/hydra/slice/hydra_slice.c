/* Verbatim from c/hydra.c (ReadField, ReadUntilEOL). The whole hydra.c cannot be the source:
   getch() uses <termios.h> (tcflag_t, struct termios), which the project loader (cfront / pycparser,
   system headers stripped) cannot parse, so the translation unit is rejected as a whole. */
#include <stdio.h>
#include <stdlib.h>
/* hydra.h (struct Command, colour macros) is not needed by these two functions */

char* ReadField(char** file, char *field) {
  char* key = *file;
  while(**file != ',' && **file != '\n' && **file != 0) (*file)++;

  if( **file != ',') {
    fprintf(stderr, "Found incorrect end after %s, found: %c", field, * *file);
    exit(EXIT_FAILURE);
  }

  **file = 0;
  (*file)++;

  return key;
}

// Read until end of line character
char* ReadUntilEOL(char** file) {
  char* s = *file;
  while(**file != '\n' && **file != 0) (*file)++;

  if(**file == '\n') {
    **file = 0;
    (*file)++;
  }

  return s;
}

