package il.co.digitaloffice.app;

import android.Manifest;
import android.app.Activity;
import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.database.Cursor;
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
import android.os.SystemClock;
import android.provider.CallLog;
import android.provider.Telephony;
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

/**
 * «הטלפון» (DGO-3686): the phone itself, given to its office. The office's core (libdgo.so, a child process
 * built without cgo) answers /a/phone/ — who may ask, what was asked, the log — but it holds no Android
 * permission and can touch nothing of the device. This is the one thing only the app can be: a socket in the
 * core's own directory (files/run, the app's alone — whatever connects is this app) where the core asks one
 * thing a connection, a line of JSON, and gets a line back (packaging/dgo/internal/phone):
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
 */
final class Phone implements Closeable {

    /** The socket's name in the core's directory (phone.Socket). */
    static final String SOCKET = "phone.sock";

    /** What the owner gives, as the core and the screen name it. */
    static final String SMS = "sms", CALLS = "calls", CONTROL = "control";
    static final String[] SMS_PERMISSIONS = {Manifest.permission.SEND_SMS, Manifest.permission.READ_SMS};
    static final String[] CALL_PERMISSIONS = {Manifest.permission.CALL_PHONE, Manifest.permission.READ_CALL_LOG,
            Manifest.permission.ANSWER_PHONE_CALLS, Manifest.permission.READ_PHONE_STATE};

    private final Context app;
    private final File path;
    private final LocalSocket bound;
    private final LocalServerSocket server;
    private final ExecutorService pool = Executors.newFixedThreadPool(4, r -> {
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
        return o;
    }

    static boolean has(Context c, String... permissions) {
        for (String p : permissions) {
            if (c.checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) return false;
        }
        return true;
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
            case "screen":
            case "screen.read":
            case "tap":
            case "swipe":
            case "type":
            case "key":
                PhoneControl control = PhoneControl.get();
                return control == null ? needs(CONTROL) : control.answer(op, q);
            default:
                return refuse("input", "אין פעולה כזו: " + op);
        }
    }

    /**
     * The name servers of the network the phone is on now. The core is Go with no libc under it: it would read
     * /etc/resolv.conf, Android has none, and every lookup would go to 127.0.0.1:53 where nothing listens — so
     * the core asks here before each lookup (internal/phone/names.go), and a phone that moved from Wi-Fi to the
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
        return new Answer(o, null);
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
                all = done.await(30, TimeUnit.SECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                all = false;
            }
            // not a failure: the phone holds the message and sends it when it can. Said as what it is, so nobody
            // sends it a second time on a «נכשל» that was never true
            if (!all) {
                return refuse("pending", "ההודעה נמסרה לטלפון, והרשת עוד לא אישרה שנשלחה (30 שניות). היא עשויה "
                        + "להישלח כשתחזור קליטה: בודקים בהודעות שנשלחו לפני ששולחים שוב.");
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
     * An app, opened. Android lets an app that is not on screen start another's screen only when it holds the
     * accessibility service (or is itself in front); so with «שליטה בטלפון» off this answers that, instead of a
     * start Android would silently drop.
     */
    private Answer appOpen(String pkg, boolean far) throws JSONException {
        // an office acting from afar does not open the office that lives in the phone (PhoneControl.ownScreen)
        if (far && app.getPackageName().equals(pkg)) return refuse("permission", PhoneControl.OWN);
        Intent launch = app.getPackageManager().getLaunchIntentForPackage(pkg);
        if (launch == null) return refuse("failed", "אין בטלפון יישום בשם " + pkg + " שאפשר לפתוח");
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        PhoneControl control = PhoneControl.get();
        if (control == null && Build.VERSION.SDK_INT >= 29) return needs(CONTROL);
        (control != null ? control : app).startActivity(launch);
        return new Answer(ok().put("opened", pkg), null);
    }

    /**
     * The conversation with one number, opened in the phone's own messages app — whichever one this phone has —
     * so a picture of the screen shows a message where a person would look for it. It is a screen started from
     * behind, so it needs «שליטה בטלפון» as opening an app does.
     */
    private Answer smsShow(String to) throws JSONException {
        Intent show = new Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:" + Uri.encode(to)))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        PhoneControl control = PhoneControl.get();
        if (control == null && Build.VERSION.SDK_INT >= 29) return needs(CONTROL);
        try {
            (control != null ? control : app).startActivity(show);
        } catch (ActivityNotFoundException e) {
            return refuse("failed", "אין בטלפון יישום הודעות שאפשר לפתוח");
        }
        return new Answer(ok().put("showing", to), null);
    }
}
