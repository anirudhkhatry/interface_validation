/* Declarations for the cfront declaration pass only (not seen by gcc / goto-cc / CBMC, which define __GNUC__
   and reads the real <immintrin.h>): cfront strips #include lines, so the AVX vector type used in
   algorithm2 is unknown to it. */
#ifndef __GNUC__
typedef float __m256 __attribute__((vector_size(32)));
__m256 _mm256_loadu_ps(const float *p);
__m256 _mm256_mul_ps(__m256 a, __m256 b);
#endif
