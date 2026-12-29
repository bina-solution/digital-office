package il.co.digitaloffice.app;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

import java.io.File;
import java.io.IOException;

/**
 * The office comes back with the phone (DGO-3686).
 *
 * <p>A phone that joined the herd is one of its offices, and an office's link «comes back by itself» (AGENTS.md,
 * The DGOs). The core ran only once somebody opened the app: measured 2026-12-18, the test phone restarted and
 * the hub read «link … state=down» until the app was opened by hand — and the same after an update in place.
 * So the office that ran before the restart, or before the update, is started again: after the phone's boot,
 * and after this app's own replacement.
 *
 * <p>Nothing starts on a phone whose office never ran (its log is the sign): installing the app starts nothing
 * behind its owner's back. And an office its owner STOPPED stays stopped: «עצירה» leaves a mark that only the
 * next start removes — without it a restart of the phone, or an update, brought back the office, its link, and
 * every office that held the phone (the second reader, 2026-12-18). Both broadcasts are among the few Android
 * lets a foreground service start from.
 */
public class Boot extends BroadcastReceiver {

    /** The mark of an office its owner stopped: there from «עצירה» until the office is started again. */
    private static File stopped(Context c) {
        return new File(c.getFilesDir(), "office.stopped");
    }

    /** NativeService says which it was: the owner's stop (true), or a start (false). */
    static void stopped(Context c, boolean by) {
        try {
            if (by) stopped(c).createNewFile();
            else stopped(c).delete();
        } catch (IOException | RuntimeException e) {
            // a mark that could not be written: the office comes back after a restart, as it did before the mark
        }
    }

    @Override
    public void onReceive(Context c, Intent intent) {
        String action = intent == null ? null : intent.getAction();
        if (!Intent.ACTION_BOOT_COMPLETED.equals(action) && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)) return;
        Reminders.rearm(c);                     // Android forgot every alarm: the reminders' file has them (DGO-4374)
        try {
            WakeService.boot(c);                // «היי עזריה», when its switch was on (DGO-4180)
        } catch (RuntimeException e) {
            // a notification that could not be posted: the listening comes back when the owner opens the app
        }
        if (!NativeService.installed(c) || !NativeService.log(c).isFile() || NativeService.running()) return;
        if (stopped(c).exists()) return;
        try {
            c.startForegroundService(new Intent(c, NativeService.class));
        } catch (RuntimeException e) {
            // a phone that forbids this app a start from behind: the office starts when its owner opens it, as before
        }
    }
}
