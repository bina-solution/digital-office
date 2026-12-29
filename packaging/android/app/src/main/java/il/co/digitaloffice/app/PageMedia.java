package il.co.digitaloffice.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.webkit.PermissionRequest;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.function.Supplier;

/**
 * The camera and the microphone, and nothing else, to the pages that may have them (DGO-3799, DGO-4247) — for every
 * screen of the app that holds a page of the DGO: the console ({@link OfficeActivity}) and Azaria's sheet
 * ({@link AssistActivity}, DGO-4357: the bar's recorder and camera work inside it). One answer, so a page is given the
 * same thing wherever it is shown. The join screen scans the QR the console shows; hear records what is said; Azaria's
 * bar records a voice message and films. The WebView asks the app for VIDEO_CAPTURE or AUDIO_CAPTURE, and the app
 * answers:
 * <ul>
 *   <li>this DGO's own page ({@link CameraOrigins#ours}): once Android gave the app that permission — its own dialog,
 *       the first time only;</li>
 *   <li>a page under the phone's console host ({@link CameraOrigins#nested}): an app of an office the phone is
 *       linked to — hear runs on the herd's other computers, never on the phone — or a tile of the phone's own:
 *       the same, once the owner said yes to that page, a question for each origin while the screen lives, as a
 *       browser asks for each site;</li>
 *   <li>anything else a page asks for (a protected media id), and every other page: refused.</li>
 * </ul>
 * The screen hands it three things: a page's request ({@link #ask}), a request the page gave up
 * ({@link #canceled}), and Android's answer to the dialog ({@link #answered}).
 */
final class PageMedia {

    /** The request code of Android's dialog: the screen passes its onRequestPermissionsResult through {@link #answered}. */
    static final int REQUEST = 2;

    private final Activity screen;
    private final Supplier<String> opened;   // the address the screen was opened on: an office's own hosts are read off it
    private PermissionRequest asking;        // a page's request, held while Android's own dialog is up
    private String[] askingFor;              // what of it the app answers: VIDEO_CAPTURE, AUDIO_CAPTURE
    private boolean dialog;                  // Android's permission dialog is up (one requestPermissions at a time)
    private PermissionRequest prompted;      // a linked office's page's request, held while the owner's question is up
    private AlertDialog question;
    private final Set<String> said = new HashSet<>();   // «origin|resource» the owner gave a linked office's page

    PageMedia(Activity screen, Supplier<String> opened) {
        this.screen = screen;
        this.opened = opened;
    }

