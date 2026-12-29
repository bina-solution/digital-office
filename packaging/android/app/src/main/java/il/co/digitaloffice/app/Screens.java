package il.co.digitaloffice.app;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.Application;
import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;

import java.util.Collections;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.Set;

/**
 * Which of this office's own screens are on the display — known inside the app's process, the moment it
 * happens (DGO-3686).
 *
 * An office that was given the phone drives the phone, never the office that lives in it (PhoneControl.OWN).
 * Asking Android which windows are up answers a few hundred milliseconds late: the list comes from a cache that
 * a window event refreshes, and a window that was just added has no content to name yet. In that gap two taps
 * from afar landed on «לתת שליטה» (the second reader, 2026-12-18). The app itself knows first: a screen of its
 * own is counted from the moment Android begins to create or start it — before one pixel of it is drawn or a
 * touch can reach it — until it is stopped.
 *
 * The same watch keeps the office's screens out of the «recent apps» picture while «שליטה בטלפון» is on (Android 13
 * and up): a far office may press «recents» and take a picture of the launcher, and the card there would show the
 * office's last screen. While it is off nobody can look from afar, and the card is as every app's: it was hidden
 * always, and the owner found an empty card among his open apps (DGO-4116). A hidden card has the mark's own colour.
 */
final class Screens implements Application.ActivityLifecycleCallbacks {

    private static final Set<Activity> SHOWN = Collections.synchronizedSet(Collections.newSetFromMap(new IdentityHashMap<>()));

    /** Every screen that lives, shown or behind: control may be switched on while one is up. */
    private static final Set<Activity> ALIVE = Collections.synchronizedSet(Collections.newSetFromMap(new IdentityHashMap<>()));

    /**
     * The tasks whose card holds a screen of the office, by number: kept past this process, as the cards are. No mark at
     * all is «not known» (an update from an app that kept none), and counts as every task.
     */
    private static final String PICTURED = "card.pictured";

    /** Did the card take the screen that is leaving? Android takes it as the screen begins to leave, not when it has left. */
    private static boolean taken;

    private Screens() {
    }

    /** Called once, when the app's process starts (LogProvider.onCreate: a provider is created before any screen). */
    static void watch(Context c) {
        Context app = c == null ? null : c.getApplicationContext();
        if (app instanceof Application) ((Application) app).registerActivityLifecycleCallbacks(new Screens());
    }

    /** Is a screen of this office on the display, or on its way there? */
    static boolean shown() {
        return !SHOWN.isEmpty();
    }

    /**
     * May the card hold this screen? Not while control is on, and never the screen that leads to its switch: from
     * there the owner goes on to Android's settings, and control comes on behind the office's back.
     */
    private static boolean mayShow(Activity a) {
        return !PhoneControl.on() && !(a instanceof PhoneActivity);
    }

    private static void card(Activity a) {
        if (Build.VERSION.SDK_INT < 33) return;
        boolean show = mayShow(a);
        a.setRecentsScreenshotEnabled(show);
        a.setTaskDescription(new ActivityManager.TaskDescription.Builder()
                .setBackgroundColor(a.getColor(show ? R.color.bg : R.color.tile)).build());
    }

    private static SharedPreferences marks(Context c) {
        return c.getSharedPreferences("office", Context.MODE_PRIVATE);
    }

    private static void mark(Context c, int task, boolean pictured) {
        Set<String> now = new HashSet<>(marks(c).getStringSet(PICTURED, Collections.emptySet()));
        if (pictured) now.add(String.valueOf(task));
        else now.remove(String.valueOf(task));
        marks(c).edit().putStringSet(PICTURED, now).apply();
    }

    /**
     * «שליטה בטלפון» came on or went (PhoneControl). Once it is on, no card takes a screen of the office. One that was
     * taken before stays in Android's hands and cannot be taken back, so the card itself goes. The office runs on — it
     * is a service, not a screen — and opens from its icon.
     *
     * One way is left: a see-through window of the system's over a screen of the office (a permission it asks for) is
     * the task's top, and Android goes by the top. The card then shows what is behind it (DGO-4191).
     */
    static void control(Context c) {
        if (Build.VERSION.SDK_INT < 33) return;
        synchronized (ALIVE) {
            for (Activity a : ALIVE) card(a);
        }
        // a screen that is up is hidden from here on; one on its way out is settled when it has left (onActivityStopped)
        if (PhoneControl.on() && !shown()) dropPictured(c);
    }

    private static void dropPictured(Context c) {
        Set<String> pictured = marks(c).getStringSet(PICTURED, null);
        Set<String> left = new HashSet<>();
        for (ActivityManager.AppTask t : c.getSystemService(ActivityManager.class).getAppTasks()) {
            try {
                ActivityManager.RecentTaskInfo info = t.getTaskInfo();
                String id = String.valueOf(info.taskId);
                if (pictured != null && !pictured.contains(id)) continue;
                // Android's settings, opened from a screen of the office into its own task: that page is what the card
                // will hold, and the owner is on it — it is where he switched control on
                ComponentName top = info.topActivity;
                String on = top == null ? "" : top.getPackageName();
                if (on.endsWith(".settings") || on.endsWith(".accessibility")) left.add(id);   // the second is Samsung's
                else t.finishAndRemoveTask();
            } catch (RuntimeException e) {
                // the owner swept the card away at that very moment: there is nothing left to take
            }
        }
        marks(c).edit().putStringSet(PICTURED, left).apply();
    }

    @Override
    public void onActivityPreCreated(Activity a, Bundle saved) {
        SHOWN.add(a);
    }

    @Override
    public void onActivityCreated(Activity a, Bundle saved) {
        SHOWN.add(a);   // Android 8–9 has no «pre» call
        ALIVE.add(a);
        card(a);
    }

    @Override
    public void onActivityPreStarted(Activity a) {
        SHOWN.add(a);
    }

    @Override
    public void onActivityStarted(Activity a) {
        SHOWN.add(a);
    }

    @Override
    public void onActivityResumed(Activity a) {
        taken = false;
        card(a);   // control may have come on, or gone, while this screen was behind
    }

    @Override
    public void onActivityPaused(Activity a) {
        taken = mayShow(a);
    }

    @Override
    public void onActivityStopped(Activity a) {
        SHOWN.remove(a);
        if (Build.VERSION.SDK_INT < 33 || shown()) return;
        // the last screen to leave is the one the card holds — and control may have come on while it was leaving
        mark(a, a.getTaskId(), taken);
        if (taken && PhoneControl.on()) dropPictured(a.getApplicationContext());
    }

    @Override
    public void onActivitySaveInstanceState(Activity a, Bundle out) {
    }

    @Override
    public void onActivityDestroyed(Activity a) {
        SHOWN.remove(a);   // a screen that closed itself while it was being created was never stopped
        ALIVE.remove(a);
    }
}
