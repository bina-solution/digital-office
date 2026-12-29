package il.co.digitaloffice.app;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.accessibilityservice.GestureDescription;
import android.graphics.Bitmap;
import android.graphics.Path;
import android.graphics.Rect;
import android.os.Build;
import android.os.Bundle;
import android.view.Display;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * «שליטה בטלפון» (DGO-3686): the accessibility service the owner switches on so that his office can operate
 * the phone as he would — open an app, see the screen, read what is written on it, tap, swipe, type, go home.
 * Android gives an app no other sanctioned way to do any of these (no root, no computer, no debugging), and
 * shows the owner exactly what he is giving before he gives it; off, every one of them is refused by name
 * (Phone.needs). No event is read, kept or sent — the service acts only when the office asks (Phone), and what is
 * asked is in the office's log. While Azaria works on the screen (Steps, DGO-4493), and only then, it is also told THAT
 * an app's screen changed, so he goes on when it stands still and not after a guess of seconds: when, and nothing else.
 */
public class PhoneControl extends AccessibilityService {

    private static volatile PhoneControl live;

    /** The service, while the owner has it on and it can act (see {@link #on}); else null. */
    static PhoneControl get() {
        PhoneControl c = live;
        return alive(c) ? c : null;
    }

    /**
     * On, and able to act. A service Android bound and then cut loose stays an object with no connection: it
     * reads no window and takes no picture, and saying «on» for it sends the owner looking for the fault
     * anywhere but the switch (measured 2026-12-18 after an update in place: «מותר: שליטה בטלפון», and every
     * screen act failed until the switch was turned off and on). Its own info is null exactly then.
     */
    static boolean on() {
        return alive(live);
    }

    private static boolean alive(PhoneControl c) {
        try {
            return c != null && c.getServiceInfo() != null;
        } catch (RuntimeException e) {
            return false;
        }
    }

    /** Said to an office that acts from afar, for a screen that is this office's own. */
    static final String OWN = "המסך שפתוח הוא של הלשכה שבטלפון, והיא אינה נשלטת מרחוק — רק מי שמחזיק את הטלפון מפעיל אותה";

    /**
     * Is a screen of this app in front — or is it unknown what is? Asked for an act from afar only. An office
     * that was given the phone drives the phone; the office that lives in it holds who controls the phone, its
     * secrets and its links, and a tap there would be the owner's own hand (the second reader, 2026-12-18: two
     * taps from afar on «לתת שליטה» gave the phone to a third office). Unknown counts as own: a blind tap is
     * not given to a far caller.
     *
     * The app's own count of its screens (Screens) is asked first: it is true from the moment a screen of the
     * office begins to open, while Android's list of windows is a cache that learns of it a few hundred
     * milliseconds later. The list stays as the second answer.
     */
    boolean ownScreen() {
        if (Screens.shown()) return true;
        String own = getPackageName();
        boolean any = false;
        try {
            for (AccessibilityWindowInfo w : getWindows()) {
                // Azaria's own line over another app (Stage) is not a screen of the office: what is under it is asked
                if (w.getType() == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY) continue;
                AccessibilityNodeInfo root = w.getRoot();
                if (root == null) continue;
                any = true;
                CharSequence pkg = root.getPackageName();
                if (pkg != null && own.contentEquals(pkg)) return true;
            }
        } catch (RuntimeException e) {
            return true;
        }
        if (any) return false;
        AccessibilityNodeInfo root = appRoot();
        CharSequence pkg = root == null ? null : root.getPackageName();
        return pkg == null || own.contentEquals(pkg);
    }

    /** The window a person works in now: the active one, and never Azaria's own line over it. */
    AccessibilityNodeInfo appRoot() {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (!Steps.running()) return root;
        try {
            AccessibilityWindowInfo top = null;
            for (AccessibilityWindowInfo w : getWindows()) {
                if (w.getType() != AccessibilityWindowInfo.TYPE_APPLICATION && w.getType() != AccessibilityWindowInfo.TYPE_SYSTEM) continue;
                if (w.isActive() && w.getRoot() != null) return w.getRoot();
                if (w.getType() == AccessibilityWindowInfo.TYPE_APPLICATION && (top == null || w.getLayer() > top.getLayer())) top = w;
            }
            if (top != null && top.getRoot() != null) return top.getRoot();
        } catch (RuntimeException e) {
            // the list changed under it: the active window's own answer stands
        }
        return root != null && own(root) && Steps.running() ? null : root;
    }

    /** Told that the screen changes, while Azaria works on it; at every other time, no more than before. */
    void listen(boolean on) {
        AccessibilityServiceInfo info = getServiceInfo();
        if (info == null) return;
        int more = AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED | AccessibilityEvent.TYPE_WINDOWS_CHANGED | AccessibilityEvent.TYPE_VIEW_SCROLLED;
        info.eventTypes = on ? AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED | more : AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED;
        setServiceInfo(info);
    }

