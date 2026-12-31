"""LES 90 PREMIÈRES SECONDES (01/01/2027) — règle de la chaîne, tous les textes de prompteur, toutes les langues.

MESURÉ sur « Hôpital public : le scandale du tri des malades » (n° 1 sur 10, 67 h de visionnage) : 40 % partent avant 0:30, les
deux tiers avant 1:35, puis la courbe est presque plate. Le fond plaît : tout se joue dans l'ouverture. Donc, avant 1:30 : des
faits, une promesse, et RIEN d'autre (ni bonjour, ni « bienvenue », ni sommaire, ni contexte).
Même fichier dans OSINT-teleprompter- (src/) et Video-transcriber ; équivalent Push-overlay : scripts/lib/ouverture.mjs.
Jamais bloquant : sans IA ou au moindre doute, le texte d'origine est gardé."""
from __future__ import annotations

import re

DUREE_S = 90
REGLE = """LES 90 PREMIÈRES SECONDES (règle PRIORITAIRE de la chaîne ; mesuré : deux spectateurs sur trois partent avant 1 min 30, ensuite
presque plus personne ne part) :
- TA PREMIÈRE PHRASE tient la promesse du titre et de la miniature : LE fait le plus dur, concret (qui, quoi, combien), tout de suite.
- AVANT 20 SECONDES, une promesse PRÉCISE de ce qui vient plus tard et qui est VRAIMENT dans ce texte (« et le pire, c'est ce que le
  ministère a répondu ») ; jamais une promesse vide (« restez jusqu'au bout ») ni une révélation qui n'arrivera pas.
- JUSQU'À 1 MIN 30 : un fait NOUVEAU toutes les 2 ou 3 phrases, chacun plus grave que le précédent. Qui parle, où, quand : glissé DANS le
  fait, en trois mots. Pas de fait nouveau disponible ? La conséquence concrète pour celui qui regarde. Jamais un fait inventé ou gonflé.
- INTERDIT avant 1 min 30 : bonjour, bienvenue, présenter la chaîne ou la vidéo, sommaire, « aujourd'hui je vais vous parler de »,
  « dans cette vidéo », « pour comprendre », « commençons par », une définition, un rappel historique, une explication de contexte."""

