/* bake_light.c — the light of the building, computed once (DGO-4581).
 *
 *   gcc -O3 -march=native -ffast-math -fopenmp bake_light.c -o bake_light -lm
 *   ./bake_light geo.bin mats.txt probes x0 y0 z0 x1 y1 z1 nx ny nz rays out.bin
 *   ./bake_light geo.bin mats.txt floor  x0 z0 x1 z1 w h y rays out.bin row     (row: the floor's own material; a point with another under it is -1)
 *
 * geo.bin: a triangle a row, nine float32 (its three corners, in metres) and one float32, its material's row in mats.txt.
 * mats.txt: a material a row: albedo r g b, light it gives r g b, and 1 when it is a lamp (sampled) or 0 (met by chance).
 * Paths of four bounces from the sky, the sun and the lamps. What a probe keeps is the light that comes to it from every side
 * (spherical harmonics, two bands); what a point of the floor keeps is all that falls on it. The sun's own first stroke is left
 * out of both: the page draws it with its shadow, every frame.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { float x, y, z; } V;
static inline V v(float x, float y, float z) { V r = {x, y, z}; return r; }
static inline V add(V a, V b) { return v(a.x + b.x, a.y + b.y, a.z + b.z); }
static inline V sub(V a, V b) { return v(a.x - b.x, a.y - b.y, a.z - b.z); }
static inline V mul(V a, V b) { return v(a.x * b.x, a.y * b.y, a.z * b.z); }
static inline V by(V a, float k) { return v(a.x * k, a.y * k, a.z * k); }
static inline float dot(V a, V b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static inline V cross(V a, V b) { return v(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x); }
static inline V unit(V a) { return by(a, 1.f / sqrtf(dot(a, a) + 1e-20f)); }
static inline float axis(V a, int k) { return k == 0 ? a.x : k == 1 ? a.y : a.z; }
static inline V lo(V a, V b) { return v(fminf(a.x, b.x), fminf(a.y, b.y), fminf(a.z, b.z)); }
static inline V hi(V a, V b) { return v(fmaxf(a.x, b.x), fmaxf(a.y, b.y), fmaxf(a.z, b.z)); }

typedef struct { V a, e1, e2, n; int mat; } Tri;
typedef struct { V lo, hi; int first, count; } Node;          /* count 0: children at first and first + 1 */
typedef struct { V albedo, light; int lamp; } Mat;
static Tri *T; static int nT; static Node *B; static int nB; static Mat M[256]; static int nM;
static int *lampOf; static float *lampSum, lampArea; static int nL;
static V SUN, SUNLIGHT; static const float PI = 3.14159265f, SKY = 1.3f;

