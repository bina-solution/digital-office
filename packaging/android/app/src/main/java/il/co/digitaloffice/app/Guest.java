package il.co.digitaloffice.app;

import android.content.Context;
import android.content.res.AssetFileDescriptor;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.BooleanSupplier;
import java.util.function.IntConsumer;

/**
 * The office's machine into the app's own storage, once — out of the APK (assets/guest's .img.xz: the one
 * unpack the machine's own screen, {@link MainActivity}, and the native core, {@link NativeService}, both
 * run), or fetched in pieces where the APK names a published one (DGO-1089, the core's alone) — one at a
 * time, and never over a machine that is there: it holds the office's data. The work is the native core's,
 * `libdgo.so be-child machine` (DGO-3613: the list, each piece by its SHA-256 with a resume where a fetch was cut,
 * the sweep, the unpack through the APK's zstd into the disk's .part); what stays here is what Android alone does —
 * the network the fetch goes out on ({@link Unmetered}: never the owner's data plan) and the asset — and placing
 * the disk once it is whole: a cut unpack is never the machine.
 */
final class Guest {

    /**
     * The machine's architecture, Docker's name for it: the one this app runs as (os.arch, the ABI Android installed
     * it for) — amd64 on an x86_64 Android (the emulator, DGO-1723), arm64 on a phone (guest-box.sh's GUEST_ARCH).
     */
    static final String ARCH = "x86_64".equals(System.getProperty("os.arch")) ? "amd64" : "arm64";
    static final String ASSET = "guest/dgo-guest-" + ARCH + ".img.xz";
    /** What unpacks it: zstd, built with QEMU (it reads .xz too), from the native-library directory. */
    static final String UNPACKER = "libzstd-cli.so";
    /** Free room asked before the unpack: the machine holds ~7 GB, every image the office runs in it. */
    static final long ROOM = 10L << 30;

    private static final AtomicBoolean BUSY = new AtomicBoolean();

    // ── what it does now, for the status screen (DGO-1328): the stage, its bytes, since when ───────────

    /** "fetch", "unpack", "boot" (the AVF kernel and initrd), or "" while nothing is under way. */
    static volatile String stage = "";
    static volatile long done, total, since;

    private static void stage(String s, long t) {
        stage = s;
        total = t;
        done = 0;
        since = System.currentTimeMillis();
    }

    /** files/guest.list: the SHA-256 of the list the machine on this phone was fetched by — which machine it is. */
    static File listRecord(Context c) {
        return new File(c.getFilesDir(), "guest.list");
    }

    /** The APK carries no machine (or carries it compressed, which is no machine this can read). */
    static final class Absent extends Exception {
    }

    /** Another unpack is running: its caller says its progress. */
    static final class Busy extends Exception {
    }

    /** Whoever asked for this unpack wants it no more (the core that asked stopped), and it stopped. */
    static final class Cancelled extends Exception {
    }

    /** Why the core could not (DGO-3611's codes: no_room, metered, offline, fetch_failed), as it said it. */
    static final class Refused extends Exception {
        final Office.Refusal refusal;

        Refused(Office.Refusal refusal) {
            super(refusal.words);
            this.refusal = refusal;
        }
    }

    private Guest() {
    }

    static boolean inApk(Context c) {
        try (AssetFileDescriptor afd = c.getAssets().openFd(ASSET)) {
            return afd.getLength() > 0;
        } catch (IOException e) {
            return false;
        }
    }

    /** This APK names a published machine to fetch (BuildConfig, checked in build.gradle). */
    static boolean fetchable() {
        return !BuildConfig.MACHINE_MANIFEST.isEmpty() && BuildConfig.MACHINE_URL.startsWith("https://");
    }

    static boolean busy() {
        return BUSY.get();
    }

    /**
     * The machine's disk is the native core's (its unpack placed this beside it), not the machine's own
     * office's (DGO-1084): the app opens the core, which starts the machine behind it.
     */
    static File coreMarker(Context c) {
        return new File(c.getFilesDir(), "guest.core");
    }

    private static File pieces(Context c) {
        return new File(c.getFilesDir(), "machine-pieces");
    }

    private static File bootDir(Context c) {
        return new File(c.getFilesDir(), "boot");
    }

