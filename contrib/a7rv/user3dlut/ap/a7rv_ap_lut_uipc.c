// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
/* Freestanding AArch64 AP UIPC/ISP hook blob for user3dlut_ap_a7rv_v1 (ILCE-7RM5 4.00).
 *
 * Unlike A7 IV 6.02, A7R V 4.00 already ships Sony's native CP Infra 0x4154..0x4158,
 * Task 160, and UserLUT/VFX MLUT handlers intact in cpapp-b.bin ROM.
 * This cave blob:
 *  1. Synchronizes S-Log3 Picture Profile (0x4056), DRO=OFF (0x4010), Creative Look=OFF
 *     (0x402F), and Base ISO 800 (0x4029 pp_min=20, pp_max=41) for BOTH Log Shooting
 *     and PPLUT1..4 (PP12..PP15) across single UIPC commands and Bulk 0x4063.
 *  2. Drives native CP 0x4157 (apply_mode=0 Rec+Monitor) & 0x4154 (out0..out4=1)
 *     when PPLUT1..4 is active with Log Shooting OFF.
 *
 * 100% volatile RAM-only. OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
 */
#include <stdint.h>

typedef uint32_t u32;
typedef uint64_t u64;

#define INFRA_CP_DEST 0x90030001u

extern void ap_uipc_trace(u32 cmd_id, const void *payload, u64 sz);
extern int  ap_infra_exec_wait(u32 dest, const void *msg, u64 sz, u64 r3, u32 r4, u64 r5);
extern u32  ap_is_movie_mode(u32 shoot_mode);

/* Verified ILCE-7RM5 4.00 appFw.so model globals (0x7EFFA98 + field offsets) */
extern volatile u32 g_still_movie_switch __attribute__((visibility("hidden"))); /* 0x07F0BE38 */
extern volatile u32 g_direct_rec         __attribute__((visibility("hidden"))); /* 0x07F14650 */
extern volatile u32 g_log_shooting       __attribute__((visibility("hidden"))); /* 0x07F1E4E8 */
extern volatile u32 g_setting_gamut      __attribute__((visibility("hidden"))); /* 0x07F1E510 */
extern volatile u32 g_setting_gamut2     __attribute__((visibility("hidden"))); /* 0x07F1E578 */
extern volatile u32 g_iso                __attribute__((visibility("hidden"))); /* 0x07F20050 */
extern volatile u32 g_picture_prof       __attribute__((visibility("hidden"))); /* 0x07F20840 */
extern volatile u32 g_shoot_mode         __attribute__((visibility("hidden"))); /* 0x07F34BB0 */
extern volatile u32 g_iso_min            __attribute__((visibility("hidden"))); /* 0x07F60AB0 */
extern volatile u32 g_iso_max            __attribute__((visibility("hidden"))); /* 0x07F60B88 */

/* Private scratch .bss state (0x08E70000..0x08E7000F): [2]=active, [3]=seq_tok */
extern volatile u32 g_lut_isp_state[4]   __attribute__((visibility("hidden")));

__attribute__((section(".text.lut_isp"), noinline))
static u32 next_tok(void) {
    u32 t = g_lut_isp_state[3] + 1u;
    g_lut_isp_state[3] = t;
    return t | 0x80000000u;
}

/* Fill exact Sony 48-byte 0x4056 set_param_picture_profile_msg payload (msg+8..msg+55). */
__attribute__((section(".text.lut_isp"), noinline))
static void fill_pp_payload(uint8_t *p, u32 on, u32 gamut_cine) {
    for (u32 i = 0u; i < 48u; ++i)
        p[i] = 0u;
    p[16] = 1u;  /* black_gamma_range = Middle */
    p[20] = 4u;  /* knee_max_point    = 100% */
    p[21] = 1u;  /* knee_sensitivity  = Mid */
    p[22] = 8u;  /* knee_point        = 95% */
    p[27] = 2u;  /* detail_bw_balance = Type3 */
    p[28] = 7u;  /* detail_limit      = 7 */
    if (on) {
        p[0]  = gamut_cine ? 11u : 10u; /* color_mode = S-Gamut3.Cine(11) / S-Gamut3(10) */
        p[18] = 12u;                    /* gamma      = S-Log3(12) */
        p[23] = 5u;                     /* knee_slope = +5 */
        p[25] = 0xF9u;                  /* detail     = -7 */
        p[46] = 1u;                     /* pp_enable  = ON */
    }
}

