package il.co.digitaloffice.app;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.Bundle;
import android.os.RemoteException;
import android.provider.Settings;
import android.service.voice.VoiceInteractionService;
import android.service.voice.VoiceInteractionSession;
import android.service.voice.VoiceInteractionSessionService;
import android.speech.RecognitionListener;
import android.speech.RecognitionService;
import android.speech.SpeechRecognizer;
import android.util.Log;

import java.util.List;

/**
 * Azaria as the phone's digital assistant, the way Android's own assistants are one (DGO-4180): a voice interaction
 * service. Android lists an app in «אפליקציית עוזר דיגיטלי» by its ACTION_ASSIST screen alone ({@link AssistActivity})
 * on the AOSP code read (AssistantRoleBehavior), and this service is the other way it lists one — the way the
 * assistants Samsung's side key names are made — so either lists Azaria. Enabled on Android 12+ only
 * (values-v31/bools.xml): on Android 10–11 the assistant's recognition service became the phone's speech recognizer
 * (VoiceInteractionManagerService, android10/11), and nothing of this app's may replace that.
 *
 * <p>No app may make itself the assistant: ROLE_ASSISTANT is not requestable, the owner picks it in the system's
 * settings, and PhoneActivity's row opens that page and says whether it is Azaria now.
 *
 * <p>Pressed and held (power or home): the system shows a session ({@link Session}), which opens Azaria's sheet. Heard
 * («היי עזריה», {@link WakeService}): the same session, asked by this service — the one door Android leaves an
 * assistant to open its screen from the background.
 */
public class AzariaVoice extends VoiceInteractionService {

    private static final String TAG = "dgo-voice";
    private static volatile AzariaVoice ready;

    @Override
    public void onReady() {
        super.onReady();
        ready = this;
    }

    @Override
    public void onShutdown() {
        ready = null;
        super.onShutdown();
    }

    /** The lock screen's assistant button (voice_interaction.xml supportsLaunchVoiceAssistFromKeyguard): the sheet, which asks for the unlock first. */
    @Override
    public void onLaunchVoiceAssistFromKeyguard() {
        try {
            showSession(new Bundle(), 0);
        } catch (RuntimeException e) {
            Log.w(TAG, "keyguard: " + e);
        }
    }

    /** Opens Azaria's sheet through the assistant's session; false when Azaria is not the phone's assistant now. */
    static boolean show(Context c) {
        AzariaVoice v = ready;
        if (v == null || !isActiveService(c, new ComponentName(c, AzariaVoice.class))) return false;
        try {
            Bundle b = new Bundle();
            b.putBoolean(AssistActivity.FROM_WAKE, true);
            v.showSession(b, 0);        // no SHOW_WITH_ASSIST: nothing of the screen under it is read
            return true;
        } catch (RuntimeException e) {
            Log.w(TAG, "session: " + e);
            return false;
        }
    }

    /** Whether Azaria holds the phone's assistant role now, by its screen or by this service. */
    static boolean isAssistant(Context c) {
        if (android.os.Build.VERSION.SDK_INT >= 29) {
            android.app.role.RoleManager rm = c.getSystemService(android.app.role.RoleManager.class);
            if (rm != null && rm.isRoleAvailable(android.app.role.RoleManager.ROLE_ASSISTANT)) {
                return rm.isRoleHeld(android.app.role.RoleManager.ROLE_ASSISTANT);
            }
        }
        String a = Settings.Secure.getString(c.getContentResolver(), "assistant");   // Android 8–9: the setting itself
        return a != null && a.startsWith(c.getPackageName() + "/");
    }

    /** The sessions' service: each press makes one session. */
    public static class Sessions extends VoiceInteractionSessionService {
        @Override
        public VoiceInteractionSession onNewSession(Bundle args) {
            return new Session(this);
        }
    }

    private static volatile Session shown;

    /** Azaria's sheet closed: its session ends with it. */
    static void done() {
        Session s = shown;
        shown = null;
        if (s != null) {
            try { s.hide(); } catch (RuntimeException ignored) { }
        }
    }

