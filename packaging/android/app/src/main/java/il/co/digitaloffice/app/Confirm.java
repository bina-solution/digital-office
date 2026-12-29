package il.co.digitaloffice.app;

import android.app.Activity;
import android.app.Application;
import android.app.Dialog;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.app.KeyguardManager;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.method.ScrollingMovementMethod;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.lang.ref.WeakReference;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Supplier;

/**
 * Approval in place (DGO-4374; the plan of «עזריה בלחיצה»: «כל פעולה מאושרת במקום»): an act that reaches a person —
 * a call, a message — asked while Azaria's press sheet is in front is confirmed on the phone itself, with one
 * tap, before anything is dialled or sent. The owner said it aloud a moment ago and the phone is in his hand:
 * the confirm says what, to whom and the number, over the sheet, and «אישור» does it. «ביטול», back, or thirty
 * seconds with no tap, and nothing is done — answered as that («לא אושר בטלפון», code {@code declined}).
 *
 * <p>When the sheet is not in front nothing here asks anything: an act from the group or from a DGO of the herd
 * is done as it always was (its confirmation is the conversation's own).
 *
 * <p>The one signal is the sheet's: {@link AssistActivity} says it came to the front ({@link #sheet}). From that
 * first word on, Android itself tells this class when a sheet comes to the front and when it leaves it (the
 * app's activity callbacks), so «in front» is the sheet's own state — resumed, not paused — and not a guess: a
 * confirm drawn over the sheet leaves it in front (a second act asked meanwhile is refused «busy», never done
 * unasked), and a sheet that goes away under a confirm ends it as a no, at once.
 */
final class Confirm {

    private Confirm() {
    }

    /** How long the owner has to tap. */
    static final long WAIT_MS = 30_000;

    private static volatile Activity front;                 // the sheet while it is resumed, else null
    private static volatile Class<?> kind;                  // the sheet's class, as it named itself
    private static volatile Dialog up;                      // the confirm on the screen now, if any
    private static final AtomicBoolean asking = new AtomicBoolean(), watching = new AtomicBoolean();

    /** The press sheet came to the front (AssistActivity.onResume). */
    static void sheet(Activity a) {
        kind = a.getClass();
        front = a;
        if (!watching.compareAndSet(false, true)) return;
        a.getApplication().registerActivityLifecycleCallbacks(new Application.ActivityLifecycleCallbacks() {
            @Override
            public void onActivityResumed(Activity x) {
                if (x.getClass() == kind) front = x;
            }

            @Override
            public void onActivityPaused(Activity x) {
                if (x != front) return;
                front = null;
                Dialog d = up;                              // the sheet left the front under a confirm: that is a no
                if (d != null && d.isShowing()) d.dismiss();
            }

            @Override
            public void onActivityCreated(Activity x, Bundle state) {
            }

            @Override
            public void onActivityStarted(Activity x) {
            }

            @Override
            public void onActivityStopped(Activity x) {
            }

            @Override
            public void onActivitySaveInstanceState(Activity x, Bundle state) {
            }

            @Override
            public void onActivityDestroyed(Activity x) {
            }
        });
    }

    /** The sheet, when it is in front now on an unlocked phone; else null. */
    private static Activity sheet() {
        Activity a = front;
        if (a == null || a.isFinishing() || a.isDestroyed()) return null;
        // over the lock screen nothing is drawn: a name, a number and a message's words are not for whoever holds
        // a locked phone
        KeyguardManager km = a.getSystemService(KeyguardManager.class);
        return km != null && km.isKeyguardLocked() ? null : a;
    }

    /** How long the owner's no holds for the same act to the same number after the sheet is gone. */
    static final long NO_HOLDS_MS = 120_000;
    private static volatile String refused;                 // what he said no to last (the act and the number)
    private static volatile long refusedAt;

    /** His no, kept: asked again right after it — the sheet closed, nothing to tap — it is still no. */
    private static Phone.Answer no(String what, String number, String say) {
        refused = what + "\n" + number;
        refusedAt = SystemClock.elapsedRealtime();
        return Phone.refuse("declined", say);
    }

