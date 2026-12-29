package il.co.digitaloffice.app;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Iterator;
import java.util.Map;

/**
 * Azaria's figure, drawn on any screen (DGO-4493): the line man of apps/azaria/web/lineman.js, bone for bone — the same
 * lengths, the same channels — so he is one person in the conversation and on the phone. What he does here is
 * res/raw/azaria_moves.json, the file the simulation the owner saw is built from.
 *
 * <p>From whatever pose he is in he goes to the next one: a move that is cut in the middle never jumps. Touched from the
 * main thread only.
 */
final class Figure {

    private static final String[] CH = {"x", "up", "sp", "hd", "la", "lf", "ra", "rf", "lx", "ly", "rx", "ry"};
    private static final int X = 0, UP = 1, SP = 2, HD = 3, LA = 4, LF = 5, RA = 6, RF = 7, LX = 8, LY = 9, RX = 10, RY = 11;

    // lineman.js: the mark is 1 u wide and 6 u tall; these are the bones, in the same units
    private static final float CAP = 0.27f, TALL = 6, HIP = 3.5f, SPINE = 2.5f, SHOULDER = 2.1f, ARM = 1.15f, HEAD = 0.5f, W0 = 0.46f;
    /** The stroke here: a little heavier than in the conversation, for he stands over somebody else's screen. */
    private static final float W = 0.56f;
    /** The figure's box: 7.5 u, from −3.75 and −1.2 (lineman.js VIEW). */
    private static final float BOX = 7.5f;

    private static final class Pose {
        final float[] v = new float[CH.length];
        int lk = 1, rk = 1;
    }

    private static final class Move {
        boolean once;
        float k;
        int[] ms;
        Pose[] to;
    }

    private final Map<String, Move> moves = new HashMap<>();
    private final Map<String, Double> times = new HashMap<>();

    private Move move;
    private String name = "";
    private int key;
    private long since;
    private boolean blend;
    private final Pose from = new Pose(), now = new Pose();
    private float k0 = 1, k = 1;

    private final Paint line = new Paint(Paint.ANTI_ALIAS_FLAG), fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path body = new Path();
    private final RectF r = new RectF();

    Figure(Context c) {
        line.setStyle(Paint.Style.STROKE);
        line.setStrokeCap(Paint.Cap.ROUND);
        line.setStrokeJoin(Paint.Join.ROUND);
        fill.setStyle(Paint.Style.FILL_AND_STROKE);
        fill.setStrokeJoin(Paint.Join.ROUND);
        try (InputStream in = c.getResources().openRawResource(R.raw.azaria_moves)) {
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            for (int n; (n = in.read(buf)) > 0; ) b.write(buf, 0, n);
            JSONObject all = new JSONObject(b.toString("UTF-8"));
            JSONObject t = all.getJSONObject("times"), m = all.getJSONObject("moves");
            for (Iterator<String> i = t.keys(); i.hasNext(); ) {
                String n = i.next();
                times.put(n, t.getDouble(n));
            }
            for (Iterator<String> i = m.keys(); i.hasNext(); ) {
                String n = i.next();
                moves.put(n, read(m.getJSONObject(n)));
            }
        } catch (IOException | JSONException e) {
            throw new IllegalStateException("azaria_moves.json", e);   // a build that lost it does not start a run
        }
        go("mark", 0);
    }

    private static Move read(JSONObject o) throws JSONException {
        Move m = new Move();
        m.once = o.optBoolean("once");
        m.k = (float) o.optDouble("k", 0);
        JSONArray round = o.getJSONArray("round");
        m.ms = new int[round.length()];
        m.to = new Pose[round.length()];
        for (int i = 0; i < m.ms.length; i++) {
            m.ms[i] = round.getJSONArray(i).getInt(0);
            JSONObject p = round.getJSONArray(i).getJSONObject(1);
            Pose to = m.to[i] = new Pose();
            for (int c = 0; c < CH.length; c++) to.v[c] = (float) p.optDouble(CH[c], 0);
            to.lk = p.optInt("lk", 1);
            to.rk = p.optInt("rk", 1);
        }
        return m;
    }

    double time(String n) {
        Double d = times.get(n);
        return d == null ? 0 : d;
    }

    /** Start a move, from the pose he is in. The same move again goes on, except a landing: that is a press, and is seen. */
    void go(String to, long at) {
        if (to.equals(name) && !"land".equals(to)) return;
        Move m = moves.get(to);
        if (m == null) return;
        move = m;
        name = to;
        begin(0, at);
        blend = true;
    }