__attribute__((section(".text.lut_iso"), noinline))
static void patch_iso_slog3(uint8_t *p) {
    if (p[1] && p[1] < 20u)
        p[1] = 20u; /* auto_min >= ISO 800 */
    if (p[2] && p[2] < 20u)
        p[2] = 20u; /* auto_max >= ISO 800 */
    p[3] = 20u;     /* pp_min = ISO 800 */
    p[4] = 41u;     /* pp_max = ISO 102400 */
}

__attribute__((section(".text.lut_iso"), noinline))
static u32 iso_to_wire(u32 v) {
    return ((v - 1u) < 41u) ? (v + 6u) : 0u;
}

__attribute__((section(".text.lut_iso"), noinline))
static void send_iso_uipc(u32 tok, u32 on) {
    union {
        u32 w[4];
        uint8_t b[16];
    } iso;
    iso.w[0] = 0x40290005u;
    iso.w[1] = tok;
    iso.w[2] = 0u;
    iso.w[3] = 0u;
    iso.b[8]  = iso_to_wire(g_iso);
    iso.b[9]  = iso_to_wire(g_iso_min);
    iso.b[10] = iso_to_wire(g_iso_max);
    if (on)
        patch_iso_slog3(&iso.b[8]);
    ap_uipc_trace(0x4029u, &iso.b[8], 8u);
    (void)ap_infra_exec_wait(INFRA_CP_DEST, iso.b, 16u, 0u, 0u, 0u);
}

__attribute__((section(".text.lut_isp"), noinline))
static void send_u32_infra(u32 cmd_id, u32 tok, u32 val) {
    u32 msg[3];
    msg[0] = (cmd_id << 16) | 5u;
    msg[1] = tok;
    msg[2] = val;
    ap_uipc_trace(cmd_id, &msg[2], 4u);
    (void)ap_infra_exec_wait(INFRA_CP_DEST, msg, 12u, 0u, 0u, 0u);
}

__attribute__((section(".text.lut_isp"), noinline))
static void send_pplut_cp_uipc(u32 tok, u32 on) {
    u32 m54[4] = { 0x41540005u, tok, on ? 0x01010101u : 0u, on ? 1u : 0u };
    ap_uipc_trace(0x4154u, &m54[2], 8u);
    (void)ap_infra_exec_wait(INFRA_CP_DEST, m54, 16u, 0u, 0u, 0u);

    u32 m57[4] = { 0x41570005u, tok, on ? 0x0000000Bu : 0x0000030Bu, 0u };
    ap_uipc_trace(0x4157u, &m57[2], 8u);
    (void)ap_infra_exec_wait(INFRA_CP_DEST, m57, 16u, 0u, 0u, 0u);
}

__attribute__((section(".text.lut_param"), noinline))
static u32 resolve_rec_gamut(void) {
    u32 g = g_setting_gamut;
    return (g == 2u) ? g_setting_gamut2 : g;
}

__attribute__((section(".text.lut_param"), noinline))
static u32 is_log_isp_active(u32 *out_cine) {
    if (g_still_movie_switch != 1u || !g_direct_rec || !ap_is_movie_mode(g_shoot_mode))
        return 0u;
    u32 pp = g_picture_prof;
    u32 log = g_log_shooting;
    if (!log && (pp - 12u) >= 4u)
        return 0u;
    if (out_cine)
        *out_cine = !log || resolve_rec_gamut() == 0u;
    return 1u;
}

