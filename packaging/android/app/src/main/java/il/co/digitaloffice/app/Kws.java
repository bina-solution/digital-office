package il.co.digitaloffice.app;

import java.util.ArrayList;
import java.util.List;

/**
 * «היי עזריה» heard on the phone itself (DGO-4180, the owner's msg 7964: «ואפשר לומר לו היי עזריה והוא מבצע פעולות?»).
 * Nothing leaves the phone and nothing is rented: no key, no cloud, no library — plain Java over the microphone's
 * samples, so the same file runs in the APK and on a computer's JVM, where it is measured (ci-artifacts/dgo-4180/kws).
 *
 * <p>How it hears: every 10 ms of sound becomes twelve numbers that describe its timbre (MFCC: a 25 ms window, a mel
 * filter bank, a cosine transform), each word's mean taken off so a room or a microphone does not count (cepstral
 * mean normalization). A steady noise (a fan, a car, the street) is learned band by band from the moments without
 * voice and taken off before that, and each frame keeps only its loudest 25 dB: so a phrase in a noisy room looks
 * like its example from a quiet one. The phrase is known by EXAMPLES of it — the DGO's own Hebrew voices saying «היי עזריה»
 * (BlueTTS, apps' assets: kws/*.wav), and the owner's own takes once he records them (WakeService.enroll) — and each
 * new 10 ms is matched against every example as it comes, by dynamic time warping with a free start: the phrase may
 * begin at any moment, faster or slower than the example. The best average distance of a match that has just ended is
 * the score; under the threshold, it was said.
 *
 * <p>What it costs: while the room is quiet only the energy of each 10 ms is measured (the matching sleeps, and one
 * frame in eight updates the noise); the matching runs while there is voice, and for a moment after it.
 */
final class Kws {

    static final int RATE = 16000;          // the microphone is read at 16 kHz, mono, 16-bit
    static final int HOP = 160;             // 10 ms
    private static final int WIN = 400;     // 25 ms
    private static final int NFFT = 512;
    private static final int MELS = 26;
    static final int DIM = 12;              // c1..c12 (c0, the loudness, is left to the voice detector)

    // ── the features ────────────────────────────────────────────────────────────────────────────────────
    private final float[] hamming = new float[WIN];
    private final float[][] mel = new float[MELS][NFFT / 2 + 1];
    private final float[][] dct = new float[DIM][MELS];
    private final float[] cosT = new float[NFFT / 2], sinT = new float[NFFT / 2];
    private final int[] rev = new int[NFFT];
    private final float[] ring = new float[WIN];   // the last 25 ms, pre-emphasized
    private int ringAt, ringFill, sinceHop;
    private float lastSample;
    private final float[] re = new float[NFFT], im = new float[NFFT];

    // ── the voice detector: is anyone speaking? ─────────────────────────────────────────────────────────
    private float floor = 0;                // the room's own level, dB (follows it down at once, up slowly)
    private boolean floorSet;
    private int voiceLeft;                  // frames the matching stays awake after the last voiced one
    private int quiet;                      // voiceless frames in a row
    private final float[] cmn = new float[DIM];
    private boolean cmnSet;

    // ── the matching ────────────────────────────────────────────────────────────────────────────────────
    private final List<float[][]> examples = new ArrayList<>();
    private float[][] cost, len;            // per example: the accumulated cost and the path's length, by its frame
    private int[][] start;                  // …and the input frame where that path began
    private long frame;                     // input frames seen
    private float threshold;
    private long refractoryUntil;           // frames: one «היי עזריה» is one detection
    private float lastBest = Float.MAX_VALUE;
    private long matched;                   // frames the matching actually ran (what it cost)
    private boolean matching;               // the matching ran since the last silence

    /** What one frame said: its loudness, whether it counted as voice, and the best score so far (lower = closer). */
    static final class Frame {
        float db;
        boolean voice;
        float best = Float.MAX_VALUE;
        boolean heard;
    }

