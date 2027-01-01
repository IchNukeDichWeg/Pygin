#!/usr/bin/env python3
"""test_avx2_kernel.py -- the x86 NNUE dot kernel is bit-identical to scalar.

    python3 testing/test_avx2_kernel.py

FI-110 restructured the AVX2 tail to compute FOUR output rows per pass and
reduce them together. That is a pure reassociation of an exact integer sum, so
it cannot change a result -- but "cannot" is a claim, and this repo has been
wrong about the x86 kernel twice already (a 16-element scalar remainder that
cost 767ns, and i8mm at -74%). The forward gate would catch it on the target
machine; this catches it HERE, before anyone rents a box.

The kernel source is EXTRACTED from NNUE/nnue.c at run time, never copied, so
the test cannot silently drift away from the code it certifies.

Checks, at the real layer widths (528 = layer 1, and the padded d2p/d3p):
  * nn_dot_row_x4 == four separate nn_dot_row calls
  * nn_dot_row    == a plain scalar loop
  both with the operand ranges the net actually produces: activations are
  UNSIGNED 0..127 (clamped accumulator lanes, nn_t8 threats, zero pads) and
  weights are signed -127..127. That split is what makes VPDPBUSD and
  _mm256_maddubs_epi16 legal here at all.

Built for BOTH x86 paths -- plain AVX2 and AVX2+VNNI -- because they are
different code and only one of them runs on any given box.

On a non-x86 host this cross-compiles to x86_64 and runs under emulation
(Rosetta 2 supports AVX2). Where that is unavailable the test SKIPS with exit
0: it is a correctness gate, not a platform requirement.
"""
import os
import re
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NNUE_C = os.path.join(REPO, "NNUE", "nnue.c")


def extract_avx2_block(src):
    """The #elif defined(__AVX2__) arm of the kernel selector, verbatim.

    Tracks preprocessor nesting so the inner VNNI #if/#else blocks are not
    mistaken for the end of the arm."""
    lines = src.splitlines()
    start = next(i for i, l in enumerate(lines)
                 if l.strip() == "#elif defined(__AVX2__)")
    depth = 0
    for i in range(start + 1, len(lines)):
        st = lines[i].strip()
        if re.match(r"#\s*(if|ifdef|ifndef)\b", st):
            depth += 1
        elif re.match(r"#\s*endif\b", st):
            if depth == 0:
                break
            depth -= 1
        elif re.match(r"#\s*(else|elif)\b", st) and depth == 0:
            break
    return "\n".join(lines[start + 1:i])


DRIVER = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
/*__KERNEL__*/

static int32_t ref_dot(const int8_t* w, const int8_t* x, int n) {
    int32_t s = 0;
    for (int i = 0; i < n; i++) s += (int32_t)w[i] * (int32_t)x[i];
    return s;
}

/* Deterministic, self-contained: a real RNG would make a failure unrepeatable
 * across the two builds we compare. */
static uint32_t rs = 123456789u;
static uint32_t nxt(void) { rs ^= rs << 13; rs ^= rs >> 17; rs ^= rs << 5; return rs; }

#define MAXN 1024
static int8_t W[4][MAXN] __attribute__((aligned(32)));
static int8_t X[MAXN]    __attribute__((aligned(32)));

