"""DGO-3804 (msg 6127): the setup wizard's accounts step, and an apps step that opens with the base and what was asked
ticked.

The owner: «בהקמה צריך גם להיות החלק שבו מגדירים את החשבונות בלשכה», «יישומים (כשהבסיס ומה שאני מבקש פה כבר מופיע
מסומן)». install.js is run whole under node over the few DOM names it touches, so what is held is the page's own
behaviour: what it asks the office for, what it draws, what it would install.

Run: python3 -m unittest platform-base/console/test_install_accounts.py
"""
import json
import pathlib
import shutil
import subprocess
import unittest

HERE = pathlib.Path(__file__).parent
JS = HERE / "static" / "install.js"

APPS = [{"id": "traefik", "name": "שער הכניסה", "name_en": "Entry gate", "core": True, "layer": 1, "enabled": True},
        {"id": "azaria", "name": "עזריה", "name_en": "Azaria", "layer": 3},
        {"id": "drive", "name": "קבצים", "name_en": "Files", "layer": 3},
        {"id": "mail", "name": "מייל", "name_en": "Mail", "layer": 3},
        {"id": "esign", "name": "חתימות", "name_en": "Signatures", "layer": 3}]
TEMPLATES = [{"id": "real-estate", "ready": True, "title": {"he": "נדל״ן", "en": "Real estate"}, "apps": ["drive", "mail"]},
             {"id": "agencies", "ready": True, "title": {"he": "סוכנויות", "en": "Agencies"}, "apps": ["mail", "esign"]},
             {"id": "broken", "ready": False, "title": {"he": "שבורה"}, "apps": ["nope"]}]
PEOPLE = {"people": [{"name": "owner", "display": "דנה", "email": "person139@example.com", "role": "admin", "me": True}], "invites": []}

HARNESS = r"""
const [src, spec] = [require("fs").readFileSync(process.argv[1], "utf8"), JSON.parse(process.argv[2])];
const el = {}, node = (k) => (el[k] = el[k] || { innerHTML: "", textContent: "", classList: { toggle() {} }, setAttribute() {}, select() {}, dataset: {} });
const sent = [];
globalThis.window = {};
globalThis.document = { documentElement: {}, title: "", querySelectorAll: () => [], querySelector: node };
globalThis.location = { search: "", hash: "", replace() {} };
globalThis.addEventListener = () => {};
globalThis.fetch = async (url, opt) => {
  sent.push({ url, method: (opt || {}).method || "GET", body: (opt || {}).body });
  const a = spec.answers[((opt || {}).method || "GET") + " " + url];
  if (!a) return { ok: false, status: 404, json: async () => { throw new Error("no body"); } };
  return { ok: a[0] < 300, status: a[0], json: async () => a[1] };
};
const wait = () => new Promise(r => setTimeout(r, 20));
(async () => {
  const page = new Function(src + "\nreturn { st, render, invite, pickTemplate, userFrom, loadPeople, loadApps };")();
  for (let i = 0; i < 500 && !page.st.langs; i++) await wait();   // the language first: a loaded machine takes its time
  const out = await new Function("page", "wait", "el", "return (async () => {" + spec.run + "})()")(page, wait, el);
  process.stdout.write(JSON.stringify({ out, sent, view: node("#view").innerHTML }));
})();
"""


