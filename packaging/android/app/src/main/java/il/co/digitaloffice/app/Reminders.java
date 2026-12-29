package il.co.digitaloffice.app;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * «תזכורות» (DGO-4374; the owner's «היי עזריה תזכיר לי לקנות חלב»): a reminder that rings ON THE PHONE at its time —
 * with no network, with the DGO's core stopped, after the phone restarted. The DGO only asks for it (Phone, op
 * {@code remind}); from then on it is the phone's own: a line in the app's own file, an alarm of Android's, and a
 * notification on the channel «תזכורות».
 *
 * <p>The file is the truth, the alarm its echo: Android forgets every alarm when the phone restarts and when the
 * app is updated, so {@link #rearm} sets them again from the file ({@link Boot}, and whenever the bridge opens),
 * and one whose time passed while the phone was off rings then, saying when it was for.
 *
 * <p>The alarm is exact. A reminder is the use Android names for USE_EXACT_ALARM (33+: held from the install, with
 * nothing for the owner to find in the settings); 31 and 32 give SCHEDULE_EXACT_ALARM by default, and where it was
 * taken back the alarm is set all the same, inexact, and the answer says so ({@code exact: false}).
 *
 * <p>What the owner gives, on «הטלפון», is the notification: without it the alarm would fire and show nothing.
 */
final class Reminders {

    private Reminders() {
    }

    static final String CHANNEL = "reminders";
    /** How many may wait at once: a loop that sets them never fills the phone. */
    static final int MAX = 100;
    private static final String FILE = "reminders.json", ID = "id";
    private static final String RING = "il.co.digitaloffice.app.REMIND";
    private static final int NOTE = 7000;                 // a reminder's notification is NOTE + its id
    private static final long YEAR_MS = 366L * 24 * 60 * 60 * 1000;

    /** Whether a reminder can be shown: the app's notifications are on, and this channel's too. */
    static boolean given(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null || !nm.areNotificationsEnabled()) return false;
        NotificationChannel ch = nm.getNotificationChannel(CHANNEL);
        return ch == null || ch.getImportance() != NotificationManager.IMPORTANCE_NONE;
    }

    /**
     * A time of day as the owner's clock says it — «18:30» (today, or tomorrow once it has passed) or
     * «2026-12-28T09:00» — as its moment, or -1 for what is neither. Resolved here and not in the core: the core
     * is Go with no zone file under it on Android, and would read both as UTC.
     */
    static long local(String said) {
        try {
            ZoneId zone = ZoneId.systemDefault();
            if (said.length() == 5) {
                ZonedDateTime at = ZonedDateTime.now(zone).with(LocalTime.parse(said)).withSecond(0).withNano(0);
                if (!at.toInstant().isAfter(Instant.now())) at = at.plusDays(1);
                return at.toInstant().toEpochMilli();
            }
            return LocalDateTime.parse(said).atZone(zone).toInstant().toEpochMilli();
        } catch (DateTimeParseException e) {
            return -1;
        }
    }

    /** Whether a reminder may be set for then: not in the past (a minute's grace), not further than a year. */
    static boolean settable(long at) {
        long now = System.currentTimeMillis();
        return at >= now - 60_000 && at <= now + YEAR_MS;
    }

    /** A moment as the owner reads it on this phone: «27/12 14:05», with the year when it is not this one. */
    static String when(long at) {
        ZonedDateTime t = Instant.ofEpochMilli(at).atZone(ZoneId.systemDefault());
        boolean thisYear = t.getYear() == ZonedDateTime.now(t.getZone()).getYear();
        return t.format(DateTimeFormatter.ofPattern(thisYear ? "dd/MM HH:mm" : "dd/MM/yyyy HH:mm"));
    }

    /** One more reminder, kept and armed: its row (id, at, when, text, exact) — or null when MAX already wait. */
    static synchronized JSONObject add(Context c, long at, String text) throws JSONException {
        JSONObject all = read(c);
        JSONArray items = all.getJSONArray("items");
        if (items.length() >= MAX) return null;
        int id = all.optInt("next", 1);
        items.put(new JSONObject().put(ID, id).put("at", at).put("text", text));
        all.put("next", id + 1);
        write(c, all);
        try {
            return row(id, at, text).put("exact", arm(c, id, at));
        } catch (RuntimeException e) {
            take(c, id);                 // Android refused the alarm: a line that would never ring is not kept
            throw e;
        }
    }

    /** The reminders that have not rung yet, the soonest first. */
    static synchronized JSONArray list(Context c) throws JSONException {
        JSONArray items = read(c).getJSONArray("items");
        List<JSONObject> rows = new ArrayList<>();
        for (int i = 0; i < items.length(); i++) rows.add(items.getJSONObject(i));
        Collections.sort(rows, (a, b) -> Long.compare(a.optLong("at"), b.optLong("at")));
        JSONArray out = new JSONArray();
        for (JSONObject r : rows) out.put(row(r.getInt(ID), r.getLong("at"), r.getString("text")));
        return out;
    }

    /** One reminder, taken back before it rang: false when none waits under that number. */
    static synchronized boolean cancel(Context c, int id) throws JSONException {
        if (take(c, id) == null) return false;
        AlarmManager am = c.getSystemService(AlarmManager.class);
        if (am != null) am.cancel(ring(c, id));
        return true;
    }

    /**
     * Every waiting reminder armed again from the file — after the phone restarted, after the app was updated,
     * and whenever the bridge opens (an app its owner force-stopped lost its alarms too). One whose time has
     * passed rings now.
     */
    static synchronized void rearm(Context c) {
        try {
            JSONArray items = read(c).getJSONArray("items");
            long now = System.currentTimeMillis();
            for (int i = 0; i < items.length(); i++) {
                JSONObject r = items.getJSONObject(i);
                if (r.getLong("at") <= now) rung(c, r.getInt(ID));
                else arm(c, r.getInt(ID), r.getLong("at"));
            }
        } catch (JSONException | RuntimeException e) {
            // a file that does not read, a phone that refuses the alarm: nothing to arm, and the core still runs
        }
    }

    /**
     * Its time came: the reminder is shown, and only then leaves the file. One that cannot be shown — the owner
     * turned the app's notifications off — stays, and rings (late, saying when it was for) the next time the bridge
     * opens with them on: a reminder is never dropped in silence. An alarm that rings for a line whose time has not
     * come (a number given again after the file was started anew) is set to that line's time instead.
     */
    private static synchronized void rung(Context c, int id) throws JSONException {
        JSONArray items = read(c).getJSONArray("items");
        for (int i = 0; i < items.length(); i++) {
            JSONObject r = items.getJSONObject(i);
            if (r.optInt(ID) != id) continue;
            long at = r.getLong("at");
            if (at > System.currentTimeMillis() + 60_000) {
                arm(c, id, at);
                return;
            }
            if (!given(c) || !show(c, id, at, r.getString("text"))) return;
            take(c, id);
            return;
        }
    }

    /** Android's alarm, at the reminder's time: here the reminder rings (the manifest names it, not exported). */
    public static final class Ring extends BroadcastReceiver {
        @Override
        public void onReceive(Context c, Intent intent) {
            if (intent == null || !RING.equals(intent.getAction())) return;
            try {
                rung(c.getApplicationContext(), intent.getIntExtra(ID, 0));
            } catch (JSONException | RuntimeException e) {
                // a reminder whose line does not read: there is nothing true to show
            }
        }
    }

    // ── the alarm and the notification ──────────────────────────────────────────────────────────────

    private static PendingIntent ring(Context c, int id) {
        // the words stay in the app's file: the alarm carries the number alone
        return PendingIntent.getBroadcast(c, id, new Intent(c, Ring.class).setAction(RING).putExtra(ID, id),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    /** Sets the alarm, awake or asleep; true when Android lets it be exact. */
    private static boolean arm(Context c, int id, long at) {
        AlarmManager am = c.getSystemService(AlarmManager.class);
        if (am == null) return false;
        boolean exact = Build.VERSION.SDK_INT < 31 || am.canScheduleExactAlarms();
        if (exact) am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, ring(c, id));
        else am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, ring(c, id));
        return exact;
    }

    /** The reminder as a notification; false when the phone has nowhere to show one. */
    private static boolean show(Context c, int id, long at, String text) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null) return false;
        if (nm.getNotificationChannel(CHANNEL) == null) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, c.getString(R.string.remind_channel),
                    NotificationManager.IMPORTANCE_HIGH);     // it rings, and comes down over what is on the screen
            ch.setDescription(c.getString(R.string.remind_channel_desc));
            ch.enableVibration(true);
            nm.createNotificationChannel(ch);
        }
        // a reminder that rings more than a minute late (the phone was off) says when it was for
        boolean late = System.currentTimeMillis() - at > 60_000;
        PendingIntent open = PendingIntent.getActivity(c, 0,
                new Intent(c, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE);
        nm.notify(NOTE + id, new Notification.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.ic_launcher_foreground)
                .setContentTitle(c.getString(late ? R.string.remind_title_late : R.string.remind_title, when(at)))
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setCategory(Notification.CATEGORY_REMINDER)
                .setWhen(at).setShowWhen(true)
                .setContentIntent(open)
                .setAutoCancel(true)
                .build());
        return true;
    }

    // ── the file ────────────────────────────────────────────────────────────────────────────────────

    private static JSONObject row(int id, long at, String text) throws JSONException {
        return new JSONObject().put(ID, id).put("at", at).put("when", when(at)).put("text", text);
    }

    /** Removes one reminder from the file and gives it back, or null when it is not there. */
    private static JSONObject take(Context c, int id) throws JSONException {
        JSONObject all = read(c);
        JSONArray items = all.getJSONArray("items"), kept = new JSONArray();
        JSONObject found = null;
        for (int i = 0; i < items.length(); i++) {
            JSONObject r = items.getJSONObject(i);
            if (found == null && r.optInt(ID) == id) found = r;
            else kept.put(r);
        }
        if (found == null) return null;
        all.put("items", kept);
        write(c, all);
        return found;
    }

    private static File file(Context c) {
        return new File(c.getFilesDir(), FILE);
    }

    private static JSONObject read(Context c) throws JSONException {
        File f = file(c);
        JSONObject all = null;
        if (f.isFile()) {
            try {
                all = new JSONObject(new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8));
            } catch (IOException e) {
                // a read that failed this once is not an empty file: started anew, the next write would drop
                // every waiting reminder
                throw new IllegalStateException("התזכורות לא נקראו בטלפון: " + e.getMessage());
            } catch (JSONException e) {
                // a file cut mid-write cannot happen (write renames a whole one into place); one that does not
                // parse is started anew rather than refusing every reminder from now on
            }
        }
        if (all == null) all = new JSONObject();
        if (all.optJSONArray("items") == null) all.put("items", new JSONArray());
        return all;
    }

    /** The whole file, written beside itself and moved into place: never half a file. */
    private static void write(Context c, JSONObject all) {
        File f = file(c), next = new File(f.getPath() + ".next");
        try (FileOutputStream out = new FileOutputStream(next)) {
            out.write(all.toString().getBytes(StandardCharsets.UTF_8));
            out.getFD().sync();
        } catch (IOException e) {
            throw new IllegalStateException("התזכורות לא נשמרו בטלפון: " + e.getMessage());
        }
        if (!next.renameTo(f)) throw new IllegalStateException("התזכורות לא נשמרו בטלפון");
    }
}
