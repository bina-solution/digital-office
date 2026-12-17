"""site_kit: scan finds what a page maps and what it does not; apply rewrites exactly the mapped
values, keeps everything else byte-for-byte, and reports missing/unused keys.

    python3 apps/digital-assets/tests/test_site_kit.py
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import site_kit  # noqa: E402

PAGE = (HERE / "fixtures" / "home.html").read_text(encoding="utf-8")
BUNDLE = {"slots": {
    "identity.name.brand-he": {"kind": "text", "text": "הלשכה הדיגיטלית"},
    "identity.description.short": {"kind": "text", "text": "מערכת ההפעלה של העסק שלך"},
    "identity.logo.primary": {"kind": "image", "url": "http://digital-assets:8985/files/abc.png", "sha": "abc"},
    "content.docs.home": {"kind": "link", "text": "https://docs.digital-office.co.il"},
    "content.website.home-hero": {"kind": "text", "text": "העסק שלך, על מחשב אחד"},
    "content.website.home-subtitle": {"kind": "richtext", "text": "שורה אחת\nשורה שתיים"},
    "content.website.cta": {"kind": "text", "text": "התקינו עכשיו"},
    "content.vision.manifesto": {"kind": "richtext", "text": "לא מופיע בעמוד"},
}}


def test_scan():
    s = site_kit.scan(PAGE)
    keys = s["keys"]
    assert "content.website.home-hero" in keys and "identity.logo.primary" in keys, keys
    whats = {(m["key"], m["what"]) for m in s["mapped"]}
    assert ("identity.name.brand-he", "alt") in whats and ("identity.name.brand-he", "text") in whats
    unmapped = [u["current"] for u in s["unmapped"]]
    assert "טקסט שעוד לא מופה לשום משבצת" in unmapped, unmapped
    assert "/team.jpg" in unmapped and "/old-og.png" in unmapped, unmapped


def test_apply():
    out, rep = site_kit.apply(PAGE, BUNDLE, lambda e: "/_da/abc.png")
    assert "<title data-da=\"identity.name.brand-he\">הלשכה הדיגיטלית</title>" in out
    assert 'content="מערכת ההפעלה של העסק שלך"' in out
    assert 'src="/_da/abc.png"' in out and 'alt="הלשכה הדיגיטלית"' in out
    assert 'href="https://docs.digital-office.co.il"' in out
    assert ">העסק שלך, על מחשב אחד</h1>" in out
    assert "שורה אחת<br>\nשורה שתיים" in out
    assert ">התקינו עכשיו</button>" in out
    assert "טקסט שעוד לא מופה לשום משבצת" in out and "נשאר כמו שהוא" in out
    assert rep["missing"] == ["content.not.in.bundle"], rep
    assert rep["unused"] == ["content.vision.manifesto"], rep
    # idempotent: applying twice changes nothing the second time
    out2, rep2 = site_kit.apply(out, BUNDLE, lambda e: "/_da/abc.png")
    assert out2 == out and rep2["changed"] == [], rep2["changed"]
    # everything outside the mapped values is untouched
    assert out.count("<p>טקסט שעוד לא מופה לשום משבצת</p>") == 1


def test_attribute_texts():
    """A text that lives in an attribute (a field's placeholder, a tooltip, a screen reader's label) is a
    slot like any other — and the attribute is matched by its whole name, never inside `data-da-…`."""
    page = ('<form><input type="text" data-da-placeholder="content.website.form-name" placeholder="Name">'
            '<a href="#" title="old" data-da-title="content.website.reset">x</a>'
            '<button aria-label="Menu" data-da-aria-label="content.website.menu"></button></form>')
    bundle = {"slots": {"content.website.form-name": {"kind": "text", "text": "שם"},
                        "content.website.reset": {"kind": "text", "text": "לאפס את כל האפשרויות"},
                        "content.website.menu": {"kind": "text", "text": "תפריט"}}}
    out, rep = site_kit.apply(page, bundle)
    assert 'placeholder="שם"' in out and 'title="לאפס את כל האפשרויות"' in out and 'aria-label="תפריט"' in out, out
    assert 'data-da-title="content.website.reset"' in out and 'data-da-aria-label="content.website.menu"' in out, out
    assert len(rep["changed"]) == 3 and rep["missing"] == [], rep
    whats = {m["what"] for m in site_kit.scan(page)["mapped"]}
    assert whats == {"placeholder", "title", "aria-label"}, whats
    out2, rep2 = site_kit.apply(out, bundle)
    assert out2 == out and rep2["changed"] == [], rep2


def test_any_attribute():
    """`data-da-attr-<name>` sets attribute <name> from a slot — a counter's number lives in
    `data-to-value`, and its text is only where the animation starts, so the text is not the slot."""
    page = ('<span class="elementor-counter-number" data-duration="2000" data-to-value="521" data-from-value="0" '
            'data-da-attr-data-to-value="content.website.units">0</span>'
            '<span data-da-attr-data-to-value="content.website.absent" data-to-value="9">0</span>')
    bundle = {"slots": {"content.website.units": {"kind": "text", "text": "530"}}}
    out, rep = site_kit.apply(page, bundle)
    assert 'data-to-value="530"' in out and 'data-from-value="0"' in out and ">0</span>" in out, out
    assert rep["changed"] == [{"key": "content.website.units", "what": "data-to-value"}], rep
    assert rep["missing"] == ["content.website.absent"] and 'data-to-value="9"' in out, rep
    mapped = site_kit.scan(page)["mapped"]
    assert {(m["key"], m["what"], m["current"]) for m in mapped} == {
        ("content.website.units", "data-to-value", "521"), ("content.website.absent", "data-to-value", "9")}, mapped
    assert site_kit.apply(out, bundle)[0] == out


def test_files_and_kinds_in_any_attribute():
    """A FILE slot goes through `file_url` whatever attribute names it (a lazy loader's `data-src`), so
    the asset service's internal address never reaches a page; a TEXT slot named by `src` leaves `src`
    alone (it used to raise, and the whole page went out unrewritten); and an attribute's name inside
    ANOTHER attribute's value is not that attribute."""
    bundle = {"slots": {"img": {"kind": "image", "url": "http://digital-assets:8985/files/a.png", "sha": "a"},
                        "txt": {"kind": "text", "text": "כותרת"}}}
    to_site = lambda e: ".assets/a.png"  # noqa: E731
    out, _ = site_kit.apply('<img data-da-attr-data-src="img" data-src="x.png" src="x.png">', bundle, to_site)
    assert 'data-src=".assets/a.png"' in out and "digital-assets:8985" not in out, out
    out, _ = site_kit.apply('<a data-da-href="img" href="old.pdf">x</a>', bundle, to_site)
    assert 'href=".assets/a.png"' in out, out
    out, rep = site_kit.apply('<img data-da-attr-src="txt" src="keep.png"><h1 data-da="txt">x</h1>', bundle, to_site)
    assert 'src="keep.png"' in out and ">כותרת</h1>" in out, out
    page = '<a onclick="tip(this, \'a\', title=\'old\')" title="real" data-da-title="txt">x</a>'
    out, _ = site_kit.apply(page, bundle)
    assert "title='old'" in out and 'title="כותרת"' in out and 'title="real"' not in out, out
    out, _ = site_kit.apply('<input data-da-placeholder="txt" disabled placeholder=old/>', bundle)
    assert 'placeholder="כותרת"' in out and "disabled" in out, out
    # every tag shape the parser reads an attribute from, the attribute is REPLACED — never a second
    # copy appended (the browser shows the first, the parser keeps the last: the slot would never show)
    for tag in ('<a href=?p=2 title=old data-da-title="txt">', '<img src="a" / title="old" data-da-title="txt">',
                '<a href="x"title="old" data-da-title="txt">', '<img/title="old" data-da-title="txt">',
                '<a href=index.php?id=5 TITLE=\'old\' data-da-title="txt">'):
        out, rep = site_kit.apply(tag, bundle)
        assert out.lower().count("title=") == 2 and 'title="כותרת"' in out.replace("TITLE", "title"), (tag, out)
        assert site_kit.apply(out, bundle)[1]["changed"] == [], (tag, out)


def test_structured_data():
    """`data-da-json` sets fields of the JSON-LD from slots — Google's site name, logo, founder and
    profiles (DGO-3314): a list field takes the lines, a one-value field the first line, a file its
    site URL; the page's own JSON stays where no slot has a value, and a second apply changes nothing."""
    page = ('<html lang="he"><head><script type="application/ld+json" data-da-json="WebSite.name=n; '
            'WebSite.alternateName=alt; Organization.logo=logo; Organization.founder.name=f; '
            'Organization.sameAs=p; Organization.email=absent">'
            '{"@context":"https://schema.org","@graph":[{"@type":"Organization","name":"X","email":"a@b",'
            '"founder":{"@type":"Person","name":"Old"},"sameAs":["https://old/"]},'
            '{"@type":"WebSite","name":"X DGO"}]}</script></head></html>')
    bundle = {"slots": {
        "n": {"kind": "text", "text": "הלשכה הדיגיטלית"},
        "alt": {"kind": "list", "text": "DGO\nDigital Office\n"},
        "logo": {"kind": "image", "url": "http://digital-assets:8985/files/x.png", "sha": "x"},
        "f": {"kind": "list", "text": "ישראל ישראלי\nשני"},
        "p": {"kind": "list", "text": "https://github.com/x\nhttps://facebook.com/y"}}}
    out, rep = site_kit.apply(page, bundle, lambda e: "/_da/x.png")
    doc = json.loads(out[out.index("{"):out.rindex("}") + 1])
    org, site = doc["@graph"]
    assert site["name"] == "הלשכה הדיגיטלית" and site["alternateName"] == ["DGO", "Digital Office"], site
    assert org["logo"] == "/_da/x.png" and "digital-assets:8985" not in out, org
    assert org["founder"] == {"@type": "Person", "name": "ישראל ישראלי"}, org
    assert org["sameAs"] == ["https://github.com/x", "https://facebook.com/y"] and org["email"] == "a@b", org
    assert rep["missing"] == ["absent"] and len(rep["changed"]) == 5, rep
    assert site_kit.apply(out, bundle, lambda e: "/_da/x.png") == (out, {**rep, "changed": []}), "not idempotent"
    mapped = {m["what"]: m["current"] for m in site_kit.scan(out)["mapped"]}
    assert mapped["json:WebSite.name"] == "הלשכה הדיגיטלית" and mapped["json:Organization.email"] == "a@b", mapped
    # a page with no slot value keeps its JSON byte for byte; one that is not JSON is said, not broken
    assert site_kit.apply(page, {"slots": {}})[0] == page
    bad = '<script type="application/ld+json" data-da-json="WebSite.name=n">{oops</script>'
    out, rep = site_kit.apply(bad, bundle)
    assert out == bad and rep["skipped"][0]["why"] == "the element is not JSON", rep
    # a JSON body that is a bare value has no nodes (it raised, and the page lost every slot); a type with no
    # field names nothing (it wrote `"": value`); and a file's URL is made absolute against the page's address
    bare = '<script type="application/ld+json" data-da-json="WebSite.name=n; WebSite=n">42</script>'
    assert site_kit.apply(bare, bundle)[0] == bare
    out, _ = site_kit.apply(page, bundle, lambda e: ".assets/x.png", base_url="https://ex.co.il/site/about/")
    assert '"logo":"https://ex.co.il/site/about/.assets/x.png"' in out, out


def test_language():
    """A page in English never receives a text in Hebrew letters, and a slot whose `lang` is set reaches
    only pages of that language. Measured (2026-12-13): digital-office.co.il's 45 English pages carry the
    Hebrew pages' data-da attributes, and the active bundle would have written Hebrew into every one."""
    bundle = {"slots": {"name": {"kind": "text", "text": "הלשכה הדיגיטלית"},
                        "brand-en": {"kind": "text", "text": "Bina Solutions", "lang": "en"},
                        "plain": {"kind": "text", "text": "DGO"},
                        "logo": {"kind": "image", "url": "http://digital-assets:8985/files/x.png", "sha": "x"}}}
    page = ('<html lang="en-US"><span data-da="name">The Digital Office</span><b data-da="brand-en">x</b>'
            '<i data-da="plain">x</i><img data-da-src="logo" src="a.png"></html>')
    out, rep = site_kit.apply(page, bundle, lambda e: "/_da/x.png")
    assert ">The Digital Office</span>" in out and ">Bina Solutions</b>" in out and ">DGO</i>" in out, out
    assert 'src="/_da/x.png"' in out, out
    assert rep["skipped"] == [{"key": "name", "what": "text", "why": "lang"}] and rep["missing"] == [], rep
    he = page.replace('lang="en-US"', 'lang="he"')
    out, rep = site_kit.apply(he, bundle, lambda e: "/_da/x.png")
    assert ">הלשכה הדיגיטלית</span>" in out and ">x</b>" in out, out
    assert rep["skipped"] == [{"key": "brand-en", "what": "text", "why": "lang"}], rep
    # a page that names no language takes every text, as before
    assert ">הלשכה הדיגיטלית</span>" in site_kit.apply(page.replace(' lang="en-US"', ''), bundle)[0]
    # the attribute by its whole name (`data-lang` is not the page's), and Hebrew's presentation forms are Hebrew
    assert site_kit.page_lang('<html data-lang="he" lang="en">') == "en"
    assert not site_kit.fits({"text": "שׁשׂ"}, "en") and site_kit.fits({"text": "שׁ"}, "he")


if __name__ == "__main__":
    test_scan()
    test_apply()
    test_attribute_texts()
    test_any_attribute()
    test_files_and_kinds_in_any_attribute()
    test_structured_data()
    test_language()
    print("site_kit: 7/7 ok")