/* Hook at 0x03560994 (BL ap_uipc_trace inside PP4056) */
void ap_pp_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    u32 cine = 1u;
    if (is_log_isp_active(&cine) && payload && sz >= 48u) {
        if (payload[46] == 0u)
            fill_pp_payload(payload, 1u, cine);
        if (!g_lut_isp_state[2]) {
            u32 tok = next_tok();
            g_lut_isp_state[2] = 1u;
            send_u32_infra(0x4010u, tok, 0u);
            send_u32_infra(0x402Fu, tok, 0xFFu);
            send_iso_uipc(tok, 1u);
            if (!g_log_shooting)
                send_pplut_cp_uipc(tok, 1u);
        }
    } else if (g_lut_isp_state[2]) {
        u32 tok = next_tok();
        g_lut_isp_state[2] = 0u;
        send_iso_uipc(tok, 0u);
        if (!g_log_shooting)
            send_pplut_cp_uipc(tok, 0u);
    }
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x0356150C (BL ap_uipc_trace inside CL402F) */
void ap_cl_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (is_log_isp_active(0) && payload && sz >= 4u)
        payload[0] = 0xFFu;
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x03562748 (BL ap_uipc_trace inside ISO4029) */
void ap_iso_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (is_log_isp_active(0) && payload && sz >= 8u)
        patch_iso_slog3(payload);
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x03563DCC (BL ap_uipc_trace inside DRO4010) */
void ap_dro_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (is_log_isp_active(0) && payload && sz >= 4u)
        payload[0] = 0u;
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x0355AA3C (BL ap_uipc_trace inside SetLutParam 0x4157) */
void ap_lut_param_4157_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (!g_log_shooting && is_log_isp_active(0) && payload && sz >= 4u)
        payload[1] = 0u; /* PPLUT1..4 -> apply_mode=0 (bake Rec out0 + Monitor out1..3) */
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x0355AAC4 (BL ap_uipc_trace inside SetDisplayLut 0x4154) */
void ap_display_lut_4154_hook(u32 cmd_id, uint8_t *payload, u64 sz) {
    if (!g_log_shooting && is_log_isp_active(0) && payload && sz >= 5u) {
        payload[0] = 1u;
        payload[1] = 1u;
        payload[2] = 1u;
        payload[3] = 1u;
        payload[4] = 1u;
    }
    ap_uipc_trace(cmd_id, payload, sz);
}

/* Hook at 0x0355A484 (BL ap_uipc_trace inside Bulk4063: buf = x20 + 8, sz = 0x958) */
void ap_bulk4063_hook(u32 cmd_id, uint8_t *buf, u64 sz) {
    u32 cine = 1u;
    if (is_log_isp_active(&cine) && buf && sz >= 0x900u) {
        buf[0xB0] = 0u;                 /* 0x4010 DRO = OFF (x20 + 0xB8) */
        patch_iso_slog3(buf + 0x198u);  /* 0x4029 ISO = Base 800 (x20 + 0x1A0) */
        buf[0x1C0] = 0xFFu;             /* 0x402F Creative Look = OFF (x20 + 0x1C8) */
        if (buf[0x2A4u + 46u] == 0u)
            fill_pp_payload(buf + 0x2A4u, 1u, cine); /* 0x4056 PP = S-Log3 (x20 + 0x2AC) */
        if (!g_log_shooting) {
            buf[0x8F0u + 1u] = 0u;      /* 0x4157 SetLutParam apply_mode=0 (x20 + 0x8F8) */
            buf[0x880u + 0u] = 1u;      /* 0x4154 SetDisplayLut out0..out4=1 (x20 + 0x888) */
            buf[0x880u + 1u] = 1u;
            buf[0x880u + 2u] = 1u;
            buf[0x880u + 3u] = 1u;
            buf[0x880u + 4u] = 1u;
        }
        g_lut_isp_state[2] = 1u;
    } else {
        g_lut_isp_state[2] = 0u;
    }
    ap_uipc_trace(cmd_id, buf, sz);
}
