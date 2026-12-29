package il.co.digitaloffice.app;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.IBinder;
import android.os.SystemClock;
import android.util.Log;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;

/**
 * «היי עזריה» (DGO-4180): while the owner keeps it on (the switch on «הטלפון», PhoneActivity), the phone listens for the
 * phrase and, when it hears it, opens Azaria listening ({@link AssistActivity}). Everything is heard on the phone
 * ({@link Kws}): no sound is kept, sent or written, except the owner's own takes of the phrase when he records them.
 *
 * <p>What Android allows an app that is not part of the system: a foreground service of the microphone type, with its
 * notification while it listens (and Android's green microphone mark), and the main processor awake a little for
 * each 10 ms of sound. The low-power listening chip that hears «Hey Google» with the screen off is reserved for the
 * phone's own system apps (MANAGE_HOTWORD_DETECTION and CAPTURE_AUDIO_HOTWORD are internal/privileged permissions), so
 * here the microphone runs as any recording does. What that costs is measured here, on the phone itself, and shown on
 * the switch's row: the listening thread's processor time over the time it listened.
 *
 * <p>The microphone is given up while Azaria's sheet listens ({@link #hold}) and taken again when it closes.
 */
public class WakeService extends Service {

    private static final String TAG = "dgo-wake";
    private static final String CHANNEL = "wake";
    private static final int ID = 4180;
    static final String OFF = "il.co.digitaloffice.app.WAKE_OFF";
    /**
     * The distance under which the phrase counts (packaging/android/kws/README.md): the highest that took nothing in
     * 4.2 hours of Hebrew read speech for the phrase. It was picked on that same speech, so this is not a held-out
     * figure, and the "owner" there is a DGO voice with three takes of its own, not a person.
     */
    static final float THRESHOLD = 4.4f;

    private static volatile boolean running, held;
    private static volatile long heldAt;
    private volatile boolean stop;
    private Thread loop;

    static boolean running() { return running; }

