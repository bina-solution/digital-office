package il.co.digitaloffice.app;

import java.util.Locale;

/**
 * Android came back to a page whose office is no longer there (DGO-4023). The office on the phone runs inside the
 * app's own process: when Android ends the process — short of memory, a permission taken back, the app long in the
 * background — the office ends with it, and on the way back Android opens the last screen, not the first one, which is
 * the only one that starts the office. The page then came from the WebView's own store with nothing behind it: bare,
 * unstyled, «טוען…» for as long as it was left (more than eight minutes, measured). Plain Java, no Android class, so
 * its test runs with javac alone (ReturnedTest).
 */
final class Returned {

    private Returned() {
    }

    /**
     * Whether the page at {@code scheme://host:port} is this phone's own office and nothing on the phone runs it —
     * neither the core nor the machine. A page of another computer's office is never this phone's to start.
     */
    static boolean toNoOffice(String scheme, String host, int port, boolean core, boolean machine) {
        if (core || machine || host == null || !("http".equals(scheme) || "https".equals(scheme))) return false;
        String h = host.toLowerCase(Locale.ROOT);
        return port == CameraOrigins.CORE_PORT && (h.equals("localhost") || h.endsWith(".localhost"));
    }
}
