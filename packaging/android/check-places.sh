#!/usr/bin/env bash
# check-places.sh — WHERE AN APP RUNS, CHECKED ON THE OFFICE'S OWN ANSWER (DGO-2995)
#
# The phone's «היישומים» screen tags every app by where it runs, and the rule that decides it is one file:
# packaging/android/app/src/main/java/il/co/digitaloffice/app/Places.java. It reads no Android class (the
# cookie is handed in), so it runs on a plain JDK — and this script runs THAT file, not a copy of it, over
# a real /api/modules answer: a saved one, or the office's own (CONSOLE=… ./check-places.sh).
#
# Why a check and not a paragraph: the rule is what the owner asked for («תיוג יישומים לפי היכן שרצים»), and a
# classification that quietly puts every app in one place would look exactly like a screen that works. So the
# counts come out with the run, and the exit code is 1 when the answer has fewer than one app in it.
#
#   ./packaging/android/check-places.sh                    # the office's own console, inside the platform
#   ./packaging/android/check-places.sh /tmp/modules.json   # a saved answer
#   CONSOLE=http://console:8000 ./packaging/android/check-places.sh
#
# Docker only (JDK 17, as build-local.sh): nothing is installed on the host and nothing in the checkout is
# written — the work lands in ci-artifacts/android (git-ignored).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(git -C "${here}" rev-parse --show-toplevel)"
cache="${DGO_ANDROID_CACHE:-${repo}/ci-artifacts/android}"
console="${CONSOLE:-http://console:8000}"
src="${here}/app/src/main/java/il/co/digitaloffice/app/Places.java"
image=dgo-android-build:local
json_version=20240303
say() { printf '\033[36m[places]\033[0m %s\n' "$*"; }
die() { printf '\033[31m[places] %s\033[0m\n' "$*" >&2; exit 1; }

command -v docker >/dev/null || die "docker is needed"
docker info >/dev/null 2>&1 || die "the docker engine does not answer"
[ -f "${src}" ] || die "no ${src}"
docker image inspect "${image}" >/dev/null 2>&1 \
  || die "no ${image} — run packaging/android/build-local.sh once (it builds the JDK 17 toolchain)"

mkdir -p "${cache}/places"
in="${1:-}"
if [ -z "${in}" ]; then
  say "the office's own answer: ${console}/api/modules"
  curl -fsS --max-time 30 "${console}/api/modules" -o "${cache}/places/modules.json" \
    || die "the console did not answer at ${console} — is the office up?"
  in="${cache}/places/modules.json"
fi
[ -s "${in}" ] || die "${in} is empty"

# the JSON library the app itself uses (Android's org.json, same contract): once, into the cache
jar="${cache}/places/json-${json_version}.jar"
if [ ! -f "${jar}" ]; then
  say "org.json ${json_version}"
  curl -fsSL -o "${jar}" "https://repo1.maven.org/maven2/org/json/json/${json_version}/json-${json_version}.jar" \
    || die "org.json was not downloaded"
fi

work="${cache}/places/work"
pkg="${work}/src/il/co/digitaloffice/app"
rm -rf "${work}" && mkdir -p "${pkg}"
cp "${src}" "${pkg}/Places.java"
cp "${in}" "${work}/modules.json"
cat > "${pkg}/PlacesCheck.java" <<'JAVA'
package il.co.digitaloffice.app;

import org.json.JSONArray;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Runs the app's own classifier ({@link Places}) over one real /api/modules answer and prints what the phone's
 * «היישומים» screen would draw: how many apps run here, how many are the doors of linked offices, and which
 * office each of the rest runs on. Nothing here decides a place — Places does, and this only reads it.
 */
