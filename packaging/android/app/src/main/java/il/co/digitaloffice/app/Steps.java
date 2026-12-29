package il.co.digitaloffice.app;

import android.app.KeyguardManager;
import android.content.Context;
import android.graphics.Path;
import android.graphics.Rect;
import android.graphics.Region;
import android.media.AudioManager;
import android.media.AudioRecordingConfiguration;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.locks.ReentrantLock;

/**
 * Azaria works on the screen (DGO-4493): a few steps at a time, each named by what is written on the thing — «press
 * Songs», «write this», «find that further down» — done here on the phone, with no trip to the office between one press
 * and the next. Before, every tap was a request of its own, with a fixed wait and a picture after it: 18–19 seconds each
 * (DGO-4403).
 *
 * <p>What holds for every step:
 * <ul>
 * <li>the thing is looked for on the screen as it is now, until it is there or its time is over — never at a point
 *     somebody remembered;
 * <li>two that fit are said back, never guessed;
 * <li>a press that sends or deletes is asked first, on the phone, whatever the asker said of it, and one that pays is
 *     never made: the person makes it;
 * <li>nothing is pressed in the office's own app, in the phone's settings, or where a permission is given ({@link #whose});
 * <li>the person's finger on the screen ends it at once, and while he writes or speaks no group of steps begins;
 * <li>all of these are asked right before the press itself ({@link #may}), and not only when the step began;
 * <li>nothing is said to be done before the screen shows it.
 * </ul>
 *
 * <p>One run at a time holds the screen. Between two groups of steps — the office thinks — Azaria stays on it and says so.
 */
final class Steps implements Stage.Watcher {

    /** How long one group of steps may take before it answers with what is left: the asker waits on a line. */
    private static final long GROUP_MS = 40_000;
    /** How long he stands and waits for the next group. */
    private static final long THINK_MS = 60_000;
    private static final long ASK_MS = 25_000;
    /** A screen on its way to another is nobody's for a moment: how long he looks before he says so. */
    private static final long TURNS_MS = 1500;

    private static Steps live;
    private static volatile long moved;                          // the last thing any app's screen said of itself

    private final PhoneControl phone;
    private final String id;
    private final Stage stage;
    private final ReentrantLock hand = new ReentrantLock();      // one group at a time
    private final Object ending = new Object();
    private final List<String> did = new ArrayList<>();
    private volatile String over;                                // why the run ended: "touch", "stop", "done"…, or null
    private volatile long waitsSince;
    private volatile boolean beside;                             // his finger was on the screen while a question was up
    private int presses, steps;                                  // his presses, and the steps he did
    private boolean keys;                                        // the keyboard that is up is one he opened himself
    private boolean anyway;                                      // «go on now», though he writes or speaks: asked once a run
    private long began, asked;
    private String line = "", next = "";

    /** What starts another app's screen: Phone's own way, so every start is one ({@code app.open}, {@code app.ask}). */
    interface Opener {
        Phone.Answer open(JSONObject q) throws JSONException;
    }

    private Steps(PhoneControl phone, String id) {
        this.phone = phone;
        this.id = id;
        this.stage = new Stage(phone, this);
        this.began = SystemClock.elapsedRealtime();
        new Thread(this::watch, "azaria-lock").start();
    }

    /** The phone was locked, or its screen went dark: the run is over, and no word of it stays over the lock. */
    private void watch() {
        do {
            sleepQuiet(400);
            if (locked(phone)) {
                finish("locked");
                stage.hide();
                return;
            }
        } while (over == null || stage.up());
    }

    // ── the doors ──────────────────────────────────────────────────────────────────────────────────────

    /** Does Azaria hold the screen now? His own windows are on it then, and the screen's changes are listened to. */
    static boolean running() {
        Steps s = live;
        return s != null && s.over == null;
    }

    /** An app's screen changed: when, and nothing else of it. */
    static void changed(AccessibilityEvent e, String own) {
        CharSequence pkg = e.getPackageName();
        if (pkg != null && !own.contentEquals(pkg)) moved = SystemClock.uptimeMillis();
    }

    /** Is this point on Azaria's own line — where only the person presses? */
    static boolean onLine(int x, int y) {
        Steps s = live;
        return s != null && s.stage.dockAt().contains(x, y);
    }

    /** The service is going: nothing of it stays on the screen. */
    static void gone() {
        Steps s = live;
        if (s == null) return;
        s.finish("gone");
        s.stage.hide();
        live = null;
    }

    static Phone.Answer stop() throws JSONException {
        Steps s = live;
        boolean stopped = s != null && s.finish("office");
        if (stopped) s.stage.end("עצרתי", "הלשכה ביקשה לעצור", s.did, "done", null);
        return new Phone.Answer(Phone.ok().put("stopped", stopped), null);
    }

