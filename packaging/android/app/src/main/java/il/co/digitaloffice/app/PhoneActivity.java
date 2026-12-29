package il.co.digitaloffice.app;

import android.Manifest;
import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsetsController;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/**
 * «הטלפון» on the phone itself (DGO-3686): what the owner gives his office of this device — its messages, its
 * calls, its operation (the accessibility service, «שליטה בטלפון»), and what Azaria at a press needs of it
 * (DGO-4374): his contacts, the phone's place, reminders — a row each, saying in a line what
 * giving it means, whether it is given, and one button. Android asks him itself for each (its own dialog, its
 * own settings screen): nothing is given here that the system did not show him. What he gives the office uses
 * for whoever he lets use the office (its apps' sign-in, the herd he joined); taking it back is the same row
 * («הגדרות»), or the system's settings.
 *
 * <p>Below them, «עזריה בקול» (DGO-4180): whether Azaria is the phone's assistant (and the system's page that makes
 * him one), the «היי עזריה» switch with what it cost on this phone, and the owner's own takes of the phrase.
 *
 * <p>A page of the office reaches it as dgo://phone, as it reaches the status screen as dgo://status.
 */
public class PhoneActivity extends Activity {

    private static final int ASK_SMS = 1, ASK_CALLS = 2, ASK_WAKE = 3, ASK_OWN = 4;
    private static final int ASK_CONTACTS = 5, ASK_PLACE = 6, ASK_ALWAYS = 7, ASK_NOTIFY = 8;

