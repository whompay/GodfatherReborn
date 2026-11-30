/* Releases of The Godfather: The Don's Edition.
 *
 * Game addresses in the port's sources are the European release's (BLES00043 v1.01), the executable the port was
 * made from. Write them as GA(00473FD4) (8 hex digits, no 0x): that is the address in the release being built.
 * CMake runs tools/gf_region.py at configure time for the player's EBOOT.elf (-DGF_EBOOT=...), which writes
 * gf_region_addrs.h (one GA_xxxxxxxx per address the sources use, from installer/regions/<TITLE_ID>.map.json) and
 * gf_region_runs.inc (the whole map, for addresses known only at run time). Without them -- a development tree on
 * the EU release -- GA() is the EU address itself.
 *
 * GA() expands to an integer constant, so it works in case labels, enums and static initialisers. An address with
 * no counterpart in the player's release fails the configure step with the address and the file that uses it. */
#ifndef GF_REGION_H
#define GF_REGION_H

#include <stdint.h>

#if defined(__has_include)
#if __has_include("gf_region_addrs.h")
#include "gf_region_addrs.h"
#endif
#endif

#ifdef GF_REGION_MAPPED
#define GA(eu) GA_##eu
#else
#define GA(eu) 0x##eu##u
#endif

#ifndef GF_REGION_ID
#define GF_REGION_ID "BLES00043"
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* EU address -> this release's, for addresses only known at run time. Unmapped addresses come back unchanged. */
uint32_t gf_region_ea(uint32_t eu);
/* Start of main(): installs gf_region_ea as the toolkit's title_ea() (runtime/title_ea.h) when translating. */
void gf_region_init(void);

#ifdef __cplusplus
}
#endif

#endif
