package il.co.digitaloffice.app;

import java.util.ArrayList;
import java.util.List;

/**
 * Labels (DGO-4493), with plain Java and no Android classes:
 *   javac -d out src/main/java/il/co/digitaloffice/app/Labels.java src/test/java/il/co/digitaloffice/app/LabelsTest.java
 *   java -cp out il.co.digitaloffice.app.LabelsTest
 */
public final class LabelsTest {
    private static int failed, ran;

    private static void expect(String name, Object got, Object want) {
        ran++;
        if (want.equals(got)) return;
        failed++;
        System.out.println("FAIL " + name + ": " + got + ", wanted " + want);
    }

    private static Labels.Thing thing(String label, String role, boolean press) {
        return new Labels.Thing() {
            public String label() { return label; }
            public String id() { return "app:id/" + (label.equals("") ? "send_button" : "x"); }
            public String role() { return role; }
            public boolean press() { return press; }
        };
    }

    private static List<Labels.Thing> screen(String... labels) {
        List<Labels.Thing> l = new ArrayList<>();
        for (String s : labels) l.add(thing(s.replaceFirst("^=", ""), s.startsWith("=") ? "text" : "button", !s.startsWith("=")));
        return l;
    }

    private static int at(String asked, String... labels) {
        return Labels.pick(asked, "", 0, screen(labels)).at;
    }