public final class PlacesCheck {
    public static void main(String[] args) throws Exception {
        String body = new String(Files.readAllBytes(Path.of(args[0])), StandardCharsets.UTF_8);
        JSONArray modules = new JSONObject(body).optJSONArray("modules");
        if (modules == null) throw new IllegalStateException("no modules in that answer");
        List<Places.Row> rows = Places.rows(modules);

        int here = 0, doors = 0, linked = 0;
        Map<String, Integer> offices = new LinkedHashMap<>();
        for (Places.Row r : rows) {
            if (r.place == Places.HERE) here++;
            else if (r.place == Places.DOOR) doors++;
            else {
                linked++;
                offices.merge(r.label, 1, Integer::sum);
            }
        }
        System.out.println("tiles: " + modules.length() + ", rows: " + rows.size());
        System.out.println("here: " + here + "  doors: " + doors + "  linked-office apps: " + linked);
        for (Map.Entry<String, Integer> e : offices.entrySet()) {
            System.out.println("  on " + e.getKey() + ": " + e.getValue());
        }
        for (Places.Row r : rows) {
            if (r.place == Places.DOOR) System.out.println("  DOOR " + r.id + " · " + r.label + " · " + r.embed);
        }
        for (String id : new String[]{"connections", "dgo-extend"}) {
            Places.Row hit = null;
            for (Places.Row r : rows) if (id.equals(r.id)) hit = r;
            System.out.println("  " + id + ": " + (hit == null ? "NOT IN THE LIST"
                    : hit.name + " · " + hit.where() + " · " + hit.embed));
        }
        for (Places.Row r : rows) {
            if (r.place == Places.HERE && here > 0) {
                System.out.println("  HERE " + r.id + " · " + r.name + " · " + r.where() + " · " + r.embed);
                break;
            }
        }
        if (rows.isEmpty()) throw new IllegalStateException("the rule put every tile nowhere");
        verify(modules.length(), rows, here, doors, linked);
    }

    /** The six things that would make the screen a lie, checked on the answer itself — any failure exits 1. */
    private static void verify(int tiles, List<Places.Row> rows, int here, int doors, int linked) {
        int bad = 0;
        bad += check("every tile has a place", rows.size() == tiles, rows.size() + " rows for " + tiles + " tiles");
        bad += check("the phone's own office is in it", here > 0, here + " here");
        bad += check("linked offices are in it", linked + doors > 0, linked + " linked + " + doors + " doors");
        bad += check("every door names its office", all(rows, Places.DOOR, r -> !r.label.isEmpty()),
                "a door without its office's own name reads as «דלת · » and says nothing");
        bad += check("every linked app names its office", all(rows, Places.OFFICE, r -> !r.label.isEmpty()),
                "a row under no office name");
        bad += check("every row opens the office's own path", all(rows, -1, r -> r.embed.startsWith("/a/")),
                "a row whose embed is not /a/<app>/ opens nothing");
        if (bad > 0) throw new IllegalStateException(bad + " check(s) failed");
    }

    private static int check(String what, boolean ok, String said) {
        System.out.println((ok ? "  PASS " : "  FAIL ") + what + (ok ? "" : " — " + said));
        return ok ? 0 : 1;
    }

    private static boolean all(List<Places.Row> rows, int place, java.util.function.Predicate<Places.Row> ok) {
        for (Places.Row r : rows) if ((place < 0 || r.place == place) && !ok.test(r)) return false;
        return true;
    }
}
JAVA

say "compiling the app's Places.java with a plain JDK 17 — the shipped source, not a copy of the rule"
docker run --rm -u "$(id -u):$(id -g)" -e HOME="${cache}/home" \
  -v "${repo}:${repo}" -v "${cache}:${cache}" -w "${work}" "${image}" bash -c "
    set -euo pipefail
    mkdir -p out
    javac -nowarn -encoding UTF-8 -d out -cp '${jar}' src/il/co/digitaloffice/app/*.java
    java -cp 'out:${jar}' il.co.digitaloffice.app.PlacesCheck '${work}/modules.json'
  " || die "the check failed (above)"
say "the rule is what the screen draws: Places.java, over ${in}"
