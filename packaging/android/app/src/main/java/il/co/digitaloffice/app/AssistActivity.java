package il.co.digitaloffice.app;

import android.animation.ObjectAnimator;
import android.animation.PropertyValuesHolder;
import android.animation.ValueAnimator;
import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.ViewGroup;
import android.view.accessibility.AccessibilityNodeInfo;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * Azaria at a press (DGO-4180, DGO-4357; the owner's msgs 7964 and 8426: «עזריה בלחיצה … במקום סירי וגוגל … לכלול את כל
 * מה שיש בווידגט … למנוע כפילות»): what opens when the phone's assistant is called — a long press of the power or home
 * key once Azaria is the phone's digital assistant (ACTION_ASSIST; Android 12+ through {@link AzariaVoice}), a
 * headset's voice button (VOICE_COMMAND), and «היי עזריה» ({@link WakeService}).
 *
 * <p>A sheet over whatever is on the screen, and A SHELL AROUND ONE CONVERSATION: it holds the console's own page at
 * {@code ?assist=1} — the home's bar itself (platform-base/console/static/azaria-bubble.js) with Azaria's own page
 * rolling inside it — in a WebView with a clear ground. Nothing of the conversation is written here: the words, the
 * recorder, the camera, his answer and his figure are the bar's, so what the home's bar learns, the button has. This
 * class is only what a page cannot be:
 * <ul>
 *   <li>the button — the entry points above, and a press again while it is open ({@code BinaAssist.press});</li>
 *   <li>the lock — Azaria acts as his owner, and a voice in the room is not the owner: a LOCKED phone is unlocked
 *       first, and the page is neither loaded nor shown before;</li>
 *   <li>the microphone and the camera, given to the bar as to every page of the DGO ({@link PageMedia}); «היי עזריה»
 *       lets go of the microphone while the sheet is open;</li>
 *   <li>what the hand feels, and the way out: back, a press beside the bar, and his mark — which opens the same
 *       conversation in the app's console ({@link OfficeActivity}).</li>
 * </ul>
 * The page speaks to it through {@link Host} ({@code DgoAssist}: wake, ready, haptic, none, full, away, close).
 *
 * <p>THE SHEET NEVER BECOMES THE APP BY ITSELF (DGO-4506, msg 8855: «עזריה בלחיצה אמור לפתוח ווידגט צף על המסך ולהקשיב
 * ולא את כל היישום עזריה»). When the phone's DGO does not answer, is not signed in, or its page does not come, the floating
 * card says so in a line, with the way to try again ({@link #stuck}); the app's own screens open only from a button he
 * presses. A press that ended in the app, whatever the reason, looked to him like the assistant was gone.
 */
public class AssistActivity extends Activity {

    static final String FROM_WAKE = "wake";
    /** The console's page, as the assistant's sheet (app.js ASSIST). */
    private static final String PAGE = MainActivity.CONSOLE + "/?assist=1";
    // the phone's DGO, started by the press, has this long to answer: 26–32 s were measured from a cold start (DGO-4487)
    private static final long START_MS = 90000;
    private static final long READY_MS = 30000;   // …and its page, loaded, this long to say its bar is up (it waits 20 s for his tile)
    private static final long HOLD_MS = 60000;    // «היי עזריה»'s hold on the microphone ends itself after 90 s

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final PageMedia media = new PageMedia(this, () -> PAGE);
    private WebView web;
    private View card, mark, acts;
    private TextView line, retry, open;
    private ObjectAnimator breath;
    private volatile boolean fromWake;   // read by the page, on the WebView's own thread
    private boolean unlocking, asked, failed, shown, left, stuck;
    private long since;

    private final Runnable hold = new Runnable() {
        @Override public void run() {
            WakeService.hold(true);
            ui.postDelayed(this, HOLD_MS);
        }
    };
    private final Runnable again = this::load;
    private final Runnable silent = () -> { if (!shown) stuck(R.string.assist_late, false); };

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        hold.run();                         // the microphone is this sheet's while it is open
        fromWake = getIntent() != null && getIntent().getBooleanExtra(FROM_WAKE, false);
        if (Build.VERSION.SDK_INT >= 27) { setShowWhenLocked(true); setTurnScreenOn(true); }
        FrameLayout root = new FrameLayout(this);
        root.setOnClickListener(v -> finish());   // a tap beside the sheet closes it; once the bar is up, the bar's own veil takes it
        card = card();
        try {
            web = new WebView(this);
        } catch (RuntimeException e) {      // no WebView on this phone, or Android is updating it just now
            web = null;
            root.addView(card, cardAt());
            Edges.pad(root);
            setContentView(root);
            stuck(R.string.assist_no_page, false);
            return;
        }
        OfficeActivity.settings(web);
        web.setBackgroundColor(Color.TRANSPARENT);
        web.setVisibility(View.INVISIBLE);  // never a page in part: shown when its bar says it is up (Host.ready)
        web.addJavascriptInterface(new Host(), "DgoAssist");
        web.setWebViewClient(new WebViewClient() {
            // The sheet is the console's page and nothing else. Anywhere else the top of it goes — the sign-in, a
            // setup link — is the app's console's to show, with its own care for each (OfficeActivity).
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (!r.isForMainFrame() || ours(r.getUrl())) return false;
                elsewhere();
                return true;
            }

            // …and what never passes the hook above (a page that replaces itself): the same answer
            @Override
            public void onPageStarted(WebView v, String url, android.graphics.Bitmap icon) {
                failed = false;
                if (url != null && url.startsWith("http") && !ours(Uri.parse(url))) {   // (not the WebView's own error page)
                    v.stopLoading();
                    elsewhere();
                }
            }

            // the phone's DGO is not up yet (nothing listens on its port), or its edge has no console behind it yet
            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) retry();
            }

            @Override
            public void onReceivedHttpError(WebView v, WebResourceRequest r, WebResourceResponse e) {
                if (!r.isForMainFrame()) return;
                if (e.getStatusCode() >= 500) retry();
                else { failed = true; stuck(R.string.assist_late, false); }
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (failed || shown || left || stuck) return;
                if (url == null || !ours(Uri.parse(url))) { elsewhere(); return; }
                ui.removeCallbacks(silent);
                ui.postDelayed(silent, READY_MS);
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest r) {
                media.ask(r);
            }

            @Override
            public void onPermissionRequestCanceled(PermissionRequest r) {
                media.canceled(r);
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        root.addView(card, cardAt());
        Edges.pad(root);
        setContentView(root);
        say(R.string.assist_opening);
    }

    /**
     * What the sheet says itself while there is no bar to say it: a card of the bar's own shape and place (style.css
     * {@code html.assist .hb-pill}), so the bar takes over from it where it stands — the mark, breathing while something
     * is on its way, one line, and two buttons when it waits for him.
     */
    private View card() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        c.setClickable(true);
        c.setPadding(dp(20), dp(16), dp(20), dp(16));
        c.setElevation(dp(16));
        c.setBackground(shape(R.color.surface, 32, R.color.line));

        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        mark = new View(this);
        mark.setBackground(shape(R.color.accent, 3, 0));
        LinearLayout.LayoutParams m = new LinearLayout.LayoutParams(dp(5), dp(28));
        m.setMarginStart(dp(6));
        m.setMarginEnd(dp(18));
        row.addView(mark, m);
        breath = ObjectAnimator.ofPropertyValuesHolder(mark, PropertyValuesHolder.ofFloat(View.SCALE_Y, 1f, .55f), PropertyValuesHolder.ofFloat(View.ALPHA, 1f, .5f));
        breath.setDuration(720);
        breath.setRepeatCount(ValueAnimator.INFINITE);
        breath.setRepeatMode(ValueAnimator.REVERSE);
        line = text(18, R.color.text);
        line.setTextDirection(View.TEXT_DIRECTION_FIRST_STRONG_RTL);
        line.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        row.addView(line, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        c.addView(row, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        LinearLayout b = new LinearLayout(this);
        retry = button(R.color.accent, R.color.accent_ink);
        open = button(R.color.surface_2, R.color.text);
        LinearLayout.LayoutParams half = new LinearLayout.LayoutParams(0, dp(48), 1), other = new LinearLayout.LayoutParams(0, dp(48), 1);
        other.setMarginStart(dp(10));
        b.addView(retry, half);
        b.addView(open, other);
        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        at.topMargin = dp(16);
        c.addView(b, at);
        acts = b;
        acts.setVisibility(View.GONE);
        return c;
    }

    private FrameLayout.LayoutParams cardAt() {
        int most = dp(536), room = getResources().getDisplayMetrics().widthPixels - dp(24);
        FrameLayout.LayoutParams p = new FrameLayout.LayoutParams(Math.min(most, room), ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        p.bottomMargin = dp(12);
        return p;
    }

    private TextView text(int sp, int color) {
        TextView v = new TextView(this);
        v.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        v.setTextColor(getColor(color));
        v.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return v;
    }

    private TextView button(int ground, int ink) {
        TextView v = text(16, ink);
        v.setGravity(Gravity.CENTER);
        v.setClickable(true);
        v.setFocusable(true);
        v.setAccessibilityDelegate(new View.AccessibilityDelegate() {
            @Override public void onInitializeAccessibilityNodeInfo(View host, AccessibilityNodeInfo info) {
                super.onInitializeAccessibilityNodeInfo(host, info);
                info.setClassName(Button.class.getName());
            }
        });
        v.setBackground(new RippleDrawable(ColorStateList.valueOf(getColor(R.color.line)), shape(ground, 24, 0), null));
        return v;
    }

    private GradientDrawable shape(int ground, int radius, int edge) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(getColor(ground));
        g.setCornerRadius(dp(radius));
        if (edge != 0) g.setStroke(Math.max(1, dp(1)), getColor(edge));
        return g;
    }

    /** The top of the sheet was sent to another page: the sign-in. It is the app's console's to show, when he says so. */
    private void elsewhere() {
        stuck(R.string.assist_signin, true);
    }

    /**
     * The sheet cannot be Azaria's bar now: the card says why and stays where it floats. The first button tries again
     * — or, for a sign-in, goes to it — and the second opens the app. Nothing else does.
     */
    private void stuck(int words, boolean signin) {
        if (left || isFinishing() || shown) return;
        stuck = true;
        ui.removeCallbacks(again);
        ui.removeCallbacks(silent);
        if (web != null) {
            web.stopLoading();
            web.setVisibility(View.INVISIBLE);
        }
        say(words);
        breath.cancel();
        mark.setScaleY(1);
        mark.setAlpha(1);
        retry.setText(signin ? R.string.assist_enter : R.string.assist_retry);
        retry.setOnClickListener(v -> { if (signin) leave(MainActivity.CONSOLE); else retried(); });
        open.setText(R.string.assist_open_app);
        open.setOnClickListener(v -> leave(null));
        open.setVisibility(signin ? View.GONE : View.VISIBLE);
        acts.setVisibility(View.VISIBLE);
        card.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
    }

    private void retried() {
        if (web == null) { recreate(); return; }
        stuck = false;
        since = SystemClock.elapsedRealtime();
        say(R.string.assist_opening);
        load();
    }

    /**
     * Whether an address is the console's page AS THE SHEET — the one thing the sheet's top frame may show. The
     * console's page without `assist` is the whole console (a page that reloads itself to sign in again drops the
     * word): on a clear ground over another app it would be a console nobody can read.
     */
    private static boolean ours(Uri u) {
        Uri c = Uri.parse(MainActivity.CONSOLE);
        return u != null && u.isHierarchical() && c.getScheme().equals(u.getScheme()) && c.getHost().equals(u.getHost())
                && c.getPort() == u.getPort() && (u.getPath() == null || u.getPath().isEmpty() || "/".equals(u.getPath()))
                && u.getQueryParameter("assist") != null;
    }

    @Override
    protected void onResume() {
        super.onResume();
        Confirm.sheet(this);                // a call or a message asked while the sheet is in front is confirmed here (DGO-4374)
        if (left || unlocking) return;
        if (!unlockFirst(this::open)) open();
    }

    /** Called again while open: the same press, made again. */
    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        fromWake = intent.getBooleanExtra(FROM_WAKE, false);
        ui.removeCallbacks(hold);
        hold.run();
        if (shown && !unlocking && !locked()) press();   // (locked: onResume unlocks, then presses)
        else if (stuck && !unlocking && !locked()) retried();
        else asked = shown;
    }

    private boolean locked() {
        KeyguardManager kg = getSystemService(KeyguardManager.class);
        return kg != null && kg.isKeyguardLocked();
    }

    /**
     * Azaria acts as the owner, so nothing is loaded, shown or heard while the phone is locked: Android's own unlock
     * first, then `then`. Asked at every resume — the sheet shows over the lock screen and may outlive a lock.
     */
    private boolean unlockFirst(Runnable then) {
        if (!locked()) return false;
        unlocking = true;
        if (web != null) web.setVisibility(View.INVISIBLE);
        say(R.string.assist_unlock);
        getSystemService(KeyguardManager.class).requestDismissKeyguard(this, new KeyguardManager.KeyguardDismissCallback() {
            @Override public void onDismissSucceeded() { unlocking = false; then.run(); }
            @Override public void onDismissCancelled() { unlocking = false; finish(); }
            @Override public void onDismissError() { unlocking = false; finish(); }
        });
        return true;
    }

    /** Unlocked and in front: the page is brought once; a page already up is shown again, and pressed if it was asked. */
    private void open() {
        if (shown) {
            show();
            if (asked) press();
        } else if (web == null) {
            stuck(R.string.assist_no_page, false);      // (the unlock's own line stood over the card)
        } else if (stuck) {
            retried();
        } else if (since == 0) {
            since = SystemClock.elapsedRealtime();
            load();
        }
    }

    private void load() {
        if (left || isFinishing()) return;
        // the phone's DGO may be stopped: start it, and give it a moment to answer
        if (!NativeService.running()) {
            try { startForegroundService(new Intent(this, NativeService.class)); } catch (RuntimeException ignored) { }
        }
        web.loadUrl(PAGE);
    }

    private void retry() {
        failed = true;
        ui.removeCallbacks(again);
        ui.removeCallbacks(silent);
        if (shown || left || stuck) return;
        if (SystemClock.elapsedRealtime() - since > START_MS) { stuck(R.string.assist_no_answer, false); return; }
        say(R.string.assist_starting);
        ui.postDelayed(again, 1500);
    }

    /** The bar is up: the sheet is the page from here on. */
    private void show() {
        stuck = false;
        breath.cancel();
        card.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
    }

    /** The assistant's button, pressed while the sheet is open: the bar listens again (app.js BinaAssist). */
    private void press() {
        asked = false;
        web.evaluateJavascript("window.BinaAssist&&BinaAssist.press(" + fromWake + ")", null);
    }

    /** The sheet gives way to one of the app's own screens: the console at `url`, or the first screen (null). */
    private void leave(String url) {
        if (left) return;
        left = true;
        ui.removeCallbacksAndMessages(null);
        if (isFinishing()) return;          // he closed the sheet meanwhile: nothing opens in its place
        if (url == null) startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        else OfficeActivity.show(this, url);
        finish();
    }

    /**
     * What the page may ask of the sheet (app.js assistHost). Every frame of the WebView can reach this object —
     * Azaria's own page inside the bar, which may be another DGO's — so it gives nothing and takes little: it closes
     * the sheet, taps the hand, and opens an address of THIS phone's console that it builds itself from a route.
     * Called on the WebView's thread; everything but {@link #wake} goes to the main one.
     */
    private final class Host {
        /** Whether this press was heard («היי עזריה») and not made: the bar then waits before it sends. */
        @JavascriptInterface
        public boolean wake() {
            return fromWake;
        }

        /** The bar is on the page, open. */
        @JavascriptInterface
        public void ready() {
            ui.post(() -> {
                if (left || isFinishing()) return;
                ui.removeCallbacks(silent);
                shown = true;
                if (!unlocking && !locked()) show();
            });
        }

        /** This DGO has no Azaria, and none came from another computer while the page waited for him. */
        @JavascriptInterface
        public void none() {
            ui.post(() -> stuck(R.string.assist_none, false));
        }

        /** listen: it began to hear · sent: what was said went · none: nobody spoke */
        @JavascriptInterface
        public void haptic(String kind) {
            ui.post(() -> {
                boolean r = Build.VERSION.SDK_INT >= 30;
                int feel = "sent".equals(kind) ? (r ? HapticFeedbackConstants.CONFIRM : HapticFeedbackConstants.CONTEXT_CLICK)
                        : "none".equals(kind) ? (r ? HapticFeedbackConstants.REJECT : HapticFeedbackConstants.LONG_PRESS)
                        : HapticFeedbackConstants.KEYBOARD_TAP;
                web.performHapticFeedback(feel);
            });
        }

        /**
         * His mark, pressed: the conversation in the app's console. Only the route the bar
         * itself builds (app.js mountHomeBar `full`): an app's tile, and one conversation in it — anything else is
         * the console's home.
         */
        @JavascriptInterface
        public void full(String route) {
            boolean ok = route != null && route.matches("#/m/[A-Za-z0-9._-]{1,80}(\\?s=[A-Za-z0-9._%-]{1,120})?");
            ui.post(() -> leave(ok ? MainActivity.CONSOLE + "/" + route : MainActivity.CONSOLE));
        }

        /**
         * The bar was put away while something said in it is still on its way to him: the sheet steps out of the
         * way at once — a clear sheet left in front would take every touch of the app under it — and stays alive
         * behind until the page says {@link #close}. Called again by the button, it comes back as it is.
         */
        @JavascriptInterface
        public void away() {
            ui.post(() -> {
                if (left || isFinishing()) return;
                AzariaVoice.done();
                moveTaskToBack(true);
            });
        }

        /** The bar was put away, and what was said in it is in his conversation. */
        @JavascriptInterface
        public void close() {
            ui.post(AssistActivity.this::finish);
        }
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        if (!media.answered(request, permissions, results)) super.onRequestPermissionsResult(request, permissions, results);
    }

    @Override
    @SuppressWarnings("deprecation")   // the framework Activity's own back, kept for Android 8–12
    public void onBackPressed() {
        // the open bar is a step in the page's history: back puts the bar away, and the bar closes the sheet
        if (shown && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    /**
     * He went elsewhere — another app, the home, the screen off: the bar is put away, as a press beside it does. A
     * recording that was being said ends, what was already said still goes, and the sheet then closes itself; nothing
     * of his conversation is left drawn over a lock screen. A sheet whose bar was not up yet simply ends: a page that
     * came up behind his back would open the bar and listen with nobody there (the second reader, DGO-4357).
     */
    @Override
    protected void onStop() {
        super.onStop();
        if (left || isFinishing() || isChangingConfigurations()) return;
        if (shown) web.evaluateJavascript("window.BinaBubble&&BinaBubble.close()", null);
        else if (!unlocking) finish();      // (Android's unlock may stand over the sheet: it comes back from it)
    }

    @Override
    protected void onDestroy() {
        ui.removeCallbacksAndMessages(null);
        breath.cancel();
        WakeService.hold(false);
        AzariaVoice.done();         // the assistant's session, when it opened this sheet
        if (web != null) {
            if (web.getParent() instanceof ViewGroup) ((ViewGroup) web.getParent()).removeView(web);
            web.destroy();
        }
        super.onDestroy();
    }

    private void say(int words) {
        line.setText(words);
        acts.setVisibility(View.GONE);
        card.setVisibility(View.VISIBLE);
        if (!breath.isStarted()) breath.start();   // (Android's own «remove animations» makes it stand)
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
