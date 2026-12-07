/* Cal-reader harness: run the firmware's own int16 -> cal-float -> int chain.
 *
 * The firmware reads a 2-byte entry at g_pCalImageBase + 0x6C06 + index*2, converts it with
 * FUN_00BE011C (int16 -> 48-bit cal float) and then with Convert48BitToInt (0xBE00FA).
 * Both are entered at addresses that Ghidra/capstone read as mid-instruction, so the only
 * honest way to learn the rule is to execute them.
 *
 * Build in ~/mus (see docs/emulation.md):
 *   gcc -O2 -I. calread.c m68kcpu.o m68kops.o m68kdasm.o softfloat/softfloat.o -o calread -lm
 * Usage: ./calread <flash.bin> <eeprom_u106.bin> [calOffsetHex] [count]
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "m68k.h"

#define S          0x4000000u
#define FLASHLO    0x7fffe4u
#define FLASHHI    0xbff000u
#define EEPROM_VA  0x80000u
#define SENTINEL   0x00000100u
#define STACKTOP   0x3ff000u

static unsigned char R[S];

unsigned int m68k_read_memory_8(unsigned int a)  { return R[a & (S - 1)]; }
unsigned int m68k_read_memory_16(unsigned int a) { unsigned char *p = R + (a & (S - 1)); return (p[0] << 8) | p[1]; }
unsigned int m68k_read_memory_32(unsigned int a) { unsigned char *p = R + (a & (S - 1)); return (p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3]; }
void m68k_write_memory_8(unsigned int a, unsigned int v)  { R[a & (S - 1)] = (unsigned char)v; }
void m68k_write_memory_16(unsigned int a, unsigned int v) { unsigned char *p = R + (a & (S - 1)); p[0] = v >> 8; p[1] = v; }
void m68k_write_memory_32(unsigned int a, unsigned int v) { unsigned char *p = R + (a & (S - 1)); p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v; }

static void w32(unsigned a, unsigned v) { m68k_write_memory_32(a, v); }

static void load(const char *path, unsigned va)
{
    FILE *f = fopen(path, "rb");
    if (!f) { perror(path); exit(1); }
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (fread(R + va, 1, (size_t)n, f) != (size_t)n) { perror("read"); exit(1); }
    fclose(f);
    printf("loaded %s (%ld bytes) at 0x%x\n", path, n, va);
}

/* Call entry(a1[,a2]) and return D0/D1. */
static int call(unsigned entry, unsigned a1, unsigned a2, int two_args,
                unsigned *d0, unsigned *d1, unsigned *pc_at_stop)
{
    unsigned sp = STACKTOP;
    w32(sp - 4, SENTINEL); sp -= 4;              /* return address */
    if (two_args) { w32(sp - 4, a2); sp -= 4; }
    w32(sp - 4, a1); sp -= 4;
    m68k_set_reg(M68K_REG_SP, sp);
    m68k_set_reg(M68K_REG_A6, sp - 4);
    m68k_set_reg(M68K_REG_PC, entry);
    m68k_set_reg(M68K_REG_SR, 0x2700);
    for (int i = 0; i < 200000; i++) {
        if (getenv("TRACE") && i < 40) {
            fprintf(stderr, "  [%02d] pc=0x%06x d0=0x%08x d1=0x%08x a6=0x%06x sp=0x%06x\n", i,
                    m68k_get_reg(NULL, M68K_REG_PC), m68k_get_reg(NULL, M68K_REG_D0),
                    m68k_get_reg(NULL, M68K_REG_D1), m68k_get_reg(NULL, M68K_REG_A6),
                    m68k_get_reg(NULL, M68K_REG_SP));
        }
        m68k_execute(1);
        unsigned pc = m68k_get_reg(NULL, M68K_REG_PC);
        if (pc == SENTINEL) {
            *d0 = m68k_get_reg(NULL, M68K_REG_D0);
            *d1 = m68k_get_reg(NULL, M68K_REG_D1);
            *pc_at_stop = pc;
            return 0;
        }
    }
    *pc_at_stop = m68k_get_reg(NULL, M68K_REG_PC);
    *d0 = m68k_get_reg(NULL, M68K_REG_D0);
    *d1 = m68k_get_reg(NULL, M68K_REG_D1);
    return 1;
}

