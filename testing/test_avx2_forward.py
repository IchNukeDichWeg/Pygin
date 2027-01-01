#!/usr/bin/env python3
"""test_avx2_forward.py -- the x86 whole-net kernel is bit-identical to nn_tail.

    python3 testing/test_avx2_forward.py

NNUE/verify_c.py forward compares the shipped code with the numpy net, but on
accumulators that real positions and one weight distribution produce. The
kernel leans on two claims those may never stress: four int16 chunk sums
cannot wrap (nn_avx2_arm moves the chunks that could into the singly widened
rows), and any pattern of zero chunks gives the same sum. So this test arms
random nets (full-range, all-extreme, mostly small, sparse) at several widths
and both layer-1 grids and feeds them accumulators from empty to fully
saturated, plus the threat bytes of random walks. The reference is nn_tail
with nn_threat_vec, the code every other platform runs.

The engine source is #included, never copied. Each x86 path is built on its
own: AVX2, AVX2 + AVX-VNNI, AVX2 + AVX-512 VNNI. A path this CPU cannot run
SKIPS. An Apple Silicon Mac with Rosetta runs the AVX2 path; any other non-x86
host skips with exit 0.
"""
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DRIVER = r"""
#include "csearch.c"
#ifndef NN_TAIL_AVX2
#error "the AVX2 whole-net kernel was not compiled"
#endif
static uint64_t S = 1;
static uint32_t R(void) { return (uint32_t)(splitmix64(&S) >> 32); }
static int8_t rw(int kind)
{
    switch (kind) {
    case 0:  return (int8_t)(R() & 255);                       /* -128..127 */
    case 1:  return (R() & 1) ? 127 : -128;                    /* extremes  */
    case 2:  return 127;                                       /* one sign  */
    case 3:  return (int8_t)((int)(R() % 15) - 7);             /* small     */
    default: return (R() % 20) ? (int8_t)((int)(R() % 9) - 4)  /* a few big */
                               : (int8_t)(R() & 255);
    }
}
static int ref(const Board* b, const NNAccum* a)
{
    int8_t x[2 * NN_H_MAX + 32] __attribute__((aligned(16)));
    uint8_t tw[8], tb[8];
    const int h = g_net.h, us = b->turn;
    for (int s = 0; s < 2; s++)
        for (int i = 0; i < h; i++) {
            int v = a->v[s ? us ^ 1 : us][i];
            x[s * h + i] = (int8_t)(v < 0 ? 0 : v > 127 ? 127 : v);
        }
    nn_threat_vec(b, tw, tb);
    memcpy(x + 2 * h, us == WHITE ? tw : tb, 8);
    memcpy(x + 2 * h + 8, us == WHITE ? tb : tw, 8);
    return nn_tail(x);
}
int main(void)
{
    const int hs[] = {32, 96, 256, 384, 512};
    long bad = 0, n = 0, hr_seen[17] = {0};
    for (int t = 0; t < 50; t++) {
        const int h = hs[t % 5], kind = (t / 5) % 5;
        NNUENet N; memset(&N, 0, sizeof N);
        N.feature_set = 1; N.in_dim = 6144; N.h = h; N.tdim = 16; N.kb = 8;
        N.d2 = 16; N.d3 = 32; N.in2 = N.in2p = 2 * h + 16; N.d2p = 16; N.d3p = 32;
        N.s2 = 6 + (t & 1); N.loaded = 1;
        N.w1 = malloc((size_t)N.in_dim * h * 2); N.b1 = malloc((size_t)h * 2);
        N.w2 = malloc((size_t)16 * N.in2p); N.b2 = malloc(64);
        N.w3 = malloc(512); N.b3 = malloc(128); N.w4 = malloc(32);
        for (int i = 0; i < N.in_dim * h; i++) N.w1[i] = (int16_t)((int)(R() % 401) - 210);
        for (int i = 0; i < h; i++) N.b1[i] = (int16_t)((int)(R() % 201) - 100);
        for (int i = 0; i < 16 * N.in2p; i++) N.w2[i] = rw(kind);
        for (int i = 0; i < 512; i++) N.w3[i] = rw((kind + t / 25) % 5);
        for (int i = 0; i < 32; i++) N.w4[i] = rw(0);
        for (int i = 0; i < 16; i++) N.b2[i] = (int)(R() % 40001) - 20000;
        for (int i = 0; i < 32; i++) N.b3[i] = (int)(R() % 40001) - 20000;
        N.b4 = (int)(R() % 20001) - 10000;
        g_net = N;
        nn_avx2_arm();
        if (!g_net.w23) { printf("  not armed at h=%d\n", h); return 1; }
        hr_seen[g_nnx.hr]++;
        for (int k = 0; k < 1500; k++) {
            Board b = nn_seed_board(NN_SEEDS[k & 15]);
            uint32_t mv[256];
            for (int d = (int)(R() % 30); d > 0; d--) {
                int c = gen_legal(&b, mv);
                if (!c) break;
                apply_move(&b, mv[R() % (unsigned)c]);
            }
            NNAccum a; memset(&a, 0, sizeof a);
            const unsigned dens = R() % 101, mode = R() % 4;
            for (int p = 0; p < 2; p++)
                for (int i = 0; i < h; i++)
                    a.v[p][i] = R() % 100 >= dens ? (int16_t)-(int)(R() % 3)
                        : mode == 0 ? (int16_t)R() : mode == 1 ? 32767
                        : mode == 2 ? (int16_t)(126 + R() % 3)
                        : (int16_t)(R() % 128);
            int g = nn_forward(&b, &a), r = ref(&b, &a);
            n++;
            if (g != r && bad++ < 5)
                printf("  MISMATCH h=%d kind=%d hr=%d kernel=%d nn_tail=%d\n",
                       h, kind, g_nnx.hr, g, r);
        }
        free(N.w1); free(N.b1); free(N.w2); free(N.b2); free(N.w3);
        free(N.b3); free(N.w4); free(g_net.w23);
    }
    int kinds = 0;
    for (int i = 0; i < 17; i++) kinds += hr_seen[i] != 0;
    printf("  %ld evals, %ld mismatches, %d different heavy-row counts\n", n, bad, kinds);
    return bad || kinds < 3;
}
"""