    private void begin(int i, long at) {
        key = i;
        since = at;
        System.arraycopy(now.v, 0, from.v, 0, CH.length);
        k0 = k;
        blend = false;
    }

    /** Does he move fast now? A slow pose needs fewer frames, and a phone's battery feels it. */
    boolean quick() {
        return blend || move.once || move.ms[key] < 200;
    }

    static float ease(float t) {
        return t < 0.5f ? 2 * t * t : 1 - (2 - 2 * t) * (2 - 2 * t) / 2;
    }

    void step(long at) {
        float d = blend ? Math.min(move.ms[key], (float) time("blend") + 60) : move.ms[key];
        float u = Math.min(1, Math.max(0, (at - since) / d)), e = ease(u);
        Pose to = move.to[key];
        for (int c = 0; c < CH.length; c++) now.v[c] = from.v[c] + (to.v[c] - from.v[c]) * e;
        now.lk = to.lk;
        now.rk = to.rk;
        k = k0 + (move.k - k0) * e;
        if (u >= 1 && !(move.once && key == move.ms.length - 1)) begin((key + 1) % move.ms.length, at);
    }

    /** He, with his feet at (x, y), in a box `size` wide, leaning `tilt` degrees; `halo` is the dark line around him. */
    void draw(Canvas c, float x, float y, float size, float tilt, int color, int halo) {
        float s = size / BOX;
        c.save();
        c.rotate(tilt, x, y - size / 2);
        c.translate(x, y - TALL * s);
        c.scale(s, s);
        shape(c, 0.42f, halo);
        shape(c, 0, color);
        c.restore();
    }

    private void shape(Canvas c, float out, int color) {
        float[] p = now.v;
        float w = W;
        double rad = Math.PI / 180;
        float foot = TALL - w / 2, leg = (foot - HIP) / 2, drop = leg / ((TALL - W0 / 2 - HIP) / 2);
        float hx = p[X], hy = HIP - (p[UP] < 0 ? p[UP] * drop : p[UP]);
        float sx = (float) Math.sin(p[SP] * rad), sy = (float) -Math.cos(p[SP] * rad);
        double hh = (p[SP] + p[HD]) * rad;
        float nx = hx + SPINE * sx, ny = hy + SPINE * sy, shx = hx + SHOULDER * sx, shy = hy + SHOULDER * sy;
        float headX = nx + HEAD * (float) Math.sin(hh), headY = ny - HEAD * (float) Math.cos(hh);

        body.rewind();
        body.moveTo(hx, hy);
        body.lineTo(nx, ny);
        arm(shx, shy, p[LA], p[LF]);
        arm(shx, shy, p[RA], p[RF]);
        leg(hx, hy, p[LX], foot - p[LY], now.lk, leg);
        leg(hx, hy, p[RX], foot - p[RY], now.rk, leg);
        line.setColor(color);
        line.setStrokeWidth(w + out * 2);
        c.drawPath(body, line);

        fill.setColor(color);
        fill.setStrokeWidth(out * 2);
        if (k > 0) {                                   // the standing line he opens from and closes into
            float ww = w + (1 - w) * k, cap = w / 2 + (CAP - w / 2) * k;
            r.set(-ww / 2, 0, ww / 2, TALL);
            c.drawRoundRect(r, cap, cap, fill);
        }
        float hr = 0.5f - (0.5f - CAP) * k;
        r.set(headX - 0.5f, headY - 0.5f, headX + 0.5f, headY + 0.5f);
        c.drawRoundRect(r, hr, hr, fill);
    }

    private void arm(float x, float y, float a, float f) {
        double rad = Math.PI / 180;
        float ex = x + ARM * (float) Math.sin(a * rad), ey = y + ARM * (float) Math.cos(a * rad);
        body.moveTo(x, y);
        body.lineTo(ex, ey);
        body.lineTo(ex + ARM * (float) Math.sin(f * rad), ey + ARM * (float) Math.cos(f * rad));
    }

    private void leg(float hx, float hy, float fx, float fy, int side, float leg) {
        float vx = fx - hx, vy = fy - hy, d = Math.max(1e-6f, (float) Math.hypot(vx, vy));
        body.moveTo(hx, hy);
        if (d >= 2 * leg) {
            float s = 2 * leg / d;
            body.lineTo(hx + vx * s / 2, hy + vy * s / 2);
            body.lineTo(hx + vx * s, hy + vy * s);
            return;
        }
        float h = (float) Math.sqrt(Math.max(0, leg * leg - d * d / 4));
        body.lineTo(hx + vx / 2 + side * h * vy / d, hy + vy / 2 - side * h * vx / d);
        body.lineTo(fx, fy);
    }
}
