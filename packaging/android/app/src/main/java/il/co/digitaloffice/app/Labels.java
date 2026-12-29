package il.co.digitaloffice.app;

import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/**
 * What is written on a thing on the screen, against what Azaria was asked to press (DGO-4493): plain Java, no Android
 * classes, no model. It is the first and the cheapest way to find a button, and it is written for Hebrew: the open-source
 * matchers that were read keep only a–z and find nothing at all in a Hebrew screen.
 *
 * <p>Two answers matter as much as the match: «several» — two different things fit as well, so nobody guesses — and the
 * {@link #risk} of a press that reaches a person, moves money or destroys something.
 */
final class Labels {

    private Labels() {
    }

    /** Below this nothing was found. */
    static final int ENOUGH = 55;
    /** Two that differ by less than this fit equally well. */
    private static final int SAME = 4;

    /** The words of a label: no vowel marks, no direction marks, no punctuation, a final letter as its plain one. */
    static String norm(CharSequence s) {
        if (s == null) return "";
        String t = Normalizer.normalize(s, Normalizer.Form.NFKC).toLowerCase(Locale.ROOT);
        StringBuilder b = new StringBuilder(t.length());
        boolean gap = false;
        for (int i = 0; i < t.length(); ) {
            int c = t.codePointAt(i);
            i += Character.charCount(c);
            int type = Character.getType(c);
            if (type == Character.NON_SPACING_MARK || type == Character.FORMAT) continue;
            if (c == '\'' || c == '"' || c == '׳' || c == '״' || c == '’') continue;   // צ׳ק = צק, ארה״ב = ארהב
            if (!Character.isLetterOrDigit(c)) {
                gap = true;
                continue;
            }
            if (gap && b.length() > 0) b.append(' ');
            gap = false;
            b.appendCodePoint(plain(c));
        }
        // a button that is only a sign («+», «✕») is its sign
        return b.length() == 0 ? t.trim() : b.toString();
    }

    /** Is it read from the right? By its first letter, as Android itself lays a line. */
    static boolean rtl(CharSequence s) {
        for (int i = 0; s != null && i < s.length(); ) {
            int c = Character.codePointAt(s, i), d = Character.getDirectionality(c);
            if (d == Character.DIRECTIONALITY_RIGHT_TO_LEFT || d == Character.DIRECTIONALITY_RIGHT_TO_LEFT_ARABIC) return true;
            if (d == Character.DIRECTIONALITY_LEFT_TO_RIGHT) return false;
            i += Character.charCount(c);
        }
        return false;
    }

    private static int plain(int c) {
        switch (c) {
            case 'ך': return 'כ';
            case 'ם': return 'מ';
            case 'ן': return 'נ';
            case 'ף': return 'פ';
            case 'ץ': return 'צ';
            default: return c;
        }
    }

    private static final List<String> KINDS = Arrays.asList(norm("כפתור"), norm("הכפתור"), norm("לחצן"), norm("סמל"), norm("שדה"),
            norm("לשונית"), norm("טאב"), "button", "icon", "tab", "field");

    /** How well a label answers what was asked, 0–100. */
    static int score(CharSequence asked, CharSequence label) {
        String a = norm(asked), b = norm(label);
        if (a.isEmpty() || b.isEmpty()) return 0;
        // «כפתור שליחה» is «שליחה»: what kind of thing it is, nobody writes on it
        if (!a.equals(b) && a.indexOf(' ') > 0 && KINDS.contains(a.substring(0, a.indexOf(' ')))) a = a.substring(a.indexOf(' ') + 1);
        if (a.equals(b)) return 100;
        int longer = Math.min(8, Math.max(0, b.length() - a.length()) / 20);
        String pa = " " + a + " ", pb = " " + b + " ";
        if (pb.startsWith(pa)) return 90 - longer;
        if (pb.contains(pa)) return 80 - longer;
        String[] wa = a.split(" "), wb = b.split(" ");
        int hit = 0;
        for (String w : wa) {
            for (String v : wb) {
                if (same(w, v)) {
                    hit++;
                    break;
                }
            }
        }
        // every word he named, or nothing: «שלח הודעה לאמא» is not «שלח הודעה לאבא»
        return hit == wa.length ? 66 - longer : 0;
    }

