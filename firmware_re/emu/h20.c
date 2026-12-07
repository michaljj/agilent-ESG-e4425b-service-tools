/* E4425B boot harness v3: OTP_BOOT_U121 (ROM @0) + main_b0386 (flash @0x7FFFE4).
   Build in ~/mus:
     gcc -O2 -I. h20.c m68kcpu.o m68kops.o m68kdasm.o softfloat/softfloat.o -o h20 -lm
   Usage: ./h20 <rom.bin> <flash.bin> <cycles>
*/
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "m68k.h"

#define S        0x4000000u
#define ROMTOP   0x20000u
#define FLASHLO  0x7fffe4u
#define FLASHHI  0xbff000u
#define APLO     0x700000u
#define APHI     0x7fffe4u
#define MMLO     0xff0000u

static unsigned char R[S];
static unsigned long wtot = 0;
static unsigned char cons[65536]; static unsigned cons_n = 0;
static unsigned sim[0x1000];
static unsigned long rd_mm[0x10000];
#define HB (1u << 16)
static unsigned long hist[HB];
static unsigned long wlog[200000]; static unsigned wlog_n = 0;  /* (addr<<8)|val */

static int is_flash(unsigned a) { return a >= FLASHLO && a < FLASHHI; }
static int is_mmio(unsigned a)  { return (a >= APLO && a < APHI) || (a >= MMLO); }

/* MC68332 SCI: TDRE lives in the SCSR low byte; ROM polls bit 3 of 0xFFFC0D */
static unsigned mmio_val(unsigned a)
{
    unsigned r = a & 0xffffffu;
    /* Internal modules: every status bit reads "ready". CPU-board aperture stays 0. */
    if (r >= 0xff0000u) return 0xff;
    return 0;
}

static void mmio_note(unsigned a, unsigned v)
{
    unsigned r = a & 0xffffffu;
    if (r >= 0xfffa00u && r < 0xfffb00u) sim[r - 0xfffa00u] = v & 0xff;
    if (r >= 0xfffc08u && r <= 0xfffc0fu && (r & 1) == 1) {
        if (cons_n < sizeof cons) cons[cons_n++] = (unsigned char)v;
    }
    if (wlog_n < sizeof wlog / sizeof wlog[0]) wlog[wlog_n++] = (r << 8) | (v & 0xff);
    wtot++;
}