    /** Is this thing on the screen — a window's root, a field — part of this office's own app? Unknown counts as own. */
    private boolean own(AccessibilityNodeInfo n) {
        CharSequence pkg = n.getPackageName();
        return pkg == null || getPackageName().contentEquals(pkg);
    }

    @Override
    protected void onServiceConnected() {
        live = this;
        Screens.control(this);
    }

    @Override
    public boolean onUnbind(android.content.Intent intent) {
        Steps.gone();
        live = null;
        Screens.control(this);
        return super.onUnbind(intent);
    }

    @Override
    public void onDestroy() {
        Steps.gone();
        live = null;
        Screens.control(this);
        super.onDestroy();
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        if (Steps.running()) Steps.changed(event, getPackageName());
    }

    @Override
    public void onInterrupt() {
    }

    /** One act on the screen, as Phone hands it over. */
    Phone.Answer answer(String op, JSONObject q) throws JSONException {
        // a key (home, back) stays: it is how a far caller leaves this office's screen
        boolean far = q.optBoolean("far");
        if (far && !"key".equals(op) && ownScreen()) return Phone.refuse("permission", OWN);
        // one hand at a time on the screen; Azaria's own steps do not come through here, but for a key (Steps)
        if (("tap".equals(op) || "swipe".equals(op) || "type".equals(op)) && Steps.running()) {
            return Phone.refuse("busy", "עזריה עובד עכשיו על המסך, והפעולה לא בוצעה");
        }
        switch (op) {
            case "screen":
                return shot(far);
            case "screen.read":
                return read(far);
            case "tap": {
                // what Azaria asks on his line is answered by a person's finger, and by nothing else
                if (Steps.onLine(q.getInt("x"), q.getInt("y"))) return Phone.refuse("permission", "על השורה של עזריה לוחץ רק מי שמחזיק את הטלפון");
                Path p = new Path();
                p.moveTo(q.getInt("x"), q.getInt("y"));
                return gesture(p, 60);
            }
            case "swipe": {
                Path p = new Path();
                p.moveTo(q.getInt("x1"), q.getInt("y1"));
                p.lineTo(q.getInt("x2"), q.getInt("y2"));
                return gesture(p, q.optInt("ms", 300));
            }
            case "type":
                return type(q.getString("text"), far);
            case "key":
                return key(q.getString("key"));
            default:
                return Phone.refuse("input", "אין פעולה כזו: " + op);
        }
    }

    // ── the screen, as a picture ───────────────────────────────────────────────────────────────────

    /**
     * The screen now, a PNG. Android lets a service take one a second: a second ask inside it waits and asks again.
     * For a far caller the question «is it the office's own screen» is asked again AFTER the picture exists: a
     * picture takes time, and the wait before a second try is a second in which the office's screen may open.
     */
    private Phone.Answer shot(boolean far) throws JSONException {
        if (Build.VERSION.SDK_INT < 30) return Phone.refuse("unsupported", "צילום מסך דורש אנדרואיד 11 ומעלה");
        for (int attempt = 0; ; attempt++) {
            Bitmap[] got = new Bitmap[1];
            int[] failed = {0};
            CountDownLatch done = new CountDownLatch(1);
            takeScreenshot(Display.DEFAULT_DISPLAY, getMainExecutor(), new TakeScreenshotCallback() {
                @Override
                public void onSuccess(ScreenshotResult r) {
                    try (android.hardware.HardwareBuffer buffer = r.getHardwareBuffer()) {
                        Bitmap hard = Bitmap.wrapHardwareBuffer(buffer, r.getColorSpace());
                        if (hard != null) {
                            got[0] = hard.copy(Bitmap.Config.ARGB_8888, false);
                            hard.recycle();
                        }
                    } catch (RuntimeException | OutOfMemoryError e) {
                        // this runs on the app's main thread: a picture that did not fit must not end the office
                        failed[0] = -1;
                    } finally {
                        done.countDown();
                    }
                }

                @Override
                public void onFailure(int code) {
                    failed[0] = code;
                    done.countDown();
                }
            });
            if (!await(done, 10)) return Phone.refuse("failed", "המסך לא צולם בתוך 10 שניות");
            if (got[0] != null) {
                if (far && ownScreen()) {
                    got[0].recycle();
                    return Phone.refuse("permission", OWN);
                }
                ByteArrayOutputStream png = new ByteArrayOutputStream(1 << 20);
                got[0].compress(Bitmap.CompressFormat.PNG, 100, png);
                JSONObject o = Phone.ok().put("width", got[0].getWidth()).put("height", got[0].getHeight());
                got[0].recycle();
                return new Phone.Answer(o, png.toByteArray());
            }
            if (failed[0] == ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT && attempt == 0) {
                sleep(1100);
                if (far && ownScreen()) return Phone.refuse("permission", OWN);
                continue;
            }
            return Phone.refuse("failed", failed[0] == ERROR_TAKE_SCREENSHOT_SECURE_WINDOW
                    ? "המסך שעל הטלפון מוגן מצילום (היישום שפתוח אוסר זאת)"
                    : "אנדרואיד לא צילם את המסך (שגיאה " + failed[0] + ")");
        }
    }

