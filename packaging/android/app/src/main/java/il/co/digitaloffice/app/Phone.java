package il.co.digitaloffice.app;

import android.Manifest;
import android.app.Activity;
import android.app.ActivityManager;
import android.app.PendingIntent;
import android.app.SearchManager;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.database.Cursor;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.media.AudioManager;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.CallLog;
import android.provider.ContactsContract;
import android.provider.MediaStore;
import android.provider.Telephony;
import android.view.KeyEvent;
import android.telecom.TelecomManager;
import android.telephony.SmsManager;
import android.telephony.SubscriptionManager;
import android.telephony.TelephonyManager;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.math.BigDecimal;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * «הטלפון» (DGO-3686): the phone itself, given to its office. The office's core (libdgo.so, a child process
 * built without cgo) answers /a/phone/ — who may ask, what was asked, the log — but it holds no Android
 * permission and can touch nothing of the device. This is the one thing only the app can be: a socket in the
 * core's own directory (files/run, the app's alone — whatever connects is this app) where the core asks one
 * thing a connection, a line of JSON, and gets a line back (apps/phone/core):
 *
 * <pre>
 *   → {"op": "sms.send", "to": "…", "text": "…"}
 *   ← {"ok": true, …}   or   {"ok": false, "code": "permission", "needs": "sms", "error": "…"}
 *   ← … "bytes": N} and N bytes after the line (the screenshot's PNG)
 * </pre>
 *
 * Messages and calls are Android's own permissions, which the owner gives on «הטלפון» (PhoneActivity). Opening
 * an app, the screen and its gestures are the accessibility service's (PhoneControl) — Android's one sanctioned
 * way for an app to operate the device — which the owner switches on in the system's settings. What he has not
 * given is answered as that ("permission", and which), never done another way.
 *
 * <p>And what Azaria at a press needs of the phone (DGO-4374): a contact's number by name, where the phone is
 * now, a reminder that rings on it ({@link Reminders}), its navigation app opened on a destination — each a row
 * on «הטלפון» too — and, while the press sheet is in front, the owner's own tap before a call or a message
 * ({@link Confirm}).
 */
final class Phone implements Closeable {

    /** The socket's name in the core's directory (phone.Socket). */
    static final String SOCKET = "phone.sock";

    /** What the owner gives, as the core and the screen name it. */
    static final String SMS = "sms", CALLS = "calls", CONTROL = "control";
    static final String CONTACTS = "contacts", LOCATION = "location", REMINDERS = "reminders";
    static final String[] SMS_PERMISSIONS = {Manifest.permission.SEND_SMS, Manifest.permission.READ_SMS};
    static final String[] CALL_PERMISSIONS = {Manifest.permission.CALL_PHONE, Manifest.permission.READ_CALL_LOG,
            Manifest.permission.ANSWER_PHONE_CALLS, Manifest.permission.READ_PHONE_STATE};
    static final String[] CONTACT_PERMISSIONS = {Manifest.permission.READ_CONTACTS};
    /** Asked together, and Android lets the owner give either: his exact place, or about where. */
    static final String[] PLACE_PERMISSIONS = {Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.ACCESS_COARSE_LOCATION};

    private final Context app;
    private final File path;
    private final LocalSocket bound;
    private final LocalServerSocket server;
    // eight hands: a place asked indoors holds one for twenty seconds and a confirm for thirty (DGO-4374), and a
    // question that waits ten seconds for a hand is answered «עסוק»
    private final ExecutorService pool = Executors.newFixedThreadPool(8, r -> {
        Thread t = new Thread(r, "phone");
        t.setDaemon(true);
        return t;
    });
    private volatile boolean closed;

    private Phone(Context c, File run) throws IOException {
        app = c.getApplicationContext();
        path = new File(run, SOCKET);
        if (path.exists() && !path.delete()) throw new IOException(path + " cannot be replaced");
        bound = new LocalSocket(LocalSocket.SOCKET_STREAM);
        bound.bind(new LocalSocketAddress(path.getAbsolutePath(), LocalSocketAddress.Namespace.FILESYSTEM));
        server = new LocalServerSocket(bound.getFileDescriptor());
        Reminders.rearm(app);   // an app that was force-stopped lost its alarms: the file has them (DGO-4374)
        Thread a = new Thread(this::accept, "phone-accept");
        a.setDaemon(true);
        a.start();
    }

    /** Listens in run (the core's directory, the app's alone). */
    static Phone open(Context c, File run) throws IOException {
        return new Phone(c, run);
    }

    @Override
    public void close() {
        closed = true;
        // accept() does not return when its socket closes: one connection of our own wakes it
        try (LocalSocket wake = new LocalSocket(LocalSocket.SOCKET_STREAM)) {
            wake.connect(new LocalSocketAddress(path.getAbsolutePath(), LocalSocketAddress.Namespace.FILESYSTEM));
        } catch (IOException ignored) {
            // nothing was accepting
        }
        try {
            server.close();
        } catch (IOException ignored) {
        }
        try {
            bound.close();
        } catch (IOException ignored) {
        }
        path.delete();
        pool.shutdownNow();
    }

    private void accept() {
        while (!closed) {
            LocalSocket c;
            try {
                c = server.accept();
            } catch (IOException e) {
                return;
            }
            if (closed) {
                quiet(c);
                return;
            }
            long asked = SystemClock.elapsedRealtime();
            try {
                pool.execute(() -> serve(c, asked));
            } catch (RuntimeException e) {
                quiet(c);
            }
        }
    }

    private static void quiet(LocalSocket c) {
        try {
            c.close();
        } catch (IOException ignored) {
        }
    }

    /** How long a question may wait for a free hand before it is answered «עסוק» instead of acted on. */
    private static final long STALE_MS = 10_000;
    /** When the question this hand is answering was asked: the core waits 45 s from then, whatever was in the way. */
    private final ThreadLocal<Long> since = new ThreadLocal<>();

    private void serve(LocalSocket c, long asked) {
        try (LocalSocket s = c) {
            s.setSoTimeout(10_000);
            InputStream in = s.getInputStream();
            ByteArrayOutputStream line = new ByteArrayOutputStream();
            for (int b; (b = in.read()) != -1 && b != '\n'; ) {
                if (line.size() > (128 << 10)) return;   // the core never asks that much
                line.write(b);
            }
            Answer a;
            since.set(asked);
            try {
                // a question that waited behind slow sends is not acted on late: whoever asked may have given up
                // and been told nothing happened — so nothing does, and it is said as that
                a = SystemClock.elapsedRealtime() - asked > STALE_MS
                        ? refuse("busy", "הטלפון עסוק בפעולות קודמות, והפעולה לא בוצעה. מנסים שוב בעוד רגע.")
                        : answer(new JSONObject(line.toString("UTF-8")));
            } catch (JSONException e) {
                a = refuse("input", "השאלה אינה JSON");
            } catch (SecurityException e) {
                a = refuse("permission", "אנדרואיד סירב: " + e.getMessage());
            } catch (RuntimeException e) {
                a = refuse("failed", e.getClass().getSimpleName() + ": " + e.getMessage());
            }
            OutputStream out = s.getOutputStream();
            if (a.body != null) a.json.put("bytes", a.body.length);
            out.write((a.json.toString() + "\n").getBytes(StandardCharsets.UTF_8));
            if (a.body != null) out.write(a.body);
            out.flush();
        } catch (IOException | JSONException ignored) {
            // the core went away mid-answer: it asks again
        }
    }

    // ── the answers ────────────────────────────────────────────────────────────────────────────────

    /** One answer: its line, and the bytes after it (a PNG) or null. */
    static final class Answer {
        final JSONObject json;
        final byte[] body;

        Answer(JSONObject json, byte[] body) {
            this.json = json;
            this.body = body;
        }
    }

    static JSONObject ok() {
        try {
            return new JSONObject().put("ok", true);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    static Answer refuse(String code, String say) {
        try {
            return new Answer(new JSONObject().put("ok", false).put("code", code).put("error", say), null);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    /** What the owner has not given yet: which, and where he gives it. */
    static Answer needs(String what) {
        String say;
        switch (what) {
            case SMS:
                say = "הבעלים עוד לא אישר ללשכה את הודעות ה-SMS של הטלפון. מאשרים במסך «הטלפון» שבמכשיר.";
                break;
            case CALLS:
                say = "הבעלים עוד לא אישר ללשכה את השיחות של הטלפון. מאשרים במסך «הטלפון» שבמכשיר.";
                break;
            case CONTACTS:
                say = "הבעלים עוד לא אישר ללשכה את אנשי הקשר של הטלפון. מאשרים במסך «הטלפון» שבמכשיר.";
                break;
            case LOCATION:
                say = "הבעלים עוד לא אישר ללשכה את המיקום של הטלפון. מאשרים במסך «הטלפון» שבמכשיר.";
                break;
            case REMINDERS:
                say = "הבעלים עוד לא אישר ללשכה להציג תזכורות בטלפון (התראות). מאשרים במסך «הטלפון» שבמכשיר.";
                break;
            default:
                say = "«שליטה בטלפון» כבויה: היא שפותחת יישומים, מצלמת את המסך ומקישה עליו. מדליקים אותה "
                        + "במסך «הטלפון» שבמכשיר (הגדרות ← נגישות).";
        }
        Answer a = refuse("permission", say);
        try {
            a.json.put("needs", what);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        return a;
    }

    private boolean granted(String... permissions) {
        return has(app, permissions);
    }

    /** What the owner has given, by name — the screen's three rows, and the core's status. */
    static JSONObject allowed(Context c) throws JSONException {
        JSONObject o = new JSONObject();
        // a row is given when ALL of it is: Android asks the call log apart from the calls, and a row that read
        // «מאושר» on half of them left «שיחות אחרונות» refused with nothing on the screen saying why
        o.put(SMS, has(c, SMS_PERMISSIONS));
        o.put("sms_read", has(c, Manifest.permission.READ_SMS));
        o.put(CALLS, has(c, CALL_PERMISSIONS));
        o.put("call_log", has(c, Manifest.permission.READ_CALL_LOG));
        o.put(CONTROL, PhoneControl.on());
        o.put(CONTACTS, has(c, CONTACT_PERMISSIONS));
        o.put(LOCATION, located(c) && always(c));
        o.put("location_in_front", located(c));     // the half of it: only while one of the app's screens is up
        o.put(REMINDERS, Reminders.given(c));
        return o;
    }

    static boolean has(Context c, String... permissions) {
        for (String p : permissions) {
            if (c.checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) return false;
        }
        return true;
    }

    /** The owner gave the phone's place: exactly, or about where. */
    static boolean located(Context c) {
        return has(c, Manifest.permission.ACCESS_FINE_LOCATION) || has(c, Manifest.permission.ACCESS_COARSE_LOCATION);
    }

    /**
     * …and gave it «כל הזמן» (Android 10+; before it there was no such choice). The DGO asks where the phone is
     * while the app is NOT on the screen — from the group, with the phone in a pocket — and the core that asks
     * runs in a foreground service the phone's restart started. Android gives such a service no place at all
     * without this permission (11+: a foreground service started from the background has no while-in-use
     * location, whatever its type; 14: one of the location type must hold the permission before it starts, and
     * this one starts before the owner gives anything). So this, and not a service type, is the sanctioned way.
     */
    static boolean always(Context c) {
        return Build.VERSION.SDK_INT < 29 || has(c, Manifest.permission.ACCESS_BACKGROUND_LOCATION);
    }

    /**
     * Whether one of the app's own screens is what the owner sees now (the press sheet, the console). Android
     * lets an app open another screen, and read the place it was given «רק בזמן השימוש», only then. The app, its
     * services and this bridge are one process: its importance is «foreground» only with a screen on top — with
     * none, the core's foreground service leaves it at «foreground service».
     */
    static boolean inFront() {
        ActivityManager.RunningAppProcessInfo me = new ActivityManager.RunningAppProcessInfo();
        ActivityManager.getMyMemoryState(me);
        return me.importance == ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND;
    }

    /** A number a phone dials: digits, and a leading plus. Never * or # — those are the network's own commands. */
    static boolean dialable(String to) {
        return to != null && to.matches("\\+?[0-9]{2,20}");
    }

    private Answer answer(JSONObject q) throws JSONException {
        String op = q.optString("op");
        switch (op) {
            case "status":
                return status();
            case "net.dns":
                return nameServers();
            case "sms.send":
                return smsSend(q.getString("to"), q.getString("text"));
            case "sms.list":
                return smsList(q.optInt("limit", 20), q.optString("box", "all"));
            case "sms.show":
                return smsShow(q.getString("to"));
            case "call":
                return call(q.getString("to"));
            case "call.end":
                return callEnd();
            case "calls":
                return calls(q.optInt("limit", 20));
            case "apps":
                return apps();
            case "app.open":
                return appOpen(q.getString("package"), q.optBoolean("far"));
            case "app.ask":
                return appAsk(q);
            case "contacts.find":
                return contactsFind(q.getString("q"));
            case "location":
                return location();
            case "remind":
                return remind(q);
            case "reminders":
                return new Answer(ok().put("reminders", Reminders.list(app)), null);
            case "reminder.cancel":
                return Reminders.cancel(app, q.getInt("id"))
                        ? new Answer(ok().put("id", q.getInt("id")).put("cancelled", true), null)
                        : refuse("input", "אין בטלפון תזכורת ממתינה שמספרה " + q.getInt("id"));
            case "navigate":
                return navigate(q);
            case "screen":
            case "screen.read":
            case "tap":
            case "swipe":
            case "type":
            case "key":
                PhoneControl control = PhoneControl.get();
                return control == null ? needs(CONTROL) : control.answer(op, q);
            case "do": {
                // Azaria on the screen (DGO-4493): a few steps, done here one after the other
                PhoneControl hand = PhoneControl.get();
                boolean far = q.optBoolean("far");
                return hand == null ? needs(CONTROL)
                        : Steps.go(hand, s -> s.has("how") ? appAsk(s) : appOpen(s.getString("package"), far), q);
            }
            case "do.stop":
                return Steps.stop();
            default:
                return refuse("input", "אין פעולה כזו: " + op);
        }
    }

    /**
     * The name servers of the network the phone is on now. The core is Go with no libc under it: it would read
     * /etc/resolv.conf, Android has none, and every lookup would go to 127.0.0.1:53 where nothing listens — so
     * the core asks here before each lookup (apps/phone/core/names.go), and a phone that moved from Wi-Fi to the
     * cellular network is answered with that network's servers.
     */
    private Answer nameServers() throws JSONException {
        JSONArray servers = new JSONArray();
        ConnectivityManager cm = app.getSystemService(ConnectivityManager.class);
        Network n = cm == null ? null : cm.getActiveNetwork();
        LinkProperties link = n == null ? null : cm.getLinkProperties(n);
        if (link != null) {
            for (InetAddress a : link.getDnsServers()) servers.put(a.getHostAddress());
        }
        return new Answer(ok().put("servers", servers), null);
    }

    private Answer status() throws JSONException {
        JSONObject o = ok();
        o.put("model", (Build.MANUFACTURER + " " + Build.MODEL).trim());
        o.put("android", Build.VERSION.RELEASE);
        o.put("sdk", Build.VERSION.SDK_INT);
        o.put("app", BuildConfig.VERSION_NAME);
        BatteryManager bm = app.getSystemService(BatteryManager.class);
        if (bm != null) {
            o.put("battery", bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY));
            o.put("charging", bm.isCharging());
        }
        String net = "none";
        boolean metered = false;
        ConnectivityManager cm = app.getSystemService(ConnectivityManager.class);
        Network n = cm == null ? null : cm.getActiveNetwork();
        NetworkCapabilities caps = n == null ? null : cm.getNetworkCapabilities(n);
        if (caps != null) {
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) net = "wifi";
            else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)) net = "cellular";
            else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) net = "ethernet";
            else net = "other";
            metered = cm.isActiveNetworkMetered();
        }
        o.put("network", net);
        o.put("metered", metered);
        boolean telephony = app.getPackageManager().hasSystemFeature(PackageManager.FEATURE_TELEPHONY);
        o.put("telephony", telephony);
        TelephonyManager tm = app.getSystemService(TelephonyManager.class);
        if (telephony && tm != null) {
            o.put("operator", tm.getNetworkOperatorName());
            o.put("sim", tm.getSimState() == TelephonyManager.SIM_STATE_READY);
        }
        o.put("allowed", allowed(app));
        o.put("containers", containers());
        return new Answer(o, null);
    }

    private static final long CONTAINERS_MS = 60_000;
    private JSONObject containers;          // the last answer, and when: the screen asks the status every few seconds
    private long containersAt;

    /**
     * Whether an app that needs a container can run on this very phone, in the phone's own words (DGO-1723): the
     * engine («hardware» — AVF; «emulated» — QEMU, many times slower; «none»), the first of Virt's checks that is not
     * green, whether the machine is here, and the free space it would need. Until now only the phone's own status
     * screen said it, so no office could tell the owner why.
     */
    private synchronized JSONObject containers() throws JSONException {
        long now = android.os.SystemClock.elapsedRealtime();
        if (containers != null && now - containersAt < CONTAINERS_MS) return containers;
        Virt.Choice v = Virt.choose(app);
        JSONObject c = new JSONObject();
        boolean qemu = EngineService.hasQemu(app);
        File dev = new File("/dev/kvm");                               // EngineService's own test: QEMU at the hardware's speed
        boolean kvm = !v.hardware && qemu && dev.canRead() && dev.canWrite();
        c.put("engine", v.hardware || kvm ? "hardware" : qemu ? "emulated" : "none");
        c.put("why", kvm ? "הטלפון פותח ליישום את ‎/dev/kvm" : v.why);
        c.put("grant_missing", v.pairable());
        c.put("installed", EngineService.guest(app).exists());
        c.put("free_gb", app.getFilesDir().getUsableSpace() / 1_000_000_000L);
        containers = c;
        containersAt = now;
        return c;
    }

    // ── messages ───────────────────────────────────────────────────────────────────────────────────

    /**
     * One message, sent and waited for: the radio's own word on every part (sentIntent), thirty seconds at most.
     * Android writes a message an app sends this way into the phone's messages, so the owner's own messages app
     * shows it in its conversation — the phone hides nothing the office did with it.
     */
    private Answer smsSend(String to, String text) throws JSONException {
        if (!granted(Manifest.permission.SEND_SMS)) return needs(SMS);
        if (!dialable(to)) return refuse("input", "המספר אינו מספר טלפון");
        SmsManager sm = Build.VERSION.SDK_INT >= 31 ? app.getSystemService(SmsManager.class) : SmsManager.getDefault();
        if (sm == null) return refuse("unsupported", "בטלפון הזה אין שירות הודעות");
        // with two cards and none chosen Android would ask on the phone's screen, where nobody is looking
        if (SmsManager.getDefaultSmsSubscriptionId() == SubscriptionManager.INVALID_SUBSCRIPTION_ID) {
            return refuse("failed", "אין בטלפון כרטיס SIM שנבחר להודעות: אין כרטיס, או שיש שניים ולא נבחר אחד "
                    + "מהם להודעות בהגדרות הטלפון");
        }
        // at the press sheet the owner taps before anything is sent (Confirm); anywhere else nothing is asked
        Answer no = Confirm.ask(app.getString(R.string.confirm_sms), () -> nameOf(to), to, text);
        if (no != null) return no;
        // the core waits 45 s for this whole answer, from when it asked: the wait for a hand and the owner's tap
        // come off the radio's thirty, so a slow network ends as «pending» here and never as a bridge that did
        // not answer (ten seconds for a hand, thirty for the tap, and three are still left for the radio)
        Long asked = since.get();
        long spent = asked == null ? 0 : SystemClock.elapsedRealtime() - asked;
        long radioMs = Math.max(3_000, Math.min(30_000, 42_000 - spent));
        ArrayList<String> parts = sm.divideMessage(text);
        // a name nobody can guess and no earlier send had: the radio's word on THIS message, and only the radio's
        String action = app.getPackageName() + ".SMS_SENT." + UUID.randomUUID();
        CountDownLatch done = new CountDownLatch(parts.size());
        int[] worst = {Activity.RESULT_OK};
        BroadcastReceiver heard = new BroadcastReceiver() {
            @Override
            public void onReceive(Context c, Intent i) {
                if (getResultCode() != Activity.RESULT_OK) worst[0] = getResultCode();
                done.countDown();
            }
        };
        if (Build.VERSION.SDK_INT >= 33) {
            app.registerReceiver(heard, new IntentFilter(action), Context.RECEIVER_NOT_EXPORTED);
        } else {
            app.registerReceiver(heard, new IntentFilter(action));
        }
        try {
            ArrayList<PendingIntent> sent = new ArrayList<>();
            for (int i = 0; i < parts.size(); i++) {
                sent.add(PendingIntent.getBroadcast(app, i, new Intent(action).setPackage(app.getPackageName()),
                        PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_ONE_SHOT));
            }
            sm.sendMultipartTextMessage(to, null, parts, sent, null);
            boolean all;
            try {
                all = done.await(radioMs, TimeUnit.MILLISECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                all = false;
            }
            // not a failure: the phone holds the message and sends it when it can. Said as what it is, so nobody
            // sends it a second time on a «נכשל» that was never true
            if (!all) {
                return refuse("pending", "ההודעה נמסרה לטלפון, והרשת עוד לא אישרה שנשלחה (" + radioMs / 1000
                        + " שניות). היא עשויה להישלח כשתחזור קליטה: בודקים בהודעות שנשלחו לפני ששולחים שוב.");
            }
            if (worst[0] != Activity.RESULT_OK) {
                Answer a = refuse("failed", "הטלפון לא שלח את ההודעה: " + radio(worst[0]));
                a.json.put("radio", worst[0]);
                return a;
            }
            return new Answer(ok().put("sent", true).put("to", to).put("parts", parts.size()), null);
        } finally {
            app.unregisterReceiver(heard);
        }
    }

    private static String radio(int code) {
        switch (code) {
            case SmsManager.RESULT_ERROR_RADIO_OFF:
                return "הרדיו כבוי (מצב טיסה)";
            case SmsManager.RESULT_ERROR_NO_SERVICE:
                return "אין קליטה";
            case SmsManager.RESULT_ERROR_NULL_PDU:
                return "ההודעה לא נבנתה";
            default:
                return "שגיאה " + code + " של הרדיו";
        }
    }

    private Answer smsList(int limit, String box) throws JSONException {
        if (!granted(Manifest.permission.READ_SMS)) return needs(SMS);
        Uri from = "inbox".equals(box) ? Telephony.Sms.Inbox.CONTENT_URI
                : "sent".equals(box) ? Telephony.Sms.Sent.CONTENT_URI : Telephony.Sms.CONTENT_URI;
        JSONArray rows = new JSONArray();
        try (Cursor c = app.getContentResolver().query(from,
                new String[]{Telephony.Sms.ADDRESS, Telephony.Sms.BODY, Telephony.Sms.DATE, Telephony.Sms.TYPE},
                null, null, Telephony.Sms.DATE + " DESC")) {
            while (c != null && rows.length() < limit && c.moveToNext()) {
                int type = c.getInt(3);
                rows.put(new JSONObject().put("with", c.getString(0)).put("text", c.getString(1))
                        .put("at", c.getLong(2))
                        .put("box", type == Telephony.Sms.MESSAGE_TYPE_INBOX ? "inbox"
                                : type == Telephony.Sms.MESSAGE_TYPE_SENT ? "sent" : "other"));
            }
        }
        return new Answer(ok().put("messages", rows), null);
    }

    // ── calls ──────────────────────────────────────────────────────────────────────────────────────

    /** A call placed through the phone's own dialer (Telecom): its in-call screen comes up as for any call. */
    private Answer call(String to) throws JSONException {
        if (!granted(Manifest.permission.CALL_PHONE, Manifest.permission.READ_PHONE_STATE)) return needs(CALLS);
        if (!dialable(to)) return refuse("input", "המספר אינו מספר טלפון");
        TelecomManager tm = app.getSystemService(TelecomManager.class);
        TelephonyManager phone = app.getSystemService(TelephonyManager.class);
        if (tm == null || phone == null || !app.getPackageManager().hasSystemFeature(PackageManager.FEATURE_TELEPHONY)) {
            return refuse("unsupported", "בטלפון הזה אין שירות שיחות");
        }
        if (phone.getSimState() != TelephonyManager.SIM_STATE_READY) {
            return refuse("failed", "אין בטלפון כרטיס SIM פעיל — אי אפשר לחייג");
        }
        if (tm.isInCall()) return refuse("failed", "הטלפון כבר בשיחה");
        // with two cards and none chosen Android would ask on the phone's screen, where nobody is looking
        if (tm.getDefaultOutgoingPhoneAccount("tel") == null) {
            return refuse("failed", "בטלפון שני כרטיסי SIM ולא נבחר אחד מהם לשיחות בהגדרות הטלפון");
        }
        // at the press sheet the owner taps before anything is dialled (Confirm); anywhere else nothing is asked
        Answer no = Confirm.ask(app.getString(R.string.confirm_call), () -> nameOf(to), to, null);
        if (no != null) return no;
        if (tm.isInCall()) return refuse("failed", "הטלפון כבר בשיחה");   // one may have come in while he was asked
        tm.placeCall(Uri.fromParts("tel", to, null), new Bundle());
        // placeCall says nothing, whatever happened: «מחייג» is said only once the phone holds a call
        for (int i = 0; i < 30 && !tm.isInCall(); i++) {
            try {
                Thread.sleep(100);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                break;
            }
        }
        if (!tm.isInCall()) {
            return refuse("failed", "הטלפון לא התחיל לחייג בתוך 3 שניות (אין קליטה, מצב טיסה, או שהוא שואל משהו על המסך)");
        }
        return new Answer(ok().put("calling", to), null);
    }

    @SuppressWarnings("deprecation")   // endCall: the one way to end a call for an app that is not the dialer
    private Answer callEnd() throws JSONException {
        if (Build.VERSION.SDK_INT < 28) return refuse("unsupported", "ניתוק שיחה דורש אנדרואיד 9 ומעלה");
        if (!granted(Manifest.permission.ANSWER_PHONE_CALLS)) return needs(CALLS);
        TelecomManager tm = app.getSystemService(TelecomManager.class);
        if (tm == null) return refuse("unsupported", "בטלפון הזה אין שירות שיחות");
        return new Answer(ok().put("ended", tm.endCall()), null);
    }

    private Answer calls(int limit) throws JSONException {
        if (!granted(Manifest.permission.READ_CALL_LOG)) return needs(CALLS);
        JSONArray rows = new JSONArray();
        try (Cursor c = app.getContentResolver().query(CallLog.Calls.CONTENT_URI,
                new String[]{CallLog.Calls.NUMBER, CallLog.Calls.TYPE, CallLog.Calls.DATE, CallLog.Calls.DURATION},
                null, null, CallLog.Calls.DATE + " DESC")) {
            while (c != null && rows.length() < limit && c.moveToNext()) {
                int type = c.getInt(1);
                rows.put(new JSONObject().put("with", c.getString(0)).put("at", c.getLong(2)).put("seconds", c.getLong(3))
                        .put("kind", type == CallLog.Calls.OUTGOING_TYPE ? "out"
                                : type == CallLog.Calls.INCOMING_TYPE ? "in"
                                : type == CallLog.Calls.MISSED_TYPE ? "missed" : "other"));
            }
        }
        return new Answer(ok().put("calls", rows), null);
    }

    // ── apps ───────────────────────────────────────────────────────────────────────────────────────

    /** The apps a person can open: every launcher entry, one a package, by name. */
    private Answer apps() throws JSONException {
        PackageManager pm = app.getPackageManager();
        List<ResolveInfo> found = pm.queryIntentActivities(
                new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0);
        List<String[]> rows = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        for (ResolveInfo r : found) {
            String pkg = r.activityInfo.packageName;
            if (seen.add(pkg)) rows.add(new String[]{String.valueOf(r.loadLabel(pm)), pkg});
        }
        Collections.sort(rows, (a, b) -> a[0].compareToIgnoreCase(b[0]));
        JSONArray out = new JSONArray();
        for (String[] r : rows) out.put(new JSONObject().put("name", r[0]).put("package", r[1]));
        return new Answer(ok().put("apps", out), null);
    }

    /**
     * A screen of another app, started — the one way every such start goes (an app, a conversation, a
     * navigation). Android 10+ lets an app start another's screen only when it holds the accessibility service
     * or is itself what is on the screen; so with «שליטה בטלפון» off and none of the app's screens in front this
     * answers that, instead of a start Android would silently drop. At Azaria's press sheet the app IS in front,
     * and nothing more is needed. Null: started.
     */
    private Answer start(Intent screen) {
        screen.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        PhoneControl control = PhoneControl.get();
        if (control == null && Build.VERSION.SDK_INT >= 29 && !inFront()) return needs(CONTROL);
        (control != null ? control : app).startActivity(screen);
        return null;
    }

    /** An app, opened ({@link #start}). */
    private Answer appOpen(String pkg, boolean far) throws JSONException {
        // an office acting from afar does not open the office that lives in the phone (PhoneControl.ownScreen)
        if (far && app.getPackageName().equals(pkg)) return refuse("permission", PhoneControl.OWN);
        Intent launch = app.getPackageManager().getLaunchIntentForPackage(pkg);
        if (launch == null) return refuse("failed", "אין בטלפון יישום בשם " + pkg + " שאפשר לפתוח");
        Answer no = start(launch);
        return no != null ? no : new Answer(ok().put("opened", pkg), null);
    }

    /**
     * One act asked of an app through its own door (DGO-4433; the acts are the core's table, apps/phone/core/use.go):
     * an address it opens, Android's «play from search», or the app's search. Addressed to its package, so no
     * chooser asks which app, and started as every screen is ({@link #start}).
     */
    private Answer appAsk(JSONObject q) throws JSONException {
        String pkg = q.getString("package"), how = q.getString("how");
        if ("media".equals(how)) return mediaKey(q.getString("key"));
        Intent go;
        switch (how) {
            case "view":
                go = new Intent(Intent.ACTION_VIEW, Uri.parse(q.getString("uri")));
                break;
            case "play":
                go = new Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH)
                        .putExtra(MediaStore.EXTRA_MEDIA_FOCUS, "vnd.android.cursor.item/*")
                        .putExtra(SearchManager.QUERY, q.getString("q"));
                break;
            case "search":
                go = new Intent(Intent.ACTION_SEARCH).putExtra(SearchManager.QUERY, q.getString("q"));
                break;
            default:
                return refuse("input", "אין פעולה כזו: " + how);
        }
        Answer no;
        try {
            no = start(go.setPackage(pkg));
        } catch (ActivityNotFoundException e) {
            return refuse("failed", "היישום " + pkg + " לא מותקן בטלפון, או שאינו מקבל את הבקשה הזו");
        }
        return no != null ? no : new Answer(ok().put("asked", pkg), null);
    }

    /**
     * A player's key, as the button on a headset sends it: Android hands it to whatever plays now, or played last.
     * No permission and no screen. With nothing playing, «pause» and the like have nobody to hear them, and are refused
     * rather than answered as done.
     */
    private Answer mediaKey(String key) throws JSONException {
        AudioManager audio = (AudioManager) app.getSystemService(Context.AUDIO_SERVICE);
        int code;
        switch (key) {
            case "pause": code = KeyEvent.KEYCODE_MEDIA_PAUSE; break;
            case "play": code = KeyEvent.KEYCODE_MEDIA_PLAY; break;
            case "next": code = KeyEvent.KEYCODE_MEDIA_NEXT; break;
            case "previous": code = KeyEvent.KEYCODE_MEDIA_PREVIOUS; break;
            default: return refuse("input", "אין מקש כזה: " + key);
        }
        if (audio == null || (code != KeyEvent.KEYCODE_MEDIA_PLAY && !audio.isMusicActive())) {
            return refuse("failed", "שום דבר לא מתנגן עכשיו בטלפון");
        }
        audio.dispatchMediaKeyEvent(new KeyEvent(KeyEvent.ACTION_DOWN, code));
        audio.dispatchMediaKeyEvent(new KeyEvent(KeyEvent.ACTION_UP, code));
        // «go on» has somebody to hear it only if a player is still there: said done when something is heard to play
        for (int i = 0; code == KeyEvent.KEYCODE_MEDIA_PLAY && !audio.isMusicActive(); i++) {
            if (i == 15) return refuse("failed", "אין בטלפון נגן שממשיך מהמקום שבו נעצר");
            SystemClock.sleep(100);
        }
        return new Answer(ok().put("asked", key), null);
    }

    /**
     * The conversation with one number, opened in the phone's own messages app — whichever one this phone has —
     * so a picture of the screen shows a message where a person would look for it ({@link #start}).
     */
    private Answer smsShow(String to) throws JSONException {
        Answer no;
        try {
            no = start(new Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:" + Uri.encode(to))));
        } catch (ActivityNotFoundException e) {
            return refuse("failed", "אין בטלפון יישום הודעות שאפשר לפתוח");
        }
        return no != null ? no : new Answer(ok().put("showing", to), null);
    }

    /**
     * The phone's navigation app, opened on a destination: a place as a person says it («היכל מנורה מבטחים») or
     * a point (lat, lon). A {@code geo:} address is every maps app's own — Google Maps, Waze, whichever this
     * phone opens them with; with several and none chosen, Android asks the owner which, once ({@code choose}).
     * Started as every screen is ({@link #start}).
     */
    private Answer navigate(JSONObject q) throws JSONException {
        // a point as plain digits: Java writes 0.0005 as «5.0E-4», which is no address
        String to = q.has("lat") ? BigDecimal.valueOf(q.getDouble("lat")).toPlainString() + ","
                + BigDecimal.valueOf(q.getDouble("lon")).toPlainString() : q.getString("to");
        Intent go = new Intent(Intent.ACTION_VIEW,
                Uri.parse(q.has("lat") ? "geo:" + to + "?q=" + to : "geo:0,0?q=" + Uri.encode(to)));
        ResolveInfo with = app.getPackageManager().resolveActivity(go, PackageManager.MATCH_DEFAULT_ONLY);
        if (with == null || with.activityInfo == null) {
            return refuse("failed", "אין בטלפון יישום ניווט או מפות שאפשר לפתוח");
        }
        Answer no;
        try {
            no = start(go);
        } catch (ActivityNotFoundException e) {
            return refuse("failed", "אין בטלפון יישום ניווט או מפות שאפשר לפתוח");
        }
        if (no != null) return no;
        JSONObject o = ok().put("to", to);
        // the system's own chooser («android», or a maker's resolver): several maps apps, and the owner has not
        // said which
        String screen = String.valueOf(with.activityInfo.name);
        if ("android".equals(with.activityInfo.packageName) || screen.endsWith("ResolverActivity")
                || screen.endsWith("ChooserActivity")) o.put("choose", true);
        else o.put("opened", with.activityInfo.packageName);
        return new Answer(o, null);
    }

    // ── contacts ───────────────────────────────────────────────────────────────────────────────────

    /** How many contacts one answer names: more than that is not «which one?», it is a name too short. */
    private static final int CONTACTS_MOST = 5;

    /**
     * The owner's contacts whose name holds what was asked, each with a number: the one named exactly so first,
     * then the names that start with it, then the rest — five at most ({@code more} when there were others). A
     * contact with two numbers is two rows, told apart by their label («נייד», «בית»). Nothing is guessed here
     * and nothing is dialled: whoever asked reads the rows and, with more than one, asks the owner which.
     */
    private Answer contactsFind(String q) throws JSONException {
        if (!granted(Manifest.permission.READ_CONTACTS)) return needs(CONTACTS);
        String name = ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME;
        // the words as written: a % or a _ in a name is itself, not «anything»
        String like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%";
        List<String[]> found = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        try (Cursor c = app.getContentResolver().query(ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                new String[]{name, ContactsContract.CommonDataKinds.Phone.NUMBER,
                        ContactsContract.CommonDataKinds.Phone.TYPE, ContactsContract.CommonDataKinds.Phone.LABEL},
                name + " LIKE ? ESCAPE '\\'", new String[]{like}, name)) {
            while (c != null && found.size() < 200 && c.moveToNext()) {
                String who = c.getString(0), number = c.getString(1);
                if (who == null || number == null) continue;
                // as a person wrote it → as it is dialled: no spaces, dashes, dots, slashes, brackets or direction marks
                number = number.replaceAll("[\\s\\-()./\\u00a0\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]", "");
                if (number.isEmpty() || !seen.add(who + "\n" + number)) continue;   // one contact in two accounts
                CharSequence label = ContactsContract.CommonDataKinds.Phone.getTypeLabel(
                        app.getResources(), c.getInt(2), c.getString(3));
                found.add(new String[]{who, number, label == null ? "" : label.toString()});
            }
        }
        String asked = q.toLowerCase();
        Collections.sort(found, (a, b) -> {
            int by = Integer.compare(rank(a[0], asked), rank(b[0], asked));
            return by != 0 ? by : a[0].compareToIgnoreCase(b[0]);
        });
        JSONArray rows = new JSONArray();
        for (String[] r : found.subList(0, Math.min(found.size(), CONTACTS_MOST))) {
            JSONObject row = new JSONObject().put("name", r[0]).put("number", r[1]);
            if (!r[2].isEmpty()) row.put("label", r[2]);
            rows.put(row);
        }
        JSONObject o = ok().put("contacts", rows);
        if (found.size() > CONTACTS_MOST) o.put("more", true);
        return new Answer(o, null);
    }

    /** How near a contact's name is to what was asked: itself, starting with it, holding it. */
    private static int rank(String name, String asked) {
        String n = name.trim().toLowerCase();
        return n.equals(asked) ? 0 : n.startsWith(asked) ? 1 : 2;
    }

    /** Whose number this is, as the owner's contacts name it — for the confirm he reads — or null. */
    private String nameOf(String number) {
        if (!granted(Manifest.permission.READ_CONTACTS)) return null;
        try (Cursor c = app.getContentResolver().query(
                Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(number)),
                new String[]{ContactsContract.PhoneLookup.DISPLAY_NAME}, null, null, null)) {
            return c != null && c.moveToFirst() ? c.getString(0) : null;
        } catch (RuntimeException e) {
            return null;      // a phone whose contacts do not answer: the number alone is shown
        }
    }

    // ── the phone's place ──────────────────────────────────────────────────────────────────────────

    /** A place the phone knew this recently is where it is now; an older one is asked anew. */
    private static final long FRESH_MS = 2 * 60 * 1000;
    /** How long a new fix is waited for. */
    private static final long FIX_MS = 20_000;

    /**
     * Where the phone is now: lat, lon, how exact (metres) and when it was measured. Android's own location
     * service, with no Google library under it: the fused provider where the phone has one (12+), the network's
     * and the satellites'. A place measured in the last two minutes is the answer; otherwise a new one is asked
     * of every provider at once and the first to answer wins, twenty seconds at most. When none comes — indoors,
     * no reception — the last place the phone knew is given, marked {@code stale} with its own time, never
     * passed off as now.
     */
    private Answer location() throws JSONException {
        boolean fine = granted(Manifest.permission.ACCESS_FINE_LOCATION);
        if (!located(app)) return needs(LOCATION);
        // given «רק בזמן השימוש»: Android answers only while one of the app's screens is in front (always())
        if (!always(app) && !inFront()) {
            Answer half = refuse("permission", "הבעלים אישר ללשכה את המיקום של הטלפון רק כשהיישום פתוח על המסך. "
                    + "כדי שהלשכה תדע איפה הטלפון גם אחרת, בוחרים «כל הזמן» בשורה «מיקום» שבמסך «הטלפון» שבמכשיר.");
            half.json.put("needs", LOCATION);
            return half;
        }
        LocationManager lm = app.getSystemService(LocationManager.class);
        if (lm == null) return refuse("unsupported", "בטלפון הזה אין שירות מיקום");
        if (Build.VERSION.SDK_INT >= 28 && !lm.isLocationEnabled()) {
            return refuse("failed", "המיקום כבוי בטלפון. מדליקים אותו בהגדרות הטלפון ← מיקום.");
        }
        List<String> providers = new ArrayList<>();
        List<String> has = lm.getAllProviders();
        for (String p : new String[]{"fused", LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER}) {
            // the satellites answer only to an exact permission; «about where» has the other two
            if ((fine || !LocationManager.GPS_PROVIDER.equals(p)) && has.contains(p) && lm.isProviderEnabled(p)) {
                providers.add(p);
            }
        }
        if (providers.isEmpty()) return refuse("failed", "אין בטלפון מקור מיקום פעיל (GPS או רשת).");
        Location best = null;
        for (String p : providers) {
            Location l = lm.getLastKnownLocation(p);
            if (l != null && (best == null || age(l) < age(best))) best = l;
        }
        if (best == null || age(best) > FRESH_MS) {
            // one look at a time, and its answer serves whoever asked meanwhile: eight askers indoors would
            // otherwise hold every hand of the bridge for twenty seconds each, and a call would find none
            Location now;
            synchronized (fixing) {
                if (SystemClock.elapsedRealtime() - fixedAt > FIX_MS || fixedAt == 0) {
                    fixed = fix(lm, providers);
                    fixedAt = SystemClock.elapsedRealtime();
                }
                now = fixed;
            }
            if (now != null) best = now;
        }
        if (best == null) {
            return refuse("failed", "הטלפון לא מצא את מקומו בתוך 20 שניות (בתוך בניין, או בלי קליטה). מנסים שוב "
                    + "ליד חלון או בחוץ.");
        }
        // «at» is the phone's own clock less the fix's age: a satellite's clock and the phone's may differ
        JSONObject o = ok().put("lat", best.getLatitude()).put("lon", best.getLongitude())
                .put("at", System.currentTimeMillis() - age(best));
        if (best.hasAccuracy()) o.put("accuracy_m", Math.round(best.getAccuracy()));
        if (age(best) > FRESH_MS) o.put("stale", true);
        return new Answer(o, null);
    }

    /** How long ago a place was measured, by the phone's running clock — the one clock both readings share. */
    private static long age(Location l) {
        return Math.max(0, (SystemClock.elapsedRealtimeNanos() - l.getElapsedRealtimeNanos()) / 1_000_000);
    }

    /** One new fix, asked of every provider at once: the first that answers, or null after FIX_MS. */
    @SuppressWarnings("deprecation")   // requestSingleUpdate: the one way to ask for one fix before Android 11
    private final Object fixing = new Object();
    private Location fixed;              // what the last look found (null: nothing), and when it ended
    private long fixedAt;

    private Location fix(LocationManager lm, List<String> providers) {
        CountDownLatch done = new CountDownLatch(1);
        Location[] got = {null};
        List<CancellationSignal> stops = new ArrayList<>();   // one per provider: a signal holds one request
        AtomicInteger asked = new AtomicInteger(providers.size());
        LocationListener heard = new LocationListener() {
            @Override
            public void onLocationChanged(Location l) {
                if (l == null) {         // Android 11+: this provider gave up — and when all have, so does the wait
                    if (asked.decrementAndGet() <= 0) done.countDown();
                    return;
                }
                synchronized (got) {
                    if (got[0] == null) got[0] = l;
                }
                done.countDown();
            }

            @Override
            public void onStatusChanged(String provider, int status, Bundle extras) {
            }

            @Override
            public void onProviderEnabled(String provider) {
            }

            @Override
            public void onProviderDisabled(String provider) {
            }
        };
        try {
            for (String p : providers) {
                // answered on the thread Android calls on: the bridge's own hands may all be waiting, as this one is
                if (Build.VERSION.SDK_INT >= 30) {
                    CancellationSignal stop = new CancellationSignal();
                    stops.add(stop);
                    lm.getCurrentLocation(p, stop, Runnable::run, heard::onLocationChanged);
                } else {
                    lm.requestSingleUpdate(p, heard, Looper.getMainLooper());
                }
            }
            done.await(FIX_MS, TimeUnit.MILLISECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } finally {
            for (CancellationSignal stop : stops) stop.cancel();
            if (Build.VERSION.SDK_INT < 30) lm.removeUpdates(heard);
        }
        synchronized (got) {
            return got[0];
        }
    }

    // ── reminders ──────────────────────────────────────────────────────────────────────────────────

    /** A reminder, set ({@link Reminders}): its number, its moment, and that moment as the owner's clock reads it. */
    private Answer remind(JSONObject q) throws JSONException {
        if (!Reminders.given(app)) return needs(REMINDERS);
        long at = q.has("local") ? Reminders.local(q.getString("local")) : q.getLong("at");
        if (at < 0) return refuse("input", "השעה של התזכורת אינה שעה או תאריך שהטלפון מכיר");
        if (!Reminders.settable(at)) return refuse("input", "השעה של התזכורת כבר עברה, או רחוקה יותר משנה");
        JSONObject made = Reminders.add(app, at, q.getString("text"));
        if (made == null) {
            return refuse("failed", "כבר ממתינות בטלפון " + Reminders.MAX + " תזכורות. מבטלים אחת לפני שמוסיפים.");
        }
        return new Answer(made.put("ok", true), null);
    }
}