    /** The owner's switch. */
    static boolean wanted(Context c) { return prefs(c).getBoolean("on", false); }

    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("wake", MODE_PRIVATE); }

    static void set(Context c, boolean on) {
        prefs(c).edit().putBoolean("on", on).apply();
        if (on) c.startForegroundService(new Intent(c, WakeService.class));
        else c.stopService(new Intent(c, WakeService.class));
    }

    /** Azaria's sheet takes the microphone (true) and gives it back (false). A hold forgotten for 90 s ends itself. */
    static void hold(boolean h) {
        held = h;
        heldAt = SystemClock.elapsedRealtime();
    }

    /** The owner's own takes of «היי עזריה», beside the assets' examples. */
    static File own(Context c) {
        File d = new File(c.getFilesDir(), "kws");
        if (!d.isDirectory() && !d.mkdirs()) Log.w(TAG, "no folder for the owner's takes");
        return d;
    }

    /** Keep one take of the owner's (16 kHz samples); false when it holds too little voice to learn from. */
    static boolean enroll(Context c, short[] pcm, int n) {
        short[] s = java.util.Arrays.copyOf(pcm, n);
        if (!new Kws(THRESHOLD).addExample(s)) return false;
        // written beside, then renamed: a take cut short (a full disk) is never left as a file the detector reads
        File f = new File(own(c), "own-" + System.currentTimeMillis() + ".wav"), part = new File(f.getPath() + ".part");
        try (FileOutputStream o = new FileOutputStream(part)) {
            o.write(Kws.wav(s, n));
        } catch (IOException e) {
            if (!part.delete()) Log.w(TAG, "kept " + part);
            return false;
        }
        if (!part.renameTo(f)) { part.delete(); return false; }
        restartIfRunning(c);
        return true;
    }

    static int owned(Context c) {
        String[] l = own(c).list((d, name) -> name.endsWith(".wav"));
        return l == null ? 0 : l.length;
    }

    static void forget(Context c) {
        File[] l = own(c).listFiles();
        if (l != null) for (File f : l) if (!f.delete()) Log.w(TAG, "kept " + f);
        restartIfRunning(c);
    }

    private static void restartIfRunning(Context c) {
        if (running) {
            c.stopService(new Intent(c, WakeService.class));
            c.startForegroundService(new Intent(c, WakeService.class));
        }
    }

    @Override
    public IBinder onBind(Intent intent) { return null; }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && OFF.equals(intent.getAction())) {
            set(this, false);
            stopSelf();
            return START_NOT_STICKY;
        }
        // foreground first, always: a service started as one that stops before it says so is a crash of the app
        try {
            if (Build.VERSION.SDK_INT >= 30) startForeground(ID, notice(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE);
            else startForeground(ID, notice());
        } catch (RuntimeException e) {
            // Android refuses a microphone service started from the background (a boot, Android 14+), or one without
            // the microphone: it waits for the owner to open the app or the notification (Boot posts one that says so)
            Log.w(TAG, "not started: " + e);
            stopSelf();
            return START_NOT_STICKY;
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
            return START_NOT_STICKY;
        }
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(ID + 2);          // «…stopped: a tap brings it back» — it is back
        if (loop == null) {
            stop = false;
            loop = new Thread(this::listen, "dgo-wake");
            loop.setPriority(Thread.NORM_PRIORITY - 1);
            loop.start();
        }
        running = true;
        // not sticky: Android 11+ gives a microphone service restarted from behind no microphone (14+ refuses the
        // start itself), so a stopped listening comes back when the owner opens the app ({@link #resume})
        return START_NOT_STICKY;
    }

    /** The switch is on and the listening is not (the phone restarted, Android stopped it): listen again. */
    static void resume(Context c) {
        if (running || !wanted(c) || c.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) return;
        try {
            c.startForegroundService(new Intent(c, WakeService.class));
        } catch (RuntimeException e) {
            Log.w(TAG, "resume: " + e);
        }
    }

    /**
     * After the phone's restart. Before Android 11 the listening starts again by itself; from 11 Android gives a
     * microphone service started at boot no microphone, so a notification says it is off, and its tap (an app the
     * owner opened) turns it back on.
     */
    static void boot(Context c) {
        if (!wanted(c) || running) return;
        if (Build.VERSION.SDK_INT < 30) { resume(c); return; }
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null) return;
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(new NotificationChannel(CHANNEL, c.getString(R.string.wake_channel), NotificationManager.IMPORTANCE_LOW));
        }
        nm.notify(ID + 2, new Notification.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.ic_launcher_foreground)
                .setContentTitle(c.getString(R.string.wake_back))
                .setContentIntent(PendingIntent.getActivity(c, 3, new Intent(c, PhoneActivity.class),
                        PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT))
                .setAutoCancel(true)
                .build());
    }

    @Override
    public void onDestroy() {
        stop = true;
        Thread l = loop;
        loop = null;
        if (l != null) {
            l.interrupt();
            try { l.join(1500); } catch (InterruptedException ignored) { }
        }
        running = false;
        super.onDestroy();
    }

    private Notification notice() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null && nm.getNotificationChannel(CHANNEL) == null) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, getString(R.string.wake_channel), NotificationManager.IMPORTANCE_LOW);
            ch.setShowBadge(false);
            nm.createNotificationChannel(ch);
        }
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, PhoneActivity.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent off = PendingIntent.getService(this, 1, new Intent(this, WakeService.class).setAction(OFF),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_launcher_foreground)
                .setContentTitle(getString(R.string.wake_notice))
                .setContentText(getString(R.string.wake_notice_text))
                .setContentIntent(open)
                .addAction(new Notification.Action.Builder(null, getString(R.string.wake_off), off).build())
                .setOngoing(true)
                .setCategory(Notification.CATEGORY_SERVICE)
                .build();
    }

    /** The examples: the DGO's own voices (assets/kws) and the owner's takes (files/kws). */
    private Kws detector() {
        Kws k = new Kws(prefs(this).getFloat("threshold", THRESHOLD));
        int n = 0;
        try {
            String[] l = getAssets().list("kws");
            if (l != null) for (String f : l) {
                if (!f.endsWith(".wav")) continue;
                try (InputStream in = getAssets().open("kws/" + f)) {
                    if (k.addExample(Kws.wav(bytes(in)))) n++;
                } catch (RuntimeException e) {
                    Log.w(TAG, f + ": " + e);
                }
            }
        } catch (IOException e) {
            Log.w(TAG, "assets: " + e);
        }
        File[] own = own(this).listFiles((d, name) -> name.endsWith(".wav"));
        if (own != null) for (File f : own) {
            try {
                if (k.addExample(Kws.wav(Files.readAllBytes(f.toPath())))) n++;
            } catch (IOException | RuntimeException e) {      // a broken take is skipped, never the end of the app
                Log.w(TAG, f + ": " + e);
            }
        }
        Log.i(TAG, "examples: " + n);
        return k;
    }

    private static byte[] bytes(InputStream in) throws IOException {
        java.io.ByteArrayOutputStream o = new java.io.ByteArrayOutputStream();
        byte[] b = new byte[16384];
        for (int r; (r = in.read(b)) > 0; ) o.write(b, 0, r);
        return o.toByteArray();
    }

    private void listen() {
        Kws k = detector();
        int min = AudioRecord.getMinBufferSize(Kws.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        short[] buf = new short[Kws.HOP * 4];
        AudioRecord mic = null;
        cpuAt = SystemClock.currentThreadTimeMillis();
        wallAt = SystemClock.elapsedRealtime();
        long lastSaved = wallAt, heard = prefs(this).getLong("heard", 0);
        try {
            while (!stop) {
                if (held && SystemClock.elapsedRealtime() - heldAt > 90_000) held = false;
                if (held) {
                    if (mic != null) { mic.stop(); mic.release(); mic = null; }
                    SystemClock.sleep(200);
                    k.reset();
                    continue;
                }
                if (mic == null) {
                    try {
                        mic = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, Kws.RATE, AudioFormat.CHANNEL_IN_MONO,
                                AudioFormat.ENCODING_PCM_16BIT, Math.max(min, Kws.RATE / 5 * 2));
                        if (mic.getState() != AudioRecord.STATE_INITIALIZED) throw new IllegalStateException("not initialized");
                        mic.startRecording();
                        if (mic.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) throw new IllegalStateException("not recording");
                    } catch (RuntimeException e) {          // the microphone is someone's (a call): try again shortly
                        if (mic != null) mic.release();
                        mic = null;
                        SystemClock.sleep(3000);
                        continue;
                    }
                }
                int n = mic.read(buf, 0, buf.length);
                if (n < 0) {                            // the microphone is gone (Android's audio restarted): again
                    mic.release();
                    mic = null;
                    SystemClock.sleep(1000);
                    continue;
                }
                if (n == 0) { SystemClock.sleep(50); continue; }
                if (k.feed(buf, n, null, null)) {
                    heard++;
                    mic.stop(); mic.release(); mic = null;
                    hold(true);
                    open();
                }
                long now = SystemClock.elapsedRealtime();
                if (now - lastSaved > 60_000) {         // what it costs, for the switch's row
                    lastSaved = now;
                    save(k, heard);
                }
            }
        } catch (RuntimeException e) {
            // whatever it was, the listening ends here and says so (the row reads «נעצרה»), not the app
            Log.w(TAG, "listening ended: " + e);
            stopSelf();
        } finally {
            if (mic != null) { try { mic.stop(); } catch (RuntimeException ignored) { } mic.release(); }
            save(k, heard);
        }
    }

    private long cpuAt, wallAt;

    /** what the listening thread used since the last save, added to the totals (on the listening thread only) */
    private void save(Kws k, long heard) {
        long cpu = SystemClock.currentThreadTimeMillis(), wall = SystemClock.elapsedRealtime();
        SharedPreferences p = prefs(this);
        p.edit().putLong("cpu_ms", p.getLong("cpu_ms", 0) + (cpu - cpuAt))
                .putLong("wall_ms", p.getLong("wall_ms", 0) + (wall - wallAt))
                .putLong("heard", heard)
                .putFloat("matching", k.frames() == 0 ? 0 : (float) k.matchedFrames() / k.frames())
                .apply();
        cpuAt = cpu;
        wallAt = wall;
    }

    /** The CPU share of one core the listening took, over every hour it listened ("" before a minute of it). */
    static String cost(Context c) {
        SharedPreferences p = prefs(c);
        long wall = p.getLong("wall_ms", 0), cpu = p.getLong("cpu_ms", 0);
        if (wall < 60_000) return "";
        return String.format(java.util.Locale.ROOT, "%.1f", 100.0 * cpu / wall);
    }

    /**
     * Azaria's sheet, listening. As the phone's assistant (Android 12+) through the assistant's own session — Android
     * lets the assistant open its screen from the background; otherwise the sheet itself, which Android opens from
     * the background when «שליטה בטלפון» is on (a service the system holds), and the notification's tap when not.
     */
    private void open() {
        if (AzariaVoice.show(this)) return;
        Intent i = new Intent(this, AssistActivity.class).putExtra(AssistActivity.FROM_WAKE, true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        try {
            startActivity(i);
        } catch (RuntimeException e) {
            Log.w(TAG, "sheet: " + e);
        }
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm == null) return;
        if (nm.getNotificationChannel("wake-heard") == null) {
            nm.createNotificationChannel(new NotificationChannel("wake-heard", getString(R.string.wake_heard_channel), NotificationManager.IMPORTANCE_HIGH));
        }
        nm.notify(ID + 1, new Notification.Builder(this, "wake-heard")
                .setSmallIcon(R.drawable.ic_launcher_foreground)
                .setContentTitle(getString(R.string.wake_heard))
                .setContentIntent(PendingIntent.getActivity(this, 2, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT))
                .setAutoCancel(true)
                .setTimeoutAfter(15_000)
                .build());
    }
}
