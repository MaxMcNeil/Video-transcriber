"""CONTRÔLE DE CONFORMITÉ FINAL (27/12/2026) — règles de la chaîne, appliquées SANS IA à tout texte lu à l'antenne, dans
tous les workflows qui écrivent un script (live, podcast, NotebookLM, dossier noir, document, commentaires, War Room,
Video-transcriber). Même code en Python (copié tel quel depuis OSINT-teleprompter-) et en JavaScript (Push-overlay,
scripts/lib/conformite.mjs).

Retire, phrase par phrase :
  • les invitations « d'ado » : tapez 1 / écrivez X si… / likez / partagez / abonnez-vous / activez la cloche / commentez /
    dites-le en commentaire… (seules les questions OUVERTES au public sont gardées) ;
  • les rappels « pour ceux qui viennent d'arriver », « vous arrivez ? » (le bandeau à l'écran dit déjà le sujet).
Une phrase qui commence par une vraie question et finit par l'invitation garde sa question (« Vous prêteriez vos économies
à votre hôpital ? Tapez 1… » → « Vous prêteriez vos économies à votre hôpital ? »). Les lignes « ▶ … » ne sont jamais touchées."""
from __future__ import annotations

import re

INVITE = re.compile(
    r"\b(tapez\s+(\d|«|\"|oui\b|non\b|(?-i:[A-ZÉ]{2,}\b))|[ée]crivez(?:[- ]moi)?\s+(«|\"|oui\b|non\b|\d|(?-i:[A-ZÉ]{2,}\b)|le\s+mot|\S+\s+(dans\s+le\s+chat|si)\b)|"
    r"[ée]crivez[- ]moi\s+dans\s+le\s+chat|commentez|likez|liker|lâchez\s+un\s+(like|pouce)|mettez\s+(un\s+)?(like|pouce)|"
    r"partagez\s+(cette|ce|la|le)\s+(vidéo|live|direct)|abonnez[- ]vous|abonnez|activez\s+la\s+cloche|"
    r"dans\s+les\s+commentaires|en\s+commentaire|lâchez\s+(vos|un)\s+com|"
    r"subscribe|hit\s+the\s+bell|smash\s+(that\s+)?like|comment\s+below|type\s+\d|"
    r"iscrivetevi|mettete\s+(un\s+)?like|scrivete\s+nei\s+commenti|"
    r"اشتركوا|اشترك\s+في\s+القناة|فعّ?لوا\s+الجرس|اكتبوا\s+في\s+التعليقات|ضعوا\s+(لايك|إعجاب)|علّ?قوا)",
    re.I)
ARRIVE = re.compile(r"(pour\s+ceux\s+qui\s+(viennent\s+d['’]arriver|arrivent|nous\s+rejoignent|vous\s+rejoignent)|vous\s+arrivez\s*\?|"
                    r"vous\s+venez\s+d['’]arriver|je\s+le\s+redis\s+pour\s+ceux|for\s+those\s+just\s+joining|لمن\s+(وصل|انضم)\s+(للتو|الآن))",
                    re.I)
_PHRASES = re.compile(r"[^.!?…؟]+(?:[.!?…؟]+[»”\"]?|$)", re.S)


def _phrase(p: str) -> tuple[str, int]:
    """Phrase conforme (éventuellement raccourcie) ou chaîne vide ; nombre de corrections."""
    if ARRIVE.search(p):
        return "", 1
    m = INVITE.search(p)
    if not m:
        return p, 0
    avant = p[:m.start()]
    k = max(avant.rfind("?"), avant.rfind("؟"))
    if k >= 0 and len(avant[:k].split()) >= 4:            # vraie question avant l'invitation : on la garde
        return avant[:k + 1].strip(), 1
    # « Dites-moi … si vous accepteriez … : tapez 1 » → on garde la proposition avant « : » / « — » si elle tient seule
    for sep in (" : ", " — ", " – ", ": "):
        j = avant.rfind(sep)
        if j > 0 and len(avant[:j].split()) >= 6 and not INVITE.search(avant[:j]):
            return avant[:j].rstrip(" ,;") + ".", 1
    return "", 1


def nettoyer(texte: str) -> tuple[str, int]:
    """Texte d'antenne conforme ; nombre de phrases corrigées ou retirées. Les lignes « ▶ » restent telles quelles."""
    if not texte:
        return texte, 0
    n, lignes = 0, []
    for ligne in str(texte).split("\n"):
        if ligne.lstrip().startswith("▶") or not ligne.strip():
            lignes.append(ligne)
            continue
        morceaux = []
        for ph in _PHRASES.findall(ligne):
            q, c = _phrase(ph.strip())
            n += c
            if q:
                morceaux.append(q)
        nouvelle = " ".join(morceaux).strip()
        if nouvelle or not ligne.strip():
            lignes.append(nouvelle)
    out = "\n".join(lignes)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out, n


if __name__ == "__main__":    # essais rapides : python -m src.conformite
    for t in ["Dites-moi dans le chat si vous accepteriez de prêter vos économies à votre hôpital : tapez 1 pour oui, tapez 2 pour non. Ce naufrage continue.",
              "Vous prêteriez vos économies à votre hôpital ? Tapez 1 pour oui.",
              "Pour ceux qui viennent d'arriver, on parle de la dette. La dette explose.",
              "Abonnez-vous et activez la cloche. Merci d'être là.",
              "Écrivez « NON » dans le chat si vous êtes d'accord.",
              "Et vous, qu'en pensez-vous ? Le chat est à vous.",
              "▶ 📊 Question ? | Oui | Non"]:
        print(nettoyer(t))
