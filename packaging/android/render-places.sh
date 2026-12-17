#!/usr/bin/env bash
# render-places.sh — THE «היישומים» SCREEN, AS THE APP WOULD DRAW IT (DGO-2995)
#
# The screen cannot be photographed here: this container has no /dev/kvm (measured 2026-12-07 — the office's
# Android device runs on the Dell), so there is no device to install the APK on and no browser to fake one.
# What CAN be shown is the thing that would fail silently — WHICH place each row is drawn under — so this
# renders the screen's own text, in its own order, from the app's own rule: Places.java, compiled by
# check-places.sh and run over the office's real /api/modules answer. Every line comes from the same fields
# AppsActivity.java reads, and nothing here decides a place — Places does.
#
#   ./packaging/android/render-places.sh                    # the office's own console
#   ./packaging/android/render-places.sh /tmp/modules.json   # a saved answer
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(git -C "${here}" rev-parse --show-toplevel)"
cache="${DGO_ANDROID_CACHE:-${repo}/ci-artifacts/android}"
image=dgo-android-build:local
jar="${cache}/places/json-20240303.jar"
work="${cache}/places/work"
pkg="${work}/src/il/co/digitaloffice/app"
in="${1:-${cache}/places/modules.json}"

# the rule, compiled once by the check (and its answer, when no file was given)
[ -f "${work}/out/il/co/digitaloffice/app/Places.class" ] || "${here}/check-places.sh" "${1:-}"
[ -s "${in}" ] || { echo "render-places: no ${in} — run check-places.sh first" >&2; exit 1; }

cat > "${pkg}/Render.java" <<'JAVA'
package il.co.digitaloffice.app;

import org.json.JSONArray;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** The screen's rows as AppsActivity.show() lays them out — the same Places.rows, order and words. */
public final class Render {

    public static void main(String[] args) throws Exception {
        JSONArray modules = new JSONObject(new String(Files.readAllBytes(Path.of(args[0])), StandardCharsets.UTF_8))
                .optJSONArray("modules");
        List<Places.Row> rows = Places.rows(modules);
        int here = 0, doors = 0, linked = 0;
        for (Places.Row r : rows) {
            if (r.place == Places.HERE) here++;
            else if (r.place == Places.DOOR) doors++;
            else linked++;
        }
        p("הלשכה הדיגיטלית · היישומים לפי איפה שהם רצים          [" + here + " כאן]");
        p("");
        p("── מה שביקש ──────────────────────────────────────");
        p("שני אלה על הטלפון, כמו על כל מחשב בלשכה.");
        pins(rows, "connections", "סודות", "כל החשבונות והמפתחות של הלשכה, במקום אחד");
        pins(rows, "dgo-extend", "הרחבת לשכה", "קישור הלשכה הזו ללשכה נוספת, ופתיחתה מכאן");

        section("בטלפון הזה", here + " אפליקציות של הלשכה הזו, שרצות כאן", rows, Places.HERE);
        section("דלתות ציבוריות", "לשכה שלמה מאחורי אריח אחד, מהאינטרנט", rows, Places.DOOR);
        Map<String, List<Places.Row>> byOffice = new LinkedHashMap<>();
        for (Places.Row r : rows) {
            if (r.place == Places.OFFICE) byOffice.computeIfAbsent(r.label, k -> new ArrayList<>()).add(r);
        }
        for (Map.Entry<String, List<Places.Row>> e : byOffice.entrySet()) {
            section(e.getKey(), "לשכה מקושרת · " + e.getValue().size() + " אפליקציות שרצות שם", e.getValue());
        }
        p("");
        p("(" + here + " כאן · " + doors + " דלתות · " + linked + " אצל לשכות מקושרות · " + rows.size() + " שורות)");
    }

    private static void pins(List<Places.Row> rows, String id, String name, String desc) {
        for (Places.Row r : rows) {
            if (!id.equals(r.id)) continue;
            p("    " + pad(name, 18) + "[" + r.where() + "]");
            p("      " + desc + "   →  " + r.embed);
        }
    }

    private static void section(String title, String meta, List<Places.Row> rows, int place) {
        List<Places.Row> sel = new ArrayList<>();
        for (Places.Row r : rows) if (r.place == place) sel.add(r);
        section(title, meta, sel);
    }

    private static void section(String title, String meta, List<Places.Row> rows) {
        if (rows.isEmpty()) return;
        p("");
        p("── " + title + " — " + meta);
        for (Places.Row r : rows) {
            p("    " + pad(r.name, 24) + "[" + r.where() + "]" + (r.desc.isEmpty() ? "" : "   " + r.desc));
        }
    }

    private static String pad(String s, int n) {
        if (s.length() >= n) return s.substring(0, n - 1) + "…";
        StringBuilder b = new StringBuilder(s);
        while (b.length() < n) b.append(' ');
        return b.toString();
    }

    private static void p(String s) {
        System.out.println(s);
    }
}
JAVA

docker run --rm -u "$(id -u):$(id -g)" -e HOME="${cache}/home" -v "${repo}:${repo}" -v "${cache}:${cache}" \
  -w "${work}" "${image}" bash -c "set -euo pipefail
    javac -nowarn -encoding UTF-8 -d out -cp '${jar}:out' '${pkg}/Render.java'
    java -cp 'out:${jar}' il.co.digitaloffice.app.Render '${in}'"