    static Phone.Answer go(PhoneControl phone, Opener opener, JSONObject q) throws JSONException {
        String id = q.optString("run");
        JSONArray steps = q.getJSONArray("steps");
        if (locked(phone)) return Phone.refuse("locked", "הטלפון נעול או שהמסך כבוי, ועזריה לא עובד על מסך נעול");
        Steps s;
        synchronized (Steps.class) {
            s = live;
            if (s == null || s.over != null) {
                if (s != null && s.id.equals(id) && !q.optBoolean("new")) return s.answer(new JSONArray(), 0);
                if (s != null) s.stage.hide();
                s = live = new Steps(phone, id);
                phone.listen(true);
            } else if (!s.id.equals(id)) {
                return Phone.refuse("busy", "עזריה עובד עכשיו על המסך במשימה אחרת, והבקשה לא התחילה");
            }
        }
        // the same run asked again while its last steps are still being done: whoever asked has gone, and would not be heard
        if (!s.hand.tryLock()) return Phone.refuse("busy", "עזריה עוד עושה את הצעדים הקודמים, והבקשה לא התחילה");
        try {
            return s.group(opener, steps);
        } catch (JSONException | RuntimeException | StackOverflowError | OutOfMemoryError e) {
            // whatever it was, the screen is let go: a run nobody ends would hold it, and his card, for good
            Log.w("azaria-screen", "a group of steps broke", e);
            if (s.finish("failed")) s.stage.end("עצרתי באמצע", "משהו השתבש אצלי, ולא נגעתי בכלום מאז", s.did, "oops", null);
            if (e instanceof JSONException) throw (JSONException) e;
            return Phone.refuse("failed", "העבודה על המסך נעצרה בתקלה: " + e.getClass().getSimpleName());
        } finally {
            s.hand.unlock();
        }
    }

    private static boolean locked(Context c) {
        KeyguardManager lock = c.getSystemService(KeyguardManager.class);
        PowerManager power = c.getSystemService(PowerManager.class);
        return (lock != null && lock.isKeyguardLocked()) || (power != null && !power.isInteractive());
    }

    // ── the person ─────────────────────────────────────────────────────────────────────────────────────

    @Override
    public void touched() {
        // a finger beside a question is not an answer to it: he may look around before he answers, and what he moved is
        // looked for again after it (guard)
        if (stage.asking()) beside = true;
        else letGo("touch", "נגעת במסך, אז עצרתי");
    }

    @Override
    public void stopped() {
        letGo("stop", "עצרתי");
    }

    private void letGo(String why, String say) {
        if (finish(why)) stage.end(say, "לא נגעתי בכלום מאז", did, "aside", null);
    }

    /** The run ends here, once: true for whoever ended it, and he says the last words. */
    private boolean finish(String why) {
        synchronized (ending) {
            if (over != null) return false;
            over = why;
        }
        stage.unask();
        phone.listen(false);
        return true;
    }

    // ── a group of steps ───────────────────────────────────────────────────────────────────────────────

    private static final class Stop extends Exception {
        final String state;
        final JSONObject more;

        Stop(String state, JSONObject more) {
            super(state, null, false, false);
            this.state = state;
            this.more = more;
        }
    }

    private static Stop why(String state, String words) throws JSONException {
        return new Stop(state, new JSONObject().put("why", words));
    }

    private Phone.Answer group(Opener opener, JSONArray steps) throws JSONException {
        waitsSince = 0;
        long until = SystemClock.elapsedRealtime() + GROUP_MS;
        JSONArray out = new JSONArray();
        int i = 0;
        try {
            his();
            // his card is on the screen before anything on it moves: what he does is said, and there is a button that stops him
            JSONObject first = steps.getJSONObject(0);
            String kind = first.optString("do");
            if (!"ask".equals(kind) && !"done".equals(kind) && !"stuck".equals(kind)) {
                words(first);
                speak(null);
            }
            boolean last = "done".equals(steps.getJSONObject(steps.length() - 1).optString("do"));
            for (; i < steps.length(); i++) {
                if (SystemClock.elapsedRealtime() > until) break;
                JSONObject step = steps.getJSONObject(i);
                long t = SystemClock.elapsedRealtime();
                JSONObject r = new JSONObject().put("do", step.getString("do"));
                out.put(r);
                try {
                    if (over != null) throw new Stop("stopped", null);
                    String state = one(opener, step, r);
                    r.put("state", state).put("ms", SystemClock.elapsedRealtime() - t);
                    this.steps++;
                    // how long the whole will be nobody knows before its last group: two more are always expected
                    int left = steps.length() - i - 1 + (last ? 0 : 2);
                    stage.far(this.steps / (float) (this.steps + left));
                } catch (Stop e) {
                    r.put("state", over != null ? "stopped" : e.state).put("ms", SystemClock.elapsedRealtime() - t);
                    if (e.more != null) {
                        for (java.util.Iterator<String> k = e.more.keys(); k.hasNext(); ) {
                            String n = k.next();
                            r.put(n, e.more.get(n));
                        }
                    }
                    break;
                }
            }
        } catch (Stop e) {
            out.put(new JSONObject().put("do", "start").put("state", over != null ? "stopped" : e.state));
        }
        keys = keyboard();
        if (over == null) think();
        return answer(out, steps.length() - i);
    }

