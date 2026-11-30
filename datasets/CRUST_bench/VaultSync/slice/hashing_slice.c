/* generate_random_data, verbatim from c/src/crypto/hashing.c, with a model of OpenSSL's RAND_bytes.
   hashing.c itself cannot be a source: it includes <openssl/sha.h> / <openssl/rand.h> (SHA256_CTX is
   unknown to the project loader, cfront, which strips system headers), and RAND_bytes has no body (CBMC
   would make every check calling it inconclusive). The model: RAND_bytes fills buf[0..num) with
   arbitrary bytes and reports success (1) or failure (0) arbitrarily -- the documented contract of
   RAND_bytes, nothing more. (An uninitialised local is a non-deterministic value under CBMC.) */
#include <stdio.h>
#include <stdlib.h>

int RAND_bytes(unsigned char *buf, int num) {
  for (int i = 0; i < num; i++) {
    unsigned char any;
    buf[i] = any;
  }
  int ok;
  return ok ? 1 : 0;
}

void generate_random_data(char *word, int length) {
    const char charset[] = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
    const size_t charset_size = sizeof(charset) - 1;

    for (int i = 0; i < length; i++) {
        if (RAND_bytes((unsigned char *)&word[i], 1) != 1) {
            fprintf(stderr, "Error generating random byte.\n");
            exit(EXIT_FAILURE);
        }

        // Map the random byte to the charset
        word[i] = charset[word[i] % charset_size];
    }

    word[length] = '\0';  // Null-terminate the string
}