    Kws(float threshold) {
        this.threshold = threshold;
        for (int i = 0; i < WIN; i++) hamming[i] = (float) (0.54 - 0.46 * Math.cos(2 * Math.PI * i / (WIN - 1)));
        // the mel bank: 26 triangles from 80 Hz to 7600 Hz, on HTK's mel scale
        double lo = hzToMel(80), hi = hzToMel(7600);
        double[] edges = new double[MELS + 2];
        for (int m = 0; m < MELS + 2; m++) edges[m] = melToHz(lo + (hi - lo) * m / (MELS + 1)) * NFFT / RATE;
        for (int m = 0; m < MELS; m++) {
            for (int k = 0; k <= NFFT / 2; k++) {
                double w = 0;
                if (k >= edges[m] && k <= edges[m + 1]) w = (k - edges[m]) / Math.max(1e-9, edges[m + 1] - edges[m]);
                else if (k > edges[m + 1] && k <= edges[m + 2]) w = (edges[m + 2] - k) / Math.max(1e-9, edges[m + 2] - edges[m + 1]);
                mel[m][k] = (float) w;
            }
        }
        for (int c = 0; c < DIM; c++) {
            for (int m = 0; m < MELS; m++) {
                dct[c][m] = (float) (Math.sqrt(2.0 / MELS) * Math.cos(Math.PI * (c + 1) * (m + 0.5) / MELS));
            }
        }
        for (int i = 0; i < NFFT / 2; i++) {
            cosT[i] = (float) Math.cos(-2 * Math.PI * i / NFFT);
            sinT[i] = (float) Math.sin(-2 * Math.PI * i / NFFT);
        }
        int bits = Integer.numberOfTrailingZeros(NFFT);
        for (int i = 0; i < NFFT; i++) rev[i] = Integer.reverse(i) >>> (32 - bits);
    }

    private static double hzToMel(double hz) { return 2595 * Math.log10(1 + hz / 700); }

    private static double melToHz(double m) { return 700 * (Math.pow(10, m / 2595) - 1); }

    void threshold(float t) { threshold = t; }

    float threshold() { return threshold; }

    int examples() { return examples.size(); }

    long matchedFrames() { return matched; }

    long frames() { return frame; }

    /**
     * An example of the phrase, as 16 kHz samples: run through the very path a live phrase takes — after a moment of
     * a quiet room, so the voice detector and the mean are where they are when someone starts to speak — and kept as
     * the frames that carried voice. An example with too little voice (under 0.3 s) is not kept.
     */
    boolean addExample(short[] pcm) {
        if (pcm == null) return false;          // not a WAV this reads (Kws.wav)
        Kws k = new Kws(threshold);
        java.util.Random r = new java.util.Random(7);
        List<float[]> got = new ArrayList<>();
        short[] pad = new short[RATE * 3 / 10];
        for (int i = 0; i < pad.length; i++) pad[i] = (short) (r.nextGaussian() * 3);   // a microphone's own hiss
        k.feed(pad, pad.length, null, null);
        k.feed(pcm, pcm.length, null, got);
        short[] tail = new short[RATE / 5];
        for (int i = 0; i < tail.length; i++) tail[i] = (short) (r.nextGaussian() * 3);
        k.feed(tail, tail.length, null, got);
        int first = 0, last = got.size() - 1;           // from its first voiced frame to its last
        while (first <= last && got.get(first)[DIM] == 0) first++;
        while (last >= first && got.get(last)[DIM] == 0) last--;
        if (last - first + 1 < 30) return false;
        examples.add(got.subList(first, last + 1).toArray(new float[0][]));
        reset();
        return true;
    }

