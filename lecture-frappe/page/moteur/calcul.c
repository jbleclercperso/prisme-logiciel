// Produits scalaires en rafale, compilé en WebAssembly SIMD par build.js (clang --target=wasm32). calcul.js sait s'en passer.
#include <wasm_simd128.h>
#define SUM(v) (wasm_f32x4_extract_lane(v, 0) + wasm_f32x4_extract_lane(v, 1) + wasm_f32x4_extract_lane(v, 2) + wasm_f32x4_extract_lane(v, 3))
// out[i·m + j] = A[i] · B[j], vecteurs de longueur d (multiple de 4)
__attribute__((export_name("mm"))) void mm(const float *A, int n, const float *B, int m, int d, float *out) {
  for (int i = 0; i < n; i++, A += d, out += m) {
    int j = 0; const float *b = B;
    for (; j + 3 < m; j += 4, b += 4 * d) {
      v128_t p = wasm_f32x4_splat(0), q = p, r = p, s = p; const float *b1 = b + d, *b2 = b1 + d, *b3 = b2 + d;
      for (int k = 0; k < d; k += 4) { v128_t a = wasm_v128_load(A + k); p = wasm_f32x4_add(p, wasm_f32x4_mul(a, wasm_v128_load(b + k))); q = wasm_f32x4_add(q, wasm_f32x4_mul(a, wasm_v128_load(b1 + k))); r = wasm_f32x4_add(r, wasm_f32x4_mul(a, wasm_v128_load(b2 + k))); s = wasm_f32x4_add(s, wasm_f32x4_mul(a, wasm_v128_load(b3 + k))); }
      out[j] = SUM(p); out[j + 1] = SUM(q); out[j + 2] = SUM(r); out[j + 3] = SUM(s);
    }
    for (; j < m; j++, b += d) { v128_t p = wasm_f32x4_splat(0); for (int k = 0; k < d; k += 4) p = wasm_f32x4_add(p, wasm_f32x4_mul(wasm_v128_load(A + k), wasm_v128_load(b + k))); out[j] = SUM(p); }
  }
}
