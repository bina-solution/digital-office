package il.co.digitaloffice.app;

import android.accessibilityservice.AccessibilityService;
import android.animation.ValueAnimator;
import android.annotation.SuppressLint;
import android.content.Context;
import android.content.res.Configuration;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Point;
import android.graphics.RadialGradient;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.InsetDrawable;
import android.graphics.drawable.LayerDrawable;
import android.graphics.drawable.Drawable;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.animation.Interpolator;
import android.view.animation.LinearInterpolator;
import android.view.animation.PathInterpolator;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * What the person sees while Azaria works on his screen (DGO-4493): Azaria himself, who drops onto the thing he presses,
 * which stands in the light while the rest of the screen is a shade darker; and one card that says in plain words what he
 * does now and what comes next, with a button that stops him and a hair of light for how far he is. The owner: «כי לוקח
 * הרבה זמן ולא מסביר את עצמו מספיק למשתמש שרואה את המסך זז ולא מבין מה קורה», and of the first drawing: «צריך להיות
 * יותר פרימיום» (msg 8855) — so: one dark glass over any screen, by day too, thin lines and one accent. The measures are
 * those of the simulation he saw (digital-office/sim/azaria-screen-mock.src.html).
 *
 * <p>Two windows of the accessibility service, over any app and with no further permission: the drawing, which no touch
 * ever meets, and the line, a small window of its own. The line hears that a finger came down anywhere outside it — that
 * and nothing else: not where, not what was touched — and Azaria lets go of the screen at once ({@link Watcher#touched}).
 *
 * <p>Called from the run's own thread ({@link Steps}); everything is drawn on the main one.
 */
final class Stage {

    interface Watcher {
        /** The person's own finger came down on the screen. */
        void touched();

        /** «עצור». */
        void stopped();
    }

    private final AccessibilityService service;
    private final WindowManager windows;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Watcher watcher;
    private final float dp;

    /** The palette's own dark, whatever the phone's setting: the same glass over a light app and a dark one. */
    private final Context night;
    private final int ground, ink, quiet, mint, shade;
    private static final Interpolator SOFT = new PathInterpolator(.2f, .9f, .25f, 1);
    private static final long STAYS = 5000;                            // how long the end is on the screen

    private Layer layer;
    private FrameLayout dock;                   // the card's window: the card, and room for its shadow
    private Card card;
    private LinearLayout text, acts;
    private TextView say, more, quote, chip;
    private View stop;
    private ValueAnimator rise;
    private WindowManager.LayoutParams at;
    private boolean high;                       // the line stands at the top: what matters now is at the bottom
    private volatile Rect dockAt = new Rect();
    private volatile boolean up;
    private int turn;                           // a card that was replaced does not close the one after it
    private boolean dead;                       // the last words were said, or the windows are gone: nothing is drawn after them

    Stage(AccessibilityService service, Watcher watcher) {
        this.service = service;
        this.watcher = watcher;
        this.windows = service.getSystemService(WindowManager.class);
        this.dp = service.getResources().getDisplayMetrics().density;
        Configuration dark = new Configuration(service.getResources().getConfiguration());
        dark.uiMode = (dark.uiMode & ~Configuration.UI_MODE_NIGHT_MASK) | Configuration.UI_MODE_NIGHT_YES;
        night = service.createConfigurationContext(dark);
        ground = night.getColor(R.color.surface);
        ink = night.getColor(R.color.text);
        quiet = night.getColor(R.color.muted);
        shade = night.getColor(R.color.bg);
        mint = night.getColor(R.color.mint);
    }

    private static int thin(int color, float alpha) {
        return (color & 0xffffff) | Math.round(255 * alpha) << 24;
    }

    // ── from the run's thread ──────────────────────────────────────────────────────────────────────────

    /** On the main thread, and back once it is done: what is said to have been drawn, was. */
    private void draw(Runnable r) {
        if (Looper.myLooper() == Looper.getMainLooper()) {
            r.run();
            return;
        }
        CountDownLatch done = new CountDownLatch(1);
        main.post(() -> {
            try {
                r.run();
            } finally {
                done.countDown();
            }
        });
        try {
            done.await(2, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    boolean up() {
        return up;
    }

    /** Where the line is, for whoever is about to put a gesture on the screen. */
    Rect dockAt() {
        return dockAt;
    }

    /** What he does now, and what comes after it. `near` is where he is about to work: the line stands clear of it. */
    void say(String now, String next, Rect near) {
        draw(() -> {
            if (!open()) return;
            turn++;
            words(now, next == null || next.isEmpty() ? "" : "אחר כך: " + next, null, false);
            buttons(true);
            clear(near);
        });
    }

    /** How far he is, 0 to 1: the hair of light along the card's foot. It only grows. */
    void far(float at) {
        main.post(() -> {
            if (!dead && card != null) card.to(Math.max(card.far, Math.min(1, at)), 500, SOFT, null);
        });
    }

    void move(String name) {
        draw(() -> {
            if (!dead && layer != null) layer.figure.go(name, SystemClock.uptimeMillis());
        });
    }

    /** Back to his place at the line. */
    void home(String move) {
        draw(() -> {
            if (dead || layer == null) return;
            layer.out = false;
            layer.lit = false;
            layer.figure.go(move, SystemClock.uptimeMillis());
        });
    }

    /** A frame around the thing, and he drops onto it. Back when he has landed: a fifth of a second. */
    void drop(Rect on, float x, float y, String landing) {
        CountDownLatch there = new CountDownLatch(1);
        draw(() -> {
            if (dead || layer == null) {
                there.countDown();
                return;
            }
            if (!on.isEmpty()) layer.aim.set(on);
            layer.lit = !on.isEmpty();
            layer.fly(x, y, landing, there);
        });
        try {
            there.await(600, TimeUnit.MILLISECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    /** The light of a press, where he stands. It is drawn as the press is made, and nothing waits for it. */
    void ring() {
        main.post(() -> {
            if (!dead && layer != null) layer.ringAt = SystemClock.uptimeMillis();
        });
    }

    void aimOff() {
        main.post(() -> {
            if (layer != null) layer.lit = false;
        });
    }

    /**
     * A question, and the person's answer: the index of what he pressed, or −1 when he pressed nothing in time. Nothing
     * is pressed for him: the buttons are deaf for a moment, so a finger already on its way does not answer, and they
     * take no touch that an accessibility service made — this one's included, and another's that is no tool of his own
     * does not even see them (Android 14).
     */
    int ask(String title, String words, String[] options, long waitMs, Rect near) {
        CountDownLatch done = new CountDownLatch(1);
        int[] said = {-1};
        int[] mine = {0};
        cancel = done;                                                 // before it is drawn: it may be taken back at once
        draw(() -> {
            if (!open()) {
                done.countDown();
                return;
            }
            mine[0] = ++turn;
            words(title, "", words, true);
            buttons(false);
            card.to(0, 0, SOFT, null);
            long from = SystemClock.uptimeMillis() + 600;
            for (int i = 0; i < options.length; i++) {
                int n = i;
                TextView b = button(options[i], i == 0, () -> {
                    if (SystemClock.uptimeMillis() < from || turn != mine[0]) return;
                    said[0] = n;
                    done.countDown();
                });
                if (Build.VERSION.SDK_INT >= 34) b.setAccessibilityDataSensitive(View.ACCESSIBILITY_DATA_SENSITIVE_YES);
                acts.addView(b, wide(i));
            }
            layer.out = false;
            layer.lit = false;
            layer.figure.go("ask", SystemClock.uptimeMillis());
            clear(near);
        });
        try {
            done.await(waitMs, TimeUnit.MILLISECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        cancel = null;
        return said[0];
    }

    private volatile CountDownLatch cancel;

    /** The question on the screen, if there is one, is answered by nobody. */
    void unask() {
        CountDownLatch c = cancel;
        if (c != null) c.countDown();
    }

    boolean asking() {
        return cancel != null;
    }

    /** The end, in words, with what he did for whoever wants to read it. It goes by itself, and nothing is said after it. */
    void end(String title, String sub, List<String> all, String pose, Rect near) {
        List<String> did = new ArrayList<>(all);
        draw(() -> {
            if (!open()) return;
            dead = true;
            int mine = ++turn;
            words(title, sub, null, false);
            buttons(false);
            card.to(1, 200, SOFT, () -> card.to(0, STAYS, new LinearInterpolator(), null));
            if (!did.isEmpty()) {
                chip("מה עשיתי", () -> {
                    turn++;                                   // he reads: it stays until he closes it
                    card.to(0, 0, SOFT, null);
                    StringBuilder b = new StringBuilder();
                    for (int i = 0; i < did.size(); i++) b.append(i == 0 ? "" : "\n").append(i + 1).append(". ").append(did.get(i));
                    words("מה עשיתי", b.toString(), null, false);
                    more.setMaxLines(14);
                    chip("סגור", this::leave);
                });
            }
            layer.out = false;
            layer.lit = false;
            layer.figure.go(pose, SystemClock.uptimeMillis());
            clear(near);
            main.postDelayed(() -> {
                if (turn == mine) leave();
            }, STAYS + 200);
        });
    }

    /** The card goes the way it came, and then the windows. */
    private void leave() {
        if (dock == null) return;
        int mine = ++turn;
        layer.figure.go("mark", SystemClock.uptimeMillis());
        layer.gone = true;
        card.animate().alpha(0).translationY(px(26)).scaleX(.97f).scaleY(.97f).setDuration(200).withEndAction(() -> {
            if (turn == mine) hide();
        });
        main.postDelayed(() -> {
            if (turn == mine) hide();                         // a phone with its animations off, or a window Android holds
        }, 400);
    }

    /** Off the screen, both windows. */
    void hide() {
        draw(() -> {
            dead = true;
            turn++;
            up = false;
            dockAt = new Rect();
            if (rise != null) rise.cancel();
            rise = null;
            for (View v : new View[]{layer, dock}) {
                if (v == null) continue;
                try {
                    windows.removeViewImmediate(v);
                } catch (IllegalArgumentException e) {
                    // Android took the window already (the service was switched off)
                }
            }
            layer = null;
            dock = null;
            card = null;
        });
    }

    // ── on the main thread ─────────────────────────────────────────────────────────────────────────────

    private int px(float d) {
        return Math.round(d * dp);
    }

    private static final int OVER = WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY;

    private WindowManager.LayoutParams window(int w, int h, int flags) {
        WindowManager.LayoutParams p = new WindowManager.LayoutParams(w, h, OVER, flags
                | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
                | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED, PixelFormat.TRANSLUCENT);
        if (Build.VERSION.SDK_INT >= 30) {
            p.setFitInsetsTypes(0);
            p.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
        } else if (Build.VERSION.SDK_INT >= 28) {
            p.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        }
        return p;
    }

    /** The room around the card in its own window, for its shadow. */
    private static final int ROOM = 12, UNDER = 24;

    /** Both windows on the screen: true when they are, false when nothing is drawn any more — or Android gave no window. */
    private boolean open() {
        if (dead) return false;
        if (up) return true;
        try {
            build();
            up = true;
        } catch (WindowManager.BadTokenException | WindowManager.InvalidDisplayException | IllegalStateException e) {
            Log.w("azaria-screen", "no window over the screen: " + e);
            hide();                                                    // the service was switched off under him
        }
        return up;
    }

    @SuppressLint("ClickableViewAccessibility")
    private void build() {
        card = new Card();
        text = new LinearLayout(service);
        text.setOrientation(LinearLayout.VERTICAL);
        say = line(16, true);
        say.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        more = line(13, false);
        more.setTextColor(quiet);
        text.addView(say);
        text.addView(more);
        LinearLayout row = new LinearLayout(service);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(px(44));
        row.addView(text, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));

        stop = new View(service);
        stop.setContentDescription("עצור");
        GradientDrawable round = round(thin(ink, .1f), 21), square = round(ink, 3);
        LayerDrawable face = new LayerDrawable(new Drawable[]{new InsetDrawable(round, px(3)), new InsetDrawable(square, px(18))});
        face.setPaddingMode(LayerDrawable.PADDING_MODE_STACK);        // each inset is its own, not one inside the other
        stop.setBackground(face);
        press(stop, () -> watcher.stopped());
        LinearLayout.LayoutParams sp = new LinearLayout.LayoutParams(px(48), px(48));     // 42 to the eye
        sp.setMarginStart(px(7));
        sp.setMarginEnd(-px(3));
        sp.topMargin = sp.bottomMargin = -px(2);
        row.addView(stop, sp);

        chip = line(14, true);
        chip.setMaxLines(1);
        chip.setGravity(Gravity.CENTER);
        chip.setPadding(px(16), 0, px(16), 0);
        chip.setBackground(round(thin(ink, .1f), 21));
        chip.setVisibility(View.GONE);
        LinearLayout.LayoutParams cp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, px(42));
        cp.setMarginStart(px(10));
        row.addView(chip, cp);
        card.addView(row, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        quote = line(16, false);
        quote.setMaxLines(8);
        quote.setPadding(px(14), px(10), px(14), px(10));
        quote.setBackground(round(thin(ink, .08f), 16));
        LinearLayout.LayoutParams qp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        qp.topMargin = px(8);
        card.addView(quote, qp);

        acts = new LinearLayout(service);
        LinearLayout.LayoutParams ap = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, px(48));
        ap.topMargin = px(10);
        ap.bottomMargin = px(2);
        ap.setMarginStart(-px(56));                                   // the buttons take the card's whole width, under him
        card.addView(acts, ap);

        dock = new FrameLayout(service);
        dock.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        dock.setPadding(px(ROOM), px(ROOM), px(ROOM), px(UNDER));
        dock.setClipToPadding(false);
        dock.setClipChildren(false);
        dock.addView(card, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        dock.setOnTouchListener((v, e) -> {
            // a finger outside the card — anywhere on the screen, or on the shadow's own room. This service's own gestures
            // arrive here too, with no device behind them: the person's are a real finger's
            int a = e.getActionMasked();
            if ((a == MotionEvent.ACTION_OUTSIDE || a == MotionEvent.ACTION_DOWN) && !made(e)) watcher.touched();
            return false;
        });
        card.setClickable(true);                                       // a finger on the card itself is not one beside it
        dock.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> main.post(this::seat));

        int wide = Math.min(service.getResources().getDisplayMetrics().widthPixels, px(420));
        at = window(wide, ViewGroup.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL | WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH);
        at.gravity = Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
        at.y = stand();
        windows.addView(dock, at);
        card.setAlpha(0);
        card.setTranslationY(px(26));
        card.animate().alpha(1).translationY(0).setDuration(340).setInterpolator(SOFT);

        layer = new Layer();
        layer.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        windows.addView(layer, window(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS));
    }

    private GradientDrawable round(int color, float radius) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(px(radius));
        return d;
    }

    /** The glass, with the hair of light along its foot that says how far he is. */
    private final class Card extends LinearLayout {
        float far;
        private final Paint hair = new Paint();
        private ValueAnimator runs;

        Card() {
            super(service);
            setOrientation(VERTICAL);
            setLayoutDirection(LAYOUT_DIRECTION_RTL);
            setPaddingRelative(px(66), px(9), px(10), px(9));          // the start is his place
            setMinimumHeight(px(62));
            setGravity(Gravity.CENTER_VERTICAL);
            GradientDrawable glass = round(ground, 30);
            glass.setStroke(Math.max(1, px(1)), thin(ink, .13f));
            setBackground(glass);
            setElevation(px(16));
            setClipToOutline(true);
            setClipToPadding(false);
            hair.setColor(mint);
        }

        /** The hair goes to `to`; `then` is once it is there, unless another word came first. */
        void to(float to, long ms, Interpolator how, Runnable then) {
            if (runs != null) {
                runs.removeAllListeners();
                runs.cancel();
            }
            if (ms == 0) {
                far = to;
                invalidate();
                return;
            }
            runs = ValueAnimator.ofFloat(far, to);
            runs.setDuration(ms);
            runs.setInterpolator(how);
            runs.addUpdateListener(a -> {
                far = (float) a.getAnimatedValue();
                invalidate();
            });
            if (then != null) runs.addListener(new android.animation.AnimatorListenerAdapter() {
                @Override public void onAnimationEnd(android.animation.Animator a) {
                    main.post(then);
                }
            });
            runs.start();
        }

        @Override
        protected void dispatchDraw(Canvas c) {
            super.dispatchDraw(c);
            if (far > 0) c.drawRect(getWidth() * (1 - far), getHeight() - 2.5f * dp, getWidth(), getHeight(), hair);
        }
    }

    /** Was this touch made by an accessibility service — this one's own gesture — and not by a finger? */
    static boolean made(MotionEvent e) {
        return (e.getFlags() & 0x800) != 0                             // FLAG_IS_ACCESSIBILITY_EVENT, Android 12 and up
                || (e.getDeviceId() == 0 && e.getToolType(0) == MotionEvent.TOOL_TYPE_UNKNOWN);
    }

    private int tall() {
        Point p = new Point();
        windows.getDefaultDisplay().getRealSize(p);
        return p.y;
    }

    /** Where the window's foot is, from the screen's: the card 58 from the bottom, or its head 40 from the top. */
    private int stand() {
        int h = dock == null || dock.getHeight() == 0 ? px(62 + ROOM + UNDER) : dock.getHeight();
        return high ? tall() - px(40 - ROOM) - h : px(58 - UNDER);
    }

    /** The card leaves the place he is about to work in. */
    private void clear(Rect near) {
        if (near == null || near.isEmpty() || card == null) return;
        int tall = tall(), need = Math.max(card.getHeight(), px(90)) + px(72);
        boolean low = near.bottom > tall - need, top = near.top < need;
        boolean want = low && !top ? true : top && !low ? false : high;
        if (low && top) want = near.centerY() > tall / 2;
        if (want == high) return;
        high = want;
        if (rise != null) rise.cancel();
        rise = ValueAnimator.ofInt(at.y, stand());
        rise.setDuration(340);
        rise.setInterpolator(SOFT);
        rise.addUpdateListener(a -> put((int) a.getAnimatedValue()));
        rise.start();
        // where it will be, at once: a gesture is planned around the place it goes to, not the one it left
        int to = stand(), h = card.getHeight(), left = dockAt.left, right = dockAt.right;
        if (h > 0 && !dockAt.isEmpty()) dockAt = new Rect(left, tall - to - px(UNDER) - h, right, tall - to - px(UNDER));
    }

    private void put(int y) {
        if (dock == null || at.y == y) return;
        at.y = y;
        windows.updateViewLayout(dock, at);
        seat();
    }

    private void seat() {
        if (card == null || layer == null || layer.gone) return;
        if (rise == null || !rise.isRunning()) {
            int want = stand();                                       // the card grew or shrank: its head stays where it was
            if (want != at.y) {
                put(want);
                return;
            }
        }
        int[] xy = new int[2];
        dock.getLocationOnScreen(xy);
        int l = xy[0] + px(ROOM), t = xy[1] + px(ROOM);
        layer.glass.set(l, t, l + card.getWidth(), t + card.getHeight());
        if (rise == null || !rise.isRunning()) dockAt = new Rect(l, t, l + card.getWidth(), t + card.getHeight());
        layer.seatX = layer.glass.right - px(34);
        layer.seatY = t + px(31 + 21);
        if (!layer.placed) {
            layer.placed = true;
            layer.x = layer.seatX;
            layer.y = layer.seatY;
        }
    }

    private void words(String title, String sub, String said, boolean asked) {
        boolean same = title.contentEquals(say.getText()) && (sub == null ? "" : sub).contentEquals(more.getText());
        say.setText(title);
        more.setMaxLines(3);
        more.setText(sub == null ? "" : sub);
        more.setVisibility(sub == null || sub.isEmpty() ? View.GONE : View.VISIBLE);
        quote.setText(said == null ? "" : said);
        quote.setVisibility(said == null || said.isEmpty() ? View.GONE : View.VISIBLE);
        if (same) return;
        text.setAlpha(0);
        text.setTranslationY(px(7));
        text.animate().alpha(1).translationY(0).setDuration(240).setInterpolator(SOFT);
    }

    private void buttons(boolean working) {
        acts.removeAllViews();
        acts.setVisibility(View.GONE);
        chip.setVisibility(View.GONE);
        stop.setVisibility(working ? View.VISIBLE : View.GONE);
    }

    private void chip(String label, Runnable does) {
        chip.setText(label);
        chip.setVisibility(View.VISIBLE);
        press(chip, does);
    }

    private TextView line(int sp, boolean strong) {
        TextView t = new TextView(service);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(ink);
        if (strong) t.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        t.setTextDirection(View.TEXT_DIRECTION_FIRST_STRONG_RTL);
        t.setMaxLines(3);
        return t;
    }

    private LinearLayout.LayoutParams wide(int i) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1);
        if (i > 0) p.setMarginStart(px(8));
        return p;
    }

    private TextView button(String label, boolean main, Runnable does) {
        TextView b = line(16, true);
        b.setText(label);
        b.setMaxLines(1);
        b.setGravity(Gravity.CENTER);
        b.setBackground(round(main ? mint : thin(ink, .1f), 24));
        if (main) b.setTextColor(ground);
        press(b, does);
        acts.setVisibility(View.VISIBLE);
        return b;
    }

    @SuppressLint("ClickableViewAccessibility")
    private void press(View b, Runnable does) {
        b.setClickable(true);
        b.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
            does.run();
        });
        b.setOnTouchListener((v, e) -> made(e));                      // a press nobody's finger made is not his answer
    }

    /** The drawing: the shade with one thing in the light, the light of a press, and him with his line behind him. */
    private final class Layer extends View {
        final Figure figure = new Figure(service);
        final RectF aim = new RectF(), glass = new RectF(), box = new RectF();
        final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG), edge = new Paint(Paint.ANTI_ALIAS_FLAG), spot = new Paint(Paint.ANTI_ALIAS_FLAG);
        final Path veil = new Path(), trail = new Path();
        final int[] me = new int[2];
        float x, y, tilt, seatX, seatY, x0, y0, x1, y1, light, big = SEATED;
        boolean lit, out, placed, gone;
        long flyAt, ringAt, before;
        float flyMs;
        String landing;
        CountDownLatch there;
        private static final float SEATED = 50 / 68f;                  // in the card he is 50 tall, and 68 once he is out

        Layer() {
            super(service);
            edge.setStyle(Paint.Style.STROKE);
            edge.setStrokeCap(Paint.Cap.ROUND);
            spot.setShader(new RadialGradient(0, 0, 32 * dp, thin(mint, .55f), thin(mint, .12f), Shader.TileMode.CLAMP));
        }

        void fly(float toX, float toY, String then, CountDownLatch arrived) {
            if (there != null) there.countDown();
            x0 = x;
            y0 = y;
            x1 = toX;
            y1 = toY;
            landing = then;
            there = arrived;
            out = true;
            float far = (float) Math.hypot(x1 - x0, y1 - y0) / dp;
            flyMs = (float) Math.max(figure.time("glide_min"), Math.min(figure.time("glide_max"), far * figure.time("glide_per_dp") + 80));
            flyAt = SystemClock.uptimeMillis();
            figure.go("fly", flyAt);
        }

        /** His way at `u` of it: straight, with a small hop. */
        private float wayX(float u) {
            return x0 + (x1 - x0) * Figure.ease(u);
        }

        private float wayY(float u) {
            float hop = Math.min(px(40), (float) Math.hypot(x1 - x0, y1 - y0) * .12f);
            return y0 + (y1 - y0) * Figure.ease(u) - (float) Math.sin(Math.PI * u) * hop;
        }

        @Override
        protected void onDraw(Canvas c) {
            long now = SystemClock.uptimeMillis();
            float frame = before == 0 ? 1 : Math.min(4, (now - before) / 16f);     // as many sixtieths as have passed
            before = now;
            getLocationOnScreen(me);
            c.translate(-me[0], -me[1]);                               // everything here is in the screen's own points
            light = lit ? Math.min(1, light + frame / 10) : Math.max(0, light - frame / 10);
            if (light > 0) shade(c);
            press(c, now);
            if (flyMs > 0) {
                float u = Math.min(1, (now - flyAt) / flyMs);
                x = wayX(u);
                y = wayY(u);
                tilt = Math.max(-28, Math.min(28, (x1 - x0) / dp / 6)) * (float) Math.sin(Math.PI * u);
                line(c, u);
                if (u >= 1) {
                    flyMs = 0;
                    tilt = 0;
                    figure.go(landing, now);
                    if (there != null) there.countDown();
                    there = null;
                }
            } else if (!out && placed) {
                float near = 1 - (float) Math.pow(.7, frame);
                x += (seatX - x) * near;
                y += (seatY - y) * near;
            }
            big += ((gone ? 0 : out ? 1 : SEATED) - big) * (1 - (float) Math.pow(.84, frame));
            figure.step(now);
            if (placed && big > .02f) figure.draw(c, x, y, 68 * dp * big, tilt, mint, ground);
            // a frame for each of the screen's while something moves; a slow breath while he only stands and thinks
            boolean still = flyMs == 0 && !figure.quick() && light == (lit ? 1 : 0) && now - ringAt > figure.time("ring")
                    && (out || !placed || Math.hypot(seatX - x, seatY - y) < 1);
            if (still) postInvalidateDelayed(33);
            else postInvalidateOnAnimation();
        }

        /** The rest of the screen a shade darker, the card left out of it, and a thin light around what he goes to. */
        private void shade(Canvas c) {
            float r = Math.min(px(16), Math.min(aim.width(), aim.height()) / 2);
            veil.rewind();
            veil.setFillType(Path.FillType.EVEN_ODD);
            veil.addRect(me[0], me[1], me[0] + getWidth(), me[1] + getHeight(), Path.Direction.CW);
            veil.addRoundRect(aim, r, r, Path.Direction.CW);
            if (!RectF.intersects(aim, glass)) {
                box.set(glass);
                box.inset(dp, dp);                                      // under the card's own edge: no bright hair around it
                veil.addRoundRect(box, px(29), px(29), Path.Direction.CW);
            }
            fill.setColor(thin(shade, .46f * light));
            c.drawPath(veil, fill);
            float ring = 22 * dp / 8;                                  // the glow, in eight thin rings that fade outward
            for (int i = 0; i < 8; i++) {
                float out = (i + .5f) * ring, a = 1 - (i + .5f) / 8;
                box.set(aim);
                box.inset(-out, -out);
                edge.setStrokeWidth(ring + 1);
                edge.setColor(thin(mint, .45f * a * a * light));
                c.drawRoundRect(box, r + out, r + out, edge);
            }
            box.set(aim);
            box.inset(-.75f * dp, -.75f * dp);
            edge.setStrokeWidth(1.5f * dp);
            edge.setColor(thin(mint, light));
            c.drawRoundRect(box, r, r, edge);
        }

        private void press(Canvas c, long now) {
            float t = (now - ringAt) / (float) figure.time("ring");
            if (t < 0 || t >= 1) return;
            float e = 1 - (1 - t) * (1 - t), size = .2f + 1.1f * e;
            c.save();
            c.translate(x1, y1);
            c.scale(size, size);
            spot.setAlpha(Math.round(255 * (1 - e)));
            c.drawCircle(0, 0, 32 * dp, spot);
            c.restore();
        }

        /** A line of light over the last of his way, that is gone as he lands. */
        private void line(Canvas c, float u) {
            float from = Math.max(0, u - .42f);
            trail.rewind();
            for (int i = 0; i <= 12; i++) {
                float v = from + (u - from) * i / 12, px = wayX(v), py = wayY(v) - 24 * dp;
                if (i == 0) trail.moveTo(px, py);
                else trail.lineTo(px, py);
            }
            edge.setStrokeWidth(2 * dp);
            edge.setColor(thin(mint, .55f * (float) Math.max(0, Math.sin(Math.PI * Math.min(1, u * 1.05)))));
            c.drawPath(trail, edge);
        }
    }
}