unsigned int m68k_read_memory_8(unsigned int a)
{
    if (is_mmio(a)) { rd_mm[a & 0xffff]++; return mmio_val(a); }
    return R[a & (S - 1)];
}
unsigned int m68k_read_memory_16(unsigned int a)
{
    if (is_mmio(a)) { rd_mm[a & 0xffff]++; return mmio_val(a); }
    unsigned char *p = R + (a & (S - 1)); return (p[0] << 8) | p[1];
}
unsigned int m68k_read_memory_32(unsigned int a)
{
    if (is_mmio(a)) { rd_mm[a & 0xffff]++; return mmio_val(a); }
    unsigned char *p = R + (a & (S - 1));
    return (p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
}
void m68k_write_memory_8(unsigned int a, unsigned int v)
{
    if (is_mmio(a)) { mmio_note(a, v); return; }
    R[a & (S - 1)] = v;
}
void m68k_write_memory_16(unsigned int a, unsigned int v)
{
    if (is_mmio(a)) { mmio_note(a, v); return; }
    if (is_flash(a)) return;
    unsigned char *p = R + (a & (S - 1)); p[0] = v >> 8; p[1] = v;
}
void m68k_write_memory_32(unsigned int a, unsigned int v)
{
    if (is_mmio(a)) { mmio_note(a, v); return; }
    if (is_flash(a)) return;
    unsigned char *p = R + (a & (S - 1));
    p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v;
}
unsigned int m68k_read_disassembler_16(unsigned int a) { return m68k_read_memory_16(a); }
unsigned int m68k_read_disassembler_32(unsigned int a) { return m68k_read_memory_32(a); }

static int load(const char *path, unsigned at)
{
    FILE *f = fopen(path, "rb");
    if (!f) { printf("FOPEN_FAIL %s\n", path); return -1; }
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    size_t rd = fread(R + at, 1, (size_t)n, f);
    printf("LOADED %s -> %08x  %ld bytes (read %zu)\n", path, at, n, rd);
    fclose(f); return 0;
}

static void top(const char *lbl, unsigned long *t, int n, int scale)
{
    printf("%s", lbl);
    for (int k = 0; k < 5; k++) {
        unsigned long b = 0; int bi = 0;
        for (int i = 0; i < n; i++) if (t[i] > b) { b = t[i]; bi = i; }
        printf(" %06lx:%lu", (unsigned long)bi * scale, b);
        t[bi] = 0;
    }
    printf("\n");
}

int main(int argc, char **argv)
{
    long budget = argc > 3 ? atol(argv[3]) : 4000000;
    if (load(argv[1], 0)) return 1;
    if (load(argv[2], FLASHLO)) return 1;
    /* vector 0 SSP is 0 in this ROM; the ROM sets its own stack early, but give it a sane one */
    R[0] = 0x00; R[1] = 0x3f; R[2] = 0xc0; R[3] = 0x00;
    m68k_init();
    m68k_set_cpu_type(M68K_CPU_TYPE_68020);
    m68k_pulse_reset();
    printf("after reset: PC=%08x SP=%08x SR=%04x\n",
           m68k_get_reg(NULL, M68K_REG_PC), m68k_get_reg(NULL, M68K_REG_A7),
           m68k_get_reg(NULL, M68K_REG_SR));

    if (argc > 4) {   /* skip ROM: jump straight to a caller-supplied entry */
        unsigned e = (unsigned)strtoul(argv[4], 0, 16);
        m68k_set_reg(M68K_REG_A7, 0x3fc000u);
        m68k_set_reg(M68K_REG_SR, 0x2000u);
        m68k_set_reg(M68K_REG_PC, e);
        printf("SKIP_ROM entry=%08x\n", e);
    }
    unsigned prev = 0xffffffffu; long cyc = 0; int in_fw = 0;
    while (cyc < budget) {
        m68k_execute(20000); cyc += 20000;
        unsigned pc = m68k_get_reg(NULL, M68K_REG_PC);
        hist[(pc >> 4) & (HB - 1)]++;
        if (!in_fw && pc >= FLASHLO && pc < FLASHHI) {
            in_fw = 1;
            printf("ENTERED_MAIN_FW pc=%08x cyc=%ld\n", pc, cyc);
            if (argc <= 4) break;
        }
        if (pc == prev) { printf("SAME_PC pc=%08x cyc=%ld\n", pc, cyc); }
        prev = pc;
    }
    printf("END cyc=%ld pc=%08x sp=%08x sr=%04x d0=%08x a0=%08x a5=%08x in_fw=%d\n",
           cyc, m68k_get_reg(NULL, M68K_REG_PC), m68k_get_reg(NULL, M68K_REG_A7),
           m68k_get_reg(NULL, M68K_REG_SR), m68k_get_reg(NULL, M68K_REG_D0),
           m68k_get_reg(NULL, M68K_REG_A0), m68k_get_reg(NULL, M68K_REG_A5), in_fw);
    top("top_pc_bins:", hist, (int)HB, 16);
    top("top_mmio_polls:", rd_mm, 0x10000, 1);
    printf("console(%u):%.*s\n", cons_n, (int)(cons_n < 200 ? cons_n : 200), cons);
    printf("SIM:"); for (int i = 0; i < 0x60; i++) if (sim[i]) printf(" %02x:%02x", i, sim[i]);
    printf("\nmmio_writes=%lu log:", wtot);
    for (unsigned i = 0; i < wlog_n && i < 40; i++) printf(" %06lx=%02lx",
         wlog[i] >> 8, wlog[i] & 0xff);
    printf("\n");
    return 0;
}