    /** Forget every match under way (after a detection, or when the microphone was away). */
    void reset() {
        int n = examples.size();
        if (cost == null || cost.length != n) {
            cost = new float[n][];
            len = new float[n][];
            start = new int[n][];
            for (int e = 0; e < n; e++) {
                int m = examples.get(e).length;
                cost[e] = new float[m];
                len[e] = new float[m];
                start[e] = new int[m];
            }
        }
        for (int e = 0; e < n; e++) java.util.Arrays.fill(cost[e], Float.MAX_VALUE);
        lastBest = Float.MAX_VALUE;
    }

    /**
     * Feed samples as the microphone gives them. Returns true when the phrase was heard in them. `out` (may be null)
     * receives the last frame's account; `voiced` (may be null) collects the normalized features of every voiced
     * frame — how an example is learned.
     */
    boolean feed(short[] pcm, int n, Frame out, List<float[]> voiced) {
        boolean heard = false;
        for (int i = 0; i < n; i++) {
            float s = pcm[i] / 32768f;
            ring[ringAt] = s - 0.97f * lastSample;
            lastSample = s;
            ringAt = (ringAt + 1) % WIN;
            if (ringFill < WIN) ringFill++;
            if (++sinceHop >= HOP && ringFill == WIN) {
                sinceHop = 0;
                heard |= frame(out, voiced);
            }
        }
        return heard;
    }

    private final float[] feat = new float[DIM];
    private final float[] logMel = new float[MELS];

    private boolean frame(Frame out, List<float[]> voiced) {
        frame++;
        double energy = 0;
        for (int i = 0; i < WIN; i++) {
            float v = ring[(ringAt + i) % WIN];
            energy += v * v;
            re[i] = v * hamming[i];
            im[i] = 0;
        }
        for (int i = WIN; i < NFFT; i++) { re[i] = 0; im[i] = 0; }
        float db = (float) (10 * Math.log10(energy / WIN + 1e-12));
        // the room's level: down at once, up by 0.02 dB a frame (2 dB a second), so a long voice does not become it
        // …but not from digital silence (a microphone opening, or silenced by another recorder): at −120 dB the
        // floor would fall there at once, and a room's ordinary sound would count as voice for half a minute
        if (db > -100) {
            if (!floorSet) { floor = db; floorSet = true; }
            floor = db < floor ? db : floor + 0.02f;
        }
        boolean voice = db > floor + 9 && db > -62;
        boolean fresh = voice && silentBefore >= 50;    // the first voice after half a second without it
        silentBefore = voice ? 0 : silentBefore + 1;
        if (voice) { voiceLeft = 40; quiet = 0; } else { if (voiceLeft > 0) voiceLeft--; quiet++; }
        if (out != null) { out.db = db; out.voice = voice; out.heard = false; out.best = lastBest; }
        if (voiceLeft == 0) {                    // a quiet room: nothing to match, nothing kept
            if (matching) { reset(); matching = false; }    // no half-match carried across a silence
            // …but the room's own sound, band by band, is learned from one frame in eight
            if (quietTick++ % 8 == 0) { fft(); bands(); learnNoise(); }
            return false;
        }
        fft();
        bands();
        if (!voice) learnNoise();
        // the room's noise taken off each band, and every band kept within 25 dB of the frame's loudest: what is
        // left is the voice's own shape, the same in a quiet room (the examples) and a noisy one (DGO-4180, KwsEval)
        float peak = 0;
        for (int m = 0; m < MELS; m++) {
            band[m] = Math.max(0, band[m] - noise[m]);
            if (band[m] > peak) peak = band[m];
        }
        for (int m = 0; m < MELS; m++) logMel[m] = (float) Math.log(Math.max(band[m], peak * 0.00316f) + 1e-10);
        for (int c = 0; c < DIM; c++) {
            double v = 0;
            for (int m = 0; m < MELS; m++) v += dct[c][m] * logMel[m];
            feat[c] = (float) v;
        }
        // the mean of this utterance: it starts over after half a second without voice
        if (!cmnSet || fresh) { System.arraycopy(feat, 0, cmn, 0, DIM); cmnSet = true; }
        if (voice) for (int c = 0; c < DIM; c++) cmn[c] = 0.985f * cmn[c] + 0.015f * feat[c];
        float[] x = new float[DIM + 1];                 // [DIM] says whether the frame was voiced (examples trim by it)
        for (int c = 0; c < DIM; c++) x[c] = feat[c] - cmn[c];
        x[DIM] = voice ? 1 : 0;
        if (voiced != null) {
            voiced.add(x);                              // every frame of the utterance: its weak «ה», its pauses
            return false;
        }
        return match(x, out);
    }

