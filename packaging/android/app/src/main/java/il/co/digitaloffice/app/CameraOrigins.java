package il.co.digitaloffice.app;

import java.util.Locale;

/**
 * Which pages get the camera (DGO-3799) and the microphone (DGO-4247): this DGO's own, and no other without the owner's
 * yes. Plain Java, no Android class, so its test runs with javac alone (CameraOriginsTest); OfficeActivity.media() asks
 * it with the parts of the page's origin and of the address the screen was opened on.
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

    /**
     * The name of a page under the phone's console host, or null when it is not one (DGO-4247): {@code hear.vps1} for
     * http://hear.vps1.console.localhost:8080, an app of an office the phone is linked to, and {@code n8n} for a tile
     * of the phone's own (packaging/dgo native_test: «its console tile's own host»). Only the phone's own core serves
     * those names, the linked ones only for the offices the owner linked. Such a page is not {@link #ours}, and
     * OfficeActivity asks the owner before it gets the camera or the microphone, as a browser asks for each site.
     */
    static String nested(String scheme, String host, int port) {
        if (host == null || port != CORE_PORT || !("http".equals(scheme) || "https".equals(scheme))) return null;
        String h = host.toLowerCase(Locale.ROOT);
        if (!h.endsWith(LINKED) || h.length() == LINKED.length()) return null;
        return h.substring(0, h.length() - LINKED.length());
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