# phrases d'installation : le spectateur attend, donc il part
_INSTALLE = {
    "fr": r"\b(?:bonjour|bonsoir|bienvenue|salut à tous|chers? (?:amis|abonnés))\b|\baujourd'hui,? (?:je|on) (?:vais|va) (?:vous )?(?:parler|voir|revenir|commenter)|"
          r"\b(?:dans cette vidéo|dans ce live),? (?:je|on|vous|nous) (?:vais|va|allez|allons)\b|\b(?:je|on) (?:vais|va) (?:vous )?(?:présenter|parler de|commenter une vidéo)|"
          r"^pour (?:bien )?comprendre\b|\bil faut (?:d'abord )?(?:remonter|revenir)\b|^commençons\b|^avant de (?:commencer|continuer)\b|\bau programme\b|"
          r"^(?:petit )?rappel(?:ons|ez-vous)?\b|^(?:un peu de|remettons|d'abord,? (?:un peu de |le )?)(?: ?le | ?les )?(?:contexte|choses en contexte)|\bla route de ce soir\b",
    "ar": r"السلام عليكم|مرحبا|أهلا|صباح الخير|مساء الخير|في هذا (?:الفيديو|البث)|(?:اليوم|سوف|راح) (?:سنتحدث|نتكلم|أتكلم|أحدثكم|نتحدث)|لكي نفهم|لنبدأ|حتى نفهم|برنامج (?:اليوم|الليلة)",
    "en": r"\b(?:hello|hi everyone|good (?:evening|morning)|welcome)\b|\bin this video\b|\btoday (?:i|we)(?:'re|'m| are| am|'ll| will) (?:going to |gonna )?(?:talk|look)|^to understand\b|^let's (?:start|begin)\b",
    "it": r"\b(?:buongiorno|buonasera|benvenut\w+|ciao a tutti)\b|\bin questo video\b|\boggi (?:vi )?(?:parl\w+|vedremo)|^per capire\b|^(?:cominciamo|partiamo)\b",
    "es": r"\b(?:hola a todos|buenos días|buenas (?:tardes|noches)|bienvenid\w+)\b|\ben este v[ií]deo\b|\bhoy (?:les |os |vamos a )?habl\w+|^para entender\b|^(?:empecemos|comencemos)\b",
    "de": r"\b(?:hallo zusammen|guten (?:tag|abend|morgen)|willkommen)\b|\bin diesem video\b|\bheute (?:sprechen|reden) wir\b|^um das zu verstehen\b|^fangen wir an\b",
}
_PROMESSE = {
    "fr": r"\bpire\b|à la fin|tout à l'heure|dans (?:un instant|quelques (?:minutes|secondes))|vous allez (?:voir|entendre|comprendre|découvrir|tomber)|attendez|gardez (?:ça|bien|ce)|"
          r"pas (?:encore )?(?:fini|tout)\b|plus loin|\bla suite\b|ce (?:que|qu')[^.!?]{3,60}(?:arrive|vient)|et là,? vous|c'est (?:que )?le début|le plus grave",
    "ar": r"الأسوأ|الأخطر|في النهاية|بعد قليل|بعد شوي|سترون|ستسمعون|راح (?:تسمع|تشوف)|انتظروا|استنوا|ليس كل شيء|مو كل شي|لم ينته|ما خلص|تذكروا|احفظوا|هذه (?:فقط |مجرد )?البداية|والقادم",
    "en": r"\bworse\b|\bworst\b|at the end|in a (?:moment|minute|few)|you'll (?:see|hear)|wait\b|keep that|not (?:all|over)|just the (?:start|beginning)|coming up",
    "it": r"\bpeggio\b|\bpeggiore\b|alla fine|tra (?:poco|un attimo)|(?:vedrete|sentirete|capirete)|aspettate|tenete|non è (?:finita|tutto)|solo l'inizio",
    "es": r"\bpeor\b|al final|en un (?:momento|minuto)|(?:van a|vais a) (?:ver|oír|escuchar)|esperen|esperad|no (?:es todo|termina)|solo el (?:principio|comienzo)",
    "de": r"\bschlimm(?:er|ste)|am ende|gleich (?:hören|sehen)|sie werden|warten sie|nicht (?:alles|vorbei)|erst der anfang",
}
_PHR = re.compile(r"(?<=[.!?…؟])\s+")
_CIT = re.compile(r"«[^»]*»|“[^”]*”")
_MARQ = re.compile(r"\[F\d+\]")


def _code(langue: str) -> str:
    return langue if langue in _INSTALLE else "fr"


def _norm(t: str) -> str:
    return t.replace("’", "'").strip()


def lu(prompteur: str) -> str:
    """Seulement ce qui est lu à voix haute (ni repères, ni « ne pas lire »)."""
    return "\n".join(x for x in str(prompteur).split("————————————")[0].split("\n")
                     if x.strip() and not x.lstrip().startswith(("▶", "#", "[", "🎬", "📄", "📼", "⚠", "WAR ROOM")))


def tete(texte: str, wpm: float = 150, secondes: float = DUREE_S) -> str:
    return " ".join(texte.split()[:max(20, int(wpm * secondes / 60))])


def defauts(texte: str, langue: str, wpm: float = 150, promesse: bool = True) -> list:
    """Ce qui fait partir le public dans les 90 premières secondes. [] = ouverture conforme."""
    c, t = _code(langue), _norm(tete(_MARQ.sub("", texte or ""), wpm))
    if len(t.split()) < 20:
        return []
    ko = []
    for ph in _PHR.split(_CIT.sub("«»", t)):
        m = re.search(_INSTALLE[c], ph.strip(" «»\"—-"), re.I)
        if m:
            ko.append(f"phrase d'installation avant 1 min 30 (« {' '.join(ph.split()[:9])}… »)")
    if promesse and not re.search(_PROMESSE[c], t, re.I):
        ko.append("aucune promesse précise de ce qui vient plus tard")
    return ko


