"""PASSAGES FORTS (01/01/2027) — rien de mou dans un script : Shorts 🎬, vidéos 📼, ouverture de chaque dossier, réactions.

Né du live « Malade ? » : un Short commençait par un rappel d'histoire, deux vidéos donnaient leur chiffre choc au bout d'une minute, un
titre disait plus que les faits (« taxé à 100 % » pour « imposable en totalité »), une vidéo parlait de personnes présentées ailleurs
dans le live. Une consigne à l'écriture ne suffit pas : ici chaque passage est NOTÉ, RÉÉCRIT s'il est mou, puis JUGÉ contre le script.
  1. l'IA note chaque passage et réécrit ceux qui sont sous 9/10 (même sens, mêmes faits) ;
  2. des contrôles sans IA refusent tout chiffre, nom ou citation qui n'est pas dans le script, toute réserve perdue, toute longueur folle ;
  3. un 2e regard (juge) compare avant / après : gardé SEULEMENT si c'est fidèle ET meilleur. Un refus motivé = un seul nouvel essai.
Au moindre doute, le texte d'origine reste. Jamais bloquant (sauf crédit IA épuisé : arrêt net, comme partout). PASSAGES_FORTS=non : désactivé.
Même fichier dans OSINT-teleprompter- (src/) et Video-transcriber ; équivalent Push-overlay : scripts/lib/passages.mjs."""
from __future__ import annotations

import json
import os
import re

SEUIL = 9          # en dessous, le passage est réécrit
GARDE = 8          # note minimale après réécriture

REGLE = """PASSAGES FORTS (règle de la chaîne ; le public décide en 2 secondes, et les deux tiers partent avant 1 min 30) :
- SHORT (20 à 55 s, UNE idée, compris par quelqu'un qui n'a rien vu d'autre), construit comme un scénario :
  1. la 1re phrase EST le choc : une scène, un chiffre, une contradiction, une conséquence pour celui qui regarde, 16 mots au plus ;
     jamais une date, un rappel d'histoire, une définition, une présentation (« La CSG, à sa naissance… » est un mauvais début) ;
  2. une ou deux phrases pour savoir qui et où, glissées dans un fait ;
  3. AGGRAVATION : « et le plus dingue, c'est… », un fait plus dur que le premier ;
  4. CHUTE : une question ou une phrase qui claque et qui renvoie à la 1re phrase (le Short tourne en boucle).
- VIDÉO (reportage de 3 à 5 min) : le chiffre ou le fait le plus dur de TOUT le reportage est dans la 1re phrase (jamais gardé pour la
  minute suivante : « voilà ce que des médecins ont mesuré… » sans donner le résultat est un mauvais début) ; juste après, une promesse
  PRÉCISE de ce qui vient plus loin dans ce même texte ; puis un fait nouveau toutes les 2 ou 3 phrases. Décor, dates et méthode viennent
  APRÈS, à petites doses. Elle se comprend SEULE : personne ni exemple présenté ailleurs dans le live. La fin reprend le choc du début.
- DOSSIER / OUVERTURE / RÉACTION : la 1re phrase est le fait qui choque, pas l'annonce du sujet ; le contexte après.
- Parlé, phrases courtes, mots de tous les jours, colère froide. Fort par les FAITS, jamais par des adjectifs ni des mots gonflés."""

