/*
 * RAM-only, position-independent AArch64 hooks for Waveform V2 & Histogram Level Overlay
 * on Sony ILCE-7RM5 (4.00). Zero hardcoded ASLR bases, zero flash edits, zero LSE atomics.
 *
 * Hook sites on A7R V 4.00 appFw.so (reached via 5x16 B indirect relays in PH[0] tail
 * @ 0x0500FBC0..0x0500FC10, inside 1,097 B pure-zero mapped RX tail 0x0500FBB7..0x05010000):
 *   - 0x0352AA60 (BL -> br x16): wfm2_ap_on_notify       (preserves LR = 0x0352AA64)
 *   - 0x018465FC (B  -> br x16): wfm2_ap_setup_entry     (cont = env.native_setup_cont)
 *   - 0x018466D4 (B  -> br x16): wfm2_ap_update_entry    (cont = env.native_update_cont)
 *   - 0x02146210 (B  -> br x16): wfm2_lcd_hist_disp_hook (5-col table, x1 == 30)
 *   - 0x02156E64 (B  -> br x16): wfm2_evf_hist_disp_hook (8-col table, w1 == 5)
 *
 * Note: On A7R V 4.00, LCD is 5-col (x1 == 30) and EVF is 8-col (w1 == 5) — reversed vs A7 IV.
 */
.text

/* Fixed entry vector table at offset 0x00 of flat image for easy loader discovery. */
.section .text.wfm2_entry_vec, "ax", %progbits
.balign 8
.global wfm2_entry_vec
wfm2_entry_vec:
    b   wfm2_ap_on_notify         /* +0x00 */
    b   wfm2_ap_setup_entry       /* +0x04 */
    b   wfm2_ap_update_entry      /* +0x08 */
    b   wfm2_lcd_hist_disp_hook   /* +0x0C */
    b   wfm2_evf_hist_disp_hook   /* +0x10 */
    b   wfm2_ap_get_env           /* +0x14 */
.size wfm2_entry_vec, . - wfm2_entry_vec

.section .text.wfm2_ap_get_env, "ax", %progbits
.balign 4
.global wfm2_ap_get_env
.type wfm2_ap_get_env, %function
wfm2_ap_get_env:
    adrp    x0, g_wfm2_ap_env
    add     x0, x0, :lo12:g_wfm2_ap_env
    ret
.size wfm2_ap_get_env, . - wfm2_ap_get_env

/* LCD DISP Histogram visibility column on A7R V 4.00 @ 0x02146210 (5-col table, widget 6 -> x1 == 30).
 * Epilogue @ 0x02146144 is `mov w0, w2; ret`, so returning directly in w0 is safe.
 */
.section .text.wfm2_lcd_hist_disp_hook, "ax", %progbits
.balign 4
.global wfm2_lcd_hist_disp_hook
.type wfm2_lcd_hist_disp_hook, %function
wfm2_lcd_hist_disp_hook:
    cmp     x1, #30
    b.ne    .Lwfm2_lcd_hist_stock
    adrp    x9, g_wfm2_ap_env
    add     x9, x9, :lo12:g_wfm2_ap_env
    ldr     w9, [x9, #0x0c]      /* env.enable_level_hist */
    cmp     w9, #1
    b.ne    .Lwfm2_lcd_hist_stock
    mov     w0, #1
    ret
.Lwfm2_lcd_hist_stock:
    add     x1, x0, x1
    ldrb    w0, [x1, #3]
    ret
.size wfm2_lcd_hist_disp_hook, . - wfm2_lcd_hist_disp_hook

/* EVF DISP Histogram visibility column on A7R V 4.00 @ 0x02156E64 (8-col table, widget 5 -> w1 == 5).
 * Epilogue @ 0x02156DA0 is `mov w0, w2; ret`, so returning directly in w0 is safe.
 */
.section .text.wfm2_evf_hist_disp_hook, "ax", %progbits
.balign 4
.global wfm2_evf_hist_disp_hook
.type wfm2_evf_hist_disp_hook, %function
wfm2_evf_hist_disp_hook:
    cmp     w1, #5
    b.ne    .Lwfm2_evf_hist_stock
    adrp    x9, g_wfm2_ap_env
    add     x9, x9, :lo12:g_wfm2_ap_env
    ldr     w9, [x9, #0x0c]      /* env.enable_level_hist */
    cmp     w9, #1
    b.ne    .Lwfm2_evf_hist_stock
    mov     w0, #1
    ret
.Lwfm2_evf_hist_stock:
    add     x1, x0, x1, lsl #3
    ldrb    w0, [x1, #3]
    ret
.size wfm2_evf_hist_disp_hook, . - wfm2_evf_hist_disp_hook

/* view_histogram_data::setup(this) @ 0x018465FC.
 * geom_idx [this_data - 0x468]: 0..4 LiveView -> V2; 5..8 Playback Y/R/G/B -> stock.
 */
.section .text.wfm2_ap_setup_entry, "ax", %progbits
.balign 4
.global wfm2_ap_setup_entry
.type wfm2_ap_setup_entry, %function
wfm2_ap_setup_entry:
    sub     x9, x0, #0x468
    ldr     w9, [x9]
    cmp     w9, #4
    b.ls    wfm2_ap_setup_dispatch
    adrp    x16, g_wfm2_ap_env
    add     x16, x16, :lo12:g_wfm2_ap_env
    ldr     x16, [x16, #0x20]    /* env.native_setup_cont */
    stp     x29, x30, [sp, #-0x50]!
    br      x16
.size wfm2_ap_setup_entry, . - wfm2_ap_setup_entry

.section .text.wfm2_native_setup_trampoline, "ax", %progbits
.balign 4
.global wfm2_native_setup_trampoline
.type wfm2_native_setup_trampoline, %function
wfm2_native_setup_trampoline:
    adrp    x16, g_wfm2_ap_env
    add     x16, x16, :lo12:g_wfm2_ap_env
    ldr     x16, [x16, #0x20]    /* env.native_setup_cont */
    stp     x29, x30, [sp, #-0x50]!
    br      x16
.size wfm2_native_setup_trampoline, . - wfm2_native_setup_trampoline

/* view_histogram_data::update(this) @ 0x018466D4. */
.section .text.wfm2_ap_update_entry, "ax", %progbits
.balign 4
.global wfm2_ap_update_entry
.type wfm2_ap_update_entry, %function
wfm2_ap_update_entry:
    sub     x9, x0, #0x468
    ldr     w9, [x9]
    cmp     w9, #4
    b.ls    wfm2_ap_update_dispatch
    adrp    x16, g_wfm2_ap_env
    add     x16, x16, :lo12:g_wfm2_ap_env
    ldr     x16, [x16, #0x28]    /* env.native_update_cont */
    ldr     x1, [x0, #0x210]
    br      x16
.size wfm2_ap_update_entry, . - wfm2_ap_update_entry

.section .text.wfm2_native_update_trampoline, "ax", %progbits
.balign 4
.global wfm2_native_update_trampoline
.type wfm2_native_update_trampoline, %function
wfm2_native_update_trampoline:
    adrp    x16, g_wfm2_ap_env
    add     x16, x16, :lo12:g_wfm2_ap_env
    ldr     x16, [x16, #0x28]    /* env.native_update_cont */
    ldr     x1, [x0, #0x210]
    br      x16
.size wfm2_native_update_trampoline, . - wfm2_native_update_trampoline

.section .note.GNU-stack, "", %progbits
