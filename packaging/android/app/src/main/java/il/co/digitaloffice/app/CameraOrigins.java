package il.co.digitaloffice.app;

import java.util.Locale;

/**
 * Which pages get the camera (DGO-3799): this DGO's own, and no other. Plain Java, no Android class, so its test
 * runs with javac alone (CameraOriginsTest); OfficeActivity.camera() asks it with the parts of the page's origin and
 * of the address the screen was opened on.
 *
 * <ul>
 *   <li>The phone's own core: any {@code *.localhost} at the core's port, 8080, over http or https — the WebView
 *       resolves those names to the phone itself (NativeService's edge listens on 127.0.0.1:8080). The join
 *       screen is dgo-extend.localhost:8080, inside console.localhost:8080. The hosts UNDER the console's are not
 *       its own: they are the apps of the offices this phone is linked to (DGO-4040), and another office's page
 *       does not open this phone's camera.</li>
 *   <li>Over https, the office the screen was opened on: its host, and its office's other hosts — opened on
 *       console.bina-solutions.digital-office.co.il, the apps live at drive.bina-solutions.digital-office.co.il
 *       and the like. Only a DGO door's own label comes off the opened host ({@link #DOORS}); any other host is
 *       the office itself. Cutting any first label widened it to everything beside it: opened on example.co.il,
 *       every site under co.il (the second reader, DGO-3799).</li>
 * </ul>
 */
final class CameraOrigins {

    /** The port of the phone's own core (NativeService: {@code --listen 127.0.0.1:8080}). */
    static final int CORE_PORT = 8080;

    /** The labels of a DGO's own doors (connect.js DOOR_LABELS): the office is the name under them. */
    static final String[] DOORS = {"console", "dgo-extend", "link", "auth", "signin"};

    /** What the host of a linked office's app ends with on the phone's core (packaging/dgo internal/native). */
    static final String LINKED = ".console.localhost";

    private CameraOrigins() {
    }

    static boolean ours(String scheme, String host, int port, String openedScheme, String openedHost) {
        if (scheme == null || host == null || host.isEmpty()) return false;
        String h = host.toLowerCase(Locale.ROOT);
        boolean web = "http".equals(scheme) || "https".equals(scheme);
        if (h.endsWith(LINKED)) return false;
        if (web && port == CORE_PORT && (h.equals("localhost") || h.endsWith(".localhost"))) return true;
        if (!"https".equals(scheme) || !"https".equals(openedScheme) || openedHost == null || openedHost.isEmpty()) {
            return false;
        }
        String office = openedHost.toLowerCase(Locale.ROOT);
        int dot = office.indexOf('.');
        if (dot > 0 && office.indexOf('.', dot + 1) > 0) {
            String label = office.substring(0, dot);
            for (String d : DOORS) {
                if (d.equals(label)) {
                    office = office.substring(dot + 1);
                    break;
                }
            }
        }
        return h.equals(office) || h.endsWith("." + office);
    }
}