def sans_installation(texte: str, langue: str) -> str:
    """Filet sans IA : retire les phrases d'installation, sans jamais vider le texte."""
    c = _code(langue)
    sortie = []
    for para in str(texte or "").split("\n"):
        g = [p for p in _PHR.split(para) if not re.search(_INSTALLE[c], _norm(_CIT.sub("«»", p)).strip(" «»\"—-"), re.I)]
        sortie.append(" ".join(g))
    r = re.sub(r"\n{3,}", "\n\n", "\n".join(sortie)).strip()
    return r if len(r.split()) >= max(8, 0.5 * len(str(texte or "").split())) else texte


def corriger(textes: dict, code: str, nom_langue: str, demander_json, wpm: float = 150, suite: str = "") -> tuple:
    """textes = morceaux lus à la suite (ex. hook, intro). Une seule réécriture si l'ouverture a un défaut, gardée SEULEMENT si elle
    est meilleure, de même longueur et sans fait perdu ni chiffre ajouté. Renvoie (textes, défauts restants)."""
    colle = lambda x: "\n".join(str(x.get(k) or "") for k in textes)   # noqa: E731
    ko = defauts(colle(textes), code, wpm)
    if not ko:
        return textes, []
    print("   ⏱ 90 premières secondes à reprendre : " + " · ".join(ko))
    chiffres = lambda t: set(re.findall(r"\d+", _MARQ.sub("", t)))     # noqa: E731
    try:
        j = demander_json(f"""{REGLE}

Voici le début d'un texte lu à voix haute, en {nom_langue}. Défauts à corriger : {' ; '.join(ko)}.
Réécris chaque morceau en {nom_langue} pour respecter la règle, en gardant : les mêmes faits, les attributions (« selon… »), les réserves (« je
n'ai aucun moyen de le vérifier »), les marqueurs comme [F12], le ton indigné et parlé, et la même longueur (±15 %). N'ajoute AUCUN fait, AUCUN chiffre.
La promesse s'appuie uniquement sur ce qui vient vraiment ensuite : {str(suite or '(rien de fourni : promets seulement un fait déjà annoncé dans le texte)')[:1500]}
Textes : {__import__('json').dumps(textes, ensure_ascii=False)}
Réponds UNIQUEMENT en JSON avec les mêmes clés.""", temperature=0.4)
    except Exception as e:  # noqa: BLE001 - jamais bloquant, sauf crédit IA épuisé (la règle : le dire, pas un résultat moyen)
        if type(e).__name__ == "IAPayanteEpuisee":
            raise
        j = None
    if isinstance(j, dict) and all(isinstance(j.get(k), str) and j[k].strip() for k in textes if str(textes[k] or "").strip()):
        n = {k: j.get(k) or "" for k in textes}
        a, b = colle(textes), colle(n)
        if (0.65 <= len(b.split()) / max(1, len(a.split())) <= 1.35 and chiffres(b) <= chiffres(a) | chiffres(str(suite))
                and set(_MARQ.findall(b)) == set(_MARQ.findall(a)) and len(defauts(b, code, wpm)) < len(ko)):
            textes = n
            print("   ⏱ ouverture réécrite")
    textes = {k: sans_installation(v, code) for k, v in textes.items()}
    return textes, defauts(colle(textes), code, wpm)


def rapport(prompteur: str, langue: str, wpm: float = 150) -> list:
    ko = defauts(lu(prompteur), langue, wpm)
    print("   ⏱ 90 PREMIÈRES SECONDES : " + ("conformes ✅" if not ko else " · ".join(ko)))
    return ko