    private LinearLayout content;
    private long askedAt;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        content.setPadding(dp(16), dp(14), dp(16), dp(16));
        ScrollView scroll = new ScrollView(this);
        scroll.addView(content);
        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(getColor(R.color.bg));
        frame.addView(scroll);
        Edges.pad(frame);
        setContentView(frame);
        // this screen's ground is light: the clock and the battery are drawn dark on it (they were white on it)
        if (Build.VERSION.SDK_INT >= 30 && getWindow().getInsetsController() != null) {
            int dark = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            getWindow().getInsetsController().setSystemBarsAppearance(dark, dark);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        WakeService.resume(this);       // «היי עזריה», stopped since a restart while its switch is on (DGO-4180)
        Reminders.rearm(this);          // one whose time came with notifications off rings now that the row is given
        draw();
        content.postDelayed(this::draw, 700);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        boolean refused = false;
        for (int r : results) refused |= r != PackageManager.PERMISSION_GRANTED;
        // Android answers at once, with no dialog, for what was refused twice: the button would do nothing. The
        // one place left to give it is the app's page in the system's settings, so that is where it leads
        if (refused && SystemClock.elapsedRealtime() - askedAt < 600) {
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.fromParts("package", getPackageName(), null)));
        }
        // what the microphone was asked for goes on once it is given (the notifications' refusal stops nothing)
        // the phone's place is asked in two steps: once it is given, «כל הזמן» is asked next (place())
        if (code == ASK_PLACE && Phone.located(this) && !Phone.always(this)) { askAlways(); return; }
        if (code == ASK_WAKE && mic()) { turnWakeOn(); return; }
        if (code == ASK_OWN && mic()) { recordOwn(); return; }
        draw();
    }

    private void ask(String[] permissions, int code) {
        askedAt = SystemClock.elapsedRealtime();
        requestPermissions(permissions, code);
    }

    private void draw() {
        boolean sms = Phone.has(this, Phone.SMS_PERMISSIONS);       // a row is given when all of it is
        boolean calls = Phone.has(this, Phone.CALL_PERMISSIONS);
        boolean control = PhoneControl.on();
        content.removeAllViews();

        LinearLayout head = card();
        head.addView(text(getString(R.string.phone_title), 18, true, R.color.text));
        head.addView(text(getString(R.string.phone_lead), 13, false, R.color.muted), spacedTop(4));
        content.addView(head, spaced(12));

        LinearLayout rows = card();
        rows.addView(give(getString(R.string.phone_sms), getString(R.string.phone_sms_desc), sms,
                v -> ask(Phone.SMS_PERMISSIONS, ASK_SMS)));
        rows.addView(rule());
        rows.addView(give(getString(R.string.phone_calls), getString(R.string.phone_calls_desc), calls,
                v -> ask(Phone.CALL_PERMISSIONS, ASK_CALLS)));
        rows.addView(rule());
        rows.addView(give(getString(R.string.phone_control), getString(R.string.phone_control_desc), control,
                v -> openControl()));
        // what Azaria at a press needs of the phone (DGO-4374): a contact's number, the phone's place, a reminder
        rows.addView(rule());
        rows.addView(give(getString(R.string.phone_contacts), getString(R.string.phone_contacts_desc),
                Phone.has(this, Phone.CONTACT_PERMISSIONS), v -> ask(Phone.CONTACT_PERMISSIONS, ASK_CONTACTS)));
        rows.addView(rule());
        rows.addView(place());
        rows.addView(rule());
        rows.addView(give(getString(R.string.phone_reminders), getString(R.string.phone_reminders_desc),
                Reminders.given(this), v -> askReminders()));
        content.addView(rows, spaced(12));

        content.addView(voice(), spaced(12));

        content.addView(text(getString(R.string.phone_foot), 12, false, R.color.muted));
    }

    // ── the phone's place, and its reminders (DGO-4374) ───────────────────────────────

    /**
     * «מיקום»: given in two steps, because Android asks them apart. First where the phone is (exactly, or about
     * where — the owner's choice in Android's dialog); then «כל הזמן», which Android 11+ gives only on its own
     * page — the DGO asks where the phone is while the app is not on the screen (Phone.always). The row reads
     * «מאושר» when both are given, and between the two it says what is left.
     */
    private View place() {
        boolean some = Phone.located(this), all = some && Phone.always(this);
        View more = null;
        if (some && !all) {
            LinearLayout box = new LinearLayout(this);
            box.setOrientation(LinearLayout.VERTICAL);
            box.addView(text(getString(R.string.phone_location_always), 12, true, R.color.warn), spacedTop(4));
            more = box;
        }
        return row(getString(R.string.phone_location), getString(R.string.phone_location_desc), more,
                getString(all ? R.string.phone_given : some ? R.string.phone_location_more : R.string.phone_give), all,
                all ? v -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        Uri.fromParts("package", getPackageName(), null)))
                        : some ? v -> askAlways() : v -> ask(Phone.PLACE_PERMISSIONS, ASK_PLACE));
    }

    /** «כל הזמן»: Android 10 asks it in a dialog, 11+ opens its own page of the app's location choice. */
    private void askAlways() {
        if (Build.VERSION.SDK_INT >= 29) ask(new String[]{Manifest.permission.ACCESS_BACKGROUND_LOCATION}, ASK_ALWAYS);
    }

    /**
     * «תזכורות»: the notification a reminder is shown with. Android 13+ asks it in a dialog; before it, and for
     * a channel the owner silenced, the one place is the app's notifications page.
     */
    private void askReminders() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            ask(new String[]{Manifest.permission.POST_NOTIFICATIONS}, ASK_NOTIFY);
            return;
        }
        startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
    }

    // ── Azaria by voice (DGO-4180) ────────────────────────────────────────────────────

    /**
     * «עזריה בקול»: Azaria as the phone's assistant (whether he is, and the system's page that makes him), «היי עזריה»
     * (its switch, what it costs, measured here), and the owner's own takes of the phrase.
     */
    private View voice() {
        LinearLayout c = card();
        c.addView(text(getString(R.string.voice_title), 16, true, R.color.text));
        c.addView(text(getString(R.string.voice_lead), 12, false, R.color.muted), spacedTop(4));

        boolean assistant = AzariaVoice.isAssistant(this);
        c.addView(row(getString(R.string.assistant_row), getString(R.string.assistant_desc), null,
                getString(assistant ? R.string.assistant_held : R.string.assistant_set), assistant, v -> openAssistant()));
        c.addView(rule());

        boolean wake = WakeService.wanted(this) && WakeService.running();
        LinearLayout more = new LinearLayout(this);
        more.setOrientation(LinearLayout.VERTICAL);
        String cost = WakeService.cost(this);
        if (!cost.isEmpty()) {
            more.addView(text(getString(R.string.wake_cost, cost, (int) WakeService.prefs(this).getLong("heard", 0)),
                    12, true, R.color.text), spacedTop(4));
        }
        if (WakeService.wanted(this) && !WakeService.running()) {
            more.addView(text(getString(R.string.wake_stopped), 12, false, R.color.warn), spacedTop(4));
        }
        PowerManager pm = getSystemService(PowerManager.class);
        if (WakeService.wanted(this) && pm != null && !pm.isIgnoringBatteryOptimizations(getPackageName())) {
            TextView b = text(getString(R.string.wake_battery), 12, true, R.color.info);
            b.setOnClickListener(v -> askBattery());
            more.addView(b, spacedTop(4));
        }
        c.addView(row(getString(R.string.wake_row), getString(R.string.wake_desc), more,
                getString(wake ? R.string.wake_is_on : R.string.wake_turn_on), wake,
                v -> { if (wake) { WakeService.set(this, false); draw(); } else turnWakeOn(); }));
        c.addView(rule());

        int owned = WakeService.owned(this);
        LinearLayout mine = new LinearLayout(this);
        mine.setOrientation(LinearLayout.VERTICAL);
        if (owned > 0) {
            mine.addView(text(getString(R.string.own_count, owned), 12, true, R.color.text), spacedTop(4));
            TextView f = text(getString(R.string.own_forget), 12, true, R.color.info);
            f.setOnClickListener(v -> { WakeService.forget(this); draw(); });
            mine.addView(f, spacedTop(4));
        }
        c.addView(row(getString(R.string.own_row), getString(R.string.own_desc), mine,
                getString(recording ? R.string.own_say : R.string.own_record), false, v -> recordOwn()));
        return c;
    }

    /**
     * The system's page that names the phone's assistant. No app may name itself: the assistant role is the
     * owner's choice in the system's own settings (RoleManager does not let an app ask for it), so the row opens
     * that page — the voice input page where the phone has one (it holds «אפליקציית עוזר דיגיטלי»), else the
     * default apps.
     */
    private void openAssistant() {
        for (String a : new String[]{Settings.ACTION_VOICE_INPUT_SETTINGS, Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS, Settings.ACTION_SETTINGS}) {
            try {
                startActivity(new Intent(a));
                return;
            } catch (RuntimeException e) {
                // this phone's settings have no such page: the next one
            }
        }
    }

    private static final String[] WAKE_PERMISSIONS = Build.VERSION.SDK_INT >= 33
            ? new String[]{Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS}
            : new String[]{Manifest.permission.RECORD_AUDIO};

    private boolean mic() {
        return checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
    }

    /** the microphone first (Android's dialog), then the switch, then the battery's exemption (Android's dialog) */
    private void turnWakeOn() {
        if (!mic()) { ask(WAKE_PERMISSIONS, ASK_WAKE); return; }
        WakeService.set(this, true);
        PowerManager pm = getSystemService(PowerManager.class);
        if (pm != null && !pm.isIgnoringBatteryOptimizations(getPackageName())) askBattery();
        content.postDelayed(this::draw, 700);      // the service says it runs once it started
    }

    private void askBattery() {
        try {
            startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    Uri.fromParts("package", getPackageName(), null)));
        } catch (RuntimeException e) {
            try {
                startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
            } catch (RuntimeException none) {
                // a phone with neither page: the app's own settings page holds its battery choice
                startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", getPackageName(), null)));
            }
        }
    }

    private volatile boolean recording, busy;

    /**
     * One take of the owner's «היי עזריה», 2.5 s, kept on the phone (WakeService.enroll). «עכשיו» shows only once the
     * microphone records, so the take does not lose its first «ה».
     */
    private void recordOwn() {
        if (busy) return;
        if (!mic()) { ask(new String[]{Manifest.permission.RECORD_AUDIO}, ASK_OWN); return; }
        busy = true;
        new Thread(() -> {
            WakeService.hold(true);                  // «היי עזריה» gives the microphone up meanwhile
            boolean kept = false;
            AudioRecord rec = null;
            try {
                SystemClock.sleep(250);
                int min = AudioRecord.getMinBufferSize(Kws.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
                rec = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, Kws.RATE, AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT, Math.max(min, Kws.RATE));
                short[] pcm = new short[Kws.RATE * 5 / 2];
                rec.startRecording();
                recording = true;
                runOnUiThread(this::draw);
                int n = 0;
                while (n < pcm.length) {
                    int r = rec.read(pcm, n, Math.min(1600, pcm.length - n));
                    if (r <= 0) break;
                    n += r;
                }
                rec.stop();
                rec.release();
                rec = null;
                WakeService.hold(false);
                kept = n > Kws.RATE && WakeService.enroll(this, pcm, n);
            } catch (RuntimeException e) {
                if (rec != null) rec.release();
            } finally {
                WakeService.hold(false);
                recording = false;
                busy = false;
            }
            boolean k = kept;
            runOnUiThread(() -> {
                Toast.makeText(this, k ? R.string.own_kept : R.string.own_too_little, Toast.LENGTH_SHORT).show();
                draw();
            });
        }, "dgo-own-take").start();
    }

    /**
     * The accessibility list, scrolled to «שליטה בטלפון»'s row with the row flashed (DGO-3805, msg 6121: the bare list
     * left the owner to find the row himself, and he did not). Android has no public way for an app to open its own
     * service's switch: ACTION_ACCESSIBILITY_DETAILS_SETTINGS is a system API (absent from the SDK's android.jar,
     * measured 2026-12-20 with javac against platforms/android-35). The settings app's own search highlight is
     * what is left: the row's key is the service's component, flattened (AOSP's key for a downloaded service). A
     * settings app that does not know the extras opens the plain list, as before; Samsung's lists downloaded
     * services one screen deeper, so there the row is not found and the phone page's written path is the guide.
     */
    private void openControl() {
        String self = new ComponentName(this, PhoneControl.class).flattenToString();
        Bundle args = new Bundle();
        args.putString(":settings:fragment_args_key", self);
        startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                .putExtra(":settings:fragment_args_key", self)
                .putExtra(":settings:show_fragment_args", args));
    }

    /** One thing the owner gives: its name and what it means, whether it is given, and the button that asks. */
    private View give(String name, String desc, boolean given, View.OnClickListener ask) {
        return row(name, desc, null, getString(given ? R.string.phone_given : R.string.phone_give), given,
                given ? v -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        android.net.Uri.fromParts("package", getPackageName(), null))) : ask);
    }

    /** A row: its name, what it means (and what more it says), and its one button — green when it is on. */
    private View row(String name, String desc, View more, String label, boolean on, View.OnClickListener click) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(12), 0, dp(12));
        LinearLayout tx = new LinearLayout(this);
        tx.setOrientation(LinearLayout.VERTICAL);
        tx.addView(text(name, 15, true, R.color.text));
        tx.addView(text(desc, 12, false, R.color.muted), spacedTop(2));
        if (more != null) tx.addView(more);
        row.addView(tx, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        TextView b = text(label, 14, true, on ? R.color.ok : R.color.accent_ink);
        b.setGravity(Gravity.CENTER);
        b.setPadding(dp(14), 0, dp(14), 0);
        b.setBackground(on ? round(R.color.ok_soft, 0, 10) : round(R.color.accent, 0, 10));
        b.setClickable(true);
        b.setFocusable(true);
        b.setOnClickListener(click);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(40));
        lp.setMarginStart(dp(12));
        row.addView(b, lp);
        return row;
    }

    // ── the screens' own look (StatusActivity) ───────────────────────────────────────

    private GradientDrawable round(int fill, int stroke, int radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(getColor(fill));
        if (stroke != 0) d.setStroke(Math.max(1, dp(1)), getColor(stroke));
        d.setCornerRadius(dp(radiusDp));
        return d;
    }

    private LinearLayout card() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setBackground(round(R.color.surface, R.color.line, 14));
        c.setPadding(dp(14), dp(12), dp(14), dp(12));
        return c;
    }

    private View rule() {
        View v = new View(this);
        v.setBackgroundColor(getColor(R.color.line));
        v.setLayoutParams(new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Math.max(1, dp(1))));
        return v;
    }

    private TextView text(String s, int sp, boolean bold, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(getColor(color));
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setTextDirection(View.TEXT_DIRECTION_FIRST_STRONG_RTL);
        return t;
    }

    private LinearLayout.LayoutParams spaced(int bottomDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(bottomDp);
        return lp;
    }

    private LinearLayout.LayoutParams spacedTop(int topDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(topDp);
        return lp;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