    /**
     * Asks the owner, when the press sheet is in front. Null: go on — he approved, or the sheet is not in front
     * and nothing was asked. Otherwise the refusal to answer with, and nothing is to be done.
     *
     * @param what   the act as a question: «לחייג?», «לשלוח הודעה?»
     * @param whose  whose number it is, as the owner's contacts name them, or null — looked up only when he is asked
     * @param number the number
     * @param text   a message's words, or null
     */
    static Phone.Answer ask(String what, Supplier<String> whose, String number, String text) {
        Activity a = sheet();
        if (a == null) {
            String was = refused;
            if (was != null && was.equals(what + "\n" + number)
                    && SystemClock.elapsedRealtime() - refusedAt < NO_HOLDS_MS) {
                return Phone.refuse("declined", "לא אושר בטלפון: הבעלים לא אישר את זה לפני רגע, והפעולה לא בוצעה. "
                        + "היא תבוצע כשיבקש שוב ויאשר.");
            }
            return null;
        }
        if (!asking.compareAndSet(false, true)) {
            return Phone.refuse("busy", "אישור אחר ממתין על מסך הטלפון, והפעולה לא בוצעה. מנסים שוב אחריו.");
        }
        try {
            String name = whose.get();
            CountDownLatch done = new CountDownLatch(1);
            boolean[] yes = {false};
            Dialog[] shown = {null};
            a.runOnUiThread(() -> {
                try {
                    if (a.isFinishing() || a.isDestroyed()) {
                        done.countDown();
                        return;
                    }
                    shown[0] = dialog(a, what, name, number, text, approved -> {
                        up = null;
                        yes[0] = approved;
                        done.countDown();
                    });
                    up = shown[0];
                } catch (RuntimeException e) {     // the sheet went away between the question and its window
                    done.countDown();
                }
            });
            boolean answered;
            try {
                answered = done.await(WAIT_MS, TimeUnit.MILLISECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                answered = false;
            }
            if (!answered) {
                up = null;
                a.runOnUiThread(() -> {
                    try {
                        if (shown[0] != null && shown[0].isShowing()) shown[0].dismiss();
                    } catch (RuntimeException e) {
                        // its window is already gone
                    }
                });
                return no(what, number, "לא אושר בטלפון: «אישור» לא נלחץ בתוך 30 שניות, והפעולה לא בוצעה.");
            }
            if (yes[0]) {
                refused = null;
                return null;
            }
            return no(what, number, "לא אושר בטלפון: הבעלים בחר שלא, והפעולה לא בוצעה.");
        } finally {
            asking.set(false);
        }
    }

    private interface Decided {
        void say(boolean approved);
    }

    /** The confirm itself, in the app's own look (PhoneActivity's cards and buttons): shown, and answered once. */
    private static Dialog dialog(Activity a, String what, String name, String number, String text, Decided decided) {
        Dialog d = new Dialog(a);
        d.requestWindowFeature(Window.FEATURE_NO_TITLE);
        AtomicBoolean said = new AtomicBoolean();

        LinearLayout box = new LinearLayout(a);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        box.setPadding(dp(a, 22), dp(a, 20), dp(a, 22), dp(a, 16));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(a.getColor(R.color.surface));
        bg.setStroke(Math.max(1, dp(a, 1)), a.getColor(R.color.line));
        bg.setCornerRadius(dp(a, 18));
        box.setBackground(bg);

        box.addView(line(a, what, 18, true, R.color.text));
        if (name != null && !name.isEmpty()) box.addView(line(a, name, 17, true, R.color.text), top(a, 10));
        TextView digits = line(a, number, 16, false, name == null || name.isEmpty() ? R.color.text : R.color.muted);
        digits.setTextDirection(View.TEXT_DIRECTION_LTR);      // a number reads left to right…
        digits.setGravity(Gravity.RIGHT);                      // …and sits under the name, where a Hebrew line starts
        box.addView(digits, top(a, name == null || name.isEmpty() ? 10 : 2));
        if (text != null && !text.isEmpty()) {
            TextView words = line(a, text, 15, false, R.color.text);
            words.setMaxLines(8);                              // a longer message scrolls: what he approves, he can read
            words.setMovementMethod(new ScrollingMovementMethod());
            words.setVerticalScrollBarEnabled(true);
            words.setPadding(dp(a, 12), dp(a, 10), dp(a, 12), dp(a, 10));
            GradientDrawable in = new GradientDrawable();
            in.setColor(a.getColor(R.color.surface_2));
            in.setCornerRadius(dp(a, 10));
            words.setBackground(in);
            box.addView(words, top(a, 12));
        }
        box.addView(line(a, a.getString(R.string.confirm_wait), 12, false, R.color.muted), top(a, 12));

        LinearLayout buttons = new LinearLayout(a);
        buttons.setOrientation(LinearLayout.HORIZONTAL);
        TextView yes = button(a, a.getString(R.string.confirm_yes), R.color.accent, R.color.accent_ink);
        TextView no = button(a, a.getString(R.string.confirm_no), R.color.ok_soft, R.color.text);
        yes.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
            if (said.compareAndSet(false, true)) decided.say(true);
            d.dismiss();
        });
        no.setOnClickListener(v -> d.cancel());
        LinearLayout.LayoutParams wide = new LinearLayout.LayoutParams(0, dp(a, 48), 1);
        buttons.addView(yes, wide);
        LinearLayout.LayoutParams second = new LinearLayout.LayoutParams(0, dp(a, 48), 1);
        second.setMarginStart(dp(a, 10));
        buttons.addView(no, second);
        box.addView(buttons, top(a, 16));

        d.setContentView(box);
        d.setCanceledOnTouchOutside(false);     // a stray touch beside it neither dials nor refuses
        // back, «ביטול», the sheet leaving the front under it (sheet()'s callbacks dismiss it): whatever ends it
        // without «אישור» is a no
        d.setOnDismissListener(x -> {
            if (said.compareAndSet(false, true)) decided.say(false);
        });
        Window w = d.getWindow();
        if (w != null) {
            w.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            w.setLayout(Math.min(a.getResources().getDisplayMetrics().widthPixels - dp(a, 40), dp(a, 380)),
                    ViewGroup.LayoutParams.WRAP_CONTENT);
        }
        d.show();
        return d;
    }

    private static TextView line(Activity a, String s, int sp, boolean bold, int color) {
        TextView t = new TextView(a);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(a.getColor(color));
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setTextDirection(View.TEXT_DIRECTION_FIRST_STRONG_RTL);
        return t;
    }

    private static TextView button(Activity a, String label, int fill, int ink) {
        TextView b = line(a, label, 16, true, ink);
        b.setGravity(Gravity.CENTER);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(a.getColor(fill));
        bg.setCornerRadius(dp(a, 12));
        b.setBackground(bg);
        b.setClickable(true);
        b.setFocusable(true);
        return b;
    }

    private static LinearLayout.LayoutParams top(Activity a, int topDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(a, topDp);
        return lp;
    }

    private static int dp(Activity a, int v) {
        return Math.round(v * a.getResources().getDisplayMetrics().density);
    }
}
