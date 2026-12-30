#!/usr/bin/env python3
"""FACEBOOK sans compte (vidéos PUBLIQUES) — aucune dépendance.

  python facebook_video.py lien URL             → affiche le vrai lien (les liens « /share/r/… », « /share/v/… », « fb.watch »
                                                   de l'appli Facebook ne sont pas reconnus par yt-dlp)
  python facebook_video.py telecharger URL F.mp4 → télécharge la vidéo (lecteur intégré de Facebook, puis page publique)
Codes : 0 = réussi · 2 = vidéo visible seulement en étant connecté · 1 = autre échec (raison affichée).
Même fichier dans Video-transcriber (téléphone) et OSINT-teleprompter- (GitHub)."""
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
ENTETES = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none",
           "Sec-Fetch-Dest": "document", "Sec-Fetch-User": "?1", "Upgrade-Insecure-Requests": "1"}
CLES = ("browser_native_hd_url", "playable_url_quality_hd", "hd_src_no_ratelimit", "hd_src",
        "browser_native_sd_url", "playable_url", "sd_src_no_ratelimit", "sd_src")
_ouvreur = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))


def page(url):
    """(adresse finale après redirections, contenu)"""
    with _ouvreur.open(urllib.request.Request(url, headers=ENTETES), timeout=40) as r:
        return r.geturl(), r.read(12_000_000).decode("utf-8", "replace")


def sans_connexion(url):
    """Page de connexion « …/login/?next=<vrai lien> » → le vrai lien."""
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return q["next"][0] if re.search(r"/(login|checkpoint)", url) and q.get("next") else url


def numero(url):
    m = (re.search(r"/(?:reel|videos?)/(?:[^/?#]+/)?(\d{6,})", url) or re.search(r"[?&](?:v|video_id)=(\d{6,})", url))
    return m.group(1) if m else ""


def propre(url):
    """Lien court et stable : seulement ce qui désigne la vidéo (le suivi publicitaire est retiré)."""
    n = numero(url)
    if n and "/reel/" in url:
        return f"https://www.facebook.com/reel/{n}"
    if n:
        return f"https://www.facebook.com/watch/?v={n}"
    return url


def resoudre(url, lire=page):
    if numero(url):
        return propre(url)
    try:
        final, corps = lire(url)
    except Exception:  # noqa: BLE001
        return url
    final = sans_connexion(final)
    if numero(final):
        return propre(final)
    for motif in (r'<link[^>]+rel="canonical"[^>]+href="([^"]+)"', r'<meta[^>]+property="og:url"[^>]+content="([^"]+)"',
                  r'<meta[^>]+http-equiv="refresh"[^>]+url=([^"]+)"'):
        m = re.search(motif, corps)
        if m:
            u = sans_connexion(urllib.parse.urljoin(final, html.unescape(m.group(1))))
            if numero(u):
                return propre(u)
    return final if "facebook.com" in final and "/login" not in final else url


def adresses(corps, vid="", unique=False):
    """Adresses .mp4 (image + son) de CETTE vidéo, la meilleure qualité d'abord. Une page peut contenir d'autres vidéos
    (suggestions) : sans preuve que c'est la bonne (numéro à côté), rien n'est pris."""
    corps = html.unescape(corps) if "&quot;" in corps else corps
    trouve = []
    for rang, cle in enumerate(CLES):
        for m in re.finditer(r'\\?"?%s\\?"?\s*:\s*\\?"((?:[^"\\]|\\.)+?)\\?"' % cle, corps):
            trouve.append((rang, m.start(), m.group(1)))
    for m in re.finditer(r'\\?"progressive_url\\?"\s*:\s*\\?"((?:[^"\\]|\\.)+?)\\?"(?=([^}]{0,200}))', corps):
        trouve.append((0 if '"HD' in m.group(2).replace("\\", "") else 4, m.start(), m.group(1)))
    out = []
    for rang, pos, u in trouve:
        for _ in range(2):
            try:
                u = json.loads('"' + u.replace('"', '\\"') + '"') if "\\" in u else u
            except ValueError:
                u = u.replace("\\/", "/")
        if not re.match(r"https://[^/]*(fbcdn\.net|facebook\.com|fbvideo\.com)/", u):
            continue
        loin = min((abs(m.start() - pos) for m in re.finditer(re.escape(vid), corps)), default=10 ** 9) if vid else 10 ** 9
        out.append((rang, loin, u))
    if not out:
        return []
    if not unique:
        if vid:
            out = [x for x in out if x[1] < 20000]
            mini = min((x[1] for x in out), default=0)
            out = [x for x in out if x[1] <= mini + 8000]
        elif len({re.sub(r"\?.*", "", x[2]) for x in out}) > 2:
            return []
    return list(dict.fromkeys(u for _, _, u in sorted(out, key=lambda x: (x[0], x[1]))))


def telecharger(url, sortie, lire=page, ouvrir=None):
    lien = resoudre(url, lire)
    vid = numero(lien)
    q = urllib.parse.quote(lien, safe="")
    essais = [(f"https://www.facebook.com/plugins/video.php?href={q}&show_text=false&width=1080", True), (lien, False)]
    if vid:
        essais += [(f"https://www.facebook.com/watch/?v={vid}", False), (f"https://www.facebook.com/reel/{vid}", False),
                   (f"https://www.facebook.com/video.php?v={vid}", False)]
    connexion, raison = False, "aucune vidéo dans la page"
    for u, unique in dict.fromkeys(essais):
        try:
            final, corps = lire(u)
        except Exception as e:  # noqa: BLE001
            raison = str(e)[:120]
            continue
        connexion = connexion or "/login" in final or 'id="login_form"' in corps or "You must log in" in corps
        for mp4 in adresses(corps, vid, unique)[:4]:
            try:
                tmp = sortie + ".part"
                r = ouvrir(mp4) if ouvrir else urllib.request.urlopen(
                    urllib.request.Request(mp4, headers={"User-Agent": UA, "Referer": "https://www.facebook.com/"}), timeout=60)
                attendu = int(r.headers.get("Content-Length") or 0)
                with r, open(tmp, "wb") as f:
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                t = os.path.getsize(tmp)
                with open(tmp, "rb") as f:
                    mp4_ok = b"ftyp" in f.read(64)
                if t > 100_000 and mp4_ok and (not attendu or t == attendu):
                    os.replace(tmp, sortie)
                    print(f"✅ Vidéo Facebook récupérée ({t / 1e6:.0f} Mo)")
                    return 0
                raison = "fichier incomplet"
            except Exception as e:  # noqa: BLE001
                raison = str(e)[:120]
    if os.path.exists(sortie + ".part"):
        os.remove(sortie + ".part")
    if connexion:
        print("🔒 Facebook ne montre cette vidéo qu'aux personnes connectées (groupe, amis, âge ou page protégée).")
        return 2
    print(f"⚠️  Vidéo Facebook non récupérée : {raison}")
    return 1


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "lien":
        print(resoudre(sys.argv[2]))
    elif len(sys.argv) >= 4 and sys.argv[1] == "telecharger":
        sys.exit(telecharger(sys.argv[2], sys.argv[3]))
    else:
        sys.exit(__doc__)