    private Phone.Answer answer(JSONArray results, int left) throws JSONException {
        JSONObject o = Phone.ok().put("run", id).put("results", results).put("left", Math.max(0, left)).put("presses", presses)
                .put("ms", SystemClock.elapsedRealtime() - began).put("asked_ms", asked);
        if (over != null) o.put("over", over);
        // what is on the screen now, for whoever says the next steps: the same words a step names
        if (over == null || "done".equals(over)) o.put("screen", screen());
        return new Phone.Answer(o, null);
    }

    /** The office thinks: he stands at his line and says so, and lets go of the screen if nothing comes. */
    private void think() {
        long mine = waitsSince = SystemClock.elapsedRealtime();
        stage.home("think");
        new Thread(() -> {
            sleepQuiet(1500);
            if (waitsSince == mine && over == null) stage.say("חושב על הצעד הבא", "", null);
            sleepQuiet(THINK_MS - 1500);
            if (waitsSince == mine && finish("silent")) stage.end("עצרתי באמצע", "לא קיבלתי המשך מהלשכה", did, "oops", null);
        }, "azaria-waits").start();
    }

    /** The screen is the person's while he writes or speaks: nothing moves under his hands until he is done or says so. */
    private void his() throws Stop {
        boolean talks = !anyway && speaking();
        if (anyway || !talks && !writing()) return;
        long t = SystemClock.elapsedRealtime();
        boolean[] open = {true};
        Thread watch = new Thread(() -> {
            do sleepQuiet(300); while (open[0] && (writing() || speaking()));
            if (open[0]) stage.unask();          // he is done: it goes on by itself
        }, "azaria-waits-for-him");
        watch.start();
        int said = stage.ask(talks ? "אני מחכה שתסיים לדבר" : "אני מחכה שתסיים לכתוב", null,
                new String[]{steps == 0 ? "להתחיל עכשיו" : "להמשיך עכשיו", "לא עכשיו"}, ASK_MS, null);
        open[0] = false;
        asked += SystemClock.elapsedRealtime() - t;
        if (over != null) throw new Stop("stopped", null);
        anyway = said == 0;
        if (anyway || said == -1 && !writing() && !speaking()) return;
        if (finish(said == 1 ? "declined" : "writing")) {
            String not = steps == 0 ? "אז לא התחלתי" : "אז לא המשכתי";
            stage.end(said == 1 ? "בסדר, לא עכשיו" : speaking() ? "עדיין מדברים, " + not : "עדיין כותבים, " + not, "", did, "done", null);
        }
        throw new Stop("stopped", null);
    }

    private boolean writing() {
        return !keys && keyboard();
    }

    private boolean keyboard() {
        for (AccessibilityWindowInfo w : phone.getWindows()) if (w.getType() == AccessibilityWindowInfo.TYPE_INPUT_METHOD) return true;
        return false;
    }

    /**
     * A call, one that rings, or an app that records him. The office's own ear for its name (WakeService) listens all day
     * under a source of its own and is not him speaking; who dictates has the keyboard up.
     */
    private boolean speaking() {
        AudioManager audio = phone.getSystemService(AudioManager.class);
        if (audio == null) return false;
        if (audio.getMode() != AudioManager.MODE_NORMAL) return true;
        for (AudioRecordingConfiguration c : audio.getActiveRecordingConfigurations()) {
            int from = c.getClientAudioSource();
            if (from == MediaRecorder.AudioSource.MIC || from == MediaRecorder.AudioSource.DEFAULT || from == MediaRecorder.AudioSource.CAMCORDER) return true;
        }
        return false;
    }

    // ── one step ───────────────────────────────────────────────────────────────────────────────────────

    private void words(JSONObject s) {
        if (s.has("say")) line = s.optString("say");
        if (s.has("say") || s.has("next")) next = s.optString("next");
    }