int main(void) {
    const int widths[] = {528, 528, 64, 48, 32, 16};
    int bad = 0, checked = 0;
    for (int t = 0; t < 400; t++) {
        for (int wi = 0; wi < (int)(sizeof widths / sizeof *widths); wi++) {
            int n = widths[wi];
            /* activations UNSIGNED 0..127, weights signed -127..127 */
            for (int i = 0; i < n; i++) {
                X[i] = (int8_t)(nxt() % 128u);
                for (int k = 0; k < 4; k++)
                    W[k][i] = (int8_t)((int)(nxt() % 255u) - 127);
            }
            int32_t got[4];
            nn_dot_row_x4(&W[0][0], (size_t)MAXN, X, n, got);
            for (int k = 0; k < 4; k++) {
                int32_t one = nn_dot_row(&W[k][0], X, n);
                int32_t ref = ref_dot(&W[k][0], X, n);
                checked++;
                if (got[k] != one || one != ref) {
                    if (bad++ < 5)
                        printf("  MISMATCH n=%d row=%d x4=%d row=%d scalar=%d\n",
                               n, k, got[k], one, ref);
                }
            }
        }
    }
    printf("  %d row-comparisons, %d mismatches\n", checked, bad);
    return bad ? 1 : 0;
}
"""


# One instruction of each path. Only this decides whether the machine can build
# and run the path. A kernel that then fails to build or to run is a FAIL: it
# used to count as "no x86 here", so a broken kernel passed.
PROBE = """
#include <immintrin.h>
int main(int c, char **v) {
    __m256i a = _mm256_set1_epi8((char)c), b = _mm256_set1_epi16((short)c);
    a = _mm256_maddubs_epi16(a, b);
#ifdef __AVXVNNI__
    a = _mm256_dpbusd_avx_epi32(a, b, b);
#endif
    volatile int sink = _mm256_movemask_epi8(a);     /* keeps the work */
    (void)sink;
    return 0;
}
"""


def build_and_exec(source, flags, name):
    """(stage, returncode, output): stage is "build" or "run"."""
    with tempfile.TemporaryDirectory() as td:
        c, exe = os.path.join(td, name + ".c"), os.path.join(td, name)
        with open(c, "w") as fh:
            fh.write(source)
        arch = [] if os.uname().machine == "x86_64" else ["-arch", "x86_64"]
        p = subprocess.run(["cc", "-O2", "-w", *arch, *flags, c, "-o", exe],
                           capture_output=True, text=True)
        if p.returncode != 0:
            return "build", p.returncode, (p.stderr or "").strip()
        try:
            r = subprocess.run([exe], capture_output=True, text=True)
        except OSError as ex:
            # No Rosetta: the kernel refuses to exec an x86_64 image at all
            # (errno 86, "Bad CPU type"), which raises instead of returning a
            # non-zero exit. Seen 2026-10-13 on an arm64 Mac without Rosetta.
            return "run", -1, ex.strerror
        return "run", r.returncode, r.stdout.rstrip()


def build_and_run(kernel, flags, label):
    stage, rc, text = build_and_exec(PROBE, flags, "probe")
    if rc != 0:
        print(f"  SKIP  {label} -- this machine cannot {stage} it "
              f"({(text.splitlines() or [f'status {rc}'])[-1]})")
        return None
    stage, rc, text = build_and_exec(
        DRIVER.replace("/*__KERNEL__*/", kernel), flags, "k")
    print(f"  {'PASS' if rc == 0 else 'FAIL'}  {label}"
          + ("" if rc == 0 else f" -- {stage} status {rc}"))
    print(text)
    return rc == 0


def main():
    kernel = extract_avx2_block(open(NNUE_C).read())
    if "nn_dot_row_x4" not in kernel:
        sys.exit("test_avx2_kernel: no nn_dot_row_x4 in the AVX2 arm -- "
                 "extraction is out of date with NNUE/nnue.c")
    print(f"extracted {len(kernel.splitlines())} lines of AVX2 kernel "
          f"from NNUE/nnue.c")
    results = [build_and_run(kernel, ["-mavx2"], "plain AVX2"),
               build_and_run(kernel, ["-mavx2", "-mavxvnni"], "AVX2 + VNNI")]
    ran = [r for r in results if r is not None]
    if not ran:
        print("\ntest_avx2_kernel SKIPPED (no x86_64 toolchain/runtime)")
        return 0
    if not all(ran):
        print("\ntest_avx2_kernel FAILED")
        return 1
    print("\ntest_avx2_kernel OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
