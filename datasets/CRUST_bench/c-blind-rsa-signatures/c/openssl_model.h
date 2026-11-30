/* Environment model of the few OpenSSL entry points reached by the checked functions
   (datasets/c-blind-rsa-signatures/NOTES.md, "CBMC back end (wave 3)"). Not part of the project:
   listed first in migration.json `sources`, so both the cfront declaration pass and CBMC see it.

   * EVP_MD handles: OpenSSL keeps the digest descriptors opaque; the model gives each of the three
     digests used by BRSA one static descriptor carrying its identity (BRSAHashFunction order) and its
     output size (EVP_MD_get_size: SHA-256 32, SHA-384 48, SHA-512 64 bytes, as in OpenSSL).
   * OPENSSL_malloc / OPENSSL_free / OPENSSL_clear_free expand to CRYPTO_malloc / CRYPTO_free /
     CRYPTO_clear_free: modelled as malloc / free / (zero, free), OpenSSL's default allocator. */
#ifndef SA_OPENSSL_MODEL_H
#define SA_OPENSSL_MODEL_H
#ifdef __GNUC__   /* gcc, goto-cc, cbmc; cfront preprocesses with -U__GNUC__ */
#include <stdlib.h>
#include <string.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#else
/* cfront strips #include lines: the OpenSSL type names the project uses */
typedef unsigned long size_t;
typedef struct evp_md_st EVP_MD;
typedef struct evp_md_ctx_st EVP_MD_CTX;
typedef struct evp_pkey_st EVP_PKEY;
typedef struct bignum_st BIGNUM;
typedef struct bignum_ctx BN_CTX;
typedef struct bn_mont_ctx_st BN_MONT_CTX;
typedef struct rsa_st RSA;
typedef struct X509_algor_st X509_ALGOR;
typedef struct asn1_string_st ASN1_STRING;
typedef struct { unsigned int sa_opaque[28]; } SHA256_CTX;
void *malloc(size_t n);
void free(void *p);
void *memset(void *p, int c, size_t n);
#define ASN1_ITEM_rptr(ref) 0   /* OpenSSL macro taking a type name */
#endif

struct evp_md_st {
    int sa_md_id;      /* 0 SHA-256, 1 SHA-384, 2 SHA-512 (BRSAHashFunction order) */
    int sa_size;       /* digest size in bytes */
};

/* function-local statics: a file-scope `static const struct` would count as a mutable global for
   the CBMC back end (cfront only treats integer constants as read-only) */
const EVP_MD *EVP_sha256(void) { static const struct evp_md_st m = { 0, 32 }; return &m; }
const EVP_MD *EVP_sha384(void) { static const struct evp_md_st m = { 1, 48 }; return &m; }
const EVP_MD *EVP_sha512(void) { static const struct evp_md_st m = { 2, 64 }; return &m; }
int EVP_MD_get_size(const EVP_MD *md) { return md->sa_size; }

void *CRYPTO_malloc(size_t num, const char *file, int line) { return malloc(num); }
void CRYPTO_free(void *ptr, const char *file, int line) { free(ptr); }
void CRYPTO_clear_free(void *ptr, size_t num, const char *file, int line)
{
    if (ptr == 0)
        return;
    if (num)
        memset(ptr, 0, num);
    free(ptr);
}
#endif