    private String one(Opener opener, JSONObject s, JSONObject r) throws JSONException, Stop {
        String what = s.getString("do");
        words(s);
        switch (what) {
            case "say":
                speak(null);
                return "done";
            case "open": {
                speak(null);
                if (phone.getPackageName().equals(s.optString("package"))) throw why("permission", PhoneControl.OWN);
                String was = sign(things());
                awake();
                Phone.Answer a = opener.open(s);
                if (!a.json.optBoolean("ok")) throw why("failed", a.json.optString("error"));
                settle(was, 8000);
                add();
                return "done";
            }
            case "tap":
            case "hold":
                return tap(s, r, "hold".equals(what));
            case "type":
                return type(s, r);
            case "enter":
                return enter(r);
            case "scroll":
                speak(null);
                r.put("moved", scroll("up".equals(s.optString("dir"))));
                return "done";
            case "key": {
                speak(null);
                String was = sign(things());
                awake();
                Phone.Answer a = phone.answer("key", new JSONObject().put("key", s.getString("key")));
                if (!a.json.optBoolean("ok")) throw new Stop("failed", null);
                settle(was, 2000);
                return "done";
            }
            case "wait":
                speak(null);
                if (!seen(s.getString("for"), s.optInt("ms", 8000))) throw new Stop("not_found", null);
                return "done";
            case "ask": {
                JSONArray o = s.getJSONArray("options");
                String[] options = new String[Math.min(4, o.length())];
                for (int i = 0; i < options.length; i++) options[i] = o.getString(i);
                int n = ask(s.getString("say"), s.optString("words"), options, null);
                if (n < 0) throw new Stop("no_answer", null);
                r.put("chose", n).put("option", options[n]);
                line = "ממשיך לפי מה שבחרת";
                speak(null);
                return "done";
            }
            case "done":
            case "stuck": {
                String said = s.getString("say");
                Rect at = s.has("at") ? rect(s.getJSONArray("at")) : null;
                if (!finish(what)) throw new Stop("stopped", null);
                long ms = SystemClock.elapsedRealtime() - began - asked;
                stage.end(said, many(presses) + " · " + String.format(java.util.Locale.ROOT, "%.1f", ms / 1000.0) + " שניות",
                        did, "done".equals(what) ? "done" : "oops", at);
                return "done";
            }
            default:
                throw why("input", "אין צעד כזה: " + what);
        }
    }

    private static String many(int n) {
        return n == 0 ? "בלי לחיצות" : n == 1 ? "לחיצה אחת" : n + " לחיצות";
    }

    private static Rect rect(JSONArray a) throws JSONException {
        return new Rect(a.getInt(0), a.getInt(1), a.getInt(2), a.getInt(3));
    }

    private void speak(Rect near) {
        stage.say(line.isEmpty() ? "עובד על המסך" : line, next, near);
    }

    /** What he said of this step is what he did, for whoever reads it at the end; two steps under one line are one. */
    private void add() {
        if (!line.isEmpty() && (did.isEmpty() || !did.get(did.size() - 1).equals(line))) did.add(line);
    }

    private int ask(String title, String words, String[] options, Rect near) throws Stop {
        long t = SystemClock.elapsedRealtime();
        beside = false;
        int n = stage.ask(title, words, options, ASK_MS, near);
        asked += SystemClock.elapsedRealtime() - t;
        if (over != null) throw new Stop("stopped", null);
        return n;
    }

    // ── what he may ────────────────────────────────────────────────────────────────────────────────────

    /** Still his to go on: nobody stopped him, the phone is open and lit, and his card is on the screen. */
    private void awake() throws Stop {
        if (over == null && locked(phone)) {
            finish("locked");
            stage.hide();
        } else if (over == null && !stage.up()) {
            finish("gone");                                      // Android took the card: a press nobody is told of is not made
        }
        if (over != null) throw new Stop("stopped", null);
    }

    /** Why nothing on this screen is his to press, or null when it is. */
    private Stop whose() throws JSONException {
        AccessibilityNodeInfo root = phone.appRoot();
        CharSequence pkg = root == null ? null : root.getPackageName();
        if (pkg == null) return why("failed", "אין כרגע חלון פתוח");
        if (phone.ownScreen()) return why("permission", PhoneControl.OWN);
        if (Labels.closed(pkg.toString())) return why("yours", "זה מסך של הגדרות או הרשאות, ושם רק בעל הטלפון לוחץ");
        return null;
    }

    /** Right before a press, a word or a pull: nothing stands between this and it. */
    private void may() throws Stop, JSONException {
        awake();
        Stop no = whose();
        if (no != null) throw no;
    }

    /** While he only looks: false when the screen is on its way to another, and one that stays closed to him is said. */
    private boolean look(long from) throws Stop, JSONException {
        awake();
        Stop no = whose();
        if (no == null) return true;
        if (SystemClock.uptimeMillis() - from > TURNS_MS) throw no;
        SystemClock.sleep(45);
        return false;
    }

