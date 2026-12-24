package il.co.digitaloffice.app;

/**
 * CameraOrigins.ours (DGO-3799), with plain Java and no Android classes:
 *   javac -d out src/main/java/il/co/digitaloffice/app/CameraOrigins.java src/test/java/il/co/digitaloffice/app/CameraOriginsTest.java
 *   java -cp out il.co.digitaloffice.app.CameraOriginsTest
 */
public final class CameraOriginsTest {
    private static int failed;

    private static void expect(String name, boolean got, boolean want) {
        if (got != want) {
            failed++;
            System.out.println("FAIL " + name + ": " + got + ", wanted " + want);
            return;
        }
        System.out.println("ok   " + name);
    }

    public static void main(String[] args) {
        String hub = "console.bina-solutions.digital-office.co.il";
        // the phone's own core, opened on its own console
        expect("the join screen on the phone's core", CameraOrigins.ours("http", "dgo-extend.localhost", 8080, "http", "console.localhost"), true);
        expect("the phone's console itself", CameraOrigins.ours("http", "console.localhost", 8080, "http", "console.localhost"), true);
        expect("bare localhost at the core's port", CameraOrigins.ours("http", "localhost", 8080, "https", hub), true);
        expect("a localhost name at another port is not the core", CameraOrigins.ours("http", "x.localhost", 9999, "http", "console.localhost"), false);
        expect("a name that only ends in localhost", CameraOrigins.ours("http", "evil-localhost", 8080, "http", "console.localhost"), false);
        expect("a name ending .localhost.evil.com", CameraOrigins.ours("http", "a.localhost.evil.com", 8080, "http", "console.localhost"), false);
        expect("an app of an office the phone is linked to", CameraOrigins.ours("http", "drive.vps1.console.localhost", 8080, "http", "console.localhost"), false);
        expect("…whatever the case of its name", CameraOrigins.ours("http", "Drive.vps1.Console.localhost", 8080, "http", "console.localhost"), false);
        // the office it was opened on, over https
        expect("the opened host", CameraOrigins.ours("https", hub, -1, "https", hub), true);
        expect("an app of the same office", CameraOrigins.ours("https", "dgo-extend.bina-solutions.digital-office.co.il", -1, "https", hub), true);
        expect("the office's own name", CameraOrigins.ours("https", "bina-solutions.digital-office.co.il", -1, "https", hub), true);
        expect("another office under the same parent", CameraOrigins.ours("https", "console.staging.digital-office.co.il", -1, "https", hub), false);
        expect("a look-alike suffix", CameraOrigins.ours("https", "evilbina-solutions.digital-office.co.il", -1, "https", hub), false);
        expect("plain http to the office's name", CameraOrigins.ours("http", "drive.bina-solutions.digital-office.co.il", -1, "https", hub), false);
        expect("an https page when the screen was opened over http", CameraOrigins.ours("https", "x.example.com", -1, "http", "console.localhost"), false);
        expect("a two-label door is not cut to its TLD", CameraOrigins.ours("https", "other.com", -1, "https", "example.com"), false);
        expect("a two-label door keeps its subdomains", CameraOrigins.ours("https", "app.example.com", -1, "https", "example.com"), true);
        // only a door's label comes off: any other opened host is the office itself (the second reader, DGO-3799)
        expect("opened on an office's own name, its neighbour is not it",
                CameraOrigins.ours("https", "console.staging.digital-office.co.il", -1, "https", "bina-solutions.digital-office.co.il"), false);
        expect("opened on an office's own name, its apps are",
                CameraOrigins.ours("https", "drive.bina-solutions.digital-office.co.il", -1, "https", "bina-solutions.digital-office.co.il"), true);
        expect("a site under a public suffix is not widened to it",
                CameraOrigins.ours("https", "evil.co.il", -1, "https", "example.co.il"), false);
        expect("an app's host that is no door is not cut",
                CameraOrigins.ours("https", "x.bina-solutions.digital-office.co.il", -1, "https", "drive.bina-solutions.digital-office.co.il"), false);
        expect("the sign-in door counts as a door",
                CameraOrigins.ours("https", "console.bina-solutions.digital-office.co.il", -1, "https", "auth.bina-solutions.digital-office.co.il"), true);
        expect("case does not matter", CameraOrigins.ours("https", "DRIVE.Bina-Solutions.digital-office.co.il", -1, "https", hub), true);
        expect("nothing known", CameraOrigins.ours(null, null, -1, null, null), false);
        expect("an empty origin", CameraOrigins.ours("https", "", -1, "https", hub), false);
        expect("a file page", CameraOrigins.ours("file", "", -1, "https", hub), false);
        if (failed > 0) {
            System.out.println(failed + " failed");
            System.exit(1);
        }
        System.out.println("all passed");
    }
}
