/* Title address translation.
 *
 * A port is written against the addresses of one executable of its game. Another release of the same program
 * (another region, compiled again) has the same code at other addresses. The port can install a translator from
 * the addresses it was written for to the running executable's; the toolkit runs every title-specific address it
 * holds -- environment settings such as PS3_USLEEP_CAP / PAD_CONNECT_WAIT and the hard-coded title hooks -- through
 * title_ea(). Nothing installed (any other title, or the release the port was made from): the identity. */
#ifndef PS3RECOMP_TITLE_EA_H
#define PS3RECOMP_TITLE_EA_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

extern uint32_t (*g_title_ea)(uint32_t ea);

static inline uint32_t title_ea(uint32_t ea) { return g_title_ea ? g_title_ea(ea) : ea; }

#ifdef __cplusplus
}
#endif

#endif