/* Call entry with D0/D1 preset (for the raw double->int converter). */
static int call_regs(unsigned entry, unsigned d0v, unsigned d1v, unsigned *out0, unsigned *out1, unsigned *pc)
{
    unsigned sp = STACKTOP;
    w32(sp - 4, SENTINEL); sp -= 4;
    m68k_set_reg(M68K_REG_SP, sp);
    m68k_set_reg(M68K_REG_A6, sp - 4);
    m68k_set_reg(M68K_REG_D0, d0v);
    m68k_set_reg(M68K_REG_D1, d1v);
    m68k_set_reg(M68K_REG_PC, entry);
    m68k_set_reg(M68K_REG_SR, 0x2700);
    for (int i = 0; i < 20000; i++) {
        m68k_execute(1);
        unsigned p = m68k_get_reg(NULL, M68K_REG_PC);
        if (p == SENTINEL) {
            *out0 = m68k_get_reg(NULL, M68K_REG_D0);
            *out1 = m68k_get_reg(NULL, M68K_REG_D1);
            return 0;
        }
    }
    *pc = m68k_get_reg(NULL, M68K_REG_PC);
    *out0 = m68k_get_reg(NULL, M68K_REG_D0);
    *out1 = m68k_get_reg(NULL, M68K_REG_D1);
    return 1;
}

int main(int argc, char **argv)
{
    if (argc > 3 && strcmp(argv[3], "conv") == 0) {
        /* calread <flash> <eeprom> conv <entryHex> <d0Hex> <d1Hex> */
        load(argv[1], FLASHLO); load(argv[2], EEPROM_VA);
        m68k_init(); m68k_set_cpu_type(M68K_CPU_TYPE_68020); m68k_pulse_reset();
        unsigned entry = (unsigned)strtoul(argv[4], 0, 0);
        unsigned d0v = (unsigned)strtoul(argv[5], 0, 0);
        unsigned d1v = (unsigned)strtoul(argv[6], 0, 0);
        unsigned o0 = 0, o1 = 0, pc = 0;
        int bad = call_regs(entry, d0v, d1v, &o0, &o1, &pc);
        printf("entry=0x%x d0=0x%08x d1=0x%08x -> d0=0x%08x (%d) d1=0x%08x%s pc=0x%x\n",
               entry, d0v, d1v, o0, (int)o0, o1, bad ? "  STOPPED" : "", pc);
        return 0;
    }
    if (argc < 3) { fprintf(stderr, "usage: %s <flash.bin> <eeprom_u106.bin> [off] [count]\n", argv[0]); return 1; }
    unsigned off = (argc > 3) ? (unsigned)strtoul(argv[3], 0, 0) : 0x6c06u;
    int count = (argc > 4) ? atoi(argv[4]) : 20;

    load(argv[1], FLASHLO);
    load(argv[2], EEPROM_VA);

    m68k_init();
    m68k_set_cpu_type(M68K_CPU_TYPE_68020);
    m68k_pulse_reset();

    if (argc > 3 && strcmp(argv[3], "rows") == 0) {
        off = (argc > 4) ? (unsigned)strtoul(argv[4], 0, 0) : 0x6c06u;
        count = (argc > 5) ? atoi(argv[5]) : 20;
        /* executable chain only: 0xBE26FA (int->cal float) then 0xBE2600 (round) */
        printf("%3s %8s %12s %12s %10s %6s\n", "idx", "int16", "asDoubleHi", "asDoubleLo", "rounded", "bit1");
        for (int i = 0; i < count; i++) {
            unsigned va = EEPROM_VA + off + 2u * i;
            short v = (short)m68k_read_memory_16(va);
            unsigned fh = 0, fl = 0, rh = 0, rl = 0, pc = 0;
            call_regs(0xbe26fa, (unsigned)(int)v, 0, &fh, &fl, &pc);
            call_regs(0xbe2600, fh, fl, &rh, &rl, &pc);
            double d; unsigned long long bits = ((unsigned long long)rh << 32) | rl;
            memcpy(&d, &bits, 8);
            int iv = (int)d;
            printf("%3d %8d %12x %12x %10.3f %6d\n", i, v, fh, fl, d, (iv >> 1) & 1);
        }
        return 0;
    }
    printf("%3s %8s %10s %12s %12s %6s\n", "idx", "int16", "floatHi", "floatLo", "int", "bit1");
    for (int i = 0; i < count; i++) {
        unsigned va = EEPROM_VA + off + 2u * i;
        short v = (short)m68k_read_memory_16(va);
        unsigned fh = 0, fl = 0, iv = 0, pc = 0;
        int bad1 = call(0xbe011c, (unsigned)(int)v, 0, 0, &fh, &fl, &pc);
        int bad2 = call(0xbe00fa, fh, fl, 1, &iv, &fl, &pc);
        printf("%3d %8d %10x %12x %12d %6u%s%s\n", i, v, fh, fl, (int)iv, (iv >> 1) & 1,
               bad1 ? "  STOP1@0x" : "", bad2 ? "  STOP2@0x" : "");
        if (bad1) printf("      pc=0x%x\n", pc);
        if (bad2) printf("      pc=0x%x\n", pc);
    }
    return 0;
}