    /**
     * The APK's machine unpacked, for the core's machine (core) or the machine's own office's, its step at step
     * (null: none); wanted is asked every second — once it says no, the unpack is ended, its .part deleted, and
     * Cancelled thrown (no core is left: nobody waits for the disk). A disk unpacked whole is placed whatever
     * wanted says by then. percent, if given, hears 0–99.
     */
    static void unpack(Context c, boolean core, File step, BooleanSupplier wanted, IntConsumer percent) throws Exception {
        if (!BUSY.compareAndSet(false, true)) throw new Busy();
        try {
            AssetFileDescriptor opened;
            try {
                opened = c.getAssets().openFd(ASSET);
            } catch (IOException e) {   // absent, or packed compressed: either way not a machine this APK has
                throw new Absent();
            }
            try (AssetFileDescriptor afd = opened; InputStream in = afd.createInputStream()) {
                List<String> cmd = machine(c, "unpack", "--disk", EngineService.guest(c).getPath(),
                        "--unpacker", unpacker(c), "--room", String.valueOf(ROOM), "--size", String.valueOf(Math.max(1, afd.getLength())));
                if (step != null) cmd.addAll(Arrays.asList("--step", step.getPath()));
                run(c, null, cmd, in, wanted, percent);
            }
            place(c, core);
        } finally {
            stage = "";
            BUSY.set(false);
        }
    }

    /**
     * The machine fetched in pieces, for the core (DGO-1089), by the core — the list named by the SHA-256 this APK
     * carries, every piece it names held to its own, kept in files/machine-pieces so a cut fetch (or the next one)
     * fetches only what it lacks, then unpacked — its step at step; then placed, and its AVF kernel and initrd
     * fetched where the list names them. Nothing goes out but through {@link Unmetered}.
     */
    static void fetch(Context c, File step, BooleanSupplier wanted) throws Exception {
        if (!fetchable()) throw new Absent();
        if (!BUSY.compareAndSet(false, true)) throw new Busy();
        try (Unmetered door = Unmetered.open(c)) {
            List<String> cmd = machine(c, "fetch", "--url", BuildConfig.MACHINE_URL, "--list", BuildConfig.MACHINE_MANIFEST,
                    "--dir", pieces(c).getPath(), "--disk", EngineService.guest(c).getPath(), "--unpacker", unpacker(c),
                    "--room", String.valueOf(ROOM));
            if (step != null) cmd.addAll(Arrays.asList("--step", step.getPath()));
            run(c, door, cmd, null, wanted, null);
            place(c, true);
            // which machine this is: its AVF kernel must be its own (the disk's modules are that kernel's)
            try (FileOutputStream o = new FileOutputStream(listRecord(c))) {
                o.write(BuildConfig.MACHINE_MANIFEST.getBytes(StandardCharsets.UTF_8));
                o.getFD().sync();
            }
            try {
                boot(c, door, wanted);
            } catch (Cancelled e) {
                throw e;
            } catch (Exception e) {   // the machine is whole and boots under QEMU: AVF waits for its kernel
                EngineService.say(c, "[the app] the machine's AVF kernel was not fetched (" + e.getMessage() + "): QEMU boots it");
            }
            File[] all = pieces(c).listFiles();   // the list too, now: the machine and its kernel are here
            if (all != null) for (File f : all) f.delete();
            pieces(c).delete();
        } finally {
            stage = "";
            BUSY.set(false);
        }
    }

    /**
     * The machine's AVF kernel and initrd (DGO-1328), where its list names them — for the machine whose list this
     * APK names and which this phone holds (listRecord): a kernel is the one whose modules the disk carries.
     */
    static void bootIfMissing(Context c, BooleanSupplier wanted) throws Exception {
        if (!fetchable() || (Virt.kernel(c).isFile() && Virt.initrd(c).isFile())) return;
        String had = "";
        try {
            had = new String(Files.readAllBytes(listRecord(c).toPath()), StandardCharsets.UTF_8).trim();
        } catch (IOException ignored) {
            // no record: a machine unpacked before there was one — its kernel is not known
        }
        if (!had.equals(BuildConfig.MACHINE_MANIFEST) || !EngineService.guest(c).isFile()) return;
        if (!BUSY.compareAndSet(false, true)) throw new Busy();
        try (Unmetered door = Unmetered.open(c)) {
            boot(c, door, wanted);
        } finally {
            stage = "";
            BUSY.set(false);
        }
    }

    private static void boot(Context c, Unmetered door, BooleanSupplier wanted) throws Exception {
        run(c, door, machine(c, "boot", "--url", BuildConfig.MACHINE_URL, "--list", BuildConfig.MACHINE_MANIFEST,
                "--dir", pieces(c).getPath(), "--boot", bootDir(c).getPath()), null, wanted, null);
    }

    // ── the core's command ───────────────────────────────────────────────────────────────────────────

    private static String unpacker(Context c) {
        return new File(c.getApplicationInfo().nativeLibraryDir, UNPACKER).getPath();
    }

    private static List<String> machine(Context c, String verb, String... args) {
        List<String> cmd = new ArrayList<>(Arrays.asList(
                new File(c.getApplicationInfo().nativeLibraryDir, "libdgo.so").getPath(), "be-child", "machine", verb));
        cmd.addAll(Arrays.asList(args));
        return cmd;
    }