CONSIGNE = {
    "short": "SHORT entier à noter et réécrire : {min} à {max} mots",
    "video": "DÉBUT DE VIDÉO (environ 90 premières secondes, la suite du reportage vient juste après) : {min} à {max} mots",
    "dossier": "OUVERTURE DE DOSSIER (ses premières phrases, la suite vient juste après) : {min} à {max} mots",
    "ouverture": "OUVERTURE du texte (la suite vient juste après) : {min} à {max} mots",
    "reaction": "RÉACTION entière du commentateur, juste après un extrait vidéo : {min} à {max} mots",
    "conclusion": "CONCLUSION du texte (verdict, puis question ouverte) : {min} à {max} mots",
}
_PHR = re.compile(r"(?<=[.!?…؟])\s+")
_RESERVE = re.compile(r"(?i)\b(?:selon|d'après|d’après|aurai(?:t|ent)|serai(?:t|ent)|présumé\w*|suppos\w+|accus\w+|soupçon\w*|pas (?:encore )?(?:confirm\w+|jug\w+|prouv\w+)|non confirm\w+|"
                      r"enquête|plainte|v[ée]rifi\w*|si c'est vrai|mon analyse|à mon avis|affirme\w*|dénonce\w*|according to|alleged\w*|secondo|presunt\w+)\b|"
                      r"حسب|بحسب|وفق|غير مؤكد|لم يتأكد|تحقيق|يزعم|زعم|مزاعم|يقول|أتأكد|التحقق|اتهام")
_INVITE = re.compile(r"(?i)abonne[sz]?[- ](?:toi|vous)|\babonnez\b|\blikez\b|lâche[sz]? un (?:like|pouce)|\bpartage[sz] (?:la|cette|ce|le) (?:vid|live|direct|short)|clochette|"
                     r"écrivez\s+[«\"\d]|subscribe|iscriviti|اشتركوا?|فعّ?لوا? الجرس")
_SALUT = re.compile(r"(?i)^\W*(?:bonjour|bonsoir|salut|bienvenue|hello|buongiorno|مرحبا|أهلا|السلام عليكم)")
_NOUS = re.compile(r"(?i)(?<![\w'’])(?:nous|notre|nos)(?!\w)")
_ARABE = re.compile(r"[\u0600-\u06FF]")
_CIT = re.compile(r"«\s*([^»]{3,}?)\s*»|“([^”]{3,}?)”")


def actif() -> bool:
    return (os.getenv("PASSAGES_FORTS") or "oui").strip().lower() != "non"


def _nb(t) -> int:
    return len(str(t or "").split())


def _plat(t) -> str:
    return re.sub(r"[\s\u00a0\u202f]+", " ", str(t or "").replace("’", "'")).strip()


def _chiffres(t) -> set:
    """Nombres tels qu'écrits (47 700 = 47700, 9,2 reste 9,2)."""
    t = re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d{3}(?!\d))", "", str(t or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
    return {x.replace(",", ".") for x in re.findall(r"\d+(?:[.,]\d+)?", t)}