/* ── the tree of boxes ── */
static V mid(int i) { return add(T[i].a, by(add(T[i].e1, T[i].e2), 1.f / 3)); }
static void build(int at, int first, int count) {
  Node *n = &B[at]; n->lo = v(1e9, 1e9, 1e9); n->hi = v(-1e9, -1e9, -1e9); V cl = n->lo, ch = n->hi;
  for (int i = first; i < first + count; i++) { V a = T[i].a, b = add(a, T[i].e1), c = add(a, T[i].e2), m = mid(i); n->lo = lo(n->lo, lo(a, lo(b, c))); n->hi = hi(n->hi, hi(a, hi(b, c))); cl = lo(cl, m); ch = hi(ch, m); }
  n->first = first; n->count = count; if (count <= 3) return;
  int bestK = -1; float bestAt = 0, best = 1e30f;
  for (int k = 0; k < 3; k++) {
    float a = axis(cl, k), w = axis(ch, k) - a; if (w < 1e-5f) continue;
    enum { S = 16 }; int c[S] = {0}; V l[S], h[S]; for (int s = 0; s < S; s++) { l[s] = v(1e9, 1e9, 1e9); h[s] = v(-1e9, -1e9, -1e9); }
    for (int i = first; i < first + count; i++) { int s = (int)((axis(mid(i), k) - a) / w * S); if (s > S - 1) s = S - 1; if (s < 0) s = 0; c[s]++; V p = T[i].a, q = add(p, T[i].e1), r = add(p, T[i].e2); l[s] = lo(l[s], lo(p, lo(q, r))); h[s] = hi(h[s], hi(p, hi(q, r))); }
    for (int s = 1; s < S; s++) {
      V al = v(1e9, 1e9, 1e9), ah = v(-1e9, -1e9, -1e9), bl = al, bh = ah; int ca = 0, cb = 0;
      for (int j = 0; j < s; j++) if (c[j]) { al = lo(al, l[j]); ah = hi(ah, h[j]); ca += c[j]; }
      for (int j = s; j < S; j++) if (c[j]) { bl = lo(bl, l[j]); bh = hi(bh, h[j]); cb += c[j]; }
      if (!ca || !cb) continue; V d = sub(ah, al), e = sub(bh, bl); float cost = ca * (d.x * d.y + d.y * d.z + d.z * d.x) + cb * (e.x * e.y + e.y * e.z + e.z * e.x);
      if (cost < best) { best = cost; bestK = k; bestAt = a + w * s / S; }
    }
  }
  int i = first, j = first + count - 1;
  if (bestK >= 0) while (i <= j) { if (axis(mid(i), bestK) < bestAt) i++; else { Tri t = T[i]; T[i] = T[j]; T[j] = t; j--; } }
  if (bestK < 0 || i == first || i == first + count) { if (count <= 24) return; i = first + count / 2; }
  int kid = nB; nB += 2; n->first = kid; n->count = 0; build(kid, first, i - first); build(kid + 1, i, first + count - i);
}
static inline float box(const Node *n, V o, V inv, float far) {
  float a = (n->lo.x - o.x) * inv.x, b = (n->hi.x - o.x) * inv.x, c = (n->lo.y - o.y) * inv.y, d = (n->hi.y - o.y) * inv.y, e = (n->lo.z - o.z) * inv.z, f = (n->hi.z - o.z) * inv.z;
  float s = fmaxf(fmaxf(fminf(a, b), fminf(c, d)), fmaxf(fminf(e, f), 0.f)), t = fminf(fminf(fmaxf(a, b), fmaxf(c, d)), fminf(fmaxf(e, f), far)); return s <= t ? s : 1e30f;
}
static int hit(V o, V d, float far, float *t, int any) {
  V inv = v(1.f / (fabsf(d.x) < 1e-9f ? 1e-9f : d.x), 1.f / (fabsf(d.y) < 1e-9f ? 1e-9f : d.y), 1.f / (fabsf(d.z) < 1e-9f ? 1e-9f : d.z)); int st[96], n = 0, who = -1; st[n++] = 0;
  while (n) {
    const Node *b = &B[st[--n]]; if (box(b, o, inv, far) > 1e29f) continue;
    if (b->count) { for (int i = b->first; i < b->first + b->count; i++) {
      const Tri *q = &T[i]; V p = cross(d, q->e2); float det = dot(q->e1, p); if (fabsf(det) < 1e-12f) continue; float k = 1.f / det; V s = sub(o, q->a); float u = dot(s, p) * k; if (u < 0 || u > 1) continue;
      V w = cross(s, q->e1); float vv = dot(d, w) * k; if (vv < 0 || u + vv > 1) continue; float at = dot(q->e2, w) * k; if (at > 1e-4f && at < far) { far = at; who = i; if (any) return who; } } }
    else { float x = box(&B[b->first], o, inv, far), y = box(&B[b->first + 1], o, inv, far); if (x < y) { if (y < 1e29f) st[n++] = b->first + 1; st[n++] = b->first; } else { if (x < 1e29f) st[n++] = b->first; if (y < 1e29f) st[n++] = b->first + 1; } }
  }
  *t = far; return who;
}

