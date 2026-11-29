"""
Bot che controlla i siti degli Uffici Scolastici e avvisa (Telegram e/o email)
quando esce un interpello per Matematica e/o Fisica.

Solo libreria standard Python: nessun pacchetto da installare.

Configurazione tramite variabili d'ambiente (tutte facoltative, servono solo
per il canale di notifica che vuoi usare):
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
  SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, EMAIL_TO
"""

import html
import json
import os
import re
import smtplib
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.message import EmailMessage
from pathlib import Path

# ----------------------------------------------------------------------------
# CONFIGURAZIONE
# ----------------------------------------------------------------------------

# Siti da controllare. Per aggiungerne uno basta una riga in più.
# "feed" = feed RSS della categoria (sui siti WordPress: URL categoria + "feed/").
# "page" = pagina HTML, usata come riserva se il feed non funziona.
SITES = [
    {
        "name": "UST Ferrara",
        "feed": "https://fe.istruzioneer.gov.it/category/interpelli_docenti/feed/",
        "page": "https://fe.istruzioneer.gov.it/category/interpelli_docenti/",
    },
    {
        "name": "UST Padova",
        "feed": "https://padova.istruzioneveneto.gov.it/category/interpelli-personale-docente/feed/",
        "page": "https://padova.istruzioneveneto.gov.it/category/interpelli-personale-docente/",
    },
    {
        "name": "UST Rovigo",
        "feed": "https://rovigo.istruzioneveneto.gov.it/category/5-interpelli/docenti-rovigo/feed/",
        "page": "https://rovigo.istruzioneveneto.gov.it/category/5-interpelli/docenti-rovigo/",
    },
    # ATTENZIONE: Modena e Forlì-Cesena creano una categoria nuova ogni anno scolastico
    # (…-2026-27). A settembre 2027 vanno aggiornati a "2027-28".
    {
        "name": "UST Modena",
        "feed": "https://mo.istruzioneer.gov.it/category/interpelli-personale-docente-2026-27/feed/",
        "page": "https://mo.istruzioneer.gov.it/category/interpelli-personale-docente-2026-27/",
    },
    {
        "name": "UST Reggio Emilia",
        "feed": "https://re.istruzioneer.gov.it/category/docenti/interpello/feed/",
        "page": "https://re.istruzioneer.gov.it/category/docenti/interpello/",
    },
    {
        "name": "UST Forlì-Cesena",
        "feed": "https://fc.istruzioneer.gov.it/category/interpelli-a-s-2026-27/feed/",
        "page": "https://fc.istruzioneer.gov.it/category/interpelli-a-s-2026-27/",
    },
    # Bologna: la categoria interpelli 2025-26 è ferma a maggio 2026 e per il 2026-27
    # non ne esiste una nuova (l'ufficio non pubblica più gli interpelli docenti sul sito).
    # In parte la copre interpelloweb.it, piattaforma usata da varie scuole (anche bolognesi):
    # elenca gli interpelli aperti di tutta Italia, qui filtrati sulle province vicine.
    {
        "name": "InterpelloWeb",
        "type": "interpelloweb",
        "page": "https://interpelloweb.it/interpelli-supplenze/",
        "provinces": ["BOLOGNA", "MODENA", "FERRARA", "RAVENNA", "REGGIO", "FORL",
                      "ROVIGO", "PADOVA", "VENEZIA", "MANTOVA", "VERONA", "VICENZA"],
    },
    # Non aggiunti (verificato a fine novembre 2026):
    #  - Venezia: tabella "Interpelli supplenze" ferma al 06/10/2026
    #  - Treviso: solo un elenco di link alle sezioni interpelli delle singole scuole
    #  - Ravenna: solo interpelli DSGA/dirigenti
]

# Classi di concorso che ti interessano.
#   A020 = Fisica, A026 = Matematica, A027 = Matematica e Fisica
#   (aggiungi "A028" se vuoi anche Matematica e Scienze alle medie)
WANTED_CODES = {"A020", "A026", "A027"}

# Se un titolo non contiene nessuna classe di concorso, si cercano queste parole.
KEYWORDS = ["matematica", "fisica"]
EXCLUDE_PHRASES = ["educazione fisica"]

# Domini considerati affidabili per i link diretti (PDF, candidatura).
# Un link verso un dominio diverso viene comunque inviato, ma con un ⚠️:
# a volte gli uffici copiano male gli indirizzi (es. "spaqqiari" invece di "spaggiari").
TRUSTED_DOMAINS = [
    "gov.it", "edu.it", "istruzione.it",
    "spaggiari.eu", "madisoft.it", "argofamiglia.it", "portaleargo.it", "axioscloud.it",
    "interpelloweb.it",
]
MAX_LINKS = 6