    /**
     * One word, as said and as written: with the article or without, its ו and י written or left out. No other prefix:
     * «ירון» is not «לירון», and «רון» is not «שרון».
     */
    private static boolean same(String a, String b) {
        if (a.equals(b) || bare(a, "ה").equals(b) || a.equals(bare(b, "ה"))) return true;
        return a.length() > b.length() ? full(a, b) : full(b, a);
    }

    private static String bare(String w, String prefixes) {
        return w.length() >= 4 && prefixes.indexOf(w.charAt(0)) >= 0 ? w.substring(1) : w;
    }

    /** «הגדרות» and «הגדרת»: a ו or a י more inside a long word. A letter at its end is another word («דניאל», «דניאלה»). */
    private static boolean full(String more, String less) {
        if (less.length() < 5 || more.length() != less.length() + 1) return false;
        int i = 0;
        while (i < less.length() && more.charAt(i) == less.charAt(i)) i++;
        return i > 0 && i < less.length() && "וי".indexOf(more.charAt(i)) >= 0 && more.substring(i + 1).equals(less.substring(i));
    }

    /** One thing on the screen, as the match sees it. */
    interface Thing {
        String label();

        /** Its name in the app's code, when it has one. */
        String id();

        String role();

        boolean press();
    }

    /** What was found: the index of the best one (−1: nothing), and whether others fit as well. */
    static final class Pick {
        final int at, score;
        final List<Integer> also;

        Pick(int at, int score, List<Integer> also) {
            this.at = at;
            this.score = score;
            this.also = also;
        }
    }

    /**
     * The thing that was asked for. {@code role} (edit, button, tab, switch…) narrows it, empty for any; {@code nth}
     * from 1 picks among equals in the order of the screen, 0 when the asker did not say.
     */
    static Pick pick(String asked, String role, int nth, List<? extends Thing> things) {
        int best = 0;
        int[] s = new int[things.size()];
        for (int i = 0; i < s.length; i++) {
            Thing t = things.get(i);
            if (role != null && !role.isEmpty() && !role.equals(t.role())) continue;
            s[i] = score(asked, t.label());
            if (s[i] < ENOUGH && t.id() != null && !t.id().isEmpty()) {
                int slash = t.id().lastIndexOf('/');
                if (score(asked, t.id().substring(slash + 1).replace('_', ' ')) >= 90) s[i] = ENOUGH + 5;
            }
            if (s[i] >= ENOUGH && t.press()) s[i] += 6;     // of two that say the same, the one that can be pressed
            best = Math.max(best, s[i]);
        }
        List<Integer> fit = new ArrayList<>();
        for (int i = 0; i < s.length; i++) if (s[i] >= ENOUGH && s[i] > best - SAME) fit.add(i);
        if (fit.isEmpty()) return new Pick(-1, 0, fit);
        if (nth > 0) {
            return nth <= fit.size() ? new Pick(fit.get(nth - 1), s[fit.get(nth - 1)], new ArrayList<>()) : new Pick(-1, 0, fit);
        }
        int first = fit.remove(0);
        return new Pick(first, s[first], fit);
    }

    // ── a press that cannot be taken back ──────────────────────────────────────────────────────────────

