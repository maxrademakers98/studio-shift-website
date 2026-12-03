#!/usr/bin/env python3
"""
STUDIO SHIFT: build step
  python3 build.py            build the staging pages (English + Dutch), llms.txt, sitemap.xml
  python3 build.py --publish  also write the live pages

Templates (the only HTML that is edited by hand):
  index-staging.html, freelancers-staging.html   (English; they share all text with content.js)
Generated:
  index-staging.html, freelancers-staging.html   baked with English text + SEO block
  nl/index-staging.html, nl/freelancers-staging.html   Dutch, baked from content.nl.js
  --publish: index.html, freelancers.html, nl/index.html, nl/freelancers.html
  llms.txt, nl/llms.txt, sitemap.xml

Why bake: the site fills its text from content.js with JavaScript, and most AI crawlers do not run
JavaScript. Baking the same text into the HTML makes it readable to them. The browser still re-fills
everything from content.js / content.nl.js, so editing those files and the ?edit mode keep working.
Run this after every content change, before committing.
"""
import html, json, re, sys
from pathlib import Path

ROOT = Path(__file__).parent
SITE = "https://studioshift.eu"
DUTCH_LIVE = False  # flip to True to publish the Dutch pages, the EN/NL switch, hreflang, nl/llms.txt and sitemap alternates
HOLD_BIOS = False  # bios are real now; set True to hide the bio popups on live pages again


# ── 1. read content files ───────────────────────────────
def parse_js_object(src):
    """Turn a JS object literal (comments, bare keys, trailing commas) into a dict."""
    out, i, n = [], 0, len(src)
    while i < n:                                   # strip comments, keep strings intact
        c = src[i]
        if c == '"':
            j = i + 1
            while src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1]); i = j + 1
        elif src.startswith("//", i):
            while i < n and src[i] != "\n": i += 1
        elif src.startswith("/*", i):
            i = src.index("*/", i) + 2
        else:
            out.append(c); i += 1
    s = "".join(out)
    parts, i = [], 0                               # quote bare keys outside strings
    key = r'([{,]\s*)([A-Za-z_]\w*)(\s*:)'
    for m in re.finditer(r'"(?:[^"\\]|\\.)*"', s):
        parts.append(re.sub(key, r'\1"\2"\3', s[i:m.start()]))
        parts.append(m.group(0)); i = m.end()
    parts.append(re.sub(key, r'\1"\2"\3', s[i:]))
    s = re.sub(r',(\s*[}\]])', r'\1', "".join(parts))
    return json.loads(s)


def load_content(lang):
    src = (ROOT / "content.js").read_text()
    src = src[src.index("const CONTENT = ") + len("const CONTENT = "):]
    en = parse_js_object(src[: src.rindex("};") + 1])
    if lang == "en":
        return en
    src = (ROOT / "content.nl.js").read_text()
    src = src[src.index("Object.assign(CONTENT, ") + len("Object.assign(CONTENT, "):]
    nl = parse_js_object(src[: src.rindex("});") + 1])
    unknown = [k for k in nl if k not in en]
    if unknown:
        print("WARNING: keys in content.nl.js that do not exist in content.js:", unknown)
    missing = [k for k in en if k not in nl and not k.startswith(("s3_", "specialist")) and not k.endswith(("_name", "_linkedin", "_quote", "_email", "_val", "_tags"))]
    if missing:
        print("note: not translated (shown in English):", missing)
    return {**en, **nl}