    // ── the screen, as what is written on it ───────────────────────────────────────────────────────

    private static final int MOST = 400;

    /** What a person would read on the screen, and where each thing is: its text, its bounds, whether it is pressed or typed into. */
    private Phone.Answer read(boolean far) throws JSONException {
        AccessibilityNodeInfo root = appRoot();
        if (root == null) return Phone.refuse("failed", "אין כרגע חלון פתוח שאפשר לקרוא");
        // the window that is read names its own app: for a far caller that is the exact answer, whatever the
        // list of windows said a moment ago
        if (far && own(root)) return Phone.refuse("permission", OWN);
        JSONArray items = new JSONArray();
        walk(root, items, 0);
        if (far && ownScreen()) return Phone.refuse("permission", OWN);
        return new Phone.Answer(Phone.ok().put("package", String.valueOf(root.getPackageName())).put("items", items)
                .put("cut", items.length() >= MOST), null);
    }

    private void walk(AccessibilityNodeInfo n, JSONArray items, int depth) throws JSONException {
        if (n == null || depth > 40 || items.length() >= MOST) return;
        if (n.isVisibleToUser()) {
            // a password field is named and placed, never read — also when its own screen shows it in clear
            CharSequence text = n.isPassword() ? null : n.getText(), desc = n.getContentDescription();
            boolean says = (text != null && text.length() > 0) || (desc != null && desc.length() > 0);
            if (says || n.isClickable() || n.isEditable()) {
                Rect b = new Rect();
                n.getBoundsInScreen(b);
                JSONObject o = new JSONObject();
                if (text != null && text.length() > 0) o.put("text", clip(text));
                if (desc != null && desc.length() > 0) o.put("label", clip(desc));
                if (n.getViewIdResourceName() != null) o.put("id", n.getViewIdResourceName());
                o.put("at", new JSONArray().put(b.left).put(b.top).put(b.right).put(b.bottom));
                if (n.isClickable()) o.put("press", true);
                if (n.isEditable()) o.put("edit", true);
                if (n.isPassword()) o.put("secret", true);
                if (n.isFocused()) o.put("focus", true);
                items.put(o);
            }
        }
        for (int i = 0; i < n.getChildCount(); i++) walk(n.getChild(i), items, depth + 1);
    }

    private static String clip(CharSequence s) {
        return s.length() > 500 ? s.subSequence(0, 500) + "…" : s.toString();
    }

    // ── a finger ───────────────────────────────────────────────────────────────────────────────────

    Phone.Answer gesture(Path path, int ms) throws JSONException {
        GestureDescription g = new GestureDescription.Builder()
                .addStroke(new GestureDescription.StrokeDescription(path, 0, Math.max(1, ms))).build();
        boolean[] did = {false};
        CountDownLatch done = new CountDownLatch(1);
        boolean taken = dispatchGesture(g, new GestureResultCallback() {
            @Override
            public void onCompleted(GestureDescription d) {
                did[0] = true;
                done.countDown();
            }

            @Override
            public void onCancelled(GestureDescription d) {
                done.countDown();
            }
        }, null);
        if (!taken || !await(done, 8) || !did[0]) return Phone.refuse("failed", "אנדרואיד לא ביצע את המחווה");
        return new Phone.Answer(Phone.ok().put("done", true), null);
    }

    /** Text into the field that holds the cursor: what is in the field becomes the text. */
    private Phone.Answer type(String text, boolean far) throws JSONException {
        AccessibilityNodeInfo field = findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (field == null || !field.isEditable()) {
            return Phone.refuse("failed", "אין על המסך שדה כתיבה עם סמן — מקישים עליו קודם");
        }
        if (far && own(field)) return Phone.refuse("permission", OWN);   // the field itself says whose it is
        Bundle args = new Bundle();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text);
        if (!field.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) {
            return Phone.refuse("failed", "השדה לא קיבל את הטקסט");
        }
        return new Phone.Answer(Phone.ok().put("typed", text.length()), null);
    }

    private Phone.Answer key(String key) throws JSONException {
        int action;
        switch (key) {
            case "home":
                action = GLOBAL_ACTION_HOME;
                break;
            case "back":
                action = GLOBAL_ACTION_BACK;
                break;
            case "recents":
                action = GLOBAL_ACTION_RECENTS;
                break;
            case "notifications":
                action = GLOBAL_ACTION_NOTIFICATIONS;
                break;
            default:
                return Phone.refuse("input", "אין מקש כזה: " + key);
        }
        if (!performGlobalAction(action)) return Phone.refuse("failed", "אנדרואיד לא ביצע את " + key);
        return new Phone.Answer(Phone.ok().put("key", key), null);
    }

    private static boolean await(CountDownLatch latch, int seconds) {
        try {
            return latch.await(seconds, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        }
    }

    private static void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