    private String tap(JSONObject s, JSONObject r, boolean hold) throws JSONException, Stop {
        Thing t = find(s, s.optString("role"), false);
        speak(t.at);
        guard(t, s.optString("risk"), r);
        String was = sign(things());
        // where he lands: on a wide row, on the side its words do not begin at, so they can still be read
        float x = t.at.left + t.at.width() * (t.at.width() < 420 * density() / 2.75f ? .5f : Labels.rtl(t.label) ? .24f : .76f), y = t.at.exactCenterY();
        stage.drop(t.at, x, y, "land");
        // the screen may have moved while he flew: the thing itself is asked where it is, and whether it still says that
        if (!t.fresh()) {
            t = find(s, s.optString("role"), false);
            guard(t, s.optString("risk"), r);
            stage.drop(t.at, t.at.exactCenterX(), t.at.exactCenterY(), "land");
        }
        stage.ring();
        long at = SystemClock.uptimeMillis();
        may();
        boolean took = !hold && t.node.performAction(AccessibilityNodeInfo.ACTION_CLICK);
        if (!took) finger(t.at, hold ? 600 : 45);
        presses++;
        boolean changed = settle(was, s.optBoolean("slow") ? 8000 : 2500);
        if (!changed && took && moved < at && risk(t, s.optString("risk")).isEmpty() && t.fresh()) {
            // the app took the click and nothing at all happened: some rows answer a finger only
            finger(t.at, 45);
            changed = settle(was, 2500);
        }
        stage.aimOff();
        r.put("pressed", clip(t.label)).put("changed", changed);
        add();
        if (s.has("expect") && !seen(s.getString("expect"), 5000)) {
            throw new Stop("unexpected", new JSONObject().put("wanted", s.getString("expect")));
        }
        return "done";
    }

    private static String risk(Thing t, String said) {
        String own = Labels.risk(t.label, t.id);
        return own.isEmpty() && ("send".equals(said) || "delete".equals(said) || "pay".equals(said)) ? said : own;
    }

    /** A press that cannot be taken back is his: asked for one that sends or deletes, left to him when it pays. */
    private void guard(Thing t, String said, JSONObject r) throws Stop, JSONException {
        String risk = risk(t, said);
        if (risk.isEmpty()) return;
        String on = clip(t.label);
        if ("pay".equals(risk)) {
            if (finish("pay")) {
                stage.end("מכאן זה שלך", (on.isEmpty() ? "הגעתי עד התשלום" : "הגעתי עד «" + on + "»") + ". על תשלום אתה לוחץ", did, "done", t.at);
            }
            throw new Stop("yours", new JSONObject().put("risk", risk).put("button", on));
        }
        boolean delete = "delete".equals(risk);
        // what a send would send is what is written on the screen; of what is deleted only the button itself is known
        String words = delete ? "" : filled(), button = on.isEmpty() ? "" : "הכפתור: " + on;
        Rect was = new Rect(t.at);
        int n = ask(delete ? "למחוק?" : "לשלוח?", words.isEmpty() ? button : button.isEmpty() ? words : words + "\n" + button,
                new String[]{delete ? "למחוק" : "לשלוח", "לא"}, t.at);
        if (n != 0) throw new Stop("declined", new JSONObject().put("risk", risk).put("button", on).put("answered", n >= 0));
        // what he approved is what is pressed: a list he pulled meanwhile puts another row's button in the same place
        if (beside || !t.fresh() || !t.at.equals(was)) throw new Stop("moved", new JSONObject().put("button", on));
        r.put("approved", true);
        speak(t.at);
    }

    /** What is written in the field on the screen — what a «send» would send. */
    private String filled() {
        for (Thing t : things()) {
            if (t.edit && !t.secret && t.node.getText() != null && !hint(t.node)) return clip(t.node.getText().toString());
        }
        return "";
    }

    private static boolean hint(AccessibilityNodeInfo n) {
        return n.isShowingHintText();
    }

    private static final String SECRET = "שדה סיסמה: רק בעל הטלפון ממלא אותו";