    public static void main(String[] args) {
        // the owner's own screens of 27.12
        String[] results = {"זושא הנני", "Songs", "Videos", "Artists", "Community playlists", "Don’t Leave Me On My Own Song • Zusha • 3:08 • 3.4M plays",
                "Play", "Save", "=Listen again", "דרך העושים מאהבה Ishay Ribo & Zusha • 3:15", "המלך בשדה Bar Tsabari & Shuli R…", "Home", "Search", "Library"};
        expect("a chip", at("Songs", results), 1);
        expect("a song by its name, in a row that says more", at("Don't Leave Me On My Own", results), 5);
        expect("Hebrew in a row", at("המלך בשדה", results), 10);
        expect("a name by two of its words", at("דרך העושים", results), 9);
        expect("Play is the button, not the row's «plays»", at("Play", results), 6);
        expect("nothing like it", at("הורדות", results), -1);

        expect("vowel marks", Labels.score("שליחה", "שְׁלִיחָה"), 100);
        expect("direction marks", Labels.score("שלח", "\u200fשלח\u200e"), 100);
        expect("a final letter", Labels.score("חיפוש שירים", "חיפוש שירימ"), 100);
        expect("gershayim", Labels.score("דוא״ל", "דואל"), 100);
        expect("the article", Labels.score("העגלה", "עגלה") >= Labels.ENOUGH, true);
        expect("a sign is itself", Labels.score("+", "+"), 100);
        expect("a sign is not another", Labels.score("+", "−"), 0);
        expect("case", Labels.score("SEND", "Send"), 100);
        expect("a word is not its piece", Labels.score("שיר", "שירותים"), 0);
        expect("a long word with its ו or without", Labels.score("הגדרות", "הגדרת") >= Labels.ENOUGH, true);
        expect("two short words are not one letter off", Labels.score("חלב", "חלה"), 0);
        expect("another person is not him", Labels.score("שלח הודעה לאמא", "שלח הודעה לאבא"), 0);
        expect("…by one letter at the end", Labels.score("הודעה לדניאל", "הודעה לדניאלה"), 0);
        expect("…or by the first", Labels.score("הילה", "לילה"), 0);
        expect("…or by one more before it", Labels.score("ירון", "לירון"), 0);
        expect("…in a longer line too", Labels.score("שיחה עם רון", "שיחה עם שרון"), 0);
        expect("a number is itself", Labels.score("הזמנה 12345", "הזמנה 12346"), 0);
        expect("the button without the word «button»", Labels.score("כפתור שליחה", "שליחה"), 100);
        expect("a word that is not there is not let go", Labels.score("הודעה לאמא", "הודעה"), 0);

        Labels.Pick two = Labels.pick("הוספה", "", 0, screen("חלב תנובה 3%", "הוספה", "חלב טרה 3%", "הוספה"));
        expect("two that fit are said, never guessed", two.also.size(), 1);
        expect("the second, when asked", Labels.pick("הוספה", "", 2, screen("חלב", "הוספה", "חלה", "הוספה")).at, 3);
        expect("a third there is not", Labels.pick("הוספה", "", 3, screen("הוספה", "הוספה")).at, -1);
        expect("the pressable one of two", at("הגדרות", "=הגדרות", "הגדרות"), 1);
        expect("exact before longer", at("חלב", "חלב שקדים אלפרו", "חלב"), 1);
        List<Labels.Thing> icon = new ArrayList<>();
        icon.add(thing("", "button", true));
        expect("an icon by its name in the code", Labels.pick("send button", "", 0, icon).at, 0);
        expect("a field by its role", Labels.pick("חיפוש", "edit", 0, screen("חיפוש")).at, -1);

        expect("send", Labels.risk("שלח", null), "send");
        expect("send, an icon's words", Labels.risk("Send message", null), "send");
        expect("pay", Labels.risk("לתשלום ₪312.40", null), "pay");
        expect("pay, in a long button", Labels.risk("לתשלום 129.90 ₪ כולל משלוח ומע״מ", null), "pay");
        expect("pay, at the end of a long button", Labels.risk("סה״כ 3 פריטים 129.90 ₪ כולל משלוח, המשך ולתשלום", null), "pay");
        expect("an order that is sent is paid", Labels.risk("שלח הזמנה", null), "pay");
        expect("…with the article too", Labels.risk("לביצוע ההזמנה", null), "pay");
        expect("a dial", Labels.risk("חיוג", null), "send");
        expect("…and to dial", Labels.risk("לחייג עכשיו", null), "send");
        expect("a call's icon", Labels.risk("שיחה קולית", null), "send");
        expect("delete", Labels.risk("מחיקת השיחה", null), "delete");
        expect("an icon that sends, by its name in the code", Labels.risk("", "com.whatsapp:id/send"), "send");
        expect("…in the code's other manner", Labels.risk("", "app:id/btnSendMessage"), "send");
        expect("…with a sign for a label", Labels.risk("➤", "app:id/send_button"), "send");
        expect("…and one that pays", Labels.risk("", "app:id/checkout_btn"), "pay");
        expect("a send in a language that is not read here", Labels.risk("Отправить", "app:id/send_btn"), "send");
        expect("a post's title is not a post", Labels.risk("הרכבת הקלה נפתחה", "app:id/post_title"), "");
        expect("an icon that does nothing of these", Labels.risk("", "app:id/search_button"), "");
        expect("a chat row is not a button", Labels.risk("דוד: תגיד לה שישלח לי את הקובץ היום ואני אבדוק אותו", null), "");
        expect("search is safe", Labels.risk("חיפוש", null), "");
        expect("play is safe", Labels.risk("Play", null), "");
        expect("add to the cart is safe", Labels.risk("הוספה לעגלה", null), "");
        expect("a delivery is not a send", Labels.risk("משלוח חינם", null), "");
        expect("to complete is not to pay", Labels.risk("השלם פרטים", null), "");
        expect("a message list is safe", Labels.risk("הודעות", null), "");

        expect("settings", Labels.closed("com.android.settings"), true);
        expect("a maker's own settings", Labels.closed("com.samsung.android.settings.intelligence"), true);
        expect("a permission's question", Labels.closed("com.google.android.permissioncontroller"), true);
        expect("what installs", Labels.closed("com.miui.packageinstaller"), true);
        expect("the phone's own bars", Labels.closed("com.android.systemui"), true);
        expect("music is open", Labels.closed("com.google.android.apps.youtube.music"), false);

        expect("a Hebrew line is read from the right", Labels.rtl("הגדרות"), true);
        expect("…one that begins with a number too", Labels.rtl("3 הודעות חדשות"), true);
        expect("an English line is not", Labels.rtl("Network & internet"), false);
        expect("a line of signs is not", Labels.rtl("+ 12"), false);

        System.out.println(ran + " checks, " + failed + " failed");
        if (failed > 0) System.exit(1);
    }
}
