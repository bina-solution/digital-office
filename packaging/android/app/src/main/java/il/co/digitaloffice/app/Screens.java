package il.co.digitaloffice.app;

import android.app.Activity;
import android.app.Application;
import android.content.Context;
import android.os.Build;
import android.os.Bundle;

import java.util.Collections;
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
 * The same watch keeps the office's screens out of the «recent apps» picture (Android 13 and up): a far office
 * may press «recents» and take a picture of the launcher, and the card there would show the office's last screen.
 */
final class Screens implements Application.ActivityLifecycleCallbacks {

    private static final Set<Activity> SHOWN = Collections.synchronizedSet(Collections.newSetFromMap(new IdentityHashMap<>()));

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

    @Override
    public void onActivityPreCreated(Activity a, Bundle saved) {
        SHOWN.add(a);
    }

    @Override
    public void onActivityCreated(Activity a, Bundle saved) {
        SHOWN.add(a);   // Android 8–9 has no «pre» call
        if (Build.VERSION.SDK_INT >= 33) a.setRecentsScreenshotEnabled(false);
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
    }

    @Override
    public void onActivityPaused(Activity a) {
    }

    @Override
    public void onActivityStopped(Activity a) {
        SHOWN.remove(a);
    }

    @Override
    public void onActivitySaveInstanceState(Activity a, Bundle out) {
    }

    @Override
    public void onActivityDestroyed(Activity a) {
        SHOWN.remove(a);   // a screen that closed itself while it was being created was never stopped
    }
}