/* ── chance, one stream a point ── */
static inline float rnd(uint32_t *s) { *s ^= *s << 13; *s ^= *s >> 17; *s ^= *s << 5; return (*s >> 8) * (1.f / 16777216.f); }
static V around(V n, uint32_t *s) {                            /* more often near the normal, as light falls */
  float a = 2 * PI * rnd(s), r2 = rnd(s), r = sqrtf(r2); V t = unit(fabsf(n.y) < 0.9f ? cross(n, v(0, 1, 0)) : cross(n, v(1, 0, 0))), b = cross(n, t); return unit(add(add(by(t, r * cosf(a)), by(b, r * sinf(a))), by(n, sqrtf(1 - r2))));
}
static float step(float a, float b, float x) { float t = (x - a) / (b - a); t = t < 0 ? 0 : t > 1 ? 1 : t; return t * t * (3 - 2 * t); }
static float lin(float c) { c /= 255; return c <= 0.04045f ? c / 12.92f : powf((c + 0.055f) / 1.055f, 2.4f); }
static V mixv(V a, V b, float t) { return add(by(a, 1 - t), by(b, t)); }
static V TOP, MID, LOW, DEEP;
static V sky(V d) {                                            /* the dome of static/world/city.js, without the sun's disc */
  float s = fmaxf(dot(d, SUN), 0), h = d.y; V c = mixv(LOW, MID, step(-0.02f, 0.2f, h)); c = mixv(c, TOP, step(0.12f, 0.75f, h)); if (h < 0) c = mixv(c, DEEP, step(0, 0.25f, -h));
  return by(add(c, by(v(1, 0.72f, 0.42f), powf(s, 6) * 0.22f + powf(s, 60) * 0.5f)), SKY);
}
static V lampAt(V o, V *dir, uint32_t *s, float soft) {                    /* one point of one lamp: its light over the angle it fills, and where it is; soft: nearer than this (m2) it grows no more, for a probe speaks for a metre of air */
  if (!nL) return v(0, 0, 0); float x = rnd(s) * lampArea; int a = 0, b = nL - 1; while (a < b) { int m = (a + b) / 2; if (lampSum[m] < x) a = m + 1; else b = m; }
  const Tri *q = &T[lampOf[a]]; float u = rnd(s), w = rnd(s); if (u + w > 1) { u = 1 - u; w = 1 - w; } V p = add(q->a, add(by(q->e1, u), by(q->e2, w))), d = sub(p, o); float far = sqrtf(dot(d, d)); d = by(d, 1 / far); *dir = d;
  float c = fabsf(dot(q->n, d)), t; if (far < 0.15f) return v(0, 0, 0); if (hit(o, d, far - 0.02f, &t, 1) >= 0) return v(0, 0, 0); return by(M[q->mat].light, lampArea * c / fmaxf(far * far, soft));
}
static V path(V o, V d, uint32_t *s, float *first, int *back) {
  V L = v(0, 0, 0), k = v(1, 1, 1);
  for (int b = 0; b < 4; b++) {
    float t; int i = hit(o, d, 4000, &t, 0); if (b == 0 && first) { *first = i < 0 ? 4000 : t; *back = i >= 0 && dot(T[i].n, d) > 0; }
    if (i < 0) { L = add(L, mul(k, sky(d))); break; }
    const Mat *m = &M[T[i].mat]; if (!m->lamp) L = add(L, mul(k, m->light)); V n = dot(T[i].n, d) > 0 ? by(T[i].n, -1) : T[i].n, p = add(add(o, by(d, t)), by(n, 2e-3f)); k = mul(k, m->albedo); float c = dot(n, SUN), q; V in = v(0, 0, 0), l;
    if (c > 0 && hit(p, SUN, 4000, &q, 1) < 0) in = by(SUNLIGHT, c / PI);
    V g = lampAt(p, &l, s, 0.05f); c = dot(n, l); if (c > 0) in = add(in, by(g, c / PI)); L = add(L, mul(k, in)); d = around(n, s); o = p;
  }
  return v(fminf(L.x, 40), fminf(L.y, 40), fminf(L.z, 40));
}