    /**
     * cmd run, in (if any) fed to its stdin, its events read off its stdout — the stage and its bytes for the
     * status screen, the stage times, and at the end why it refused — its words on cache/unpack.log; wanted asked
     * every second: once it says no, the core is asked to stop (it removes what it was writing) and Cancelled thrown.
     */
    private static void run(Context c, Unmetered door, List<String> cmd, InputStream in, BooleanSupplier wanted,
                            IntConsumer percent) throws Exception {
        File log = new File(c.getCacheDir(), "unpack.log");
        ProcessBuilder pb = new ProcessBuilder(cmd).redirectError(log);
        pb.environment().put("TMPDIR", c.getCacheDir().getPath());
        if (door != null) pb.environment().put(Unmetered.ENV, door.url());
        Process p = pb.start();
        Office.Refusal[] refused = {null};
        Thread events = new Thread(() -> events(c, p.getInputStream(), percent, refused), "machine-events");
        events.start();
        Thread feed = null;
        if (in == null) {
            p.getOutputStream().close();
        } else {
            feed = new Thread(() -> {
                try (OutputStream to = p.getOutputStream()) {
                    byte[] buf = new byte[1 << 20];
                    for (int n; (n = in.read(buf)) > 0; ) to.write(buf, 0, n);
                } catch (IOException ignored) {
                    // the core stopped reading: it says why
                }
            }, "machine-feed");
            feed.start();
        }
        try {
            while (!p.waitFor(1, TimeUnit.SECONDS)) {
                if (!wanted.getAsBoolean()) {
                    p.destroy();   // SIGTERM: the core ends its unpack and removes the .part
                    if (!p.waitFor(15, TimeUnit.SECONDS)) p.destroyForcibly();
                    p.waitFor();
                    // …unless it had finished: a disk unpacked whole is placed whatever wanted says by then
                    if (p.exitValue() != 0) throw new Cancelled();
                    break;
                }
            }
        } catch (InterruptedException e) {
            p.destroyForcibly();
            throw e;
        } finally {
            events.join(5000);
            if (feed != null) feed.interrupt();
        }
        int st = p.exitValue();
        if (st == 0) return;
        if (refused[0] != null) throw new Refused(refused[0]);
        throw new IOException("libdgo.so machine " + st + ": " + MainActivity.tail(log, 300).trim());
    }

    private static void events(Context c, InputStream from, IntConsumer percent, Office.Refusal[] refused) {
        String now = "";
        try (BufferedReader r = new BufferedReader(new InputStreamReader(from, StandardCharsets.UTF_8))) {
            for (String line; (line = r.readLine()) != null; ) {
                try {
                    JSONObject o = new JSONObject(line);
                    if (o.has("stage")) {
                        String s = o.getString("stage");
                        long t = Math.max(1, o.getLong("total"));
                        if (!s.equals(now)) {
                            now = s;
                            stage(s, t);
                        }
                        done = o.getLong("done");
                        if (percent != null) percent.accept((int) Math.min(99, done * 100 / t));
                    } else if (o.has("took")) {
                        EngineService.times(c, o.getString("took"), o.getLong("s"));
                    } else if (o.has("refused")) {
                        JSONObject f = o.getJSONObject("refused");
                        refused[0] = new Office.Refusal(f.optString("code"), f.optString("words"), f.optLong("gb"),
                                f.optLong("free_gb"), f.optLong("need_gb"));
                    }
                } catch (JSONException ignored) {
                    // not an event
                }
            }
        } catch (IOException ignored) {
            // the core ended
        }
    }

    // ── the disk placed ──────────────────────────────────────────────────────────────────────────────

    /** The disk's .part, whole and synced by the core, named the machine — marked whose. */
    private static void place(Context c, boolean core) throws IOException {
        File dst = EngineService.guest(c);
        File part = new File(dst.getPath() + ".part");
        try {
            // a new disk is a new machine: the AVF kernel kept for the last one, its last AVF boot and the record
            // of which list it came from are that machine's, never this one's (fetch writes the record anew)
            File[] old = bootDir(c).listFiles();
            if (old != null) for (File f : old) f.delete();
            Virt.bootResult(c).delete();
            listRecord(c).delete();
            // whole and synced: placed even if nobody wants it now — the next ask starts the machine at once;
            // whose disk it is, before it is the machine: the core's marked, the machine's own office's not
            File marker = coreMarker(c);
            if (core) {
                try (FileOutputStream m = new FileOutputStream(marker)) {
                    m.getFD().sync();
                }
            } else if (marker.exists() && !marker.delete()) {
                throw new IOException("could not remove " + marker);
            }
            if (!part.renameTo(dst)) throw new IOException("could not place " + dst);
        } catch (IOException e) {
            part.delete();
            throw e;
        }
    }
}
