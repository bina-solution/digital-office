package il.co.digitaloffice.app;

/**
 * Returned.toNoOffice (DGO-4023), with plain Java and no Android classes:
 *   javac -d out src/main/java/il/co/digitaloffice/app/{CameraOrigins,Returned}.java src/test/java/il/co/digitaloffice/app/ReturnedTest.java
 *   java -cp out il.co.digitaloffice.app.ReturnedTest
 */
public final class ReturnedTest {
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
        expect("the phone's console, its office ended with the process", Returned.toNoOffice("http", "console.localhost", 8080, false, false), true);
        expect("the owner's first page, the same", Returned.toNoOffice("http", "signin.localhost", 8080, false, false), true);
        expect("the core runs, or is starting", Returned.toNoOffice("http", "console.localhost", 8080, true, false), false);
        expect("the machine runs the office", Returned.toNoOffice("http", "console.localhost", 8080, false, true), false);
        expect("another computer's office", Returned.toNoOffice("https", "console.bina-solutions.digital-office.co.il", -1, false, false), false);
        expect("a name that only ends in localhost", Returned.toNoOffice("http", "evil-localhost", 8080, false, false), false);
        expect("a localhost name at another port", Returned.toNoOffice("http", "x.localhost", 9999, false, false), false);
        expect("no address at all", Returned.toNoOffice(null, null, -1, false, false), false);
        if (failed > 0) {
            System.out.println(failed + " failed");
            System.exit(1);
        }
        System.out.println("all passed");
    }
}