int main(int c, char **a) {
  if (c < 13) { fprintf(stderr, "bake_light: see the file's head\n"); return 2; }
  SUN = unit(v(-0.52f, 0.42f, 0.74f)); SUNLIGHT = by(v(lin(255), lin(226), lin(184)), 4.4f); TOP = v(lin(54), lin(112), lin(178)); MID = v(lin(158), lin(196), lin(222)); LOW = v(lin(250), lin(222), lin(186)); DEEP = v(lin(176), lin(196), lin(206));
  FILE *f = fopen(a[2], "r"); if (!f) return 3; while (nM < 256 && fscanf(f, "%f %f %f %f %f %f %d", &M[nM].albedo.x, &M[nM].albedo.y, &M[nM].albedo.z, &M[nM].light.x, &M[nM].light.y, &M[nM].light.z, &M[nM].lamp) == 7) nM++; fclose(f);
  f = fopen(a[1], "rb"); if (!f) return 3; fseek(f, 0, SEEK_END); nT = ftell(f) / 40; rewind(f); float *g = malloc((size_t)nT * 40); if (fread(g, 40, nT, f) != (size_t)nT) return 3; fclose(f);
  T = malloc(sizeof(Tri) * nT); int k = 0; for (int i = 0; i < nT; i++) { float *p = g + i * 10; Tri t; t.a = v(p[0], p[1], p[2]); t.e1 = sub(v(p[3], p[4], p[5]), t.a); t.e2 = sub(v(p[6], p[7], p[8]), t.a); V n = cross(t.e1, t.e2); if (dot(n, n) < 1e-14f) continue; t.n = unit(n); t.mat = (int)p[9]; T[k++] = t; } nT = k; free(g);
  B = malloc(sizeof(Node) * (2 * nT + 2)); nB = 1; build(0, 0, nT); lampOf = malloc(sizeof(int) * nT); lampSum = malloc(sizeof(float) * nT);
  for (int i = 0; i < nT; i++) if (M[T[i].mat].lamp) { V n = cross(T[i].e1, T[i].e2); lampArea += 0.5f * sqrtf(dot(n, n)); lampOf[nL] = i; lampSum[nL++] = lampArea; }
  fprintf(stderr, "%d triangles, %d boxes, %d lamp triangles of %.2f m2\n", nT, nB, nL, lampArea);
  if (!strcmp(a[3], "probes")) {
    V p0 = v(atof(a[4]), atof(a[5]), atof(a[6])), p1 = v(atof(a[7]), atof(a[8]), atof(a[9])); int nx = atoi(a[10]), ny = atoi(a[11]), nz = atoi(a[12]), rays = atoi(a[13]); float *out = calloc((size_t)nx * ny * nz, 13 * 4);
    #pragma omp parallel for schedule(dynamic, 16)
    for (int i = 0; i < nx * ny * nz; i++) {                   /* x runs first, then y, then z */
      int ix = i % nx, iy = i / nx % ny, iz = i / nx / ny; V o = v(p0.x + (p1.x - p0.x) * (ix + 0.5f) / nx, p0.y + (p1.y - p0.y) * (iy + 0.5f) / ny, p0.z + (p1.z - p0.z) * (iz + 0.5f) / nz); uint32_t s = 2654435761u * (i + 1) | 1; double q[12] = {0}; int backs = 0;
      for (int r = 0; r < rays; r++) {
        float z = 1 - 2 * (r + rnd(&s)) / rays, w = 2.3999632f * r + rnd(&s) * 0.5f, h = sqrtf(fmaxf(0, 1 - z * z)); V d = v(h * cosf(w), z, h * sinf(w)), l; float first; int back; V L = by(path(o, d, &s, &first, &back), 4 * PI / rays); backs += back && first < 3;
        V G = by(lampAt(o, &l, &s, 1.4f), 1.f / rays); V in[2] = {L, G}, at[2] = {d, l};
        for (int e = 0; e < 2; e++) { float y[4] = {0.282095f, 0.488603f * at[e].y, 0.488603f * at[e].z, 0.488603f * at[e].x}; for (int b = 0; b < 4; b++) { q[b * 3] += in[e].x * y[b]; q[b * 3 + 1] += in[e].y * y[b]; q[b * 3 + 2] += in[e].z * y[b]; } }
      }
      for (int b = 0; b < 12; b++) out[i * 13 + b] = q[b]; out[i * 13 + 12] = (float)backs / rays;
    }
    f = fopen(a[14], "wb"); fwrite(out, 13 * 4, (size_t)nx * ny * nz, f); fclose(f);
  } else {
    float x0 = atof(a[4]), z0 = atof(a[5]), x1 = atof(a[6]), z1 = atof(a[7]), y = atof(a[10]); int w = atoi(a[8]), h = atoi(a[9]), rays = atoi(a[11]), row = c > 13 ? atoi(a[13]) : -1; float *out = calloc((size_t)w * h, 12);
    #pragma omp parallel for schedule(dynamic, 4)
    for (int j = 0; j < h; j++) for (int i = 0; i < w; i++) {
      uint32_t s = 2654435761u * (j * w + i + 1) | 1; V sum = v(0, 0, 0), up = v(0, 1, 0); float *p = out + (j * w + i) * 3;
      if (row >= 0) { float t; int k = hit(v(x0 + (x1 - x0) * (i + 0.5f) / w, y + 0.12f, z0 + (z1 - z0) * (j + 0.5f) / h), v(0, -1, 0), 0.3f, &t, 0); if (k < 0 || T[k].mat != row) { p[0] = p[1] = p[2] = -1; continue; } }
      for (int r = 0; r < rays; r++) { V o = v(x0 + (x1 - x0) * (i + rnd(&s)) / w, y + 0.004f, z0 + (z1 - z0) * (j + rnd(&s)) / h), l; sum = add(sum, by(path(o, around(up, &s), &s, 0, 0), PI)); V g = lampAt(o, &l, &s, 0.05f); if (l.y > 0) sum = add(sum, by(g, l.y)); }
      p[0] = sum.x / rays; p[1] = sum.y / rays; p[2] = sum.z / rays;
    }
    f = fopen(a[12], "wb"); fwrite(out, 12, (size_t)w * h, f); fclose(f);
  }
  return 0;
}