    /** A page's getUserMedia reached the app (WebChromeClient.onPermissionRequest): the WebView's own answer is no. */
    void ask(PermissionRequest r) {
        List<String> want = new ArrayList<>();
        for (String what : r.getResources()) {
            if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(what) || PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(what)) {
                want.add(what);
            }
        }
        Uri o = r.getOrigin();
        String at = opened.get();
        if (want.isEmpty() || o == null) {
            r.deny();
            return;
        }
        String[] wanted = want.toArray(new String[0]);
        if (ours(o, at == null ? null : Uri.parse(at))) {
            android(r, wanted);
            return;
        }
        String name = CameraOrigins.nested(o.getScheme(), o.getHost(), o.getPort());
        if (name == null || screen.isFinishing() || screen.isDestroyed()) {
            r.deny();
            return;
        }
        String origin = o.getScheme() + "://" + name + CameraOrigins.LINKED + ":" + o.getPort();
        List<String> unsaid = new ArrayList<>();
        for (String w : wanted) {
            if (!said.contains(origin + "|" + w)) unsaid.add(w);
        }
        if (unsaid.isEmpty()) {
            android(r, wanted);
            return;
        }
        if (prompted != null) {   // one question at a time; the page that asked meanwhile can ask again
            r.deny();
            return;
        }
        boolean mic = unsaid.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE);
        boolean cam = unsaid.contains(PermissionRequest.RESOURCE_VIDEO_CAPTURE);
        int ask = mic && cam ? R.string.media_ask_both : mic ? R.string.media_ask_mic : R.string.media_ask_camera;
        prompted = r;
        try {
            question = new AlertDialog.Builder(screen)
                    .setTitle(R.string.media_ask_title)
                    .setMessage(screen.getString(ask, name))
                    .setPositiveButton(R.string.media_allow, (d, w) -> {
                        if (prompted != r) return;
                        prompted = null;
                        for (String u : unsaid) said.add(origin + "|" + u);
                        android(r, wanted);
                    })
                    .setNegativeButton(R.string.media_deny, null)
                    .setOnDismissListener(d -> {
                        if (question == d) question = null;   // a newer question's may be up already
                        if (prompted != r) return;            // given, or the page gave up
                        prompted = null;
                        r.deny();
                    })
                    .show();
        } catch (RuntimeException e) {   // the window is gone (BadTokenException): no question, no hung request
            question = null;
            prompted = null;
            r.deny();
        }
    }

    /** The page gave its request up (WebChromeClient.onPermissionRequestCanceled). */
    void canceled(PermissionRequest r) {
        if (asking == r) {
            asking = null;
            askingFor = null;
        }
        if (prompted == r) {
            prompted = null;
            if (question != null) question.dismiss();
        }
    }

    /** The Android permission behind a page's resource. */
    private static String permission(String resource) {
        return PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource) ? Manifest.permission.RECORD_AUDIO : Manifest.permission.CAMERA;
    }

    /** A page's request answered once Android gave the app what it needs: its own dialog for what it has not yet. */
    private void android(PermissionRequest r, String[] wanted) {
        List<String> missing = new ArrayList<>();
        for (String w : wanted) {
            String p = permission(w);
            if (screen.checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED && !missing.contains(p)) missing.add(p);
        }
        if (missing.isEmpty()) {
            r.grant(wanted);
            return;
        }
        // One dialog at a time. While Android's is up, a newer request takes the held one's place and is answered by
        // that same dialog: a second requestPermissions would be cancelled at once with empty results, and both
        // pages refused right after the owner pressed Allow (the second reader, DGO-3799).
        if (asking != null) asking.deny();
        asking = r;
        askingFor = wanted;
        if (dialog) return;
        dialog = true;
        screen.requestPermissions(missing.toArray(new String[0]), REQUEST);
    }

    /**
     * Android's answer to the dialog (the screen's onRequestPermissionsResult). False when the answer is to another
     * request than this one's: the screen's own to take.
     */
    boolean answered(int request, String[] permissions, int[] results) {
        if (request != REQUEST) return false;
        dialog = false;
        PermissionRequest r = asking;
        String[] wanted = askingFor;
        asking = null;
        askingFor = null;
        if (r == null || wanted == null) return true;   // the page gave up meanwhile (canceled)
        // A newer request that took the held one's place may want what that dialog did not ask (hear's microphone
        // while the join screen's camera dialog was up): ask for it now. Only after a real answer — an empty one is
        // Android cancelling, and asking again would loop — and what was just asked is never asked twice.
        List<String> asked = new ArrayList<>();
        for (String p : permissions) asked.add(p);
        List<String> unasked = new ArrayList<>();
        boolean all = true;
        for (String w : wanted) {
            String p = permission(w);
            if (screen.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED) continue;
            all = false;
            if (!asked.contains(p) && !unasked.contains(p)) unasked.add(p);
        }
        if (results.length > 0 && !unasked.isEmpty()) {
            asking = r;
            askingFor = wanted;
            dialog = true;
            screen.requestPermissions(unasked.toArray(new String[0]), REQUEST);
            return true;
        }
        // All or nothing: the WebView grants a request only when every resource it asked is given.
        if (all) {
            r.grant(wanted);
        } else {
            // the page says why (connect.js cameraFailed, hear's «אין גישה למיקרופון»: NotAllowedError) and how to give it later
            r.deny();
        }
        return true;
    }

    /** Whether a page's origin is this DGO's own, by the rule of {@link CameraOrigins}. */
    private static boolean ours(Uri origin, Uri opened) {
        if (origin == null) return false;
        return CameraOrigins.ours(origin.getScheme(), origin.getHost(), origin.getPort(),
                opened == null ? null : opened.getScheme(), opened == null ? null : opened.getHost());
    }
}