    /**
     * One press (or one «היי עזריה»): Azaria's sheet, opened as the assistant's own screen. The session draws no
     * window of its own (Android's guidance for an assistant with an activity: setUiEnabled(false) in
     * onPrepareShow) — an empty one would lie over the sheet and take its taps — and it ends when the sheet closes.
     */
    static class Session extends VoiceInteractionSession {
        Session(Context c) { super(c); }

        @Override
        public void onPrepareShow(Bundle args, int flags) {
            super.onPrepareShow(args, flags);
            setUiEnabled(false);
        }

        @Override
        public void onShow(Bundle args, int flags) {
            super.onShow(args, flags);
            Intent i = new Intent(getContext(), AssistActivity.class);
            if (args != null && args.getBoolean(AssistActivity.FROM_WAKE)) i.putExtra(AssistActivity.FROM_WAKE, true);
            try {
                startAssistantActivity(i);
                shown = this;
            } catch (RuntimeException e) {
                Log.w(TAG, "sheet: " + e);
                hide();
            }
        }

        @Override
        public void onHide() {
            if (shown == this) shown = null;
            super.onHide();
        }
    }

    /**
     * The recognition service Android requires of an assistant's service. It is never the phone's own: it hands every
     * request to the phone's recognizer — the one the system names, else the first that is not this app's — so a
     * keyboard or an app that ends up asking it hears exactly what it heard before.
     */
    public static class Recognizer extends RecognitionService {
        private SpeechRecognizer inner;

        @Override
        protected void onStartListening(Intent intent, Callback cb) {
            ComponentName other = other(this);
            if (other == null) { error(cb, SpeechRecognizer.ERROR_CLIENT); return; }
            release();
            inner = SpeechRecognizer.createSpeechRecognizer(this, other);
            inner.setRecognitionListener(new RecognitionListener() {
                @Override public void onReadyForSpeech(Bundle p) { try { cb.readyForSpeech(p); } catch (RemoteException ignored) { } }
                @Override public void onBeginningOfSpeech() { try { cb.beginningOfSpeech(); } catch (RemoteException ignored) { } }
                @Override public void onRmsChanged(float db) { try { cb.rmsChanged(db); } catch (RemoteException ignored) { } }
                @Override public void onBufferReceived(byte[] b) { try { cb.bufferReceived(b); } catch (RemoteException ignored) { } }
                @Override public void onEndOfSpeech() { try { cb.endOfSpeech(); } catch (RemoteException ignored) { } }
                @Override public void onError(int e) { error(cb, e); release(); }
                @Override public void onResults(Bundle r) { try { cb.results(r); } catch (RemoteException ignored) { } release(); }
                @Override public void onPartialResults(Bundle r) { try { cb.partialResults(r); } catch (RemoteException ignored) { } }
                @Override public void onEvent(int t, Bundle p) { }
            });
            inner.startListening(intent);
        }

        @Override
        protected void onCancel(Callback cb) { if (inner != null) inner.cancel(); release(); }

        @Override
        protected void onStopListening(Callback cb) { if (inner != null) inner.stopListening(); }

        @Override
        public void onDestroy() { release(); super.onDestroy(); }

        private void release() {
            if (inner != null) { try { inner.destroy(); } catch (RuntimeException ignored) { } inner = null; }
        }

        private static void error(Callback cb, int code) {
            try { cb.error(code); } catch (RemoteException ignored) { }
        }

        /** the phone's recognizer that is not this app's: the system's choice first, then the first listed */
        static ComponentName other(Context c) {
            String mine = c.getPackageName();
            String set = Settings.Secure.getString(c.getContentResolver(), "voice_recognition_service");
            ComponentName named = set == null || set.isEmpty() ? null : ComponentName.unflattenFromString(set);
            if (named != null && !mine.equals(named.getPackageName())) return named;
            List<ResolveInfo> l = c.getPackageManager().queryIntentServices(new Intent(RecognitionService.SERVICE_INTERFACE), PackageManager.GET_META_DATA);
            ComponentName first = null;
            for (ResolveInfo r : l) {
                if (r.serviceInfo == null || mine.equals(r.serviceInfo.packageName)) continue;
                ComponentName cn = new ComponentName(r.serviceInfo.packageName, r.serviceInfo.name);
                if (r.serviceInfo.packageName.startsWith("com.google.")) return cn;
                if (first == null) first = cn;
            }
            return first;
        }
    }
}
