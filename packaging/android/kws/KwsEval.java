package il.co.digitaloffice.app;

import java.io.File;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;

/**
 * DGO-4180: the APK's own Kws.java, measured on a computer. Never in the APK.
 *
 *   java KwsEval <examples.txt> <tests.txt> <out.tsv> [snrDb|none] [ceiling] [stream]
 *
 * examples.txt: one WAV per line, the examples the detector learns (as the APK's assets would hold them).
 * tests.txt: one WAV per line, each fed alone after 0.5 s of hiss (and 0.5 s after it), noise mixed at snrDb.
 * stream: one detector hears every test file in a row, as the phone's does all day — what it keeps between phrases
 * (the room's level and noise, the cepstral mean, a half-match) is then measured too. The silence between two files
 * is 0.3–2.0 s, so some phrases follow each other closer than the detector's half-second of quiet.
 * out.tsv: per test file: file, seconds, min score, and every local dip under `ceiling` (frame:score), for
 * thresholds and false accepts to be counted afterwards. Also prints the CPU time per second of audio.
 */
public class KwsEval {
    public static void main(String[] a) throws Exception {
        List<String> ex = Files.readAllLines(new File(a[0]).toPath());
        List<String> tests = Files.readAllLines(new File(a[1]).toPath());
        Double snr = a.length > 3 && !a[3].equals("none") ? Double.parseDouble(a[3]) : null;
        float ceiling = a.length > 4 ? Float.parseFloat(a[4]) : 12f;
        boolean stream = a.length > 5 && a[5].equals("stream");
        if (stream) {                            // the phrases fall among the speech, in an order fixed by its seed
            tests = new ArrayList<>(tests);
            java.util.Collections.shuffle(tests, new Random(5));
        }
        Kws k = new Kws(-1f);                    // never fires: every score is kept
        long t0 = System.nanoTime();
        for (String f : ex) if (!f.isBlank() && !k.addExample(Kws.wav(Files.readAllBytes(new File(f.trim()).toPath())))) System.err.println("example too short: " + f);
        System.err.printf("examples: %d in %.2f s%n", k.examples(), (System.nanoTime() - t0) / 1e9);
        Random r = new Random(11);
        StringBuilder out = new StringBuilder();
        double audio = 0, cpu = 0;
        long matched = 0, frames = 0;
        for (String f : tests) {
            if (f.isBlank()) continue;
            short[] s = Kws.wav(Files.readAllBytes(new File(f.trim()).toPath()));
            if (s == null) { System.err.println("not a wav: " + f); continue; }
            int pad = stream ? Kws.RATE * (3 + r.nextInt(18)) / 20 : Kws.RATE / 2;
            short[] x = new short[s.length + 2 * pad];
            double sig = 0;
            for (short v : s) sig += (double) v * v;
            sig = Math.sqrt(sig / Math.max(1, s.length));
            double noise = snr == null ? 3 : sig / Math.pow(10, snr / 20);
            for (int i = 0; i < x.length; i++) {
                double v = (i >= pad && i < pad + s.length ? s[i - pad] : 0) + r.nextGaussian() * noise;
                x[i] = (short) Math.max(-32768, Math.min(32767, Math.round(v)));
            }
            Kws d = stream ? k : new Kws(-1f);
            // the same examples, learned once: copy by re-adding (cheap next to the matching)
            if (!stream) for (String e : ex) if (!e.isBlank()) d.addExample(Kws.wav(Files.readAllBytes(new File(e.trim()).toPath())));
            long m0 = d.matchedFrames(), f0 = d.frames();
            Kws.Frame fr = new Kws.Frame();
            float min = Float.MAX_VALUE, prev = Float.MAX_VALUE, prev2 = Float.MAX_VALUE;
            StringBuilder dips = new StringBuilder();
            // this thread's own processor time, not the clock's: runs side by side do not inflate it
            java.lang.management.ThreadMXBean tm = java.lang.management.ManagementFactory.getThreadMXBean();
            long c0 = tm.getCurrentThreadCpuTime();
            short[] buf = new short[Kws.HOP];
            for (int i = 0; i + Kws.HOP <= x.length; i += Kws.HOP) {
                System.arraycopy(x, i, buf, 0, Kws.HOP);
                d.feed(buf, Kws.HOP, fr, null);
                float b = fr.best;
                if (b < min) min = b;
                // a local dip: the previous frame was lower than both neighbours
                if (prev < ceiling && prev <= prev2 && prev < b) dips.append(i / Kws.HOP - 1).append(':').append(String.format("%.3f", prev)).append(' ');
                prev2 = prev; prev = b;
            }
            cpu += (tm.getCurrentThreadCpuTime() - c0) / 1e9;
            audio += x.length / (double) Kws.RATE;
            matched += d.matchedFrames() - m0; frames += d.frames() - f0;
            // seconds as score.py counts them (it takes 1.0 off for the two half-second pads): the clip's own length
            double sec = stream ? (s.length + Kws.RATE) / (double) Kws.RATE : x.length / (double) Kws.RATE;
            out.append(f.trim()).append('\t').append(String.format("%.2f", sec)).append('\t')
               .append(String.format("%.3f", min)).append('\t').append(dips.toString().trim()).append('\n');
        }
        Files.writeString(new File(a[2]).toPath(), out.toString());
        System.err.printf("audio %.1f s, cpu %.2f s (%.2f%% of one core), matching ran %.1f%% of frames, examples %d%n",
                audio, cpu, 100 * cpu / Math.max(1e-9, audio), 100.0 * matched / Math.max(1, frames), k.examples());
    }
}