def run(body, lang="he", answers=None):
    known = {"GET /api/language": [200, {"active": lang, "available": []}],
             "GET /a/app-management/api/apps": [200, {"apps": APPS}],
             "GET /a/app-management/api/templates": [200, {"templates": TEMPLATES}],
             "GET /api/setup/people": [200, PEOPLE]}
    known.update(answers or {})
    p = subprocess.run(["node", "-e", HARNESS, str(JS), json.dumps({"answers": known, "run": body})],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def asked(*words):
    """the office's own record before its setup is done, with what was prepared for it"""
    return {"GET /a/app-management/api/office": [200, {"office": {}, "installed": False, "asked": list(words)}]}


CHOSEN = "page.st.step = 5; await page.loadApps(); return [...page.st.chosen].sort();"


@unittest.skipUnless(shutil.which("node"), "node is not here")
class Apps(unittest.TestCase):
    def test_the_base_is_shown_ticked_and_only_the_ai_app_is_chosen(self):
        r = run(CHOSEN)
        self.assertEqual(r["out"], ["azaria"])
        self.assertIn("הבסיס של הלשכה", r["view"])
        self.assertIn("שער הכניסה", r["view"])
        self.assertIn("checked disabled", r["view"])
        self.assertNotIn("שבורה", r["view"])            # a template that cannot be installed is not offered

    def test_what_was_asked_for_the_office_is_ticked(self):
        r = run(CHOSEN, answers=asked("real-estate", "esign", "traefik", "nosuch"))
        self.assertEqual(r["out"], ["azaria", "drive", "esign", "mail"])
        self.assertIn('data-template="real-estate" aria-pressed="true"', r["view"])
        self.assertIn("nosuch", r["view"])               # said, never dropped in silence
        self.assertNotIn("traefik,", r["view"])          # the base is always here: nothing to report

    def test_a_word_that_is_no_id_is_only_text_on_the_page(self):
        r = run(CHOSEN, answers=asked("<img src=x>", "drive"))
        self.assertEqual(r["out"], ["azaria", "drive"])
        self.assertNotIn("<img", r["view"])

    def test_a_part_of_the_base_not_here_yet_is_installed_first_and_one_nobody_prepared_is_not_shown(self):
        apps = APPS + [{"id": "machine", "name": "מכונה", "name_en": "Machine", "core": True, "layer": 1},
                       {"id": "redis", "name": "מטמון", "name_en": "Cache", "core": True, "layer": 1}]
        r = run("page.st.step = 5; await page.loadApps(); const view = el['#view'].innerHTML; page.st.terms = true;"
                "el['#next'].onclick(); await wait(); return view;",
                answers={**asked("machine", "mail"), "GET /a/app-management/api/apps": [200, {"apps": apps}],
                         "PUT /a/app-management/api/office": [200, {"ok": True}],
                         **{f"POST /a/app-management/api/apps/{a}/enable": [200, {"ok": True}] for a in ("machine", "azaria", "mail")}})
        self.assertIn("מכונה", r["out"])
        self.assertNotIn("מטמון", r["out"])
        self.assertNotIn('data-app="machine"', r["out"])         # the base's own row, never a choice
        self.assertEqual([s["url"].split("/")[-2] for s in r["sent"] if s["method"] == "POST"], ["machine", "azaria", "mail"])

    def test_nothing_is_offered_before_the_ticks_are_in(self):
        """a draw while the lists are on their way must not offer «install» with only the AI app chosen"""
        r = run("page.st.step = 5; const loading = page.loadApps(); const seen = [];"
                "for (let i = 0; i < 12; i++) { await null; if (page.st.apps) seen.push([...page.st.chosen].sort().join()); }"
                "await loading; return seen;", answers=asked("mail"))
        self.assertLessEqual(set(r["out"]), {"azaria,mail"})

    def test_a_template_taken_back_keeps_what_another_brings(self):
        r = run("page.st.step = 5; await page.loadApps(); page.pickTemplate('real-estate', true); page.pickTemplate('agencies', true);"
                "page.pickTemplate('real-estate', false); return [...page.st.chosen].sort();")
        self.assertEqual(r["out"], ["azaria", "esign", "mail"])

    def test_an_office_without_templates_still_offers_its_apps(self):
        r = run(CHOSEN, answers={"GET /a/app-management/api/templates": [500, {}]})
        self.assertEqual(r["out"], ["azaria"])
        self.assertNotIn("לפי סוג העסק", r["view"])


@unittest.skipUnless(shutil.which("node"), "node is not here")
class Accounts(unittest.TestCase):
    def test_who_is_here_and_an_invitation_with_its_link(self):
        after = dict(PEOPLE, invites=[{"user": "yossi", "display": "yossi", "email": "person140@example.com"}],
                     link="https://signin.x.co/invite?code=abc", mailed=False)
        r = run("page.st.step = 4; await page.loadPeople(); page.st.inv = { email: ' person140@example.com ', user: 'Yossi' }; await page.invite();",
                answers={"POST /api/setup/people": [200, after]})
        post = [s for s in r["sent"] if s["method"] == "POST"]
        self.assertEqual([(s["url"], json.loads(s["body"])) for s in post],
                         [("/api/setup/people", {"user": "yossi", "email": "person140@example.com"})])
        self.assertIn("https://signin.x.co/invite?code=abc", r["view"])
        self.assertIn("שלחו את הקישור הזה", r["view"])   # not mailed: never said to be
        self.assertIn("החשבון שלכם", r["view"])

    def test_a_refusal_is_said_in_the_offices_words_and_keeps_what_was_typed(self):
        r = run("page.st.step = 4; await page.loadPeople(); page.st.inv = { email: 'person139@example.com', user: 'dana' }; await page.invite(); return page.st.inv;",
                answers={"POST /api/setup/people": [400, {"error": "יש כבר בלשכה אדם עם שם המשתמש הזה."}]})
        self.assertIn("יש כבר בלשכה אדם", r["view"])
        self.assertEqual(r["out"]["user"], "dana")

    def test_an_english_dgo_reads_the_step_in_english(self):
        doc = {"people": [{"name": "dana", "display": "", "email": "person139@example.com", "role": "admin", "me": True}], "invites": []}
        for step, load in ((4, "loadPeople"), (5, "loadApps")):
            r = run(f"page.st.step = {step}; await page.{load}();", lang="en", answers={"GET /api/setup/people": [200, doc]})
            self.assertNotRegex(r["view"], r"[\u0590-\u05ff]")

    def test_a_list_that_does_not_come_does_not_stop_the_setup(self):
        r = run("page.st.step = 4; await page.loadPeople(); return el['#next'].disabled;", answers={"GET /api/setup/people": [502, {"error": "x"}]})
        self.assertIs(r["out"], False)
        self.assertIn("retryPeople", r["view"])

    def test_a_username_is_made_of_the_letters_the_sign_in_takes(self):
        r = run("return ['person141.x@example.com', '_yo+si@x.co', 'דנה@x.co', ''].map(page.userFrom);")
        self.assertEqual(r["out"], ["dana.levi", "yosi", "", ""])


if __name__ == "__main__":
    unittest.main()
