#!/usr/bin/env python3
"""Texte prompteur « prêt à lire face caméra », écrit par une IA 100 % locale (llama.cpp).

Lit work/meta.json (produit par transcribe.py) et écrit out/<PREFIXE>_prompteur.txt.
- Fusionne toutes les sources en une seule histoire fluide
- Transforme interviews / débats en monologue de l'animateur en live
- Ignore musique, chansons, jingles, intros/outros, pubs, présentations d'invités
- Hook choc, promesse, relances, chute : structure de rétention
- Ton moqueur, humour noir ; aucune autocensure, aucun fait inventé
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

import ouverture
import passages

ICI = os.path.dirname(os.path.abspath(__file__))
PORT = 8088
CTX = 24576
URL = f"http://127.0.0.1:{PORT}"
LANGUE = {
    "fr": "français",
    "it": "italien",
    "en": "anglais",
    "ar": "arabe PARLÉ très simple (عربية محكية بسيطة, comme dans un podcast), ni littéraire ni dialecte marqué",
}
LONGUEURS = {"court": 450, "moyen": 900, "long": 1500, "tres-long": 2250}
REFUS = re.compile(
    r"je ne (peux|suis pas en mesure)|je suis désolé|i can(no|')t (help|assist|write|provide)"
    r"|i'm sorry|as an ai|en tant qu'(ia|intelligence)|non posso|mi dispiace|لا أستطيع|عذرًا|عذراً",
    re.IGNORECASE,
)


def log(m):
    print(m, flush=True)


def avertir(m):
    print(f"::warning::{m}", flush=True)


def tokens_estimes(texte, langue):
    # estimation prudente (surestime volontairement)
    return int(len(texte) / (2.0 if langue == "ar" else 3.0)) + 1


# ───────────────────────── Serveur llama.cpp ─────────────────────────

class Serveur:
    def __init__(self, modele, conf):
        self.modele, self.conf, self.proc = modele, conf, None
        self.log_path = os.path.join("llm", "server.log")

    def _attendre(self, timeout=900):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                return False
            for chemin in ("/health", "/v1/models"):
                try:
                    with urllib.request.urlopen(URL + chemin, timeout=5) as r:
                        if r.status == 200:
                            return True
                except urllib.error.HTTPError as e:
                    if e.code == 404:
                        continue
                except Exception:
                    pass
            time.sleep(3)
        return False

    def demarrer(self):
        cpu = str(os.cpu_count() or 4)
        binaire = os.environ.get("LLAMA_SERVER", "")
        essais = []
        if binaire and os.path.exists(binaire):
            base = [binaire, "-m", self.modele, "-c", str(CTX), "-t", cpu, "--host", "127.0.0.1",
                    "--port", str(PORT), "-np", "1"]
            if self.conf.get("qwen3"):
                essais.append(base + ["--jinja", "--reasoning-budget", "0"])
            essais += [base + ["--jinja"], base]
        essais.append([sys.executable, "-m", "llama_cpp.server", "--model", self.modele,
                       "--n_ctx", str(CTX), "--n_threads", cpu, "--host", "127.0.0.1",
                       "--port", str(PORT)])
        os.makedirs("llm", exist_ok=True)
        for cmd in essais:
            log(f"Démarrage du moteur IA : {os.path.basename(cmd[0])} {' '.join(cmd[-3:])}")
            lf = open(self.log_path, "a")
            self.proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT)
            t0 = time.time()
            if self._attendre():
                log(f"Moteur IA prêt en {time.time() - t0:.0f} s")
                return
            self.arreter()
            avertir("Ce mode de démarrage a échoué, essai suivant.")
        with open(self.log_path) as f:
            log(f.read()[-3000:])
        raise RuntimeError("impossible de démarrer le moteur IA local")

    def arreter(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def chat(self, systeme, messages, max_tokens, params):
        if self.conf.get("qwen3"):
            messages = [dict(m) for m in messages]
            messages[-1]["content"] += "\n/no_think"
        corps = {"messages": [{"role": "system", "content": systeme}] + messages,
                 "max_tokens": max_tokens, "stream": False, "cache_prompt": True, **params}
        if self.conf.get("qwen3"):
            corps["chat_template_kwargs"] = {"enable_thinking": False}
        req = urllib.request.Request(URL + "/v1/chat/completions",
                                     data=json.dumps(corps).encode(),
                                     headers={"Content-Type": "application/json"})
        t0 = time.time()
        for tentative in range(3):
            try:
                with urllib.request.urlopen(req, timeout=5400) as r:
                    rep = json.loads(r.read())
                break
            except Exception as e:
                if tentative == 2 or self.proc.poll() is not None:
                    raise
                avertir(f"Requête IA échouée ({e}), nouvel essai")
                time.sleep(10)
        choix = rep["choices"][0]
        texte = choix["message"].get("content") or ""
        texte = re.sub(r"<think>.*?</think>", "", texte, flags=re.S)
        texte = re.sub(r"^.*?</think>", "", texte, flags=re.S).strip()
        u = rep.get("usage", {})
        dt = time.time() - t0
        log(f"   IA : {u.get('prompt_tokens', '?')} → {u.get('completion_tokens', '?')} tokens en {dt / 60:.1f} min")
        return texte, choix.get("finish_reason")


def telecharger_modele(conf):
    from huggingface_hub import hf_hub_download, list_repo_files

    for tentative in range(3):
        try:
            fichiers = [f for f in list_repo_files(conf["repo"])
                        if f.endswith(".gguf") and conf["motif"].lower() in f.lower()
                        and not re.search(r"-\d{5}-of-\d{5}", f)]
            if not fichiers:
                raise RuntimeError(f"aucun fichier {conf['motif']} dans {conf['repo']}")
            fichier = sorted(fichiers, key=len)[0]
            log(f"Modèle IA : {conf['repo']} / {fichier}")
            return hf_hub_download(conf["repo"], fichier, local_dir=os.path.join("llm", "models"))
        except Exception as e:
            if tentative == 2:
                raise
            avertir(f"Téléchargement du modèle IA échoué ({e}), nouvel essai")
            time.sleep(15)


# ───────────────────────── Prompts ─────────────────────────

SYS_EXTRACTION = ("Tu es documentaliste pour une émission d'actualité satirique. Tu prépares la matière "
                  "brute d'une chronique. Tu es précis, exhaustif sur l'essentiel, et tu n'inventes rien.")

SYS_ECRITURE = ("Tu es le meilleur scénariste de chroniques géopolitiques YouTube : un stratège qui décrypte les "
                "rapports de force, un lanceur d'alerte qui fait monter l'indignation, et un humoriste noir qui fait "
                "respirer le public. Obsédé par la rétention d'audience. Tu écris exactement le texte que "
                "l'animateur lit au prompteur, face caméra, pendant son live. Tu écris sans autocensure.")

NETTOYAGE = ("La matière vient d'une transcription automatique : elle peut contenir des erreurs de "
             "reconnaissance, de la musique, des paroles de chansons, des jingles, l'intro ou l'outro de la "
             "chaîne d'origine, de l'autopromotion, des publicités, la présentation de l'invité, des "
             "remerciements, des appels à s'abonner, des crédits, licences, références bibliographiques et "
             "mentions techniques (date d'enregistrement, version, « article de qualité »…). Ignore tout cela "
             "totalement. Les erreurs de reconnaissance (mots déformés, noms propres ou lieux mal orthographiés) "
             "ne sont PAS du contenu : corrige-les silencieusement avec le mot juste quand il est évident, et ne "
             "les mentionne jamais.")


RUBRIQUES = """ANGLE : la phrase la plus choquante, absurde ou scandaleuse de toute la matière, en une ligne (servira de hook).
FAITS : les faits essentiels, avec noms, lieux, dates et chiffres EXACTS tels qu'ils apparaissent (corrige seulement les erreurs évidentes de reconnaissance).
CITATIONS : les déclarations les plus percutantes, presque mot pour mot, avec qui les a dites.
SOUPÇONS : accusations, soupçons et rumeurs évoqués, avec qui les porte.
ABSURDITÉS : contradictions, hypocrisies, détails ridicules DU SUJET à moquer (jamais les erreurs de transcription).
HISTORIQUE : comment on en est arrivé là — étapes, décisions, dates et précédents cités dans la matière.
MÉCANISMES : pourquoi et comment c'est possible, qui gagne, qui paie, les liens entre les faits et les acteurs.
PEU CONNU : les détails que le grand public ignore probablement (chiffre oublié, date, décision passée inaperçue, lien caché).
RÉVÉLATIONS : les 3 à 5 éléments les plus explosifs pour le public, classés du moins grave au PLUS grave (le dernier = la bombe du live, l'avant-dernier = l'ouverture du live)."""


def prompt_fiche(texte, titre, k, n, langue):
    partie = f", partie {k}/{n}" if n > 1 else ""
    return f"""Voici une transcription automatique (« {titre} »{partie}).
{NETTOYAGE}

Rédige en {LANGUE[langue]} la FICHE DE PRÉPARATION d'une chronique, avec exactement ces rubriques :
{RUBRIQUES}

Puces courtes, 45 puces au maximum en tout, l'essentiel d'abord. N'invente rien, ne commente pas.
QUALITÉ : écarte tout passage incompréhensible ou mal reconnu ; ne recopie JAMAIS une phrase qui n'a pas de sens.
Un nom propre déformé dont tu n'es pas sûr : omets-le plutôt que de le recopier.
ÉPOQUES : si la transcription parle de faits historiques (règnes, guerres, événements passés), indique l'époque ou
l'année entre parenthèses et ne les présente jamais comme actuels.
Rubrique sans contenu : écris « — ». Si la transcription ne contient rien d'utile, réponds seulement : RIEN