    private int silentBefore = 1000;

    private final float[] band = new float[MELS];   // this frame's energy in each mel band
    private final float[] noise = new float[MELS];  // the room's, in each band, learned from frames without voice
    private boolean noiseSet;
    private int quietTick;

    private void bands() {
        for (int m = 0; m < MELS; m++) {
            double e = 0;
            float[] w = mel[m];
            for (int k = 0; k <= NFFT / 2; k++) if (w[k] != 0) e += w[k] * (re[k] * re[k] + im[k] * im[k]);
            band[m] = (float) e;
        }
    }

    private void learnNoise() {
        if (!noiseSet) { System.arraycopy(band, 0, noise, 0, MELS); noiseSet = true; return; }
        for (int m = 0; m < MELS; m++) noise[m] = 0.95f * noise[m] + 0.05f * band[m];
    }

    private boolean match(float[] x, Frame out) {
        if (examples.isEmpty()) return false;
        if (cost == null) reset();
        matched++;
        matching = true;
        float best = Float.MAX_VALUE;
        int t = (int) frame;
        for (int e = 0; e < examples.size(); e++) {
            float[][] ex = examples.get(e);
            float[] c = cost[e], l = len[e];
            int[] s = start[e];
            int m = ex.length;
            // one new column, from the last row down (so c[i-1] is still the previous column's when row i reads it)
            float vertC = 0, vertL = 0;
            int vertS = 0;
            float[] nc = scratchC(m), nl = scratchL(m);
            int[] ns = scratchS(m);
            for (int i = 0; i < m; i++) {
                float d = dist(x, ex[i]);
                float bc, bl;
                int bs;
                if (i == 0) {                       // a match may start at any frame
                    bc = 0; bl = 0; bs = t;
                    if (c[0] != Float.MAX_VALUE && (c[0] + d) / (l[0] + 1) < d) { bc = c[0]; bl = l[0]; bs = s[0]; }
                } else {
                    bc = Float.MAX_VALUE; bl = 1; bs = t;
                    float a;
                    if (c[i - 1] != Float.MAX_VALUE && (a = (c[i - 1] + d) / (l[i - 1] + 1)) < avg(bc, bl, d)) { bc = c[i - 1]; bl = l[i - 1]; bs = s[i - 1]; }
                    if (c[i] != Float.MAX_VALUE && (a = (c[i] + d) / (l[i] + 1)) < avg(bc, bl, d)) { bc = c[i]; bl = l[i]; bs = s[i]; }
                    if (vertC != Float.MAX_VALUE && (a = (vertC + d) / (vertL + 1)) < avg(bc, bl, d)) { bc = vertC; bl = vertL; bs = vertS; }
                }
                if (bc == Float.MAX_VALUE) { nc[i] = Float.MAX_VALUE; vertC = Float.MAX_VALUE; continue; }
                nc[i] = bc + d; nl[i] = bl + 1; ns[i] = bs;
                vertC = nc[i]; vertL = nl[i]; vertS = ns[i];
            }
            System.arraycopy(nc, 0, c, 0, m);
            System.arraycopy(nl, 0, l, 0, m);
            System.arraycopy(ns, 0, s, 0, m);
            // a match that has just reached the example's last frame, and took between half and twice its time
            if (c[m - 1] != Float.MAX_VALUE) {
                int span = t - s[m - 1] + 1;
                if (span * 2 >= m && span <= m * 2) best = Math.min(best, c[m - 1] / l[m - 1]);
            }
        }
        lastBest = best;
        if (out != null) out.best = best;
        if (best < threshold && frame >= refractoryUntil) {
            refractoryUntil = frame + 150;          // 1.5 s: the same words are not a second «היי עזריה»
            reset();
            if (out != null) out.heard = true;
            return true;
        }
        return false;
    }