def plain(t):
    t = re.sub(r"<br\s*/?>", " ", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\s+", " ", t).strip()


# ── 2. bake content into the page (mirrors injectContent in content.js) ──
def chips_html(items):
    return "".join(
        f'<span class="step-chip-sub">{i["sub"]}</span>' if isinstance(i, dict) and "sub" in i
        else f'<div class="step-chip">{i["chip"] if isinstance(i, dict) else i}</div>'
        for i in items)


def element_sub(page, C, attr, render):
    """Replace the inner HTML of every element carrying data-<attr>="key" (nested tags handled)."""
    open_re = re.compile(r'<(\w+)\b[^>]*\sdata-%s="(\w+)"[^>]*>' % attr)
    out, pos, count = [], 0, 0
    while True:
        m = open_re.search(page, pos)
        if not m:
            break
        tag, val = m.group(1), C.get(m.group(2))
        tok = re.compile(r'<(/?)%s\b[^>]*>' % tag)
        depth, end = 1, None
        for t in tok.finditer(page, m.end()):
            depth += -1 if t.group(1) else 1
            if depth == 0:
                end = t; break
        if val is None or end is None:
            out.append(page[pos:m.end()]); pos = m.end(); continue
        out.append(page[pos:m.end()] + render(val)); pos = end.start(); count += 1
    out.append(page[pos:])
    return "".join(out), count


def attr_sub(page, C):
    """data-attr="placeholder=ui_ph_email" sets that attribute on the same tag."""
    def fn(m):
        tag = m.group(0)
        name, key = m.group(1), m.group(2)
        if key not in C:
            return tag
        val = html.escape(C[key], quote=True)
        if re.search(r'\s%s="[^"]*"' % re.escape(name), tag):
            return re.sub(r'(\s%s=")[^"]*(")' % re.escape(name), lambda x: x.group(1) + val + x.group(2), tag, count=1)
        return tag[:-1] + f' {name}="{val}">'
    return re.sub(r'<\w+\b[^>]*\sdata-attr="([\w-]+)=(\w+)"[^>]*>', fn, page)


def bake(page, C):
    page, n1 = element_sub(page, C, "content", lambda v: v)
    page, n2 = element_sub(page, C, "chips", chips_html)
    page, n3 = element_sub(page, C, "tags", lambda v: "".join(f'<span class="team-tag">{t}</span>' for t in v))
    page, n4 = element_sub(page, C, "how-pills", lambda v: "".join(f'<span class="how-pill">{t}</span>' for t in v))
    page, n5 = element_sub(page, C, "ticker", lambda v: "".join(f'<span class="ticker-item">{t}</span>' for t in v))
    page = attr_sub(page, C)
    if 'id="faqList"' in page:
        cats = "".join(
            f'<button type="button" class="faq-cat{" active" if n == 0 else ""}" data-cat="{c["key"]}">{c["label"]}</button>'
            for n, c in enumerate(C["faq_categories"]))
        items = "".join(
            f'<details class="faq-item" data-cat="{i["cat"]}"><summary><span class="faq-q">{i["q"]}</span></summary>'
            f'<div class="faq-answer">{i["a"]}</div></details>' for i in C["faq_items"])
        page = re.sub(r'(<div class="faq-cats" id="faqCats">).*?(</div>)', lambda m: m.group(1) + cats + m.group(2), page, count=1, flags=re.S)
        page = re.sub(r'(<div class="faq-list" id="faqList">).*?(</div>\s*</div>\s*</section>)',
                      lambda m: m.group(1) + items + m.group(2), page, count=1, flags=re.S)
    return page


# ── 3. language-specific wording for SEO + llms.txt ─────
TXT = {
    "en": dict(
        locale="en_GB", slogan="Less talk, more SHIFT", offers="What we do",
        title="Studio SHIFT | Sustainability studio in Amsterdam: CSRD, PPWR, supply chain, circular design",
        desc=("Studio SHIFT is an Amsterdam sustainability studio. Senior-led teams and a curated network of 25+ specialists "
              "turn strategy, EU regulation (CSRD, CSDDD, PPWR) and supply chain ambitions into working processes."),
        fl_title="Freelance with Studio SHIFT | Join our network of sustainability specialists",
        fl_desc=("Join the Studio SHIFT freelance pool. Sustainability specialists working on real projects "
                 "that create measurable impact, with senior oversight and fair rates."),
        og_alt="Studio SHIFT: Ambition into action. Sustainability studio in Amsterdam",
        intro=("Studio SHIFT designs and implements sustainability strategies for products, processes and supply chains, "
               "without the extensive slide decks. A senior sustainability professional leads every project and brings in "
               "specialists from a curated network of 25+ freelancers. Based in Amsterdam, working physically or remotely. "
               "Chamber of Commerce (KVK) 42225087."),
        h_what="What we do", h_faq="Questions and answers", h_pages="Pages", h_contact="Contact",
        p_home="services, team, specialists, FAQ, contact", p_fl="how specialists join the network", p_other="Dutch version",
        city="Amsterdam, Netherlands", home="Home", fl="For freelancers"),
    "nl": dict(
        locale="nl_NL", slogan="Less talk, more SHIFT", offers="Wat we doen",
        title="Studio SHIFT | Duurzaamheidsstudio in Amsterdam: CSRD, PPWR, toeleveringsketen, circulair ontwerp",
        desc=("Studio SHIFT is een duurzaamheidsstudio in Amsterdam. Teams onder senior leiding en een zorgvuldig samengesteld "
              "netwerk van 25+ specialisten maken van strategie, Europese regelgeving (CSRD, CSDDD, PPWR) en ambities in de "
              "toeleveringsketen werkende processen."),
        fl_title="Freelance bij Studio SHIFT | Word onderdeel van ons netwerk van duurzaamheidsspecialisten",
        fl_desc=("Sluit je aan bij de freelancepool van Studio SHIFT. Duurzaamheidsspecialisten die werken aan echte projecten "
                 "met meetbare impact, met senior toezicht en eerlijke tarieven."),
        og_alt="Studio SHIFT: van ambitie naar actie. Duurzaamheidsstudio in Amsterdam",
        intro=("Studio SHIFT ontwerpt en implementeert duurzaamheidsstrategieën voor producten, processen en toeleveringsketens, "
               "zonder eindeloze presentaties. Een senior duurzaamheidsprofessional leidt elk project en haalt specialisten uit een "
               "zorgvuldig samengesteld netwerk van 25+ freelancers erbij. Gevestigd in Amsterdam, op locatie of remote. "
               "Kamer van Koophandel (KVK) 42225087."),
        h_what="Wat we doen", h_faq="Vragen en antwoorden", h_pages="Pagina's", h_contact="Contact",
        p_home="diensten, team, specialisten, FAQ, contact", p_fl="hoe specialisten zich aansluiten bij het netwerk", p_other="Engelse versie",
        city="Amsterdam, Nederland", home="Home", fl="Voor freelancers"),
}
PATHS = {  # live URL paths
    "index": {"en": "/", "nl": "/nl/"},
    "freelancers": {"en": "/freelancers.html", "nl": "/nl/freelancers.html"},
}
STAGING_PATHS = {
    "index": {"en": "/index-staging.html", "nl": "/nl/index-staging.html"},
    "freelancers": {"en": "/freelancers-staging.html", "nl": "/nl/freelancers-staging.html"},
}
OUT_LIVE = {"index": {"en": "index.html", "nl": "nl/index.html"}, "freelancers": {"en": "freelancers.html", "nl": "nl/freelancers.html"}}
OUT_STAGING = {"index": {"en": "index-staging.html", "nl": "nl/index-staging.html"},
               "freelancers": {"en": "freelancers-staging.html", "nl": "nl/freelancers-staging.html"}}


def jsonld(C, lang):
    t = TXT[lang]
    services = [{"@type": "Offer", "itemOffered": {
        "@type": "Service", "name": C[f"step{n}_title"], "description": plain(C[f"step{n}_desc"]),
        "provider": {"@id": SITE + "/#org"}}} for n in range(1, 7)]
    people = [{"@type": "Person", "name": C[f"team{n}_name"], "jobTitle": C[f"team{n}_role"].split("·")[0].strip(),
               "description": plain(C[f"team{n}_bio"]), "worksFor": {"@id": SITE + "/#org"},
               "sameAs": [C[f"team{n}_linkedin"]]} for n in (1, 2)]
    org = {
        "@context": "https://schema.org", "@type": "ProfessionalService", "@id": SITE + "/#org",
        "name": "Studio SHIFT", "url": SITE + "/", "slogan": t["slogan"], "inLanguage": lang,
        "description": t["desc"], "email": "hello@studioshift.eu", "knowsLanguage": ["nl", "en"],
        "address": {"@type": "PostalAddress", "addressLocality": "Amsterdam", "addressCountry": "NL"},
        "areaServed": ["NL", "EU"],
        "identifier": {"@type": "PropertyValue", "propertyID": "KVK", "value": "42225087"},
        "sameAs": ["https://www.linkedin.com/company/studio-shift-eu/"],
        "founder": people,
        "knowsAbout": ["CSRD", "ESRS", "CSDDD", "PPWR", "ESPR", "Digital Product Passport", "EUDR", "EPR",
                       "Double materiality assessment", "GHG carbon accounting", "Science Based Targets",
                       "Human rights due diligence", "Circular design", "Life cycle assessment"],
        "hasOfferCatalog": {"@type": "OfferCatalog", "name": t["offers"], "itemListElement": services},
    }
    faq = {"@context": "https://schema.org", "@type": "FAQPage", "inLanguage": lang, "mainEntity": [
        {"@type": "Question", "name": plain(i["q"]),
         "acceptedAnswer": {"@type": "Answer", "text": plain(re.sub(r"</li>", ". ", i["a"]))}}
        for i in C["faq_items"]]}
    return [org, faq]


def seo_block(kind, lang, C, staging):
    t = TXT[lang]
    e = lambda x: html.escape(x, quote=True)
    title = t["title"] if kind == "index" else t["fl_title"]
    desc = t["desc"] if kind == "index" else t["fl_desc"]
    url = SITE + PATHS[kind][lang]
    other = "nl" if lang == "en" else "en"
    lines = [
        "<!-- SEO:START (generated by build.py) -->",
        f"<title>{e(title)}</title>",
        f'<meta name="description" content="{e(desc)}">',
        f'<link rel="canonical" href="{url}">',
        '<link rel="icon" href="/favicon.ico" sizes="16x16 32x32 48x48">',
        '<link rel="icon" type="image/png" sizes="48x48" href="/favicon-48.png">',
        '<link rel="icon" type="image/png" sizes="192x192" href="/favicon-192.png">',
        '<link rel="apple-touch-icon" href="/apple-touch-icon.png">',
    ]
    if staging or DUTCH_LIVE:
        lines += [
            f'<link rel="alternate" hreflang="en" href="{SITE + PATHS[kind]["en"]}">',
            f'<link rel="alternate" hreflang="nl" href="{SITE + PATHS[kind]["nl"]}">',
            f'<link rel="alternate" hreflang="x-default" href="{SITE + PATHS[kind]["en"]}">',
        ]
    lines += [
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="Studio SHIFT">',
        f'<meta property="og:title" content="{e(title)}">',
        f'<meta property="og:description" content="{e(desc)}">',
        f'<meta property="og:url" content="{url}">',
        f'<meta property="og:locale" content="{t["locale"]}">',
    ]
    if staging or DUTCH_LIVE:
        lines.append(f'<meta property="og:locale:alternate" content="{TXT[other]["locale"]}">')
    lines += [
        f'<meta property="og:image" content="{SITE}/og-image.png">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        f'<meta property="og:image:alt" content="{e(t["og_alt"])}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:image" content="{SITE}/og-image.png">',
        f'<meta name="twitter:title" content="{e(title)}">',
        f'<meta name="twitter:description" content="{e(desc)}">',
    ]
    if staging:
        lines.append('<meta name="robots" content="noindex, nofollow">')
    if kind == "index":
        lines += ['<script type="application/ld+json">' + json.dumps(o, ensure_ascii=False) + "</script>" for o in jsonld(C, lang)]
    lines.append("<!-- SEO:END -->")
    return "\n".join(lines)


def apply_seo(page, kind, lang, C, staging):
    block = seo_block(kind, lang, C, staging)
    if "<!-- SEO:START" in page:
        return re.sub(r"<!-- SEO:START.*?<!-- SEO:END -->", lambda m: block, page, flags=re.S)
    page = re.sub(r"<title>.*?</title>\s*", "", page, count=1, flags=re.S)
    page = re.sub(r'<meta name="description"[^>]*>\s*', "", page, count=1)
    return page.replace('<meta name="viewport" content="width=device-width, initial-scale=1.0">\n',
                        '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n' + block + "\n", 1)


# ── 4. language switch, Dutch page, staging/live links ──
def lang_switch(page, kind, lang, staging):
    if not staging and not DUTCH_LIVE:
        page = re.sub(r'\n?[ \t]*<li class="lang-switch" data-lang-switch>.*?</li>', "", page, flags=re.S)
        return re.sub(r'\n?[ \t]*<div class="lang-switch-mobile" data-lang-switch>.*?</div>', "", page, flags=re.S)
    paths = STAGING_PATHS if staging else PATHS
    en, nl = paths[kind]["en"], paths[kind]["nl"]
    if lang == "en":
        inner = f'<span aria-current="true">EN</span><a href="{nl}" hreflang="nl" lang="nl" title="Nederlands">NL</a>'
    else:
        inner = f'<a href="{en}" hreflang="en" lang="en" title="English">EN</a><span aria-current="true">NL</span>'
    page = re.sub(r'(<li class="lang-switch" data-lang-switch>).*?(</li>)', lambda m: m.group(1) + inner + m.group(2), page, flags=re.S)
    return re.sub(r'(<div class="lang-switch-mobile" data-lang-switch>).*?(</div>)', lambda m: m.group(1) + inner + m.group(2), page, flags=re.S)


def to_nl(page):
    page = page.replace('<html lang="en">', '<html lang="nl">', 1)
    page = re.sub(r'(\ssrc=")(?!https?:|data:|/|#)([^"]+)"', r'\1/\2"', page)            # assets live in the site root
    page = page.replace('<script src="/content.js"></script>', '<script src="/content.js"></script>\n<script src="/content.nl.js"></script>', 1)
    assert "content.nl.js" in page
    return page


def stagify(page):
    return re.sub(r'href="(freelancers|index)\.html', r'href="\1-staging.html', page)


def unstagify(page):
    return re.sub(r'href="(freelancers|index)-staging\.html', r'href="\1.html', page)


def make_live(page):
    if "<!-- STAGING PASSWORD GATE -->" in page:
        a, b = page.index("<!-- STAGING PASSWORD GATE -->"), page.index('<div id="scrollProgress"></div>')
        page = page[:a] + page[b:]
    page = re.sub(r'<script src="/?edit-mode\.js"></script>\n?', "", page)
    page = page.replace('<meta name="robots" content="noindex, nofollow">\n', "")
    if HOLD_BIOS and 'class="bio-overlay"' in page:
        page = re.sub(r'\n\s*<div class="specialist-more">.*?</div>', "", page, flags=re.S)
        a = page.index('<div class="bio-overlay"')
        page = page[:a] + page[page.index('<script src=', a):]
        a, b = page.index("// Specialist bios (click"), page.index("// FAQ (rendered")
        page = page[:a] + page[b:]
        a, b = page.index("/* Specialist bio: hover hint"), page.index("/* ── FAQ ── */")
        page = page[:a] + page[b:]
    return page


# ── 5. llms.txt and sitemap.xml ─────────────────────────
def llms(C, lang):
    t = TXT[lang]
    base = SITE + ("/nl" if lang == "nl" else "")
    L = ["# Studio SHIFT", "", f"> {t['desc']}", "", t["intro"], "", f"## {t['h_what']}", ""]
    for n in range(1, 7):
        chips = ", ".join(i["sub"] if isinstance(i, dict) and "sub" in i else (i["chip"] if isinstance(i, dict) else i)
                          for i in C[f"step{n}_chips"])
        L.append(f"- **{C[f'step{n}_title']}**: {plain(C[f'step{n}_desc'])} ({chips})")
    L += ["", f"## {t['h_faq']}", ""]
    for i in C["faq_items"]:
        L += [f"### {plain(i['q'])}", plain(re.sub(r'</li>', '. ', i['a'])), ""]
    other = "nl" if lang == "en" else "en"
    L += [f"## {t['h_pages']}", "", f"- [{t['home']}]({base}/): {t['p_home']}",
          f"- [{t['fl']}]({base}/freelancers.html): {t['p_fl']}",
          *([f"- [{t['p_other']}]({SITE + PATHS['index'][other]})"] if DUTCH_LIVE else []), "",
          f"## {t['h_contact']}", "", "- hello@studioshift.eu", f"- {t['city']}",
          "- LinkedIn: https://www.linkedin.com/company/studio-shift-eu/"]
    return "\n".join(L) + "\n"


def sitemap():
    rows = []
    for kind, prio in (("index", "1.0"), ("freelancers", "0.6")):
        alts = "".join(
            f'\n    <xhtml:link rel="alternate" hreflang="{l}" href="{SITE + PATHS[kind][l]}"/>' for l in ("en", "nl")
        ) + f'\n    <xhtml:link rel="alternate" hreflang="x-default" href="{SITE + PATHS[kind]["en"]}"/>'
        if not DUTCH_LIVE:
            alts = ""
        for lang in (("en", "nl") if DUTCH_LIVE else ("en",)):
            rows.append(f"  <url>\n    <loc>{SITE + PATHS[kind][lang]}</loc>{alts}\n"
                        f"    <changefreq>monthly</changefreq>\n    <priority>{prio}</priority>\n  </url>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
            + "\n".join(rows) + "\n</urlset>\n")


# ── cache busting: browsers keep an old content.js, so tie its URL to its contents ──
import hashlib
_ASSET_RE = re.compile(r'(src="/?content(?:\.nl)?\.js)(?:\?v=[0-9a-f]+)?"')

def asset_version():
    h = hashlib.md5()
    for f in ("content.js", "content.nl.js"):
        h.update((ROOT / f).read_bytes())
    return h.hexdigest()[:8]

def strip_versions(page):
    return _ASSET_RE.sub(r'\1"', page)

def add_versions(page):
    v = asset_version()
    return _ASSET_RE.sub(lambda m: f'{m.group(1)}?v={v}"', page)


# ── main ────────────────────────────────────────────────
if __name__ == "__main__":
    publish = "--publish" in sys.argv
    (ROOT / "nl").mkdir(exist_ok=True)
    CONTENT_BY_LANG = {l: load_content(l) for l in ("en", "nl")}
    for kind in ("index", "freelancers"):
        template = strip_versions((ROOT / OUT_STAGING[kind]["en"]).read_text())
        for lang in ("en", "nl"):
            C = CONTENT_BY_LANG[lang]
            page = template if lang == "en" else to_nl(template)
            page = bake(page, C)
            page = apply_seo(page, kind, lang, C, staging=True)
            page = stagify(lang_switch(page, kind, lang, staging=True))
            (ROOT / OUT_STAGING[kind][lang]).write_text(add_versions(page))
            if publish and (lang == "en" or DUTCH_LIVE):
                live = make_live(page)
                live = apply_seo(live, kind, lang, C, staging=False)
                live = unstagify(lang_switch(live, kind, lang, staging=False))
                (ROOT / OUT_LIVE[kind][lang]).write_text(add_versions(live))
    if publish:   # these list the Dutch URLs, so they only change when the Dutch pages go live
        (ROOT / "llms.txt").write_text(llms(CONTENT_BY_LANG["en"], "en"))
        if DUTCH_LIVE:
            (ROOT / "nl" / "llms.txt").write_text(llms(CONTENT_BY_LANG["nl"], "nl"))
        (ROOT / "sitemap.xml").write_text(sitemap())
    print("built staging pages (en + nl)" + (" and live pages" if publish else ""))
