/*
 * LEGACY / UNUSED ON ILCE-7RM5 4.00 — kept for cross-body reference only.
 * On A7R V 4.00, wfm2_cp_ram.bin (2,864 B) is linked directly into the already-RX
 * (XN=0) .text zero tail at 0x00BEF3C0..0x00BEFEF0, so neither this stub nor any
 * mmu_map XN=1 -> XN=0 unlock is built or written by build_waveform2_ram_a7rv.py /
 * libJit_a7rv_wfm2_{apply,putback}.so.
 *
 * Original note:
 * Optional one-shot ARM-mode MMU unlock stub for RAM-only Waveform V2 on ILCE-7RM5 4.00.
 * Placed in pure-zero unreferenced tail @ 0x00BEF168..0x00BEF1E0 (120 B; 0 nonzero,
 * 0 literal refs; disjoint from ddxbase 0x00BEFF30..0x00BF0000 and upstream 0x00BEF1E0..0x00BEF220).
 *
 * Calls stock SOLID mmu_map:
 *   mmu_map(ctx=0x019541E8, va=0x00CB9000, size=0x1000, pa=0x00CB9000,
 *           attr=0x0F (RX, XN=0), tlbi=1, domain_or_ttb=-1)
 *
 * OFFLINE-EMULATED ONLY — not yet tested on physical Cortex-A9 MPCore hardware.
 */
.syntax unified
.arch armv7-a
.arm

.section .text.wfm2_cp_mmu_unlock_stub,"ax",%progbits
.balign 4
.global wfm2_cp_mmu_unlock_stub
.type wfm2_cp_mmu_unlock_stub,%function
wfm2_cp_mmu_unlock_stub:
    push    {r4, lr}
    sub     sp, sp, #16
    movw    r0, #0x000f         /* attr = 0x0F (RX, XN=0, cacheable) */
    movs    r1, #1              /* tlbi = 1 */
    mvn     r2, #0              /* ttb = -1 (update all 4 secondary TTBs) */
    str     r0, [sp, #0]
    str     r1, [sp, #4]
    str     r2, [sp, #8]
    movw    r0, #0x41e8
    movt    r0, #0x0195         /* ctx = 0x019541E8 */
    movw    r1, #0x9000
    movt    r1, #0x00cb         /* va = 0x00CB9000 */
    mov     r2, #0x1000         /* size = 0x1000 */
    mov     r3, r1              /* pa = 0x00CB9000 */
    ldr     r4, 1f
    blx     r4
    movs    r1, #0
    mcr     p15, 0, r1, c7, c5, 0   /* ICIALLU */
    mcr     p15, 0, r1, c7, c5, 6   /* BPIALL */
    dsb     sy
    isb     sy
    add     sp, sp, #16
    pop     {r4, pc}
    .balign 4
1:  .word   0x005f13cc          /* stock mmu_map (ARM) */

.section .note.GNU-stack,"",%progbits
