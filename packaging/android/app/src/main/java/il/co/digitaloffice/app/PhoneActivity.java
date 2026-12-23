package il.co.digitaloffice.app;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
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

/**
 * «הטלפון» on the phone itself (DGO-3686): what the owner gives his office of this device — its messages, its
 * calls, and its operation (the accessibility service, «שליטה בטלפון») — three rows, each saying in a line what
 * giving it means, whether it is given, and one button. Android asks him itself for each (its own dialog, its
 * own settings screen): nothing is given here that the system did not show him. What he gives the office uses
 * for whoever he lets use the office (its apps' sign-in, the herd he joined); taking it back is the same row
 * («הגדרות»), or the system's settings.
 *
 * <p>A page of the office reaches it as dgo://phone, as it reaches the status screen as dgo://status.
 */
public class PhoneActivity extends Activity {

    private static final int ASK_SMS = 1, ASK_CALLS = 2;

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
        draw();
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
        content.addView(rows, spaced(12));

        content.addView(text(getString(R.string.phone_foot), 12, false, R.color.muted));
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
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(12), 0, dp(12));
        LinearLayout tx = new LinearLayout(this);
        tx.setOrientation(LinearLayout.VERTICAL);
        tx.addView(text(name, 15, true, R.color.text));
        tx.addView(text(desc, 12, false, R.color.muted), spacedTop(2));
        row.addView(tx, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        TextView b = text(getString(given ? R.string.phone_given : R.string.phone_give), 14, true,
                given ? R.color.ok : R.color.accent_ink);
        b.setGravity(Gravity.CENTER);
        b.setPadding(dp(14), 0, dp(14), 0);
        b.setBackground(given ? round(R.color.ok_soft, 0, 10) : round(R.color.accent, 0, 10));
        b.setClickable(true);
        b.setFocusable(true);
        b.setOnClickListener(given ? v -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                android.net.Uri.fromParts("package", getPackageName(), null))) : ask);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(40));
        lp.setMarginStart(dp(12));
        row.addView(b, lp);
        return row;
    }

    // ── the screens' own look (AppsActivity, StatusActivity) ───────────────────────────────────────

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
