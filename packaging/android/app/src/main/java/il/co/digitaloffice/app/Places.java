package il.co.digitaloffice.app;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * WHERE EVERY APP RUNS (DGO-2995) — one rule, on the tiles the console itself draws.
 *
 * <p>The owner asked for «תיוג יישומים לפי היכן שרצים» on the phone. The place of an app is not this app's
 * opinion: the console's own tiles already carry it, and every office compiles it there — `.generated/
 * registry/console.modules.yaml` and the peer placements `apps/dgo-extend` publishes. A tile with no
 * {@code remote} is an app of THIS office, and a phone's office is the phone: it runs HERE. A tile with a
 * {@code remote} block runs on the office that block names — {@code remote.label}, the office's own name,
 * because "this office" means nothing from the other side.
 *
 * <p>The third place is the door, and the console draws it by one more field of the same block:
 * {@code remote.module_id == "console"} is a whole office behind one tile (the console's shell opens it AS
 * the page — {@code static/app.js}, noNestedHost). That is a public door: an office reached from anywhere,
 * not an app of a linked machine. Measured on this office 2026-12-07: 155 tiles — 34 here, 5 doors, 116
 * apps of linked offices.
 *
 * <p>Read once per screen, off the main thread: the office's own console answers {@code /api/modules}
 * through its edge, signed with the session the office screen already keeps ({@code dgo_session}), so this
 * is the same answer the console gives itself — not a second list to keep in step.
 */
final class Places {

    /** The places a tile can be in. */
    static final int HERE = 0, DOOR = 1, OFFICE = 2;

    private Places() {
    }

    /** One app, with where it runs — what the screen draws. */
    static final class Row {
        final String id;
        final String name;
        final String desc;
        final String embed;    // the office's own path, opened in the office screen
        final int place;
        final String office;   // the linked office's id: "" for one of this phone's own apps
        final String label;    // the office's own name as it publishes it; "" here
        final boolean off;     // this office measured that office's link as down (remote.ok === false)
        final String why;      // the hop that fell, already a sentence — the link app's own words
        final int order;

        Row(String id, String name, String desc, String embed, int place, String office, String label,
            boolean off, String why, int order) {
            this.id = id;
            this.name = name;
            this.desc = desc;
            this.embed = embed;
            this.place = place;
            this.office = office;
            this.label = label;
            this.off = off;
            this.why = why;
            this.order = order;
        }

        /** The place in one word, for the pill every row carries: here, that office's door, or its own name. */
        String where() {
            return place == HERE ? "בטלפון הזה" : place == DOOR ? "דלת · " + label : label;
        }
    }

    /**
     * Every app the office shows, from the console's own answer ({@link #tiles}) — the one list the screen
     * draws. The place of each is {@link #row}'s rule and nothing else.
     */
    static List<Row> rows(JSONArray modules) {
        List<Row> out = new ArrayList<>();
        for (int i = 0; i < modules.length(); i++) {
            JSONObject m = modules.optJSONObject(i);
            if (m == null) continue;
            Row r = row(m);
            if (r != null) out.add(r);
        }
        // here first (the phone's own office), then the doors, then the linked offices; each in the
        // office's own order, then by name — a stable list, so the screen does not shuffle between reads
        Collections.sort(out, (a, b) -> a.place != b.place ? a.place - b.place
                : a.order != b.order ? a.order - b.order : a.name.compareTo(b.name));
        return out;
    }

    /** The office's own list, read through its edge now. Throws when it does not answer. */
    static List<Row> rows(String cookie) throws IOException {
        return rows(tiles(cookie));
    }

    /** One tile, as its row — the rule above. Null for a tile with nothing to open. */
    static Row row(JSONObject m) {
        String id = m.optString("id");
        String name = m.optString("name", id);
        String desc = m.optString("desc");
        String embed = m.optString("embed");
        if (embed.isEmpty()) embed = "/a/" + m.optString("alias", id) + "/";
        JSONObject remote = m.optJSONObject("remote");
        if (remote == null) return new Row(id, name, desc, embed, HERE, "", "", false, "", m.optInt("order"));
        String office = remote.optString("office");
        boolean door = "console".equals(remote.optString("module_id"));
        return new Row(id, name, desc, embed, door ? DOOR : OFFICE, office,
                label(remote.opt("label"), office), !remote.optBoolean("ok", true),
                remote.optString("why"), m.optInt("order"));
    }

    /**
     * An office's own name: the registry writes `{he, en}` (the office's two names) or a plain string. A name
     * that was not written is the office's id — never a blank pill.
     */
    static String label(Object lab, String office) {
        if (lab instanceof JSONObject) {
            JSONObject o = (JSONObject) lab;
            String he = o.optString("he");
            return he.isEmpty() ? o.optString("en", office) : he;
        }
        if (lab instanceof String) return (String) lab;
        return office;
    }

    // ── the office's own answer ─────────────────────────────────────────────────────────────────────

    /** Where this phone's office answers: its edge, and the console's host — as {@link MainActivity#CONSOLE}. */
    static final String EDGE = "http://127.0.0.1:8080", HOST = "console.localhost:8080";

    /** The console's tiles: `/api/modules` on this office's edge, with the session the office screen keeps. */
    static JSONArray tiles(String cookie) throws IOException {
        HttpURLConnection conn = null;
        try {
            // a phone's resolver knows localhost, not console.localhost: the address, and the office's host
            conn = (HttpURLConnection) new URL(EDGE + "/api/modules").openConnection(Proxy.NO_PROXY);
            conn.setRequestProperty("Host", HOST);
            conn.setRequestProperty("Accept", "application/json");
            if (cookie != null && !cookie.isEmpty()) conn.setRequestProperty("Cookie", cookie);
            conn.setConnectTimeout(4000);
            conn.setReadTimeout(15000);   // the console reads its registry once per render; a phone is slower
            conn.setInstanceFollowRedirects(false);
            int code = conn.getResponseCode();
            if (code != 200) throw new IOException("the console answered " + code);
            try (InputStream in = conn.getInputStream()) {
                ByteArrayOutputStream b = new ByteArrayOutputStream();
                byte[] buf = new byte[16 << 10];
                for (int n; (n = in.read(buf)) > 0; ) b.write(buf, 0, n);
                JSONObject doc = new JSONObject(new String(b.toByteArray(), StandardCharsets.UTF_8));
                JSONArray modules = doc.optJSONArray("modules");
                if (modules == null) throw new IOException("no modules in the console's answer");
                return modules;
            } catch (org.json.JSONException e) {
                // a page that is not the console's JSON (the sign-in, a link that fell): one kind of failure
                // to the caller — the office did not answer with its list
                throw new IOException("the console answered something that is not its list: " + e.getMessage(), e);
            }
        } finally {
            if (conn != null) conn.disconnect();
        }
    }
}
