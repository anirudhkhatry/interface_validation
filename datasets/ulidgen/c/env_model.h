/* Environment model for ulidgen_r (datasets/ulidgen/NOTES.md, "CBMC back end (wave 3)"); not part of
   the project. CBMC has no bodies for clock_gettime / getentropy / nanosleep (a body-less call makes
   every check inconclusive). The model: the clock returns an arbitrary realistic time (0 <= tv_sec <
   2^40, 0 <= tv_nsec < 10^9), getentropy fills the buffer with arbitrary bytes and succeeds, nanosleep
   cuts the execution (see below). Listed first in migration.json `sources`. */
#ifndef SA_ENV_MODEL_H
#define SA_ENV_MODEL_H
#ifdef __GNUC__          /* gcc, goto-cc, cbmc; cfront preprocesses with -U__GNUC__ */
#include <time.h>
#include <unistd.h>
#include <stddef.h>
#else                    /* cfront strips #include lines */
typedef unsigned long size_t;
typedef long time_t;
typedef int clockid_t;
struct timespec { time_t tv_sec; long tv_nsec; };
#define CLOCK_REALTIME 0
#endif

int clock_gettime(clockid_t clk, struct timespec *tp)
{
    time_t s;
    long ns;
    __CPROVER_assume(s >= 0 && s < ((time_t) 1 << 40));
    __CPROVER_assume(ns >= 0 && ns < 1000000000L);
    tp->tv_sec = s;
    tp->tv_nsec = ns;
    return 0;
}

int getentropy(void *buf, size_t len)
{
    __CPROVER_havoc_object(buf);
    return 0;
}

/* nanosleep is reached only when the 80-bit random part overflowed within one millisecond (all 16
   characters 'Z'); ulidgen_r then sleeps and calls itself. The model cuts these executions
   (probability 2^-80 per call): unrolling the recursion to CBMC's unwind depth (N + 3 = 30 calls)
   exhausts memory. Checks therefore cover every execution except the overflow-and-retry path. */
int nanosleep(const struct timespec *req, struct timespec *rem)
{
    __CPROVER_assume(0);
    return 0;
}
#endif