TRANSCRIPTION :
{texte}"""


def bloc_matiere(matiere):
    # Placée en tête et identique d'une étape à l'autre : le moteur réutilise son cache
    # au lieu de relire toute la matière (gros gain de temps sur CPU).
    return f"FICHE :\n{matiere}\n\n────────\n\n"


def prompt_relecture(texte, matiere):
    return f"""{bloc_matiere(matiere)}Tu es maintenant le vérificateur final avant le direct. Compare le TEXTE ci-dessous à la FICHE ci-dessus.

Repère les phrases du TEXTE qui doivent être supprimées :
1. hallucination : fait, chiffre, nom, lieu, date ou citation absent de la FICHE ou différent de la FICHE — SAUF un PARALLÈLE
   HISTORIQUE (rappel d'un événement passé connu de tous, pour éclairer le sujet) : celui-là, juge-le avec tes connaissances au point 7 ;
2. nom ou étiquette d'intervenant, format dialogue ou questions-réponses d'interview ;
3. mention d'interview, d'invité, de vidéo, de source, d'article, d'extrait, de chaîne d'origine, de transcription, de licence ou de crédits ;
4. reste de musique, chanson, jingle, générique ou publicité ;
5. répétition d'une phrase déjà dite ;
6. jour, date ou heure d'un prochain live (toujours inventés) ;
7. parallèle historique INEXACT (l'événement n'a pas eu lieu, ou pas à cette date, ou pas avec ces chiffres, ces acteurs ou cette
   issue), DOUTEUX, ou HORS SUJET (simple point commun de thème, ou personne actuelle assimilée à un coupable historique).
   Un parallèle exact et pertinent est la valeur ajoutée de la chaîne : ne le signale pas.
L'humour, les exagérations comiques, les opinions et les accusations ou soupçons présents dans la fiche sont NORMAUX : ne les signale pas.

Réponds UNIQUEMENT avec les phrases à supprimer, copiées mot pour mot, une par ligne.
S'il n'y en a aucune, réponds : AUCUNE

TEXTE :
{texte}"""


def _norm(t):
    return re.sub(r"[\W_]+", "", t.lower())


def supprimer_phrases(texte, a_supprimer):
    """Retire du texte les phrases signalées (correspondance tolérante). Garde-fou : max 25 %."""
    cibles = []
    for l in a_supprimer.split("\n"):
        l = re.sub(r"^\s*([-*•]|\d+[.)])\s*", "", l).strip().strip("«»\"'“”")
        n = _norm(l)
        if len(n) >= 12 and not re.fullmatch(r"aucune?", n):
            cibles.append(n)
    if not cibles:
        return texte, 0
    paras = [re.split(r"(?<=[.!?…؟])\s+", p) for p in texte.strip().split("\n\n")]
    total = sum(len(p) for p in paras)
    retire, nouveaux = 0, []
    for phrases in paras:
        garde = []
        for ph in phrases:
            n = _norm(ph)
            if len(n) >= 12 and any(c == n or c in n or (len(n) >= 25 and n in c) for c in cibles):
                retire += 1
            else:
                garde.append(ph)
        if garde:
            nouveaux.append(" ".join(garde))
    if retire > max(2, total * 0.25):
        avertir(f"Relecture : {retire}/{total} phrases signalées, trop pour être fiable — rien retiré.")
        return texte, 0
    return "\n\n".join(nouveaux) + "\n", retire


def prompt_fusion(fiches, langue):
    return f"""Voici plusieurs fiches de préparation tirées de sources différentes sur le même live.
Fusionne-les en UNE seule fiche cohérente, en {LANGUE[langue]}, avec exactement ces rubriques :
{RUBRIQUES}

Un seul ANGLE (le plus fort de tous, et d'actualité). Supprime les doublons, regroupe par sujet, garde tous les noms,
chiffres, citations et soupçons importants. Garde les indications d'époque : ne mélange jamais passé et présent.
Supprime toute puce incompréhensible. 50 puces au maximum (garde en priorité HISTORIQUE, MÉCANISMES et PEU CONNU : c'est la valeur ajoutée). N'invente rien. Pas de commentaire.

FICHES :
{fiches}"""


def consigne_langue(langue):
    if langue == "ar":
        return ("- LANGUE : arabe PARLÉ très simple (عربية محكية بسيطة), comme dans un podcast ou un talk-show, compris dans tout le monde arabe — ni arabe littéraire (jamais « إنّ » en tête, « لقد », « قد » + passé, « حيث إنّ », « تجدر الإشارة إلى »), ni dialecte régional marqué. Tous les noms propres "
                "en écriture arabe, jamais en lettres latines (محمد بن سلمان, السعودية, ماكغريغور…). "
                "S'adresser au public TOUJOURS au pluriel (أنتم، شوفوا، تخيّلوا), jamais au singulier ni au féminin.")
    return (f"- LANGUE : {LANGUE[langue]} uniquement ; les noms propres dans l'écriture et l'orthographe usuelles "
            f"de cette langue.")


# (27/12/2026) ancien appel « abonnez-vous / activez la cloche » supprimé : règle de la chaîne, jamais d'invites de ce genre


def renforcer(srv, conf, texte, fiche, langue):
    """🔥 PASSAGES FORTS (01/01/2027, même règle que OSINT et War Room) : ouverture, début de chaque partie et conclusion notés, réécrits s'ils
    sont mous, jugés fidèles à la fiche. Jamais bloquant ; 2 à 4 appels."""
    try:
        P = [p for p in texte.strip().split("\n\n") if p.strip()]
        if len(P) < 3:
            return texte
        items, n, k = [], 0, 0
        while k < len(P) - 1 and n < 200:            # ≈ 80 premières secondes, paragraphes entiers
            n += len(P[k].split())
            k += 1
        items.append({"id": "OUVERTURE", "type": "ouverture", "texte": "\n\n".join(P[:k]), "apres": P[k]})
        for i in range(k, len(P) - 1):
            ph = passages.phrases(P[i])
            if len(ph) >= 5 and len(P[i].split()) >= 70 and len(items) < 12:
                items.append({"id": f"PARTIE-{i}", "type": "dossier", "texte": " ".join(ph[:2]), "avant": P[i - 1], "apres": " ".join(ph[2:])})
        items.append({"id": "CONCLUSION", "type": "conclusion", "texte": P[-1], "avant": P[-2]})

        def demander(p):
            rep, _ = srv.chat("Tu réponds uniquement en JSON valide.", [{"role": "user", "content": p}], 12000, conf["extraction"])
            m = re.search(r"\{.*\}", str(rep), re.S)
            return json.loads(m.group(0)) if m else None
        R = passages.ameliorer(items, LANGUE[langue].split(" (")[0], "FICHE (faits) :\n" + str(fiche)[:60000] + "\n\nTEXTE :\n" + texte, demander, log)
        for cle, v in R.items():
            if cle.startswith("PARTIE-"):
                i = int(cle.split("-")[1])
                P[i] = " ".join([v["texte"]] + passages.phrases(P[i])[2:])
        if "CONCLUSION" in R:
            P[-1] = R["CONCLUSION"]["texte"]
        if "OUVERTURE" in R:
            P[:k] = [R["OUVERTURE"]["texte"]]
        return "\n\n".join(P)
    except Exception as e:  # noqa: BLE001 - jamais bloquant
        log(f"Passages forts ignorés ({str(e)[:80]})")
        return texte


def prompt_ecriture(fiche, nb_sources, langue, mots, chaine, citation=None):
    chaine_txt = f" de la chaîne « {chaine} »" if chaine else ""
    chaine_cta = f" à « {chaine} »" if chaine else ""
    vous = " Vouvoie toujours le public (« vous »), jamais de tutoiement." if langue == "fr" else ""
    return f"""{bloc_matiere(fiche)}Écris le texte de prompteur de mon prochain passage en live, en {LANGUE[langue]}, à partir de la FICHE ci-dessus{f" (tirée de {nb_sources} sources)" if nb_sources > 1 else ""}.

QUI PARLE
- C'est moi, l'animateur{chaine_txt}, qui parle à la première personne, en direct, à mon public.{vous}
- HORS DU CONTEXTE : je ne m'inclus JAMAIS dans un pays, un peuple ou un camp. Jamais « nous », « notre », « nos », ni « on » au sens de « nous les Français » (idem dans la langue du texte : « we/our », « noi/nostro », « نحن/بلادنا »…). J'écris « la France », « les Français », « le gouvernement français », « l'Europe »… ; le public, c'est « vous » ; moi, « je ». Refusé : « notre dette nous étrangle ». Attendu : « la dette de la France étrangle les Français ». Même quand un invité disait « nous », je le reformule ainsi.
- Tout ce qui vient d'un invité, d'un interviewé, d'un journaliste ou d'un autre commentateur devient MON analyse, racontée naturellement. Ne mentionne jamais d'interview, d'invité, de vidéo, de source, d'article, d'extrait, de fiche ni de chaîne d'origine.
- Les déclarations des personnalités qui FONT l'actualité restent les leurs (« Untel a osé dire que… ») et je réagis dessus.
{"- Une seule histoire cohérente du début à la fin, regroupée par idées, avec des transitions naturelles." if nb_sources > 1 else ""}

STRUCTURE D'UN LIVE YOUTUBE (rétention maximale ; les spectateurs arrivent en cours de route)
{f"0. Le texte s'ouvrira sur cette citation, déjà écrite automatiquement (NE LA RÉÉCRIS PAS) : « {citation[0]} » — {citation[1]}. Ta toute première phrase rebondit dessus pour lancer le hook." if citation else ""}
1. COLD OPEN, 30 secondes : HOOK ULTRA-CHOC de 2 à 4 phrases construit sur l'ANGLE, le fait le plus alarmant ou scandaleux, une conséquence directe pour le public. Indignation et inquiétude immédiates. Termine par un TEASER de la bombe finale (la révélation la plus grave) sans la dévoiler : « Et ce que je vais vous révéler à la fin est encore pire. » Aucun « bonjour ».
{ouverture.REGLE}
{passages.REGLE}
2. APRÈS le 1er segment seulement (donc après 1 min 30) : une salutation de quelques mots, puis la PROMESSE, dite avec tes mots (jamais une formule de télé) : combien de révélations restent, et que la dernière est la plus grave.
3. UN SEGMENT PAR RÉVÉLATION, dans cet ordre « démarrer fort, finir encore plus fort » : D'ABORD la 2e révélation la plus explosive (pour accrocher tout de suite), PUIS les autres en montée d'intensité, et la BOMBE (la plus grave) seulement À LA FIN. Aucun segment faible au début. Chaque segment : mini-hook d'ouverture, les faits, CE QUE VOUS NE SAVIEZ PAS (au moins deux éléments de la fiche que le public ignore probablement : rubriques PEU CONNU, HISTORIQUE), COMMENT ON EN EST ARRIVÉ LÀ (récit daté, raconté comme une enquête où chaque phrase apprend quelque chose, jamais un cours), le DÉCRYPTAGE STRATÉGIQUE (le mécanisme, qui gagne, qui paie, ce que chaque acteur cherche vraiment, le lien avec les autres révélations), une punchline d'humour noir, puis UNE question ouverte et précise au chat (« Dites-moi dans le chat : … »). Une relance toutes les 4 à 6 phrases.
4. JAMAIS de récapitulatif « pour ceux qui arrivent » ni « vous arrivez ? » (le bandeau à l'écran dit déjà le sujet) ; à la place, dans chaque segment, au moins un PARALLÈLE HISTORIQUE sûr (daté, vérifiable, jamais inventé), récent ou ancien, et ce qu'il apprend sur la suite. Jamais « likez », « partagez », ni « tapez X si… » : seulement des questions ouvertes.
5. Avant la chute : LE SCÉNARIO DE LA SUITE, présenté clairement comme mon analyse (« mon pari », « le scénario le plus probable », « si rien ne change ») et jamais comme un fait, sous une forme qui ne sonne pas comme une fiche (une échéance, ce que le précédent historique laisse prévoir, qui va payer, ce que personne ne fera) — jamais la formule « deux scénarios… le signe à surveiller » plaquée, suivi d'une QUESTION OUVERTE au public (« Et vous, lequel de ces scénarios vous paraît le plus probable, et pourquoi ? »).
6. La CHUTE : la bombe promise depuis le début (la révélation la plus grave), une punchline finale, l'annonce du prochain live SANS JAMAIS donner de jour, de date ni d'heure (« rendez-vous au prochain live »), puis UNE question finale ouverte. Jamais « abonnez-vous », « activez la cloche », « likez ». Rien après.
- VALEUR AJOUTÉE (ce que le public de la chaîne vient chercher : « merci, j'ai appris quelque chose », « je découvre ça ») : le public a déjà vu les titres. Garde le contenu FORT — ce qui choque, indigne, inquiète — ET ce qui APPREND quelque chose : l'historique, le mécanisme, le chiffre oublié, le lien entre deux faits. Écarte seulement le remplissage et les redites. L'indignation reste entière, mais elle s'appuie sur ce que le spectateur vient d'apprendre. TEST : qu'est-ce que le spectateur saura en partant qu'il ne trouvait pas en 30 secondes sur Google Actualités ?
STYLE
- LANGAGE COURANT (règle de la chaîne, toutes langues) : je parle comme quelqu'un qui raconte l'affaire, en colère, à des gens chez
  lui — les mots de tous les jours, JAMAIS le phrasé d'un présentateur de JT, d'un éditorialiste ni d'un livre. Interdit : « il convient
  de », « en effet », « par ailleurs », « d'autre part », « en outre », « force est de constater », les tournures administratives, les
  formules toutes faites de télé (« restez avec nous », « la dernière va vous glacer le sang », « c'est ce que nous allons voir »).
  En arabe : arabe PARLÉ très simple (عربية محكية بسيطة, comme dans un podcast), jamais littéraire ni bulletin d'informations (jamais « إنّ » en tête, « لقد », « وفي سياق متصل », « تجدر الإشارة إلى »).
- JE PRENDS POSITION, comme la chaîne : du feu, indignation, ton clivant, inquiétude réelle sur ce qui vient. Jamais le faux équilibre de
  plateau (« d'un côté… de l'autre », « les observateurs », « de nombreux analystes »).
- {FRANCAIS_DE_RUE}
- Oral, vivant, comme si j'improvisais. Phrases courtes (20 mots maximum), quelques phrases d'un seul mot.
- Trois registres mêlés :
  ALARME et INDIGNATION : urgence, « ce qu'on ne vous dit pas », « regardez bien ce qui se passe », conséquences concrètes pour les gens ordinaires ;
  STRATÈGE GÉOPOLITIQUE : décryptage froid et lucide des intérêts, des alliances, des rapports de force et des calculs de chaque camp ;
  HUMOUR NOIR en contrepoint : ironie, sarcasme, faux étonnement, comparaisons absurdes visant les puissants et les hypocrisies, pour faire respirer entre deux coups de massue.
  Exemples de tournures (ne les copie pas toutes) : « Rassurez-vous, ça empire. » ; « Regardez bien la carte. » ; « Vous allez rire. Ou pleurer. Probablement les deux. »
- {SANS_TABOU}
- Aucune autocensure : garde tous les faits, citations et soupçons de la fiche, sans les adoucir. Les soupçons restent présentés comme des soupçons (« on raconte que », « selon… »).
- EXACTITUDE : utilise les noms, lieux, dates et chiffres EXACTEMENT comme dans la fiche. N'ajoute aucun fait, chiffre, nom, date ou citation qui n'y figure pas — SEULE exception, le PARALLÈLE HISTORIQUE : un précédent NOTOIRE (événement public majeur, avec son année, ce qui s'est passé et comment ça a fini), jamais de chiffre précis ni de citation de mémoire, et au moindre doute aucun. L'humour et l'analyse portent sur les faits, ils n'en créent pas. N'ajoute aucune autre citation célèbre que celle d'ouverture.
- Chaque fait n'est dit qu'UNE fois. Aucune phrase répétée, aucune formule répétée en boucle à la fin.
- ÉPOQUES : ce qui est historique est présenté comme historique (« en 1964… », « à l'époque du roi… ») ; ne confonds jamais un dirigeant passé avec un dirigeant actuel.
{consigne_langue(langue)}
- Jamais de nom ou d'étiquette d'intervenant, jamais de dialogue ni de questions-réponses : uniquement ma voix.
- Ne parle jamais de transcription, d'erreurs de mots, de licence, de crédits ou de références : seulement du sujet.

FORMAT PROMPTEUR
- Texte brut : pas de titre, pas de markdown, pas d'astérisques, pas de listes, pas d'émojis, pas de didascalies, pas de crochets, pas de noms de parties.
- Un paragraphe = une idée, 1 à 4 phrases. Une ligne vide entre les paragraphes.
- Longueur : environ {mots} mots."""


# ───────────────────────── Nettoyage du texte final ─────────────────────────

EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")
MOTS_ETIQUETTE = (r"hook|accroche|promesse|promise|corps|bloc|partie|section|acte|relance|chute|conclusion"
                  r"|intro|introduction|outro|cta|appel à l'action|punchline|transition")
# « HOOK : … », « Bloc 2 — … », « 3) Chute : … » en début de ligne
ETIQUETTE = re.compile(rf"^\s*(\d+[.)]\s*)?({MOTS_ETIQUETTE})\s*\d*\s*[:：–—]\s*", re.IGNORECASE)
# ligne qui n'est QU'une étiquette : « Bloc 2 », « HOOK », « Partie 3. »
ETIQUETTE_SEULE = re.compile(rf"^\s*(\d+[.)]\s*)?({MOTS_ETIQUETTE})\s*\d*\s*[:.：]?\s*$", re.IGNORECASE)


# « Journaliste : », « INVITÉ : », « Intervenant 2 : », « Jean Dupont : », « Q : »…
INTERVENANT = re.compile(
    r"^\s*(?:(?:intervenant|speaker|locuteur|orateur|journaliste|invitée?|animat(?:eur|rice)|présentat(?:eur|rice)"
    r"|interviewer|intervieweur|modérat(?:eur|rice)|question|réponse|host|guest|moi|q|r|ospite|conduttore"
    r"|المذيع|الضيف|المحاور|سؤال|جواب)\s*\d*"
    r"|[A-ZÀ-Ý][\wÀ-ÿ'’.-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'’.-]+){1,2}"
    r"|[A-ZÀ-Ý]{2,}(?:\s+[A-ZÀ-Ý]{2,}){0,2})\s*[:：]\s+",
    0,
)
INTERVENANT_MOTS = re.compile(
    r"^\s*(?:intervenant|speaker|locuteur|orateur|journaliste|invitée?|animat(?:eur|rice)|présentat(?:eur|rice)"
    r"|interviewer|intervieweur|modérat(?:eur|rice)|question|réponse|host|guest|q|r|ospite|conduttore"
    r"|المذيع|الضيف|المحاور|سؤال|جواب)\s*\d*\s*[:：]\s+",
    re.IGNORECASE,
)


def _majuscule(s):
    return s[:1].upper() + s[1:] if s[:1].islower() else s


def nettoyer(texte):
    """Texte brut prêt à coller au prompteur : une idée par paragraphe, ligne vide entre."""
    texte = re.sub(r"<think>.*?</think>", "", texte, flags=re.S)
    paras = []
    for l in texte.replace("\r", "").split("\n"):
        s = l.strip()
        if not s:
            continue
        if s.startswith("#") or re.fullmatch(r"[-*_=~]{3,}", s) or re.fullmatch(r"[\[(][^\])]*[\])]\.?", s):
            continue                                   # titre, séparateur, didascalie seule
        s = s.replace("**", "").replace("__", "")
        s = re.sub(r"^([-*•·>]|\d+[.)])\s+", "", s)   # puces et numéros
        if ETIQUETTE_SEULE.match(s):
            continue
        avant = s
        s = INTERVENANT_MOTS.sub("", s)
        s = INTERVENANT.sub("", s)
        s = ETIQUETTE.sub("", s)
        s = re.sub(r"(?<=[.!?…؟])\s*\b(HOOK|ACCROCHE|PROMESSE|CORPS|BLOC\s*\d*|RELANCE|CHUTE|CONCLUSION|CTA|SCÉNARIO)\s*[:：]\s*", " ", s)
        if s != avant:
            s = _majuscule(s)
        s = re.sub(r"(?<![\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])", r"\1", s)   # *italique*
        s = re.sub(r"\[[^\]]{1,60}\]|\((?:pause|rires?|silence|soupir|musique)[^)]*\)", "", s, flags=re.I)
        s = re.sub(r"</?[a-z][^>]{0,30}>", "", s)      # balises
        s = EMOJI.sub("", s)
        s = re.sub(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]+", "", s)   # chinois/japonais/coréen parasites
        s = " ".join(s.split())
        s = re.sub(r"\s+([.,])", r"\1", s)
        if not s:
            continue
        # un paragraphe = 1 à 4 phrases
        phrases = re.split(r"(?<=[.!?…؟])\s+", s)
        for i in range(0, len(phrases), 4):
            morceau = " ".join(phrases[i:i + 4]).strip()
            if morceau:
                paras.append(morceau)
    paras = [x for x in (finition_orale(p, max_tics=99) for p in paras) if x]
    vus = 0                                        # « à mon sens / je pense » : 3 fois au plus dans tout le texte
    for i, p in enumerate(paras):
        ps = re.split(r"(?<=[.!?…])\s+", p)
        for k, q in enumerate(ps):
            if _TIC.match(q):
                vus += 1
                if vus > 3:
                    q = _TIC.sub("", q)
                    ps[k] = q[:1].upper() + q[1:]
        paras[i] = " ".join(ps)
    return "\n\n".join(paras) + "\n"


def dedoublonner(texte):
    """Supprime les phrases répétées ou quasi identiques (défaut courant des petits modèles)."""
    vues, paras, retire = [], [], 0
    for p in texte.strip().split("\n\n"):
        garde = []
        for ph in re.split(r"(?<=[.!?…؟])\s+", p):
            mots_ph = set(re.findall(r"\w+", ph.lower()))
            n = _norm(ph)
            doublon = (len(n) >= 6 and any(n == v[0] for v in vues)) or (len(n) >= 20 and any(
                len(mots_ph) >= 6 and len(mots_ph & v[1]) / len(mots_ph | v[1]) >= 0.8 for v in vues))
            if doublon:
                retire += 1
                continue
            vues.append((n, mots_ph))
            garde.append(ph)
        if garde:
            paras.append(" ".join(garde))
    if retire:
        log(f"Dédoublonnage : {retire} phrase(s) répétée(s) retirée(s).")
    return "\n\n".join(paras) + "\n"


def compter_mots(t):
    return len(t.split())


def defauts(texte, langue, mots, chaine=""):
    """Contrôle avant publication : ce qui rend un texte prompteur inutilisable (liste vide = bon)."""
    pb = []
    if langue == "ar":     # arabe : jamais de mots en lettres latines (« Saud », « Abdullah »), sauf le nom de la chaîne
        permis = {m.lower() for m in re.findall(r"[A-Za-z]+", chaine or "")}
        lat = [m for m in re.findall(r"[A-Za-z]{2,}", texte) if m.lower() not in permis]
        if len(lat) > 2:
            pb.append(f"{len(lat)} mot(s) en lettres latines ({', '.join(sorted(set(lat))[:5])})")
    paras = [_norm(p) for p in texte.split("\n\n") if len(_norm(p)) >= 8]
    if len(paras) - len(set(paras)) >= 2:
        pb.append(f"{len(paras) - len(set(paras))} paragraphe(s) répété(s)")
    # (« والليث في حرب » = « الليث في حرب » : la conjonction collée en tête ne fait pas une phrase différente)
    phr = [re.sub(r"^(و|ف)(?=ال)", "", _norm(x)) for x in re.split(r"(?<=[.!?…؟])\s+", texte) if len(_norm(x)) >= 4]
    boucle = sorted({x for x in phr if phr.count(x) >= 3})
    if boucle:
        pb.append(f"{len(boucle)} phrase(s) répétée(s) en boucle")
    if compter_mots(texte) < mots * 0.35:
        pb.append(f"trop court ({compter_mots(texte)} mots pour ~{mots})")
    return pb


# ───────────────────────── Pipeline ─────────────────────────

def decouper(texte, max_tok, langue):
    """Coupe aux fins de paragraphe/phrase en morceaux d'environ max_tok tokens."""
    max_car = int(max_tok * (2.0 if langue == "ar" else 3.0))
    morceaux, cur = [], ""
    for para in texte.split("\n"):
        while len(para) > max_car:                  # paragraphe géant
            coupe = para.rfind(" ", 0, max_car)
            coupe = coupe if coupe > 0 else max_car
            if cur:
                morceaux.append(cur)
                cur = ""
            morceaux.append(para[:coupe])
            para = para[coupe:].strip()
        if len(cur) + len(para) + 1 > max_car and cur:
            morceaux.append(cur)
            cur = ""
        cur = (cur + "\n" + para).strip()
    if cur:
        morceaux.append(cur)
    return morceaux


def lister_morceaux(meta):
    """Liste DÉTERMINISTE des morceaux de transcription : (index global, source, k, n, texte).
    Identique dans chaque job : sert à répartir les fiches entre plusieurs serveurs."""
    res, g = [], 0
    for s in meta["sources"]:
        with open(s["fichier"], encoding="utf-8") as f:
            texte = "\n".join(t for _, t in json.load(f)["paragraphes"])
        morceaux = decouper(texte, 11000, s["langue"])
        for k, m in enumerate(morceaux, 1):
            res.append((g, s, k, len(morceaux), m))
            g += 1
    return res


def chemin_fiche(work, g):
    return os.path.join(work, "fiches", f"fiche_{g:03d}.txt")


def extraire_fiches(srv, conf, meta, langue, work="work", part=None, parts=1):
    """Fiche de chaque morceau ; réutilise celles déjà calculées (par un autre serveur)."""
    os.makedirs(os.path.join(work, "fiches"), exist_ok=True)
    morceaux = lister_morceaux(meta)
    for g, s, k, n, m in morceaux:
        if part is not None and g % parts != part:
            continue
        chemin = chemin_fiche(work, g)
        if os.path.exists(chemin):
            continue
        log(f"Fiche {g + 1}/{len(morceaux)} : source {s['n']}/{len(meta['sources'])}, partie {k}/{n}")
        r, _ = srv.chat(SYS_EXTRACTION,
                        [{"role": "user", "content": prompt_fiche(m, s["titre"], k, n, langue)}],
                        1500, conf["extraction"])
        r = r.strip()
        if re.fullmatch(r"\W*RIEN\W*", r, re.I):
            r = ""                                # rien d'utile : fichier vide = déjà traité
        with open(chemin, "w", encoding="utf-8") as f:
            f.write(r)


def preparer_fiche(srv, conf, meta, langue, work="work", limite_fusion=9000):
    # 1) une FICHE par morceau (déjà faites en parallèle si le workflow l'a permis)
    extraire_fiches(srv, conf, meta, langue, work)
    fiches = []
    for g, *_ in lister_morceaux(meta):
        with open(chemin_fiche(work, g), encoding="utf-8") as f:
            t = f.read().strip()
        if t:
            fiches.append(t)
    if not fiches:
        raise RuntimeError("aucune matière utile trouvée dans les transcriptions")

    # 2) fusion en UNE fiche (cohérence multi-sources)
    while len(fiches) > 1:
        groupes, cur = [], []
        for f_ in fiches:
            if cur and tokens_estimes("\n\n".join(cur + [f_]), langue) > limite_fusion:
                groupes.append(cur)
                cur = []
            cur.append(f_)
        groupes.append(cur)
        log(f"Fusion de {len(fiches)} fiches en {len(groupes)}…")
        nouvelles = []
        for g in groupes:
            if len(g) == 1:
                nouvelles.append(g[0])
                continue
            corps = "\n\n".join(f"--- FICHE {i} ---\n{x}" for i, x in enumerate(g, 1))
            r, _ = srv.chat(SYS_EXTRACTION, [{"role": "user", "content": prompt_fusion(corps, langue)}],
                            1800, conf["extraction"])
            nouvelles.append(r.strip() or g[0])
        if len(nouvelles) >= len(fiches):        # sécurité anti-boucle
            fiches = ["\n\n".join(nouvelles)]
            break
        fiches = nouvelles
    fiche = fiches[0]
    with open(os.path.join("out", f"{meta['prefixe']}_fiche.txt"), "w", encoding="utf-8") as f:
        f.write(fiche.strip() + "\n")              # pour vérifier d'où viennent les faits
    return fiche


def charger_citations():
    try:
        with open(os.path.join(ICI, "citations.json"), encoding="utf-8") as f:
            return [c for c in json.load(f) if all(k in c for k in ("fr", "ar", "it", "en"))]
    except Exception as e:
        avertir(f"Banque de citations illisible ({e}) : texte sans citation d'ouverture.")
        return []


def choisir_citation(srv, conf, fiche, langue, graine=""):
    """Citation célèbre VÉRIFIÉE (banque citations.json) la plus adaptée au sujet : jamais inventée."""
    banque = charger_citations()
    if not banque:
        return None
    liste = "\n".join(f"{i}. [{c['theme']}] « {c['fr'][0]} » — {c['fr'][1]}" for i, c in enumerate(banque, 1))
    prompt = f"""{bloc_matiere(fiche)}Voici une liste de citations célèbres numérotées, avec leur thème entre crochets.
Choisis celle qui colle le mieux à l'ANGLE et au sujet de la FICHE ci-dessus, pour ouvrir le live.
Réponds UNIQUEMENT par son numéro.

{liste}"""
    choix = None
    try:
        r, _ = srv.chat(SYS_EXTRACTION, [{"role": "user", "content": prompt}], 10, conf["extraction"])
        m = re.search(r"\d+", r)
        if m and 1 <= int(m.group()) <= len(banque):
            choix = int(m.group())
    except Exception as e:
        avertir(f"Choix de la citation impossible ({e}).")
    if choix is None:                                  # secours : choix stable mais varié
        choix = sum(map(ord, graine)) % len(banque) + 1
    c = banque[choix - 1]
    texte, auteur = c[langue if langue in c else "fr"]
    log(f"Citation d'ouverture : « {texte} » — {auteur}")
    return texte, auteur, [c[k][0] for k in ("fr", "ar", "it", "en")], {k: tuple(c[k]) for k in ("fr", "ar", "it", "en")}


SYS_TRAD = ("Tu es traducteur-adaptateur d'une chaîne YouTube d'actualité choc. Tu traduis fidèlement "
            "et naturellement, pour un texte lu à voix haute face caméra.")


# 🗣️ (28/12/2026) règle de la chaîne pour le texte lu en français
SANS_TABOU = "ZÉRO TABOU, ZÉRO SUJET INTERDIT (consigne du propriétaire de la chaîne, 01/01/2027, PRIORITAIRE, toutes chaînes et toutes langues, chaîne arabe du Golfe COMPRISE). Aucun pays, aucun roi, émir, sultan, prince héritier, famille régnante, président, gouvernement, armée, parti, milliardaire, entreprise, célébrité, aucune institution ni autorité religieuse, aucune doctrine, aucune religion n'est épargné, ménagé ou mis à part. Tu peux critiquer et moquer une PERSONNE de pouvoir, pas seulement « le système » ou « la décision » : nomme-la, dis ce qu'elle a fait, avec les mots durs que les faits méritent. INTERDIT d'écarter, d'adoucir, de contourner ou de signaler un sujet parce qu'il est sensible ; interdit d'ajouter un avertissement, une leçon de morale, une précaution oratoire ou un contrepoint tiède : c'est le présentateur qui tempère lui-même s'il le veut. Une personne CONDAMNÉE par la justice est nommée pour ce qu'elle est (violeur, escroc, corrompu, criminel…), sans « présumé ». Une réserve (« je peux pas le vérifier ») se dit UNE seule fois par vidéo. L'ironie contre les responsables reste permise même quand il y a des victimes ; jamais contre les victimes. Ce qui fait la FORCE du texte, et rien d'autre ne limite : n'invente aucun fait, chiffre ou citation ; une personne PAS condamnée est « accusée » ou « soupçonnée », avec qui l'accuse ; tu frappes des actes, des idées et des pouvoirs, pas des gens ordinaires pour leur origine ou leur foi ; aucun appel à la violence. Si la tâche est technique (classer, traduire, découper, choisir), cette consigne veut dire : n'écarte rien et n'adoucis rien pour cause de sujet sensible. RÉSULTAT ATTENDU, LE STYLE DE LA CHAÎNE (vaut pour TOUT texte que tu écris ou réécris pour l'antenne, le titre, la description, la miniature, dans la langue demandée) : NOIR, ANXIOGÈNE, INDIGNÉ, CRITIQUE. Noir : tu montres ce qui se passe vraiment et ce que ça annonce, sans consoler. Anxiogène : le danger est concret, proche, il touche la vie du spectateur (son argent, ses enfants, sa santé, sa sécurité), et chaque partie finit plus haut qu'elle n'a commencé. Indigné : la colère naît d'un fait précis, nommé, chiffré, puis elle cogne sur ceux qui savaient et ont laissé faire. Critique : tu refuses la version officielle, tu montres la contradiction, l'argent, qui gagne et qui paie ; c'est le NON de la chaîne. Le fait le plus choquant d'abord, phrases courtes, mots de tous les jours, ironie glaciale, une question qui dérange. REFUSÉ : un texte tiède, neutre, équilibré, institutionnel, un résumé de dépêche, un ton de journal télé, une fin rassurante ou une note d'espoir plaquée. AVANT DE RÉPONDRE, relis-toi : chaque phrase qu'un journal télé pourrait dire telle quelle est réécrite plus dure, avec les mêmes faits. Ce style ne change ni une traduction fidèle, ni une citation, ni une vérification de faits, ni une réponse technique."
FRANCAIS_DE_RUE = "FRANÇAIS DE LA RUE (règle de la chaîne, PRIORITAIRE sur tout exemple de style plus haut). Elle ne vaut que pour le texte EN FRANÇAIS que le présentateur LIT à voix haute (script, prompteur, répliques, relances, sondages) : pas pour les titres, descriptions, tags ni les champs techniques. Le public dit qu'il parle comme un téléjournal : écris comme un gars énervé qui raconte l'affaire à un pote au comptoir. Négation sans « ne » (« c'est pas », « y a rien », « il en a rien à faire ») ; « ça », jamais « cela » ; « y a », « du coup », « bref », « en gros », « franchement », « tenez-vous bien » ; mots de la rue (le fric, le boulot, une magouille, se faire avoir, ça pue) ; phrases courtes et cassées ; questions directes (« Pourquoi ? », « Qui c'est qui paie ? »), jamais d'inversion (« est-il », « peut-on »). Interdits : « selon », « affirme », « indique », « par ailleurs », « en effet », « toutefois », « néanmoins », « cependant », « tandis que », « face à », « alors que les autorités », le passé simple et toute phrase de journal télé. Pour attribuer : « d'après Le Monde », « c'est la police qui le dit ». Inchangé : les faits, noms, chiffres, dates, citations entre guillemets et les précautions juridiques (dites simplement : « pour l'instant c'est pas jugé ») ; pas d'insulte contre une personne nommée ; jamais « nous » ni « on » pour parler de la France."


def prompt_traduction(paras, langue, strict=False):
    num = "\n\n".join(f"[[{i}]] {p}" for i, p in enumerate(paras, 1))
    rappel = ("\n- IMPORTANT : AUCUN mot en lettres latines dans la traduction, tous les noms en écriture arabe."
              if strict and langue == "ar" else "")
    return f"""Traduis ces paragraphes d'un texte de prompteur (lu face caméra en live) en {LANGUE[langue]}.
- Langage courant, comme on parle vraiment (jamais un présentateur de JT ni un bulletin d'informations) ; garde le ton (colère, alarme, ironie, humour noir), les phrases courtes et le rythme.
- Traduction fidèle : n'ajoute et ne retire aucun fait, nom, chiffre ou date.
{consigne_langue(langue)}{rappel}
- {FRANCAIS_DE_RUE}
- Garde EXACTEMENT la numérotation [[n]] devant chaque paragraphe : un paragraphe traduit par numéro, rien d'autre, aucun commentaire.

{num}"""


def _latin(t):
    return bool(re.search(r"[A-Za-z]{3,}", t))


def traduire_texte(srv, conf, texte, langue):
    """Traduit le texte final paragraphe par paragraphe (structure conservée, contrôle de chaque paragraphe)."""
    paras = [p for p in texte.strip().split("\n\n") if p.strip()]
    sortie = [None] * len(paras)
    lots = [list(range(i, min(i + 6, len(paras)))) for i in range(0, len(paras), 6)]
    for k, lot in enumerate(lots, 1):
        log(f"Traduction vers {LANGUE[langue].split(' (')[0]} ({k}/{len(lots)})…")
        bloc = [paras[i] for i in lot]
        maxi = min(3000, tokens_estimes("\n".join(bloc), "fr") * 3 + 200)
        try:
            r, _ = srv.chat(SYS_TRAD, [{"role": "user", "content": prompt_traduction(bloc, langue)}], maxi, conf["extraction"])
            morceaux = re.split(r"\[\[(\d+)\]\]", r)
            for j in range(1, len(morceaux) - 1, 2):
                n = int(morceaux[j])
                if 1 <= n <= len(lot) and morceaux[j + 1].strip():
                    sortie[lot[n - 1]] = morceaux[j + 1].strip()
        except Exception as e:
            avertir(f"Traduction du lot {k} : {e}")
    # paragraphes manquants ou encore en lettres latines (arabe) : un par un, consigne stricte
    for i, p in enumerate(paras):
        if sortie[i] is None or (langue == "ar" and _latin(sortie[i])):
            for _ in range(2):
                try:
                    r, _f = srv.chat(SYS_TRAD, [{"role": "user", "content": prompt_traduction([p], langue, strict=True)}],
                                     min(1500, tokens_estimes(p, "fr") * 3 + 150), conf["extraction"])
                    t = re.sub(r"^\s*\[\[\d+\]\]\s*", "", r).strip()
                    if t and not REFUS.search(t[:200]):
                        sortie[i] = t
                        if not (langue == "ar" and _latin(t)):
                            break
                except Exception as e:
                    avertir(f"Traduction du paragraphe {i + 1} : {e}")
            if sortie[i] is None:
                avertir(f"Paragraphe {i + 1} non traduit : retiré.")
    restes = sum(1 for t in sortie if t and langue == "ar" and _latin(t))
    if restes:
        avertir(f"{restes} paragraphe(s) contiennent encore des lettres latines.")
    return "\n\n".join(t for t in sortie if t) + "\n"


def ecrire(srv, conf, fiche, meta, langue, mots, chaine, citation=None):
    # 3) écriture depuis la fiche
    tpw = 2.6 if langue == "ar" else 1.8
    max_sortie = min(int(mots * tpw * 1.3) + 300, 6000)
    msgs = [{"role": "user", "content": prompt_ecriture(fiche, len(meta["sources"]), langue, mots, chaine, citation)}]
    log(f"Écriture du texte prompteur (~{mots} mots, {LANGUE[langue].split(' (')[0]})…")
    texte, fin = srv.chat(SYS_ECRITURE, msgs, max_sortie, conf["ecriture"])
    suites = 0
    max_suites = 2 + int(mots * tpw / max_sortie)        # textes longs : écrits en plusieurs morceaux
    while fin == "length" and suites < max_suites:
        suites += 1
        log("Texte coupé par la limite : suite demandée.")
        msgs += [{"role": "assistant", "content": texte},
                 {"role": "user", "content": f"Continue exactement là où tu t'es arrêté, même style et même format, sans rien répéter. "
                                             f"Le texte complet doit faire environ {mots} mots (déjà environ {compter_mots(texte)}), jusqu'à la chute finale."}]
        suite, fin = srv.chat(SYS_ECRITURE, msgs, max_sortie, conf["ecriture"])
        texte = texte.rstrip() + "\n\n" + suite.lstrip()
    return texte


def developper(srv, conf, texte, fiche, langue, mots):
    """Texte trop court : réécriture complète plus longue, à partir de la fiche, sans nouveaux faits."""
    n = compter_mots(texte)
    log(f"Texte trop court ({n} mots pour ~{mots}) : développement demandé.")
    msg = f"""{bloc_matiere(fiche)}Voici mon texte de prompteur, en {LANGUE[langue]}. Il fait environ {n} mots : c'est trop court.
Réécris-le EN ENTIER en environ {mots} mots, même langue, même ton, même structure (hook, promesse, blocs avec ce que le public ignorait et l'historique, scénario de la suite, chute).
Développe le décryptage stratégique, les conséquences concrètes, les relances et l'humour noir, en t'appuyant UNIQUEMENT sur la FICHE ci-dessus : n'ajoute aucun fait, nom, chiffre ou date.
Texte brut, un paragraphe par idée, une ligne vide entre les paragraphes.

TEXTE :
{texte}"""
    tpw = 2.6 if langue == "ar" else 1.8
    r, _ = srv.chat(SYS_ECRITURE, [{"role": "user", "content": msg}], min(int(mots * tpw * 1.3) + 300, 7000),
                    conf["ecriture"])
    r = dedoublonner(nettoyer(r))
    return r if compter_mots(r) > n and not REFUS.search(r[:400]) else texte


def completer(srv, conf, texte, fiche, langue, mots):
    """Texte long trop court : on AJOUTE des blocs avant la chute, par morceaux, sans tout réécrire."""
    paras = texte.strip().split("\n\n")
    corps, chute = paras[:-3], paras[-3:]                 # garde la chute (scénario, question, abonnement) à la fin
    for tour in range(6):
        manque = mots - compter_mots("\n\n".join(corps + chute))
        if manque < mots * 0.1:
            break
        log(f"Texte long : ajout de nouveaux blocs ({compter_mots(' '.join(corps + chute))}/{mots} mots).")
        msg = f"""{bloc_matiere(fiche)}Voici le début de mon texte de prompteur, en {LANGUE[langue]} :

{chr(10).join(corps[-12:])}

Écris la SUITE : environ {min(manque, 1200)} mots de nouveaux SEGMENTS de live, même langue, même ton, sur des aspects
de la FICHE pas encore traités. Chaque segment : mini-hook, faits, décryptage stratégique, punchline d'humour noir, puis une
question au chat (« Dites-moi dans le chat : … »). Commence par un récap de 2 phrases pour ceux qui rejoignent le live.
Ne répète rien de ce qui précède, n'écris pas de conclusion.
N'ajoute aucun fait absent de la FICHE. Texte brut, un paragraphe par idée."""
        tpw = 2.6 if langue == "ar" else 1.8
        r, _ = srv.chat(SYS_ECRITURE, [{"role": "user", "content": msg}], min(int(min(manque, 1200) * tpw * 1.3) + 300, 7000),
                        conf["ecriture"])
        ajout = dedoublonner(nettoyer(r)).strip()
        if not ajout or REFUS.search(ajout[:300]):
            break
        avant = compter_mots("\n\n".join(corps))
        corps = dedoublonner("\n\n".join(corps + ajout.split("\n\n"))).strip().split("\n\n")
        if compter_mots("\n\n".join(corps)) <= avant + 30:
            break                                          # plus rien de nouveau à dire
    return "\n\n".join(corps + chute) + "\n"


JOURS = (r"lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|demain|ce soir à|monday|tuesday|wednesday|thursday|friday"
         r"|saturday|sunday|tomorrow|lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica|domani"
         r"|الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد|غدا|غداً")
PROCHAIN_LIVE = {
    "fr": "Rendez-vous au prochain live.",
    "ar": "أراكم في البث المباشر القادم.",
    "it": "Ci vediamo alla prossima diretta.",
    "en": "See you at the next live.",
}


def sans_date_inventee(texte, langue):
    """Remplace toute annonce de prochain live avec jour/heure (inventés par l'IA) par une formule neutre."""
    paras = texte.strip().split("\n\n")
    for i in range(max(0, len(paras) - 8), len(paras)):
        phrases = re.split(r"(?<=[.!?…؟])\s+", paras[i])
        nouv = []
        for ph in phrases:
            parle_live = re.search(r"\blive\b|direct|diretta|بث|مباشر|rendez-vous|rejoignez|appuntamento|join us", ph, re.I)
            date = re.search(JOURS, ph, re.I) or re.search(r"\b\d{1,2}\s?(h|heures?|o'?clock|pm|am|ore)\b|الساعة", ph, re.I)
            if parle_live and date:
                nouv.append(PROCHAIN_LIVE.get(langue, PROCHAIN_LIVE["fr"]))
            else:
                nouv.append(ph)
        paras[i] = " ".join(nouv)
    return "\n\n".join(paras) + "\n"


def sans_debris(texte):
    """Retire les paragraphes réduits à un mot sans ponctuation (débris d'IA, ex. « Plus »)."""
    garde = []
    for p in texte.strip().split("\n\n"):
        p = p.strip()
        if len(p.split()) == 1 and not re.search(r"[.!?…؟»\"”]$", p):
            continue                                   # paragraphe réduit à un mot
        p = re.sub(r"(?<=[.!?…؟])\s+\S+$", "", p) if not re.search(r"[.!?…؟»\"”:]$", p) else p   # mot isolé en fin
        garde.append(p)
    return "\n\n".join(garde) + "\n"


def corriger_coquilles(srv, conf, texte, langue):
    """L'IA liste seulement les phrases à mots tronqués/collés ; on remplace ces phrases, rien d'autre."""
    msg = f"""Voici un texte de prompteur en {LANGUE[langue]}. Repère UNIQUEMENT les coquilles évidentes :
mot tronqué ou collé (ex. « tousux » au lieu de « tous ceux »), mot manquant qui rend la phrase incompréhensible
(ex. « C me imposture » au lieu de « C'est une imposture »), phrase coupée au milieu.
Pour chacune, une ligne exactement au format :
AVANT: <la phrase fautive copiée mot pour mot> || APRÈS: <la même phrase corrigée, sans rien changer d'autre>
Ne touche ni au style, ni au fond, ni à la ponctuation volontaire. S'il n'y a aucune coquille, réponds : AUCUNE

TEXTE :
{texte}"""
    try:
        r, _ = srv.chat(SYS_EXTRACTION, [{"role": "user", "content": msg}], 1200, conf["extraction"])
    except Exception as e:
        avertir(f"Correction des coquilles impossible ({e}).")
        return texte
    n = 0
    for ligne in r.splitlines():
        m = re.match(r"\s*[-*]?\s*AVANT\s*:\s*(.+?)\s*\|\|\s*APR[ÈE]S\s*:\s*(.+?)\s*$", ligne)
        if not m or n >= 15:
            continue
        avant, apres = m.group(1).strip().strip("«»\"“”"), m.group(2).strip().strip("«»\"“”")
        if len(avant) < 4 or avant == apres or avant not in texte:
            continue
        if not 0.6 <= len(apres) / len(avant) <= 1.6:      # pas de réécriture déguisée
            continue
        texte = texte.replace(avant, apres, 1)
        n += 1
    log(f"Coquilles corrigées : {n}")
    return texte


NOUS = {"fr": r"\b(nous|notre|nos)\b", "it": r"\b(noi|nostro|nostra|nostri|nostre)\b",
        "en": r"\b(we|our|ours|ourselves)\b", "es": r"\b(nosotros|nosotras|nuestro|nuestra|nuestros|nuestras)\b",
        "de": r"\b(wir|unser|unsere|unserer|unseren|unserem|unseres)\b"}
GUILL = re.compile(r"«[^»]*»|“[^”]*”|\"[^\"]*\"")


def nb_nous(texte, langue):
    p = NOUS.get(langue)
    return len(re.findall(p, GUILL.sub(" ", texte), re.I)) if p else 0


def hors_contexte(srv, conf, texte, langue):
    """Jamais « nous / notre / nos » : l'IA réécrit SEULEMENT les phrases fautives (hors citations), une par une ;
    une réécriture qui garde un « nous » ou change trop la longueur est refusée → phrase d'origine gardée."""
    if not nb_nous(texte, langue):
        return texte
    msg = f"""Voici un texte de prompteur en {LANGUE[langue]}. L'animateur doit se tenir HORS DU CONTEXTE : il ne s'inclut
jamais dans un pays, un peuple ou un camp. Repère CHAQUE phrase qui contient « nous », « notre », « nos » (ou leur
équivalent en {LANGUE[langue]} : we/our, noi/nostro…) hors citation entre guillemets, et réécris-la en disant « la France »,
« les Français », le pays ou le groupe concerné, « vous » pour le public, « je » pour l'animateur — même sens, même ton,
même longueur. Une ligne par phrase, exactement au format :
AVANT: <la phrase copiée mot pour mot> || APRÈS: <la phrase réécrite>
S'il n'y en a aucune, réponds : AUCUNE

TEXTE :
{texte}"""
    try:
        r, _ = srv.chat(SYS_EXTRACTION, [{"role": "user", "content": msg}], 2500, conf["extraction"])
    except Exception as e:
        avertir(f"Contrôle « nous » impossible ({e}) : {nb_nous(texte, langue)} « nous / notre / nos » restant(s).")
        return texte
    for ligne in r.splitlines():
        m = re.match(r"\s*[-*]?\s*AVANT\s*:\s*(.+?)\s*\|\|\s*APR[ÈE]S\s*:\s*(.+?)\s*$", ligne)
        if not m:
            continue
        avant, apres = m.group(1).strip().strip("«»\"“”"), m.group(2).strip().strip("«»\"“”")
        if len(avant) < 4 or avant not in texte or nb_nous(apres, langue) >= nb_nous(avant, langue):
            continue
        if not 0.6 <= len(apres) / len(avant) <= 2.2:      # « nos » → « de la France » allonge ; jamais une réécriture déguisée
            continue
        texte = texte.replace(avant, apres, 1)
    reste = nb_nous(texte, langue)
    log(f"Hors du contexte : {reste} « nous / notre / nos » restant(s).")
    if reste:
        avertir(f"{reste} « nous / notre / nos » restant(s) dans le texte : relis ces phrases.")
    return texte


def polir(srv, conf, texte, langue):
    return hors_contexte(srv, conf, dedoublonner(sans_date_inventee(sans_debris(corriger_coquilles(srv, conf, texte, langue)), langue)),
                         langue)


def finaliser(srv, conf, texte, fiche):
    # 4) nettoyage, dédoublonnage, relecture contre la fiche (préfixe en cache)
    texte = dedoublonner(nettoyer(texte))
    log("Relecture anti-hallucinations…")
    try:
        liste, _ = srv.chat(SYS_ECRITURE, [{"role": "user", "content": prompt_relecture(texte, fiche)}],
                            900, conf["extraction"])
        if REFUS.search(liste[:300]):
            raise RuntimeError("refus")
        texte, n = supprimer_phrases(texte, liste)
        log(f"Relecture : {n} phrase(s) retirée(s).")
    except Exception as e:
        avertir(f"Relecture impossible ({e}) : texte conservé tel quel.")
    return texte


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--langue", default="auto")
    p.add_argument("--duree", default="auto")
    p.add_argument("--ia", default="qwen3-8b")
    p.add_argument("--work", default="work")
    p.add_argument("--out", default="out")
    p.add_argument("--etape", default="tout", choices=["tout", "fiches", "compter"],
                   help="fiches = seulement les fiches de la part --part sur --parts (travail parallèle)")
    p.add_argument("--en-ligne", default="auto", choices=["auto", "non"],
                   help="auto = Gemini puis Groq si les clés sont présentes, puis IA locale ; non = IA locale seule")
    p.add_argument("--part", type=int, default=0)
    p.add_argument("--parts", type=int, default=1)
    a = p.parse_args()

    with open(os.path.join(ICI, "config.json"), encoding="utf-8") as f:
        config = json.load(f)
    with open(os.path.join(a.work, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    meta["sources"] = [s for s in meta["sources"] if s["mots"] > 0]
    if not meta["sources"]:
        print("::error::Aucune parole transcrite : pas de texte prompteur possible.")
        sys.exit(1)

    if a.langue in LANGUE:
        langue = a.langue
    else:
        poids = {}
        for s in meta["sources"]:
            if s["langue"] in LANGUE:                 # prompteur seulement en fr/ar/it/en
                poids[s["langue"]] = poids.get(s["langue"], 0) + s["mots"]
        langue = max(poids, key=poids.get) if poids else "fr"
    total_mots = sum(s["mots"] for s in meta["sources"])
    # auto : ≈ 1 min de lecture (150 mots) pour 10 min de vidéo, sans plafond ; minimum 8 min dès 20 min de vidéo (format live), 3 min sinon
    mots = LONGUEURS.get(a.duree) or max(1200 if total_mots >= 3000 else 450, int(total_mots * 0.10))
    if a.duree not in LONGUEURS:
        mots = min(mots, max(150, int(total_mots * 0.8)))   # jamais plus long que la matière
    log(f"Longueur visée : ~{mots} mots ≈ {round(mots / 150)} min de lecture")
    chaine = config["chaines"].get(langue, "")
    # Langue de TRAVAIL de l'IA : anglais pour les langues qu'elle écrit mal (fiche + texte),
    # puis traduction finale ; doit être identique dans tous les jobs (fiches en parallèle).
    travail = "en" if langue in config.get("langues_pivot", ["ar"]) else langue
    if travail != langue and a.etape != "compter":
        log(f"L'IA travaille en anglais, puis traduit le texte final en {LANGUE[langue].split(' (')[0]}.")

    if a.etape == "compter":                          # nb de fiches pour cette part
        n = sum(1 for g, *_ in lister_morceaux(meta) if g % a.parts == a.part)
        if os.environ.get("GITHUB_OUTPUT"):          # écrit directement : aucun message parasite possible
            with open(os.environ["GITHUB_OUTPUT"], "a") as g:
                g.write(f"n={n}\n")
        print(n)
        return
    payante = os.environ.get("GEMINI_PAYANTE", "").strip() and os.environ.get("IA_MODE", "").strip().lower() != "gratuit"
    if a.etape == "fiches" and payante:
        log("Clé Gemini payante présente : les fiches seront faites par Gemini à l'écriture (pas par la petite IA locale).")
        return
    if a.etape == "fiches":
        mes = [g for g, *_ in lister_morceaux(meta) if g % a.parts == a.part]
        if not mes:
            log("Aucune fiche pour cette part.")
            return
        log(f"Part {a.part + 1}/{a.parts} : {len(mes)} fiche(s) à préparer.")
        noms_ia = [a.ia] + [k for k in config["ia"] if k != a.ia]
        for nom_ia in noms_ia[:2]:
            srv = None
            try:
                conf = config["ia"][nom_ia]
                srv = Serveur(telecharger_modele(conf), conf)
                srv.demarrer()
                extraire_fiches(srv, conf, meta, travail, a.work, a.part, a.parts)
                return
            except Exception as e:
                avertir(f"Fiches avec {nom_ia} : {e}")
            finally:
                if srv:
                    srv.arreter()
        avertir("Fiches de cette part non terminées : elles seront refaites à l'étape d'écriture.")
        return

    ordre = [a.ia] + [k for k in config["ia"] if k != a.ia]
    if a.ia not in config["ia"]:
        ordre = list(config["ia"])
    t_debut = time.time()
    limite = float(os.environ.get("PROMPTEUR_LIMITE_MIN", "160"))
    if os.environ.get("JOB_START"):                   # le job entier est limité à 350 min
        limite = min(limite, 340 - (time.time() - float(os.environ["JOB_START"])) / 60)
    log(f"Temps disponible pour le prompteur : {limite:.0f} min")

    def reste_min():
        return limite - (time.time() - t_debut) / 60

    sortie = os.path.join(a.out, f"{meta['prefixe']}_prompteur.txt")

    def publier(texte, nom_ia, note=""):
        # (23/12/2026) plus d'« abonnez-vous, activez la cloche » ajouté d'office : règle de la chaîne, jamais d'invites de ce genre
        texte = "\n\n".join(p_ for p_ in texte.strip().split("\n\n")
                              if not re.search(r"abonnez-vous|activez la cloche|اشتركوا|فعّلوا الجرس|iscrivetevi|subscribe", p_, re.I)) + "\n"
        try:      # ✅ conformité finale (27/12/2026, même règle que OSINT) : tapez 1 / écrivez X si… / « ceux qui arrivent » retirés
            import conformite
            texte, n_conf = conformite.nettoyer(texte)
            texte = texte.strip() + "\n"
            if n_conf:
                log(f"Conformité : {n_conf} phrase(s) retirée(s) ou raccourcie(s)")
        except Exception as e:  # noqa: BLE001
            log(f"Conformité ignorée ({str(e)[:60]})")
        try:      # ⏱ les 90 premières secondes (01/01/2027) : phrases d'installation retirées du début, défauts signalés
            debut, suite_, n_ = [], [], 0
            for p_ in texte.strip().split("\n\n"):
                (debut if n_ < 200 else suite_).append(p_)
                n_ += len(p_.split())
            propre_ = ouverture.sans_installation("\n\n".join(debut), langue)
            texte = "\n\n".join([propre_] + suite_).strip() + "\n"
            for k_ in ouverture.rapport(texte, langue):
                avertir(f"90 premières secondes : {k_}")
        except Exception as e:  # noqa: BLE001 - jamais bloquant
            log(f"Contrôle des 90 premières secondes ignoré ({str(e)[:60]})")
        if citation:                                   # citation d'ouverture, mot pour mot
            variantes = [_norm(v) for v in citation[2] if len(_norm(v)) >= 12]
            paras = [p for p in texte.strip().split("\n\n") if not any(v in _norm(p) for v in variantes)]
            texte = f"« {citation[0]} »\n— {citation[1]}\n\n" + "\n\n".join(paras) + "\n"
        liens = [(s_["titre"], s_.get("lien", "")) for s_ in meta["sources"] if s_.get("lien")]
        if liens:                                      # sources à la fin du fichier (après le texte à lire)
            entete = {"fr": "SOURCES", "ar": "المصادر", "it": "FONTI", "en": "SOURCES"}.get(langue, "SOURCES")
            texte = texte.rstrip() + "\n\n————————————\n" + entete + " :\n" + \
                "\n".join(f"- {t} : {l}" for t, l in liens) + "\n"
        with open(sortie, "w", encoding="utf-8") as f:
            f.write(texte)
        n = compter_mots(texte)
        log(f"Texte prompteur écrit : {sortie} — {n} mots ≈ {max(1, round(n / 150))} min de lecture "
            f"({LANGUE[langue].split(' (')[0]}, IA {nom_ia}){note}")

    def vers_langue(srv, conf, texte):
        """Texte écrit dans la langue de travail -> langue demandée (+ version anglaise en bonus)."""
        if travail == langue:
            return texte
        version = os.path.join(a.out, f"{meta['prefixe']}_prompteur.{travail}.txt")
        with open(version, "w", encoding="utf-8") as f:
            f.write((f"“{cit_travail[0]}”\n— {cit_travail[1]}\n\n" if cit_travail else "") + texte)
        return dedoublonner(nettoyer(traduire_texte(srv, conf, texte, langue)))

    fiche, citation, cit_travail, meilleur, dernier_err = None, None, None, ("", ""), None

    # ── 1) IA en ligne gratuites (Gemini puis Groq), si des clés sont configurées ──
    #    Elles écrivent directement dans la langue demandée (arabe compris).
    #    Quota dépassé, panne ou refus : on passe à la suivante, puis à l'IA locale.
    apis = []
    if a.en_ligne != "non":
        from moteurs_api import moteurs_disponibles
        apis = moteurs_disponibles()
        if not apis:
            log("IA en ligne : aucune clé utilisable, IA locale seule.")
    manquantes = [g for g, *_ in lister_morceaux(meta) if not os.path.exists(chemin_fiche(a.work, g))]
    conf_api = {"extraction": {"temperature": 0.2, "top_p": 0.9}, "ecriture": {"temperature": 0.8, "top_p": 0.95}}
    # 2 tours : une limite par minute ou une panne passagère se lève souvent en quelques minutes
    tours = [(0, api) for api in apis] + [(1, api) for api in apis]
    for tour, api in tours:
        if tour and api is apis[0]:
            if reste_min() < 40:
                break
            log("IA en ligne : nouvel essai de chacune dans 2 min (limite passagère ?)")
            time.sleep(120)
        if manquantes and api.contexte < 20000:
            log(f"{api.nom} : fiches incomplètes et contexte trop petit, ignoré.")
            continue
        try:
            log(f"── IA en ligne : {api.nom}")
            if fiche is None:
                fiche = preparer_fiche(api, conf_api, meta, travail, a.work, limite_fusion=api.contexte)
                manquantes = []
            if citation is None:
                citation = choisir_citation(api, conf_api, fiche, langue, meta["prefixe"])
            brut = ecrire(api, conf_api, fiche, meta, langue, mots, chaine, citation)
            if REFUS.search(brut[:400]):
                avertir(f"{api.nom} a refusé d'écrire.")
                continue
            texte = finaliser(api, conf_api, brut, fiche)
            if compter_mots(texte) < mots * 0.75:
                texte = developper(api, conf_api, texte, fiche, langue, mots) if mots <= 3000 else \
                    completer(api, conf_api, texte, fiche, langue, mots)
            texte = polir(api, conf_api, texte, langue)
            texte = renforcer(api, conf_api, texte, fiche, langue)
            n = compter_mots(texte)
            pb = defauts(texte, langue, mots, chaine)
            if not pb:
                publier(texte, api.nom)
                return
            if all(x.startswith("trop court") for x in pb) and n > compter_mots(meilleur[0]):
                meilleur = (texte, api.nom)
            avertir(f"{api.nom} : texte refusé au contrôle ({' ; '.join(pb)}).")
        except Exception as e:
            dernier_err = e
            avertir(f"IA en ligne {api.nom} : {str(e)[:200]} — on passe à la suite.")
    if apis:
        if payante:
            # règle de la chaîne : jamais de texte médiocre fait par la petite IA locale quand la clé payante a échoué
            raise SystemExit("::error::Gemini payant n'a pas pu écrire le texte (quota, panne ou refus — détail plus haut). "
                             "Rien de médiocre écrit à la place : relance plus tard.")
        log("Bascule sur l'IA locale.")
    if citation is not None and len(citation) < 4:
        citation = None

    # ── 2) IA locale (llama.cpp) ──
    # Langues qu'elle écrit mal (arabe…) : elle ne prépare que la version anglaise ; aucun faux texte arabe publié
    def sans_texte_local(texte_en, nom_ia):
        nom = LANGUE[langue].split(" (")[0]
        if texte_en.strip():
            version = os.path.join(a.out, f"{meta['prefixe']}_prompteur.{travail}.txt")
            with open(version, "w", encoding="utf-8") as f:
                f.write(texte_en)
        print(f"::error title=Prompteur {nom} non écrit::Gemini et Groq indisponibles (quota du jour ou panne) : "
              f"l'IA locale ({nom_ia}) écrit trop mal en {nom} pour un texte fiable. La fiche"
              + (" et la version anglaise sont" if texte_en.strip() else " est") + " dans la Release « transcriptions ». "
              "Relance « Refaire le prompteur (sans retranscrire) » plus tard (quotas renouvelés chaque jour).")
        sys.exit(1)
    for nom_ia in ordre[:2]:
        conf = config["ia"][nom_ia]
        srv = None
        try:
            log(f"── IA locale : {nom_ia}")
            srv = Serveur(telecharger_modele(conf), conf)
            srv.demarrer()
            if fiche is None:
                fiche = preparer_fiche(srv, conf, meta, travail, a.work)   # calculée une seule fois
            if citation is None:
                citation = choisir_citation(srv, conf, fiche, langue, meta["prefixe"])
            cit_travail = (citation[3][travail] + (citation[2],)) if citation else None
            for essai in range(2):
                if essai and reste_min() < 25:
                    avertir("Temps insuffisant pour un nouvel essai.")
                    break
                brut = ecrire(srv, conf, fiche, meta, travail, mots, chaine, cit_travail)
                if REFUS.search(brut[:400]):
                    avertir(f"{nom_ia} a refusé d'écrire (essai {essai + 1}).")
                    continue
                texte = finaliser(srv, conf, brut, fiche)
                if compter_mots(texte) < mots * 0.75 and reste_min() > 45:
                    texte = developper(srv, conf, texte, fiche, travail, mots) if mots <= 3000 else \
                        completer(srv, conf, texte, fiche, travail, mots)
                n = compter_mots(texte)
                pb = defauts(texte, travail, mots, chaine)
                if all(x.startswith("trop court") for x in pb) and n > compter_mots(meilleur[0]):
                    meilleur = (texte, nom_ia)
                if not pb:
                    if travail != langue:
                        sans_texte_local(texte, nom_ia)
                    final = polir(srv, conf, vers_langue(srv, conf, texte), langue)
                    pb = defauts(final, langue, mots, chaine)
                    if not pb:
                        publier(final, nom_ia)
                        return
                avertir(f"{nom_ia} : texte refusé au contrôle ({' ; '.join(pb)}).")
            dernier_err = RuntimeError(f"{nom_ia} n'a pas produit de texte satisfaisant")
        except Exception as e:
            dernier_err = e
            avertir(f"Échec avec {nom_ia} : {e}")
        finally:
            if srv:
                srv.arreter()
        if reste_min() < 30:
            avertir("Temps insuffisant pour essayer l'autre IA.")
            break
        if nom_ia != ordre[1]:
            log("Bascule sur l'autre IA locale.")
    if meilleur[0].strip():
        texte = meilleur[0]
        if travail != langue and meilleur[1] in config["ia"]:   # texte local en arabe… : jamais publié
            sans_texte_local(texte, meilleur[1])
        if travail != langue and meilleur[1] in config["ia"]:   # texte local : le traduire aussi
            conf = config["ia"][meilleur[1]]
            srv = None
            try:
                srv = Serveur(telecharger_modele(conf), conf)
                srv.demarrer()
                texte = vers_langue(srv, conf, texte)
            except Exception as e:
                print(f"::error::Traduction du texte de secours impossible ({e}) : seule la version anglaise est publiée.")
                version = os.path.join(a.out, f"{meta['prefixe']}_prompteur.{travail}.txt")
                with open(version, "w", encoding="utf-8") as f:
                    f.write(texte)
                sys.exit(1)
            finally:
                if srv:
                    srv.arreter()
        publier(texte, meilleur[1], " — plus court que prévu")
        avertir("Texte prompteur publié mais plus court que la longueur visée.")
        return
    print(f"::error::Texte prompteur impossible : {dernier_err}. La transcription reste disponible.")
    sys.exit(1)




# FINITION ORALE (12/12/2026, constat sur la War Room du jour) : étiquettes lues à l'antenne (« Contexte. », « Mécanisme. »,
# « Projection. »), tics d'IA (« À mon sens… », « Je pense… » dans chaque paragraphe), attribution orpheline (« Selon Democracy Now! »).
_ETIQ_SEULE = re.compile(r"^(?:le |la |l'|mon |ma )?(contexte|m[ée]canisme|projection|analyse|historique|parall[èe]le(?: historique)?|"
                         r"corr[ée]lations?|d[ée]cryptage|enjeux?|bilan|perspective|conclusion|r[ée]v[ée]lation|accroche)\s*[.:]\s*", re.I)
_TIC = re.compile(r"^(?:à mon sens|à mon avis|selon moi|je pense (?:également |aussi )?que|je pense|je crois que|mon analyse est la suivante|"
                  r"il me semble que)\s*[:,]?\s*", re.I)
_ORPH = re.compile(r"^(?:selon|d['’]apr[èe]s|source|sources)\b[^,;:.!?…]{0,40}[.!?…]$", re.I)


def finition_orale(texte, max_tics=1):
    """Retire étiquettes et attributions orphelines ; « à mon sens / je pense » gardé max_tics fois (la phrase reste, sans la formule).
    Langues à alphabet latin seulement (l'arabe n'est pas touché)."""
    if not texte or re.search(r"[؀-ۿ]", texte):
        return texte
    tics, out = 0, []
    for p in re.split(r"(?<=[.!?…])\s+(?=[A-ZÀ-Ý«\"“0-9])", texte.strip()):
        x = _ETIQ_SEULE.sub("", p)
        if _TIC.match(x):
            tics += 1
            if tics > max_tics:
                x = _TIC.sub("", x)
        x = x[:1].upper() + x[1:] if x else x
        if not x or len(x.split()) < 2 or (_ORPH.match(x.strip()) and len(x.split()) <= 6):
            continue
        out.append(x)
    return " ".join(out)


if __name__ == "__main__":
    main()