    private static float avg(float c, float l, float d) { return c == Float.MAX_VALUE ? Float.MAX_VALUE : (c + d) / (l + 1); }

    private float[] sc, sl;
    private int[] ss;

    private float[] scratchC(int m) { if (sc == null || sc.length < m) sc = new float[m]; return sc; }

    private float[] scratchL(int m) { if (sl == null || sl.length < m) sl = new float[m]; return sl; }

    private int[] scratchS(int m) { if (ss == null || ss.length < m) ss = new int[m]; return ss; }

    private static float dist(float[] a, float[] b) {
        float s = 0;
        for (int i = 0; i < DIM; i++) { float d = a[i] - b[i]; s += d * d; }
        return (float) Math.sqrt(s);
    }

    /** In-place radix-2 FFT of re/im (NFFT points). */
    private void fft() {
        for (int i = 0; i < NFFT; i++) {
            int j = rev[i];
            if (j > i) {
                float tr = re[i]; re[i] = re[j]; re[j] = tr;
                float ti = im[i]; im[i] = im[j]; im[j] = ti;
            }
        }
        for (int size = 2; size <= NFFT; size <<= 1) {
            int half = size >> 1, step = NFFT / size;
            for (int i = 0; i < NFFT; i += size) {
                for (int j = 0; j < half; j++) {
                    float wr = cosT[j * step], wi = sinT[j * step];
                    int a = i + j, b = a + half;
                    float xr = re[b] * wr - im[b] * wi, xi = re[b] * wi + im[b] * wr;
                    re[b] = re[a] - xr; im[b] = im[a] - xi;
                    re[a] += xr; im[a] += xi;
                }
            }
        }
    }

    /** A 16-bit PCM mono WAV's samples (the assets' and the owner's takes); null when it is not one. */
    static short[] wav(byte[] b) {
        if (b == null || b.length < 44 || b[0] != 'R' || b[1] != 'I' || b[8] != 'W') return null;
        int p = 12;
        while (p + 8 <= b.length) {
            int size = (b[p + 4] & 0xff) | (b[p + 5] & 0xff) << 8 | (b[p + 6] & 0xff) << 16 | (b[p + 7] & 0xff) << 24;
            if (size < 0) return null;          // a broken file (a take cut short): no example, never a loop
            if (b[p] == 'd' && b[p + 1] == 'a' && b[p + 2] == 't' && b[p + 3] == 'a') {
                int n = Math.min(size, b.length - p - 8) / 2;
                short[] s = new short[n];
                for (int i = 0; i < n; i++) s[i] = (short) ((b[p + 8 + 2 * i] & 0xff) | b[p + 9 + 2 * i] << 8);
                return s;
            }
            p += 8 + size + (size & 1);
        }
        return null;
    }

    /** 16 kHz mono 16-bit samples as a WAV file (the owner's takes, kept beside the assets' examples). */
    static byte[] wav(short[] s, int n) {
        byte[] b = new byte[44 + 2 * n];
        java.nio.ByteBuffer w = java.nio.ByteBuffer.wrap(b).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        w.put(new byte[]{'R', 'I', 'F', 'F'}).putInt(36 + 2 * n).put(new byte[]{'W', 'A', 'V', 'E', 'f', 'm', 't', ' '})
                .putInt(16).putShort((short) 1).putShort((short) 1).putInt(RATE).putInt(RATE * 2).putShort((short) 2)
                .putShort((short) 16).put(new byte[]{'d', 'a', 't', 'a'}).putInt(2 * n);
        for (int i = 0; i < n; i++) w.putShort(s[i]);
        return b;
    }
}