STATE_FILE = Path(__file__).with_name("seen.json")
USER_AGENT = "Mozilla/5.0 (interpelli-bot)"

# ----------------------------------------------------------------------------

# Solo maiuscole e senza spazi, così "fino a 10 gg" o "a 27/11" non diventano A010/A027.
CODE_RE = re.compile(r"\b([AB])-?(\d{2,3})\b")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


CONTENT_TAG = "{http://purl.org/rss/1.0/modules/content/}encoded"
FILE_EXT = (".pdf", ".doc", ".docx", ".odt", ".zip", ".p7m")


def is_trusted(url):
    host = urllib.parse.urlparse(url).hostname or ""
    return any(host == d or host.endswith("." + d) for d in TRUSTED_DOMAINS)


def extract_links(content_html, post_link):
    """Link utili dentro l'annuncio: allegati (PDF, moduli) e pagine di candidatura."""
    site_host = urllib.parse.urlparse(post_link).hostname
    links, seen = [], set()
    for href, text in re.findall(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', content_html, re.S):
        url = html.unescape(href).strip()
        if not url.startswith("http") or url in seen or url == post_link:
            continue
        parsed = urllib.parse.urlparse(url)
        path = urllib.parse.unquote(parsed.path)
        is_file = path.lower().endswith(FILE_EXT)
        if parsed.hostname == site_host and not is_file:
            continue  # link ad altri articoli dello stesso sito
        if path.lower().endswith((".jpg", ".jpeg", ".png", ".gif")):
            continue
        label = html.unescape(re.sub(r"<[^>]+>", "", text)).strip()
        if not label or label.startswith("http"):
            label = path.rsplit("/", 1)[-1] if is_file else f"Candidatura ({parsed.hostname})"
        seen.add(url)
        links.append({"url": url, "label": label[:80], "file": is_file, "trusted": is_trusted(url)})
    return links[:MAX_LINKS]


def parse_feed(xml_text):
    root = ET.fromstring(xml_text)
    posts = []
    for item in root.iter("item"):
        title = html.unescape(item.findtext("title", "")).strip()
        link = item.findtext("link", "").strip()
        # uso il link come id (come in parse_page), così passare da feed a pagina non crea doppioni
        guid = link or item.findtext("guid", "").strip()
        raw_desc = item.findtext("description", "")
        desc = re.sub(r"<[^>]+>", " ", html.unescape(raw_desc))
        content = item.findtext(CONTENT_TAG, "") or raw_desc
        date = item.findtext("pubDate", "").strip()
        posts.append({"id": guid, "title": title, "link": link, "desc": desc, "date": date,
                      "links": extract_links(content, link)})
    return posts


def parse_page(html_text):
    posts = []
    pattern = r'class="entry-title"[^>]*>\s*<a href="([^"]+)"[^>]*>(.*?)</a>'
    for link, title in re.findall(pattern, html_text, re.S):
        title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
        posts.append({"id": link, "title": title, "link": link, "desc": "", "date": "", "links": None})
    return posts


def fill_links(post):
    """Se il post viene dalla pagina HTML (feed giù), scarico l'articolo per trovare i link."""
    if post["links"] is not None:
        return
    try:
        page = fetch(post["link"])
        m = re.search(r'class="entry-content[^"]*"[^>]*>(.*?)<footer', page, re.S)
        post["links"] = extract_links(m.group(1) if m else page, post["link"])
    except Exception as e:
        print(f"  impossibile leggere l'articolo ({e})")
        post["links"] = []


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xad", "")).strip()


def parse_interpelloweb(html_text, page_url, provinces):
    """Tabella di interpelloweb.it: una riga <tr> per interpello aperto."""
    posts = []
    for row in re.findall(r"<tr>\s*<td>(.*?)</td>\s*</tr>", html_text, re.S):
        head = re.search(r"<strong>(.*?)</strong>", row, re.S)
        if not head:
            continue
        lines = [clean(x) for x in re.split(r"<br\s*/?>", head.group(1)) if clean(x)]
        prov = re.search(r"\(([^()]+)\)\s*$", lines[0])
        if provinces and not (prov and any(p in prov.group(1).upper() for p in provinces)):
            continue
        downloads = re.findall(r'<a [^>]*href="([^"]*cgw_id=[^"]*)"[^>]*>(.*?)</a>', row, re.S)
        links = [{"url": html.unescape(u), "label": clean(t)[:80], "file": True, "trusted": True}
                 for u, t in downloads]
        for u in re.findall(r"<i>\s*(https?://[^<\s]+)\s*</i>", row):
            links.append({"url": u, "label": f"Candidatura ({urllib.parse.urlparse(u).hostname})",
                          "file": False, "trusted": is_trusted(u)})
        ids = re.findall(r"cgw_id=(\d+)", row)
        posts.append({
            "id": f"interpelloweb:{ids[0]}" if ids else " – ".join(lines),
            "title": " – ".join(lines[:2]),
            "link": page_url,
            "desc": clean(" ".join(re.findall(r"<p>(.*?)</p>", row, re.S)[1:2])),
            "date": lines[0][:10],
            "links": links[:MAX_LINKS],
        })
    return posts


def get_posts(site):
    if site.get("type") == "interpelloweb":
        return parse_interpelloweb(fetch(site["page"]), site["page"], site.get("provinces"))
    try:
        return parse_feed(fetch(site["feed"]))
    except Exception as e:
        print(f"[{site['name']}] feed non disponibile ({e}), provo la pagina HTML")
        return parse_page(fetch(site["page"]))


def class_codes(text):
    return {f"{l.upper()}{int(n):03d}" for l, n in CODE_RE.findall(text)}


def is_relevant(post):
    codes = class_codes(post["title"])
    if codes:
        return bool(codes & WANTED_CODES)
    # nessun codice nel titolo: guardo le parole chiave in titolo + descrizione
    text = (post["title"] + " " + post["desc"]).lower()
    for phrase in EXCLUDE_PHRASES:
        text = text.replace(phrase, "")
    if class_codes(text) & WANTED_CODES:
        return True
    return any(k in text for k in KEYWORDS)


# ---------------------------------------------------------------- notifiche --

def send_telegram(text):
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return False
    data = urllib.parse.urlencode(
        {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
    ).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=30)
    return True


def send_email(subject, body):
    host, to = os.environ.get("SMTP_HOST"), os.environ.get("EMAIL_TO")
    user, pwd = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    if not (host and to and user and pwd):
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(body)
    with smtplib.SMTP_SSL(host, int(os.environ.get("SMTP_PORT", "465")), timeout=30) as s:
        s.login(user, pwd)
        s.send_message(msg)
    return True


WARN = "⚠️ indirizzo insolito, controlla prima di aprirlo"


def format_messages(site_name, post):
    fill_links(post)
    a = lambda url, text: f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>'
    tg = [f"📢 <b>Nuovo interpello – {html.escape(site_name)}</b>", "",
          html.escape(post["title"]), "", "🔗 " + a(post["link"], "Apri l'annuncio")]
    mail = [post["title"], post["date"], "", f"Annuncio: {post['link']}"]
    for l in post["links"]:
        icon = "📄" if l["file"] else "✍️"
        tg.append(f"{icon} {a(l['url'], l['label'])}" + ("" if l["trusted"] else f"\n     {WARN}"))
        mail.append(f"{l['label']}: {l['url']}" + ("" if l["trusted"] else f"\n   {WARN}"))
    return "\n".join(tg), "\n".join(mail) + "\n"


def notify(site_name, post):
    tg, body = format_messages(site_name, post)
    subject = f"Nuovo interpello {site_name}: {post['title']}"
    sent = []
    if send_telegram(tg):
        sent.append("Telegram")
    if send_email(subject, body):
        sent.append("email")
    print(f"  -> {post['title']}  [{', '.join(sent) or 'nessun canale configurato'}]")


# --------------------------------------------------------------------- main --

def main():
    dry_run = "--dry-run" in sys.argv  # mostra cosa troverebbe, senza inviare né salvare
    state = json.loads(STATE_FILE.read_text("utf-8")) if STATE_FILE.exists() else {}
    errors = 0

    for site in SITES:
        try:
            posts = get_posts(site)
        except Exception as e:
            print(f"[{site['name']}] ERRORE: {e}")
            errors += 1
            continue
        seen = set(state.get(site["name"], []))
        new = [p for p in posts if p["id"] not in seen]
        hits = [p for p in new if is_relevant(p)]
        print(f"[{site['name']}] {len(posts)} post, {len(new)} nuovi, {len(hits)} di interesse")
        for p in reversed(hits):  # dal più vecchio al più recente
            if dry_run:
                print("  (dry-run) messaggio Telegram:\n" + format_messages(site["name"], p)[0] + "\n")
            else:
                notify(site["name"], p)
        # tengo memoria degli ultimi 300 id per sito
        state[site["name"]] = ([p["id"] for p in posts] + [i for i in state.get(site["name"], []) if i not in {p["id"] for p in posts}])[:300]

    if not dry_run:
        STATE_FILE.write_text(json.dumps(state, indent=1, ensure_ascii=False), "utf-8")
    sys.exit(1 if errors == len(SITES) else 0)


if __name__ == "__main__":
    main()
