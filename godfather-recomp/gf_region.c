/* Run-time EU -> this release address translation (see gf_region.h). */
#include "gf_region.h"
extern uint32_t (*g_title_ea)(uint32_t ea);   /* ps3recomp runtime/title_ea.h */

#include <stdio.h>

typedef struct { uint32_t lo, hi; int32_t d; } gf_region_run;

/* gf_region_runs.inc: GF_REGION_TOC_N exact entries (the TOC bases, r2 values) first, then the code and data runs
 * sorted by start. */
static const gf_region_run k_runs[] = {
#if defined(__has_include)
#if __has_include("gf_region_runs.inc")
#include "gf_region_runs.inc"
#endif
#endif
    { 0u, 0u, 0 }
};
#ifndef GF_REGION_TOC_N
#define GF_REGION_TOC_N 0
#endif

enum { N_RUNS = (int)(sizeof k_runs / sizeof k_runs[0]) - 1 };

uint32_t gf_region_ea(uint32_t a)
{
    for (int i = 0; i < GF_REGION_TOC_N; i++)
        if (k_runs[i].lo == a) return a + (uint32_t)k_runs[i].d;
    int lo = GF_REGION_TOC_N, hi = N_RUNS - 1;
    while (lo <= hi) {
        const int m = (lo + hi) / 2;
        if (a < k_runs[m].lo) hi = m - 1;
        else if (a >= k_runs[m].hi) lo = m + 1;
        else return a + (uint32_t)k_runs[m].d;
    }
    static int warned;
    if (warned++ < 8) fprintf(stderr, "[region] %s: no counterpart for EU address 0x%08X (kept)\n", GF_REGION_ID, a);
    return a;
}

void gf_region_init(void)
{
    if (N_RUNS > 0) {
        g_title_ea = gf_region_ea;
        fprintf(stderr, "[region] %s executable: game addresses translated from the EU release (%d runs)\n",
                GF_REGION_ID, N_RUNS);
    }
}