_LETTRES = {m: str(n) for n, m in enumerate("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split())}
_LETTRES.update({"vingt": "20", "trente": "30", "quarante": "40", "cinquante": "50", "soixante": "60", "cent": "100", "mille": "1000"})


def _connus(t) -> set:
    """Chiffres du script, y compris ceux écrits en lettres (« huit fois plus » autorise « 8 »)."""
    return _chiffres(t) | {_LETTRES[m] for m in re.findall(r"[^\W\d_]+", str(t or "").lower()) if m in _LETTRES}


_NOMBRES = re.compile(r"(?i)\b(?:deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|vingt|trente|quarante|cinquante|soixante|cents?|mille|"
                      r"millions?|milliards?|moitié|tiers|quart|double|triple)\b")


def _noms(t) -> set:
    """Mots à majuscule qui ne sont pas en début de phrase (langues latines)."""
    out = set()
    for ph in re.split(r"(?<=[.!?…:])\s+|[«»“”\"\n]", str(t or "")):
        for w in re.findall(r"[^\W\d_][\w'’\-]*", ph)[1:]:
            w = re.sub(r"^(?:l|d|j|c|s|n|m|t|qu)['’]", "", w, flags=re.I)
            if len(w) > 2 and w[0].isupper():
                out.add(w.lower())
    return out


def refus(x: dict, neuf: str, source: str) -> str:
    """Contrôles sans IA. "" = acceptable."""
    av, n = str(x["texte"]), _nb(neuf)
    lo, hi = bornes(x)
    if not lo <= n <= hi:
        return f"{n} mots, il en faut {lo} à {hi}"
    if bool(_ARABE.search(neuf)) != bool(_ARABE.search(av)):
        return "langue changée"
    if _ARABE.search(av) and re.search(r"[A-Za-z]{2,}", neuf) and not re.search(r"[A-Za-z]{2,}", av):
        return "mots en lettres latines"
    plus = _chiffres(neuf) - _connus(source) - _connus(av)
    if plus:
        return "chiffre absent du script : " + ", ".join(sorted(plus))
    bas = _plat(source + " " + av).lower()
    mots_nb = {m.lower() for m in _NOMBRES.findall(neuf)} - {m.lower() for m in _NOMBRES.findall(bas)}
    if mots_nb and not _chiffres(source):       # nombre écrit en lettres, aucun chiffre dans le script : rien pour le justifier
        return "nombre absent du script : " + ", ".join(sorted(mots_nb))
    noms = {w for w in _noms(neuf) if w not in bas}
    if noms:
        return "nom absent du script : " + ", ".join(sorted(noms)[:4])
    for a, b in _CIT.findall(neuf):
        c = _plat(a or b).lower().strip(" .!?…,")
        if c and c not in bas:
            return f"citation absente du script : « {c[:50]} »"
    if _RESERVE.search(av) and not _RESERVE.search(neuf):
        return "réserve ou attribution perdue (selon…, d'après…, enquête en cours…)"
    if re.search(r"v[ée]rifi|إثبات|أتأكد|التحقق", av, re.I) and not re.search(r"v[ée]rifi|إثبات|أتأكد|التحقق", neuf, re.I):
        return "l'aveu « aucun moyen de le vérifier » a disparu"
    if _INVITE.search(neuf):
        return "appel à s'abonner / liker / partager"
    if _SALUT.search(neuf):
        return "salutation"
    if _NOUS.search(_CIT.sub("", neuf)) and not _NOUS.search(_CIT.sub("", av)):
        return "« nous / notre / nos »"
    if re.search(r"\[F\d+\]|▶|🎬|📼|\*\*|^#", neuf, re.M):
        return "marqueur dans le texte"
    return ""


def bornes(x: dict) -> tuple:
    if x.get("mots"):
        return x["mots"]
    n = _nb(x["texte"])
    if x["type"] == "short":
        return max(50, int(n * .6)), min(140, max(60, int(n * 1.25)))
    return max(8, int(n * .75)), max(12, int(n * 1.25) + 2)


def _bloc(x: dict, avec_sortie=None) -> str:
    lo, hi = bornes(x)
    L = [f"### {x['id']} — " + CONSIGNE[x["type"]].format(min=lo, max=hi)]
    if x.get("lieu"):
        L.append(f"(dans : {x['lieu']})")
    if x.get("avant"):
        L.append("Juste avant, à l'oral : « … " + " ".join(str(x["avant"]).split()[-35:]) + " »")
    L.append("TEXTE : " + str(x["texte"]).strip())
    if x.get("apres"):
        L.append("Juste après, à l'oral : « " + " ".join(str(x["apres"]).split()[:60]) + " … »")
    if x.get("titre"):
        L.append("TITRE : " + str(x["titre"]))
    if x.get("fin"):
        L.append("FIN DE LA VIDÉO : " + str(x["fin"]))
    if x.get("phrases"):
        L.append("SUITE DE LA VIDÉO, phrase par phrase : " + " ".join(f"[{k}] {p}" for k, p in x["phrases"]))
    if avec_sortie:
        L.append("NOUVEAU TEXTE : " + avec_sortie["texte"])
        for k in ("titre", "fin"):
            if avec_sortie.get(k):
                L.append(f"NOUVEAU {k.upper()} : {avec_sortie[k]}")
        for k, v in (avec_sortie.get("retouches") or {}).items():
            L.append(f"PHRASE [{k}] REMPLACÉE PAR : {v}")
    return "\n".join(L)


def _reecrire(items, nom_langue, source, ask, retours=None):
    p = f"""Tu es le meilleur scénariste de YouTube pour la rétention, et un journaliste rigoureux. Voici des passages d'un script lu à voix haute, en {nom_langue}.
{REGLE}

Pour CHAQUE passage : "note" de 0 à 10 du texte ACTUEL, sans indulgence (10 = impossible de partir ; un début qui explique, annonce ou date = 5 au plus).
Note de {SEUIL} ou plus : rien d'autre à donner, SAUF un "titre" corrigé si le TITRE actuel dit plus que le script. Sinon, réécris-le en {nom_langue} selon la règle :
- MÊMES faits. Tu peux remonter un fait, un chiffre ou une scène pris dans le SCRIPT ci-dessous, mais RIEN qui n'y soit pas : aucun chiffre, nom, date, lien ou
  citation ajouté. Un chiffre est repris avec ce qu'il mesure vraiment (« imposable en totalité » n'est pas « taxé à 100 % » ; un risque n'est pas une certitude) ;
- toutes les attributions et réserves restent (« selon… », « d'après… », « rien n'est jugé », « pas confirmé »), dites une seule fois ; une accusation contre une personne PAS condamnée n'est jamais durcie en culpabilité, mais le TON, lui, peut être aussi dur que tu veux ; une personne condamnée est nommée pour ce qu'elle est ;
- ne retire jamais un fait parce qu'il te semble douteux, faux ou choquant : l'auteur le garde et le traite lui-même à l'antenne ;
- le même « je », le même niveau de langue ; aucune salutation, aucun « abonnez-vous » ; jamais « nous / notre / nos » ;
- s'enchaîne naturellement avec ce qui est dit juste avant et juste après, sans répéter mot pour mot la suite ;
- respecte le nombre de mots indiqué.
"titre" (si un TITRE est donné) : provocateur, 70 caractères au plus, strictement vrai d'après le script ; pour un Short, une question ou une analyse.
"fin" (si une FIN est donnée) : 1 ou 2 phrases qui reprennent le choc du début, puis une question ouverte ou une phrase qui claque.
"retouches" (seulement si une SUITE DE LA VIDÉO est donnée) : les phrases incompréhensibles pour quelqu'un qui n'a vu QUE cette vidéo (un prénom ou un exemple présenté
ailleurs, « comme tout à l'heure »…), réécrites en gardant le sens : {{"numéro": "phrase"}} ; 4 au plus, aucune si tout est clair.
{('CORRECTIONS DEMANDÉES sur ta proposition précédente : ' + ' ; '.join(f'{k} : {v}' for k, v in retours.items())) if retours else ''}
SCRIPT COMPLET (seule source autorisée) :
{source[:120000]}

PASSAGES :
{chr(10).join(_bloc(x) + chr(10) for x in items)}
Réponds UNIQUEMENT en JSON : {{"passages": [{{"id": "…", "note": 0, "texte": "", "titre": "", "fin": "", "retouches": {{}}}}]}}"""
    j = ask(p)
    return {str(r.get("id")): r for r in ((j or {}).get("passages") or []) if isinstance(r, dict)} if isinstance(j, dict) else {}


def _juger(paires, nom_langue, source, ask):
    p = f"""Tu es à la fois vérificateur de faits et spectateur pressé. On a réécrit des passages d'un script en {nom_langue}. Compare chaque NOUVEAU TEXTE à l'ancien et au SCRIPT.
"fidele" = false si le nouveau texte, titre, fin ou une phrase remplacée dit PLUS que le script : chiffre qui ne mesure plus la même chose, risque devenu certitude, lien de
cause ajouté, réserve ou attribution perdue, personne non condamnée présentée comme coupable, fait absent du script ; ou si la suite devient incohérente ou répétée. Explique en une phrase dans "probleme".
"avant" et "apres" : note de 0 à 10 selon cette règle, sans indulgence :
{REGLE}

SCRIPT COMPLET :
{source[:120000]}

{chr(10).join(_bloc(x, s) + chr(10) for x, s in paires)}
Réponds UNIQUEMENT en JSON : {{"avis": [{{"id": "…", "fidele": true, "probleme": "", "avant": 0, "apres": 0}}]}}"""
    j = ask(p)
    return {str(r.get("id")): r for r in ((j or {}).get("avis") or []) if isinstance(r, dict)} if isinstance(j, dict) else {}


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def ameliorer(items: list, nom_langue: str, source: str, demander_json, log=print) -> dict:
    """items = [{"id", "type", "texte", "avant", "apres", "titre", "fin", "phrases": [(n° , phrase)], "lieu", "mots": (min, max)}].
    Renvoie {id: {"texte", "titre", "fin", "retouches": {n°: phrase}, "avant": note, "apres": note}} pour les passages améliorés seulement."""
    items = [x for x in items if _nb(x.get("texte")) >= 6]
    if not actif() or not items:
        return {}

    def ask(p):
        try:
            return demander_json(p)
        except BaseException as e:  # noqa: BLE001 - quota, délai (SystemExit compris) : le script d'origine reste
            if isinstance(e, KeyboardInterrupt) or type(e).__name__ == "IAPayanteEpuisee":
                raise
            log(f"   ! passages forts : IA indisponible ({str(e)[:80]}) → textes d'origine gardés")
            return None
    garde, retours, a_faire = {}, {}, items
    for tour in range(2):
        r = _reecrire(a_faire, nom_langue, source, ask, retours)
        if not r:
            break
        paires, retours = [], {}
        for x in a_faire:
            s = r.get(x["id"])
            if not s:
                continue
            bon = not tour and _num(s.get("note")) >= SEUIL         # déjà fort : on ne touche qu'à un titre qui en dit trop
            if bon and not (x.get("titre") and str(s.get("titre") or "").strip() not in ("", str(x["titre"]).strip())):
                continue
            if bon:
                s = {"texte": x["texte"], "titre": s["titre"], "seul": True}
            if not str(s.get("texte") or "").strip():
                continue
            seul = bool(s.get("seul"))
            s = {"texte": str(s["texte"]).strip(), "titre": str(s.get("titre") or "").strip() if x.get("titre") else "",
                 "fin": str(s.get("fin") or "").strip() if x.get("fin") else "", "retouches": s.get("retouches") if isinstance(s.get("retouches"), dict) else {}}
            if x["type"] in ("video", "dossier") and "\n" not in x["texte"]:
                s["texte"] = re.sub(r"\s*\n\s*", " ", s["texte"])
            m = "" if seul else refus(x, s["texte"], source)
            if m:
                retours[x["id"]] = m
                continue
            # titre, fin, retouches : chacun contrôlé ; refusé → l'ancien reste
            if s["titre"] and (len(s["titre"]) > 100 or _chiffres(s["titre"]) - _connus(source) or {w for w in _noms(s["titre"]) if w not in _plat(source).lower()}
                               or bool(_ARABE.search(s["titre"])) != bool(_ARABE.search(x["titre"]))):
                s["titre"] = ""
            if s["fin"] and refus({"type": "fin", "texte": x["fin"], "mots": (5, 60)}, s["fin"], source):
                s["fin"] = ""
            ph, ret = dict(x.get("phrases") or []), {}
            for k, v in list(s["retouches"].items())[:4]:
                try:
                    k = int(k)
                except (TypeError, ValueError):
                    continue
                if k in ph and str(v or "").strip() and not refus({"type": "phrase", "texte": ph[k], "mots": (2, max(14, int(_nb(ph[k]) * 1.8)))}, str(v), source):
                    ret[k] = str(v).strip()
            s["retouches"] = ret
            if seul:
                if not s["titre"]:
                    continue
                s["seul"] = True
            paires.append((x, s))
        avis = _juger(paires, nom_langue, source, ask) if paires else {}
        for x, s in paires:
            v = avis.get(x["id"])
            if not v:                                       # pas d'avis = pas de preuve que c'est fidèle
                continue
            av, ap = _num(v.get("avant")), _num(v.get("apres"))
            if s.get("seul"):
                if v.get("fidele") is True:
                    garde[x["id"]] = {**s, "fin": "", "avant": av, "apres": max(av, ap)}
                continue
            if v.get("fidele") is True and ap > av and ap >= GARDE:
                garde[x["id"]] = {**s, "avant": av, "apres": ap}
            elif v.get("fidele") is not True or ap < GARDE:
                retours[x["id"]] = str(v.get("probleme") or f"pas assez fort ({ap:.0f}/10) : le choc plus tôt, une vraie aggravation")[:200]
        a_faire = [x for x in a_faire if x["id"] in retours and x["id"] not in garde]
        if not a_faire:
            break
    log(f"   🔥 passages forts : {len(garde)} réécrit(s) sur {len(items)} relu(s)"
        + (" — " + ", ".join(f"{k} {v['avant']:.0f}→{v['apres']:.0f}/10" for k, v in garde.items()) if garde else "")
        + (f" ; gardés tels quels : " + " · ".join(f"{k} ({v[:70]})" for k, v in retours.items() if k not in garde) if any(k not in garde for k in retours) else ""))
    return garde


def phrases(t: str) -> list:
    return [p for p in _PHR.split(str(t or "").strip()) if p.strip()]


def commentaire(tx: dict, source: str, nom_langue: str, demander_json, court: bool = False, log=print) -> int:
    """Commentaire de vidéo ou de document : hook, introduction, réactions et conclusion relus et renforcés SUR PLACE (longueurs tenues : le rythme
    « 30 s, 1 min, 1 min 30 » ne bouge pas). court = Short commenté : jamais plus long qu'avant."""
    if not actif():
        return 0
    B = tx.get("blocs") or []
    ok = lambda t: str(t or "").strip() and not str(t).lstrip().startswith("[")          # noqa: E731 - « [ ta réaction, librement ] »
    def mots(t, serre):
        n = _nb(t)
        return (max(4, int(n * .6)), n) if court else (max(5, int(n * (.88 if serre else .8))), int(n * (1.06 if serre else 1.15)) + 1)
    items = []
    if ok(tx.get("hook")):
        items.append({"id": "HOOK", "type": "ouverture", "texte": tx["hook"], "mots": mots(tx["hook"], True), "apres": tx.get("intro") or (B[0].get("annonce") if B else "")})
    if ok(tx.get("intro")):
        items.append({"id": "INTRO", "type": "ouverture", "texte": tx["intro"], "mots": mots(tx["intro"], True), "avant": tx.get("hook"), "apres": B[0].get("annonce") if B else ""})
    for k, b in enumerate(B):
        if ok(b.get("reaction")):
            items.append({"id": f"REACTION-{k + 1}", "type": "reaction", "texte": b["reaction"], "mots": mots(b["reaction"], k < 2), "avant": b.get("annonce"),
                          "apres": B[k + 1].get("annonce") if k + 1 < len(B) else tx.get("conclusion"), "lieu": b.get("titre")})
    if ok(tx.get("conclusion")):
        items.append({"id": "CONCLUSION", "type": "conclusion", "texte": tx["conclusion"], "mots": mots(tx["conclusion"], False), "avant": B[-1].get("reaction") if B else ""})
    script = "\n".join(str(t or "") for t in [tx.get("hook"), tx.get("intro"), *[b.get(c) for b in B for c in ("titre", "annonce", "reaction")], tx.get("conclusion")])
    R = ameliorer(items, nom_langue, "TEXTE DU COMMENTATEUR :\n" + script + "\n\nCE QUE DIT LA SOURCE COMMENTÉE :\n" + str(source or "")[:90000], demander_json, log)
    for cle, v in R.items():
        t = _plat(v["texte"]) if "\n" not in str(v["texte"]) else v["texte"]
        if cle in ("HOOK", "INTRO", "CONCLUSION"):
            tx[cle.lower()] = t
        else:
            B[int(cle.split("-")[1]) - 1]["reaction"] = t
    return len(R)