    private String type(JSONObject s, JSONObject r) throws JSONException, Stop {
        String text = s.getString("text");
        Thing f = s.has("to") ? find(s, "", true) : field();
        if (f == null) throw why("not_found", "אין על המסך שדה כתיבה");
        speak(f.at);
        if (f.secret) throw why("yours", SECRET);
        if (!f.edit) guard(f, "", r);                            // a button that opens the field is a button like any other
        stage.drop(f.at, f.at.left + f.at.width() * .36f, f.at.bottom, "type");
        if (!f.fresh()) throw new Stop("moved", new JSONObject().put("button", clip(f.label)));
        if (!f.edit || !f.node.isFocused()) {
            // a search box is often a button that opens the real one
            String was = sign(things());
            stage.ring();
            may();
            if (!f.node.performAction(AccessibilityNodeInfo.ACTION_CLICK)) finger(f.at, 45);
            presses++;
            settle(was, 1500);
            // the field he named stays the one he writes in; the one that opened is taken when it was a button, or is gone
            Thing now = f.edit && f.node.refresh() && f.node.isVisibleToUser() ? f : field();
            if (now != null) f = now;
            if (f.secret) throw why("yours", SECRET);
        }
        // in a few pieces, so it is seen being written; the whole of it is what counts, and it is checked
        int n = text.length(), pieces = Math.max(1, Math.min(5, n / 3));
        for (int i = 1; i <= pieces; i++) {
            Bundle b = new Bundle();
            b.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text.substring(0, Math.round(n * i / (float) pieces)));
            may();
            if (!f.node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, b)) throw why("failed", "השדה לא קיבל את הטקסט");
            if (i < pieces) SystemClock.sleep(55);
        }
        long until = SystemClock.uptimeMillis() + 900;
        boolean there = false;
        while (!there && SystemClock.uptimeMillis() < until) {
            f.node.refresh();
            CharSequence t = f.node.getText();
            there = t != null && Labels.norm(t).equals(Labels.norm(text));
            if (!there) SystemClock.sleep(60);
        }
        stage.aimOff();
        r.put("typed", n).put("holds", there);
        if (!there) throw why("unconfirmed", "הטקסט לא נראה בשדה אחרי הכתיבה");
        add();
        return s.optBoolean("enter") ? enter(r) : "done";
    }

    /** «Search» or «go» on the keyboard. In a field whose keyboard sends, it is a send, and is asked. */
    private String enter(JSONObject r) throws JSONException, Stop {
        may();
        AccessibilityNodeInfo f = phone.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (f == null) throw why("not_found", "אין שדה עם סמן");
        if (f.isPassword()) throw why("yours", SECRET);
        if (Build.VERSION.SDK_INT < 30) throw why("unsupported", "מקש החיפוש של המקלדת דורש אנדרואיד 11");
        CharSequence name = f.getHintText() == null ? f.getContentDescription() : f.getHintText();
        String own = String.valueOf(f.getViewIdResourceName()).toLowerCase(java.util.Locale.ROOT);
        boolean looks = Labels.score("חיפוש", name) >= Labels.ENOUGH || Labels.score("search", name) >= Labels.ENOUGH
                || own.contains("search") || own.endsWith("/url_bar");
        String text = String.valueOf(f.getText());
        if (!looks) {
            int n = ask("ללחוץ אנטר? ייתכן שזה שולח", clip(text), new String[]{"כן", "לא"}, null);
            if (n != 0) throw new Stop("declined", null);
            if (beside || !f.refresh() || !text.equals(String.valueOf(f.getText()))) throw new Stop("moved", null);
            r.put("approved", true);
            speak(null);
        }
        String was = sign(things());
        may();
        if (!f.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.getId())) throw new Stop("failed", null);
        presses++;
        r.put("changed", settle(was, 4000));
        return "done";
    }

    // ── what is on the screen ──────────────────────────────────────────────────────────────────────────

    /** One thing a person could press, write in or read. A row says all the words that are in it. */
    static final class Thing implements Labels.Thing {
        final AccessibilityNodeInfo node;
        final boolean press, edit, secret;
        final String id, role;
        final Rect at = new Rect();
        String label;

        Thing(AccessibilityNodeInfo n, boolean press) {
            node = n;
            this.press = press;
            edit = n.isEditable();
            secret = n.isPassword();
            id = n.getViewIdResourceName();
            String c = String.valueOf(n.getClassName());
            role = edit ? "edit" : n.isCheckable() ? "switch" : c.endsWith("Button") || press ? "button" : "text";
            n.getBoundsInScreen(at);
            label = own(n);
        }

        static String own(AccessibilityNodeInfo n) {
            CharSequence t = n.isPassword() ? null : n.getText(), d = n.getContentDescription();
            if (t != null && t.length() > 0) return t.toString();
            if (d != null && d.length() > 0) return d.toString();
            CharSequence h = n.getHintText();
            return h == null ? "" : h.toString();
        }

        /** Still on the screen, and still what it was? Its place is taken again: it may have moved. */
        boolean fresh() {
            String was = Labels.norm(own(node));
            if (!node.refresh() || !node.isVisibleToUser()) return false;
            node.getBoundsInScreen(at);
            return !at.isEmpty() && was.equals(Labels.norm(own(node)));
        }

        @Override
        public String label() {
            return label;
        }

        @Override
        public String id() {
            return id;
        }

        @Override
        public String role() {
            return role;
        }

        @Override
        public boolean press() {
            return press;
        }
    }

    private static final int MOST = 600;

    private List<Thing> things() {
        List<Thing> l = new ArrayList<>();
        AccessibilityNodeInfo root = phone.appRoot();
        if (root == null) return l;
        Rect all = new Rect();
        root.getBoundsInScreen(all);
        walk(root, null, l, 0, Math.max(1L, (long) all.width() * all.height()));
        return l;
    }

    private void walk(AccessibilityNodeInfo n, Thing row, List<Thing> l, int depth, long all) {
        if (n == null || depth > 60 || l.size() >= MOST) return;
        Thing in = row;
        if (n.isVisibleToUser()) {
            Rect b = new Rect();
            n.getBoundsInScreen(b);
            // a pressable thing that is most of the screen is the screen, not a button
            boolean press = (n.isClickable() || n.isCheckable()) && (long) b.width() * b.height() * 10 < all * 6;
            if (press || n.isEditable()) {
                in = new Thing(n, press);
                l.add(in);
            } else {
                String own = Thing.own(n);
                if (!own.isEmpty()) {
                    if (row == null) l.add(new Thing(n, false));
                    else if (row.label.isEmpty()) row.label = own;
                    else if (row.label.length() < 300 && !Labels.norm(row.label).contains(Labels.norm(own))) row.label += " " + own;
                }
            }
        }
        for (int i = 0; i < n.getChildCount(); i++) walk(n.getChild(i), in, l, depth + 1, all);
    }

    private String sign(List<Thing> l) {
        StringBuilder b = new StringBuilder();
        AccessibilityNodeInfo root = phone.appRoot();
        b.append(root == null ? "" : root.getPackageName()).append(root == null ? 0 : root.getWindowId());
        for (Thing t : l) {
            b.append('|').append(t.label).append('@').append(t.at.left / 8).append(',').append(t.at.top / 8)
                    .append(t.node.isChecked() ? "✓" : "").append(t.node.isSelected() ? "•" : "").append(t.node.isEnabled() ? "" : "×");
        }
        return b.toString();
    }

    /**
     * Until the screen has changed and stands still: two readings alike, and a moment with no news of it. True when it
     * did change. A screen that never rests (a player's clock) is taken as it is after 700 ms of change.
     */
    private boolean settle(String was, long ceiling) throws Stop {
        long from = SystemClock.uptimeMillis(), changedAt = 0;
        String last = was;
        while (true) {
            if (over != null) throw new Stop("stopped", null);
            SystemClock.sleep(45);
            long now = SystemClock.uptimeMillis();
            String is = sign(things());
            if (changedAt == 0 && !is.equals(was)) changedAt = now;
            boolean still = is.equals(last);
            last = is;
            if (changedAt > 0 && ((still && now - moved > 90) || now - changedAt > 700)) return true;
            // nothing changed, and nothing says it is about to
            if (changedAt == 0 && now - from > 800 && now - moved > 300) return false;
            if (now - from > ceiling) return changedAt > 0;
        }
    }

    /**
     * The thing a step names: looked for until it is there, further down the page when the step allows it. For a place
     * to write ({@code field}), the one field among what fits, or a button that opens it.
     */
    private Thing find(JSONObject s, String role, boolean field) throws JSONException, Stop {
        String to = s.getString("to");
        int nth = s.optInt("nth"), pages = s.optBoolean("scroll") ? 8 : 0;
        long from = SystemClock.uptimeMillis(), until = from + s.optInt("ms", 3500);
        String before = null;
        while (true) {
            if (!look(from)) continue;
            List<Thing> l = things();
            String is = sign(l);
            Labels.Pick p = Labels.pick(to, role, nth, l);
            // found once is not yet found: the screen may still be drawing itself under it
            if (p.at >= 0 && is.equals(before)) {
                List<Thing> fit = new ArrayList<>();
                fit.add(l.get(p.at));
                for (int i : p.also) if (!Rect.intersects(l.get(i).at, l.get(p.at).at)) fit.add(l.get(i));
                if (field) {
                    List<Thing> edits = new ArrayList<>();
                    for (Thing t : fit) if (t.edit) edits.add(t);
                    if (!edits.isEmpty()) fit = edits;
                }
                if (fit.size() == 1) return fit.get(0);
                throw several(to, fit);
            }
            boolean still = is.equals(before);
            before = is;
            if (p.at < 0 && still && pages > 0) {
                pages--;
                stage.move("read");
                if (!scroll(false)) pages = 0;
                before = null;
                from = SystemClock.uptimeMillis();
                until = Math.max(until, from + 1200);
                continue;
            }
            if (SystemClock.uptimeMillis() > until) throw new Stop("not_found", new JSONObject().put("wanted", to));
            SystemClock.sleep(45);
        }
    }

    private static Stop several(String to, List<Thing> fit) throws JSONException {
        JSONArray c = new JSONArray();
        for (Thing t : fit) if (c.length() < 6) c.put(clip(t.label));
        return new Stop("several", new JSONObject().put("wanted", to).put("fit", c));
    }

    private boolean seen(String text, long ms) throws Stop, JSONException {
        long from = SystemClock.uptimeMillis();
        do {
            if (!look(from)) continue;
            if (Labels.pick(text, "", 0, things()).at >= 0) return true;
            SystemClock.sleep(80);
        } while (SystemClock.uptimeMillis() < from + ms);
        return false;
    }

    /** The field that holds the cursor, or the only one there is; two with no cursor are said back. */
    private Thing field() throws Stop, JSONException {
        AccessibilityNodeInfo f = phone.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (f != null && f.isEditable()) return new Thing(f, true);
        List<Thing> edits = new ArrayList<>();
        for (Thing t : things()) if (t.edit) edits.add(t);
        if (edits.size() > 1) throw several("שדה כתיבה", edits);
        return edits.isEmpty() ? null : edits.get(0);
    }

    private boolean scroll(boolean back) throws Stop, JSONException {
        AccessibilityNodeInfo best = scroller(phone.appRoot(), null, 0);
        String was = sign(things());
        int act = back ? AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD : AccessibilityNodeInfo.ACTION_SCROLL_FORWARD;
        Rect b = new Rect();
        if (best != null) best.getBoundsInScreen(b);
        else b.set(0, 0, phone.getResources().getDisplayMetrics().widthPixels, phone.getResources().getDisplayMetrics().heightPixels);
        stage.drop(new Rect(), b.exactCenterX(), b.exactCenterY(), "pull");
        may();
        if (best != null && best.performAction(act)) return settle(was, 1500);
        Path p = new Path();
        float top = b.top + b.height() * .3f, low = b.top + b.height() * .72f;
        p.moveTo(b.exactCenterX(), back ? top : low);
        p.lineTo(b.exactCenterX(), back ? low : top);
        may();
        bare(b.centerX(), (int) top);
        bare(b.centerX(), (int) low);
        phone.gesture(p, 220);
        return settle(was, 1500);
    }

    /** The biggest thing on the screen that scrolls. */
    private AccessibilityNodeInfo scroller(AccessibilityNodeInfo n, AccessibilityNodeInfo best, int depth) {
        if (n == null || depth > 40) return best;
        if (n.isScrollable() && n.isVisibleToUser()) {
            Rect a = new Rect(), b = new Rect();
            n.getBoundsInScreen(a);
            if (best != null) best.getBoundsInScreen(b);
            // a row of chips scrolls too, sideways: what is taller than it is wide, or the only one
            if (best == null || (long) a.width() * a.height() > (long) b.width() * b.height()) best = n;
        }
        for (int i = 0; i < n.getChildCount(); i++) best = scroller(n.getChild(i), best, depth + 1);
        return best;
    }

    /**
     * A gesture lands on whatever is on top there, and not on the app that was read: his own card, a notice that just came
     * down with its «reply» and «delete», the keyboard. Nothing but the app may be at this point.
     */
    private void bare(int x, int y) throws Stop {
        AccessibilityNodeInfo root = phone.appRoot();
        AccessibilityWindowInfo app = root == null ? null : root.getWindow();
        if (app == null || onLine(x, y)) throw new Stop("covered", null);
        for (AccessibilityWindowInfo w : phone.getWindows()) {
            if (w.getId() == app.getId() || w.getLayer() < app.getLayer() || w.getType() == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY) continue;
            Region there = new Region();
            if (Build.VERSION.SDK_INT >= 33) {
                w.getRegionInScreen(there);
            } else {
                Rect b = new Rect();
                w.getBoundsInScreen(b);
                there.set(b);
            }
            if (there.contains(x, y)) throw new Stop("covered", null);
        }
    }

    private void finger(Rect at, int ms) throws JSONException, Stop {
        Path p = new Path();
        p.moveTo(at.exactCenterX(), at.exactCenterY());
        may();
        bare(at.centerX(), at.centerY());
        if (!phone.gesture(p, ms).json.optBoolean("ok")) throw new Stop("unconfirmed", null);
    }

    /** The screen for whoever thinks: what can be pressed and what is written, each once, short. The office's own is not told. */
    private JSONObject screen() throws JSONException {
        AccessibilityNodeInfo root = phone.appRoot();
        JSONArray l = new JSONArray();
        if (root == null || phone.ownScreen()) return new JSONObject().put("things", l);
        for (Thing t : things()) {
            if (t.label.isEmpty() && !t.edit && t.id == null) continue;
            JSONObject o = new JSONObject().put("label", clip(t.label)).put("role", t.role)
                    .put("at", new JSONArray().put(t.at.left).put(t.at.top).put(t.at.right).put(t.at.bottom));
            if (t.label.isEmpty() && t.id != null) o.put("id", t.id.substring(t.id.lastIndexOf('/') + 1));
            if (t.node.isChecked() || t.node.isSelected()) o.put("on", true);
            if (!t.node.isEnabled()) o.put("off", true);
            if (t.secret) o.put("secret", true);
            l.put(o);
        }
        return new JSONObject().put("package", String.valueOf(root.getPackageName())).put("things", l);
    }

    private float density() {
        return phone.getResources().getDisplayMetrics().density;
    }

    private static String clip(String s) {
        String t = s.replace('\n', ' ').trim();
        return t.length() > 160 ? t.substring(0, 160) + "…" : t;
    }

    private static void sleepQuiet(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