    private static final String[][] PAY = words("תשלום", "לתשלום", "שלם", "לשלם", "שלמו", "שלמי", "קנה", "קנו", "לקנות", "קנייה",
            "לקנייה", "קניה", "לקניה", "רכישה", "לרכישה", "רכישת", "רכוש", "הזמן", "הזמינו", "להזמין", "בצע הזמנה", "ביצוע הזמנה", "סיום הזמנה", "סיים הזמנה", "שלח הזמנה",
            "שליחת הזמנה", "אישור הזמנה", "אשר הזמנה", "העבר כסף", "העברת כסף", "העברה", "לקופה", "הירשם כמנוי", "תרום", "תרומה",
            "pay", "payment", "buy", "purchase", "checkout", "check out", "place order", "place your order", "order now", "book now",
            "subscribe", "transfer", "donate");
    private static final String[][] SEND = words("שלח", "שלחו", "שלחי", "לשלוח", "שליחה", "שליחת", "פרסם", "פרסמו", "פרסום",
            "הגש", "להגיש", "הגשה", "שתף", "שיתוף", "השב", "להשיב", "התקשר", "להתקשר", "חייג", "חיוג", "שיחה קולית", "שיחת קול",
            "שיחת וידאו", "send", "post", "publish", "submit", "share", "reply", "tweet", "call", "dial");
    private static final String[][] DELETE = words("מחק", "מחקו", "למחוק", "מחיקה", "מחיקת", "הסר", "להסיר", "הסרה", "הסרת", "רוקן",
            "איפוס", "אפס", "בטל מנוי", "ביטול מנוי", "ביטול הזמנה", "delete", "remove", "erase", "uninstall", "reset", "clear all",
            "empty trash", "discard");
    /** What an app's code calls the thing and not what it does: «btn_send», «call_action_icon». */
    private static final List<String> SHAPES = Arrays.asList("button", "btn", "fab", "icon", "ic", "image", "img", "view", "action", "menu",
            "item", "menuitem", "container", "layout");

    private static String[][] words(String... w) {
        String[][] out = new String[w.length][];
        for (int i = 0; i < w.length; i++) out[i] = norm(w[i]).split(" ");
        return out;
    }

    /**
     * What a press on this would do that cannot be taken back: "pay", "send", "delete", or "" — read off the thing itself,
     * whatever the asker said of it, and however long it is: «לתשלום 129.90 ₪ כולל משלוח ומע״מ» is a button too. A thing
     * with no words is read by its name in the app's code ({@code id}); one that has words, only when that name says
     * nothing but the act: «send_btn» is a send in any language, «post_title» is a post to read.
     */
    static String risk(CharSequence label, String id) {
        String b = norm(label);
        String said = risk(b.split(" "), false);
        if (!said.isEmpty() || id == null) return said;
        String name = norm(id.substring(id.lastIndexOf('/') + 1).replaceAll("(?<=[a-z0-9])(?=[A-Z])", " "));
        List<String> act = new ArrayList<>(Arrays.asList(name.split(" ")));
        act.removeAll(SHAPES);
        return risk(act.toArray(new String[0]), !b.isEmpty() && Character.isLetterOrDigit(b.codePointAt(0)));
    }

    private static String risk(String[] b, boolean only) {
        return says(b, PAY, only) ? "pay" : says(b, DELETE, only) ? "delete" : says(b, SEND, only) ? "send" : "";
    }

    /** Is one of these said here, with its prefixes or without: «ולתשלום», «לחייג», «ביצוע ההזמנה»? Or here and nothing else? */
    private static boolean says(String[] b, String[][] acts, boolean only) {
        for (String[] a : acts) {
            if (only && a.length != b.length) continue;
            for (int i = 0; i + a.length <= b.length; i++) {
                int k = 0;
                while (k < a.length && (b[i + k].equals(a[k]) || bare(b[i + k], k == 0 ? "לו" : "ה").equals(a[k]))) k++;
                if (k == a.length) return true;
            }
        }
        return false;
    }

    // ── whose screen it is ─────────────────────────────────────────────────────────────────────────────

    /** Settings, permissions, what installs, the phone's own bars, the account: every maker names them his own way. */
    private static final String[] CLOSED = {"settings", "permissioncontroller", "packageinstaller", "systemui", "securitycenter",
            "safecenter", "systemmanager", "phonemanager", "credentialmanager", "certinstaller", "vpndialogs", "keychain",
            "com.google.android.gms"};

    /**
     * A screen Azaria may bring up for the person and never presses on: one press there gives a permission, an account or
     * the phone itself — the very switch that lets him press among them.
     */
    static boolean closed(String pkg) {
        String p = pkg.toLowerCase(Locale.ROOT);
        for (String w : CLOSED) if (p.contains(w)) return true;
        return false;
    }
}