def main():
    have = "avx2"               # without /proc/cpuinfo claim only the baseline
    if os.path.exists("/proc/cpuinfo"):
        have = open("/proc/cpuinfo").read()
    cross = []
    if os.uname().machine != "x86_64":
        if sys.platform != "darwin" or subprocess.run(
                ["arch", "-x86_64", "/usr/bin/true"],
                capture_output=True).returncode:
            print("test_avx2_forward SKIPPED (no x86_64 here)")
            return 0
        cross = ["-target", "x86_64-apple-macos13"]
    paths = [("AVX2", ["-march=x86-64-v3"], "avx2"),
             ("AVX2 + AVX-VNNI", ["-march=x86-64-v3", "-mavxvnni"], "avx_vnni"),
             ("AVX2 + AVX-512 VNNI", ["-march=x86-64-v4", "-mavx512vnni",
              "-mavx512vpopcntdq"], "avx512_vpopcntdq")]
    fails = ran = 0
    for label, flags, need in paths:
        if need not in have:
            print(f"  SKIP  {label} -- this CPU has no {need}")
            continue
        with tempfile.TemporaryDirectory() as td:
            c, exe = os.path.join(td, "t.c"), os.path.join(td, "t")
            with open(c, "w") as fh:
                fh.write(DRIVER)
            cc = os.environ.get("CC", "cc")
            p = subprocess.run([cc, "-O2", "-w", *cross, *flags, "-I" + REPO, c,
                                os.path.join(REPO, "eval_c.c"),
                                os.path.join(REPO, "Constants.c"),
                                "-lm", "-lpthread", "-o", exe],
                               capture_output=True, text=True)
            if p.returncode:
                err = (p.stderr or "").strip().splitlines()[:1]
                if "not compiled" in (p.stderr or "") or label == "AVX2":
                    print(f"  FAIL  {label} -- {err}")
                    fails += 1
                else:
                    print(f"  SKIP  {label} -- compiler lacks it: {err}")
                continue
            r = subprocess.run([exe], capture_output=True, text=True)
            ran += 1
            print(f"  {'PASS' if r.returncode == 0 else 'FAIL'}  {label}")
            print(r.stdout.rstrip())
            fails += r.returncode != 0
    print("\ntest_avx2_forward " + ("FAILED" if fails or not ran else "OK"))
    return 1 if fails or not ran else 0


if __name__ == "__main__":
    sys.exit(main())
