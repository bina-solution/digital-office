package il.co.digitaloffice.app;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * «היישומים» — every app the office has, WITH WHERE IT RUNS (DGO-2995).
 *
 * <p>The owner: «תִיּוּג יישומים לפי היכן שרצים». Three places, and the office itself says which is which
 * ({@link Places}): an app of this office runs <b>on this phone</b>; an app of a linked office runs <b>there</b>,
 * under that office's own name; and a whole office behind one tile is a <b>public door</b> — reached from
 * anywhere, a second office on the phone rather than an app of it.
 *
 * <p>Two entries the owner named sit at the top, in the office's own words: <b>סודות</b> (the connections
 * vault — every account the office holds) and <b>הרחבת לשכה</b> (dgo-extend — linking this office to another).
 * Both are office apps like the rest: they are found in the same list by their ids and open the same way, so
 * there is no address here that the office does not publish itself.
 *
 * <p>Everything opens in the office's own screen ({@link OfficeActivity}), signed in with the session the
 * phone already keeps — this is a phone-shaped way into the office, never a second front end to it.
 */
public class AppsActivity extends Activity {

    /** Opened by «מצב הלשכה»: the two apps the owner named, and where every other one runs. */
    static final String TAB = "tab";   // "secrets" | "extend": the screen scrolls to that entry first

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService reader = Executors.newSingleThreadExecutor();
    private LinearLayout content;
    private volatile boolean reading;
    private String drawn = "";
    private String tab = "";

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        tab = getIntent().getStringExtra(TAB) == null ? "" : getIntent().getStringExtra(TAB);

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
    }

    @Override
    protected void onResume() {
        super.onResume();
        read();
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        reader.shutdownNow();
    }

    // ── the read, off the main thread ───────────────────────────────────────────────────────────────

    private void read() {
        if (reading) return;
        reading = true;
        reader.execute(() -> {
            List<Places.Row> rows = null;
            String failed = null;
            try {
                String cookie = CookieManager.getInstance().getCookie(MainActivity.CONSOLE);
                rows = Places.rows(cookie);
            } catch (Exception e) {
                failed = e.getMessage() == null ? e.toString() : e.getMessage();
            }
            List<Places.Row> got = rows;
            String err = failed;
            ui.post(() -> {
                reading = false;
                if (isFinishing() || isDestroyed()) return;
                if (got == null) {
                    drawn = "";
                    showFailed(err);
                } else {
                    show(got);
                }
            });
        });
    }

    private void showFailed(String said) {
        content.removeAllViews();
        LinearLayout c = card();
        c.addView(text("היישומים", 18, true, R.color.text));
        c.addView(text("הלשכה לא ענתה לרשימת היישומים שלה: " + said, 13, false, R.color.muted), spacedTop(6));
        TextView again = button("לנסות שוב", PRIMARY, v -> read());
        c.addView(again, spacedTop(12));
        content.addView(c);
    }

    // ── what is drawn ──────────────────────────────────────────────────────────────────────────────

    private void show(List<Places.Row> rows) {
        int here = 0, doors = 0, linked = 0;
        for (Places.Row r : rows) {
            if (r.place == Places.HERE) here++;
            else if (r.place == Places.DOOR) doors++;
            else linked++;
        }
        String key = here + "/" + doors + "/" + linked + "/" + rows.size() + "/" + tab;
        if (key.equals(drawn)) return;
        drawn = key;
        content.removeAllViews();

        content.addView(head(here));

        // the two the owner named, then the door of this business if the app carries one
        Places.Row secrets = find(rows, "connections");
        Places.Row extend = find(rows, "dgo-extend");
        LinearLayout pins = card();
        pins.addView(text("מה שביקש", 15, true, R.color.text));
        pins.addView(text("שני אלה על הטלפון, כמו על כל מחשב בלשכה.", 12, false, R.color.muted), spacedTop(2));
        boolean first = true;
        if (secrets != null) {
            pins.addView(pinRow("סודות", "כל החשבונות והמפתחות של הלשכה, במקום אחד", secrets, first));
            first = false;
        }
        if (extend != null) {
            pins.addView(pinRow("הרחבת לשכה", "קישור הלשכה הזו ללשכה נוספת, ופתיחתה מכאן", extend, first));
            first = false;
        }
        if (!BuildConfig.DOOR_URL.isEmpty()) {
            pins.addView(doorRow(first));
        }
        if (first) {   // neither is in this office's list: said, not left blank
            pins.addView(text("הלשכה הזו לא מפרסמת את «סודות» ואת «הרחבת לשכה».", 12, false, R.color.muted), spacedTop(8));
        }
        content.addView(pins, spaced(12));

        // 1. this phone
        List<Places.Row> mine = of(rows, Places.HERE);
        if (!mine.isEmpty()) {
            content.addView(section("בטלפון הזה", Office.count(mine.size(),
                    "אפליקציה אחת של הלשכה הזו, שרצה כאן", "אפליקציות של הלשכה הזו, שרצות כאן"), mine), spaced(12));
        }

        // 2. the public doors — a whole office behind one tile
        List<Places.Row> doorRows = of(rows, Places.DOOR);
        if (!doorRows.isEmpty()) {
            content.addView(section("דלתות ציבוריות", "לשכה שלמה מאחורי אריח אחד, מהאינטרנט", doorRows), spaced(12));
        }

        // 3. the linked offices, each under its own name
        Map<String, List<Places.Row>> byOffice = new LinkedHashMap<>();
        for (Places.Row r : rows) {
            if (r.place != Places.OFFICE) continue;
            byOffice.computeIfAbsent(r.label, k -> new ArrayList<>()).add(r);
        }
        for (Map.Entry<String, List<Places.Row>> e : byOffice.entrySet()) {
            content.addView(section(e.getKey(), "לשכה מקושרת · " + Office.count(e.getValue().size(),
                    "אפליקציה אחת שרצה שם", "אפליקציות שרצות שם"),
                    e.getValue()), spaced(12));
        }

        TextView foot = text("הרשימה הזו היא של הלשכה עצמה, אותו נתון שהקונסול מצייר — לא רשימה שנייה.", 11, false, R.color.muted);
        foot.setGravity(Gravity.CENTER);
        content.addView(foot, spacedTop(4));

        if ("secrets".equals(tab) && secrets != null) open(secrets);
        else if ("extend".equals(tab) && extend != null) open(extend);
        else if ("door".equals(tab) && !BuildConfig.DOOR_URL.isEmpty()) openDoor();
    }

    private View head(int here) {
        LinearLayout head = row();
        TextView mark = text("i0", 17, true, R.color.accent_ink);
        mark.setGravity(Gravity.CENTER);
        mark.setBackground(round(R.color.accent, 0, 10));
        head.addView(mark, new LinearLayout.LayoutParams(dp(40), dp(40)));
        LinearLayout names = column();
        names.setPadding(dp(10), 0, 0, 0);
        names.addView(text(getString(R.string.app_name), 18, true, R.color.text));
        names.addView(text("היישומים, לפי איפה שהם רצים", 12, false, R.color.muted));
        head.addView(names, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        head.addView(pill(here + " כאן", Places.HERE));
        return head;
    }

    /** One office app, as the office's own list has it: its name, what it does, and where it runs. */
    private View pinRow(String name, String desc, Places.Row r, boolean first) {
        LinearLayout row = row();
        row.setPadding(0, first ? dp(12) : dp(10), 0, dp(2));
        LinearLayout tx = column();
        tx.addView(text(name, 15, true, R.color.text));
        tx.addView(text(desc, 12, false, R.color.muted));
        if (r.off && !r.why.isEmpty()) tx.addView(text(r.why, 11, false, R.color.danger));
        row.addView(tx, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        row.addView(pill(r.where(), r.place));
        row.setOnClickListener(v -> open(r));
        LinearLayout wrap = column();
        wrap.addView(row);
        wrap.addView(rule());
        return wrap;
    }

    /** The business's own door, compiled into this APK (DGO-1332): the office from anywhere, one tap. */
    private View doorRow(boolean first) {
        LinearLayout row = row();
        row.setPadding(0, first ? dp(12) : dp(10), 0, dp(2));
        LinearLayout tx = column();
        tx.addView(text("הדלת הציבורית", 15, true, R.color.text));
        tx.addView(text(BuildConfig.DOOR_URL, 11, false, R.color.muted));
        row.addView(tx, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        row.addView(pill("מהאינטרנט", Places.DOOR));
        row.setOnClickListener(v -> openDoor());
        LinearLayout wrap = column();
        wrap.addView(row);
        wrap.addView(rule());
        return wrap;
    }

    private View section(String title, String meta, List<Places.Row> rows) {
        LinearLayout c = card();
        c.addView(text(title, 15, true, R.color.text));
        c.addView(text(meta, 12, false, R.color.muted), spacedTop(2));
        for (Places.Row r : rows) {
            c.addView(rule());
            LinearLayout line = row();
            line.setPadding(0, dp(9), 0, dp(9));
            LinearLayout tx = column();
            tx.addView(text(r.name, 14, true, R.color.text));
            if (!r.desc.isEmpty()) tx.addView(text(r.desc, 11, false, R.color.muted));
            if (r.off && !r.why.isEmpty()) tx.addView(text(r.why, 11, false, R.color.danger));
            line.addView(tx, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
            line.addView(pill(r.where(), r.place));
            line.setOnClickListener(v -> open(r));
            c.addView(line);
        }
        return c;
    }

    // ── the one action: the office's own screen, at that app ────────────────────────────────────────

    private void open(Places.Row r) {
        String url = MainActivity.CONSOLE + r.embed;
        startActivity(new Intent(this, OfficeActivity.class).putExtra(OfficeActivity.URL, url)
                .putExtra(OfficeActivity.NAME, r.name));
        if (!tab.isEmpty()) finish();   // came from the status screen for one app: back leaves the app, not this
    }

    private void openDoor() {
        startActivity(new Intent(this, OfficeActivity.class).putExtra(OfficeActivity.URL, BuildConfig.DOOR_URL)
                .putExtra(OfficeActivity.NAME, getString(R.string.app_name)));
        if (!tab.isEmpty()) finish();
    }

    private static Places.Row find(List<Places.Row> rows, String id) {
        for (Places.Row r : rows) if (id.equals(r.id)) return r;
        return null;
    }

    private static List<Places.Row> of(List<Places.Row> rows, int place) {
        List<Places.Row> out = new ArrayList<>();
        for (Places.Row r : rows) if (r.place == place) out.add(r);
        return out;
    }

    // ── small things ───────────────────────────────────────────────────────────────────────────────

    private static final int PRIMARY = 0;

    private GradientDrawable round(int fill, int stroke, int radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(getColor(fill));
        if (stroke != 0) d.setStroke(Math.max(1, dp(1)), getColor(stroke));
        d.setCornerRadius(dp(radiusDp));
        return d;
    }

    private LinearLayout card() {
        LinearLayout c = column();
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

    /** A place, as a pill: here, a door, or the linked office's own name. */
    private TextView pill(String s, int place) {
        int tone = place == Places.HERE ? R.color.ok : place == Places.DOOR ? R.color.info : R.color.muted;
        int soft = place == Places.HERE ? R.color.ok_soft : place == Places.DOOR ? R.color.info_soft : R.color.surface_2;
        TextView p = text(s, 11, true, tone);
        p.setBackground(round(soft, R.color.line, 99));
        p.setPadding(dp(9), dp(3), dp(9), dp(3));
        return p;
    }

    private TextView button(String s, int kind, View.OnClickListener l) {
        TextView b = text(s, 14, true, kind == PRIMARY ? R.color.accent_ink : R.color.text);
        b.setGravity(Gravity.CENTER);
        b.setPadding(dp(14), 0, dp(14), 0);
        b.setBackground(kind == PRIMARY ? round(R.color.accent, 0, 10) : round(R.color.surface_2, R.color.line, 10));
        b.setClickable(true);
        b.setFocusable(true);
        b.setOnClickListener(l);
        return b;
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

    private LinearLayout row() {
        LinearLayout r = new LinearLayout(this);
        r.setOrientation(LinearLayout.HORIZONTAL);
        r.setGravity(Gravity.CENTER_VERTICAL);
        return r;
    }

    private LinearLayout column() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        return c;
    }

    private LinearLayout.LayoutParams spaced(int bottomDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(bottomDp);
        return lp;
    }

    private LinearLayout.LayoutParams spacedTop(int topDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(topDp);
        return lp;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
