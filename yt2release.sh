#!/data/data/com.termux/files/usr/bin/bash
# À lancer dans Termux, pour les liens que YouTube refuse aux serveurs GitHub.
# Télécharge l'audio de chaque lien depuis le téléphone, le dépose dans la
# Release "videos", puis lance UNE transcription qui fusionne toutes les sources.
#
# Installation (une seule fois) :
#   curl -fsSL -o ~/yt2release.sh https://raw.githubusercontent.com/MaxMcNeil/Video-transcriber/main/yt2release.sh
# Usage : bash ~/yt2release.sh LIEN [LIEN2 …]
# Options (variables) : PROMPTEUR=auto|fr|ar|it|en|non  DUREE=auto|court|moyen|long
set -uo pipefail

# Garde Termux actif écran éteint (sinon Android coupe les longs téléchargements)
if command -v termux-wake-lock >/dev/null; then
  termux-wake-lock
  trap 'termux-wake-unlock 2>/dev/null' EXIT
fi
REPO="MaxMcNeil/Video-transcriber"
# tient aussi à jour le script de partage Android (installé par termux-setup.sh)
if [ -d "$HOME/bin" ]; then
  curl -fsSL -o "$HOME/bin/termux-url-opener.new" \
    "https://raw.githubusercontent.com/$REPO/main/termux-url-opener" 2>/dev/null \
    && chmod +x "$HOME/bin/termux-url-opener.new" \
    && mv "$HOME/bin/termux-url-opener.new" "$HOME/bin/termux-url-opener" || rm -f "$HOME/bin/termux-url-opener.new"
fi
PROMPTEUR="${PROMPTEUR:-auto}"
DUREE="${DUREE:-auto}"
[ $# -gt 0 ] || { echo "Usage : bash yt2release.sh LIEN [LIEN2 …]"; exit 1; }

# Outils nécessaires (installés une seule fois)
manque=()
command -v python >/dev/null || manque+=(python)
command -v ffmpeg >/dev/null || manque+=(ffmpeg)
command -v node   >/dev/null || manque+=(nodejs)
command -v gh     >/dev/null || manque+=(gh)
[ ${#manque[@]} -eq 0 ] || pkg install -y "${manque[@]}"
pip install -q -U "yt-dlp[default]"
gh auth status >/dev/null 2>&1 || gh auth login

gh release view videos -R "$REPO" >/dev/null 2>&1 || \
  gh release create videos -R "$REPO" -t "Vidéos à transcrire" -n "Dépose ici les vidéos à transcrire."

# Le fichier est-il déjà en ligne, complet (même taille) ?
deja_en_ligne() {   # $1 = nom, $2 = taille locale
  local t
  t="$(gh api "repos/$REPO/releases/tags/videos" \
       -q ".assets[] | select(.name == \"$1\" and .state == \"uploaded\") | .size" 2>/dev/null | head -n1)"
  [ -n "$t" ] && [ "$t" = "$2" ]
}

# Envoi robuste : 3 essais ; une coupure après un envoi réussi
# (« already exists ») n'est pas un échec si le fichier en ligne est complet.
envoyer() {   # $1 = fichier, $2 = nom, $3 = lien d'origine (gardé comme étiquette, pour les sources du prompteur)
  local taille essai cible="$1"
  [ -n "${3:-}" ] && cible="$1#$3"
  taille="$(stat -c %s "$1")"
  for essai in 1 2 3; do
    if deja_en_ligne "$2" "$taille"; then echo "✅ Déjà en ligne : $2"; return 0; fi
    gh release upload videos "$cible" -R "$REPO" --clobber && return 0
    sleep 10
    if deja_en_ligne "$2" "$taille"; then echo "✅ Envoi confirmé : $2"; return 0; fi
    echo "Nouvel essai d'envoi ($essai/3)…"
  done
  return 1
}

tiktok_sans_connexion() {   # $1 = lien TikTok, $2 = fichier .mp4 à écrire — sans compte, comme ssstik : 1) tikwm 2) ssstik
  local u="$1" out="$2" j v tt h
  printf '%s' "$u" | grep -qiE 'tiktok\.com' || return 1
  command -v jq >/dev/null || pkg install -y jq >/dev/null 2>&1
  echo "↪  TikTok exige une connexion : téléchargement par un service sans compte (comme ssstik)…"
  j="$(curl -fsSL --retry 2 -m 40 "https://www.tikwm.com/api/?url=$(printf '%s' "$u" | jq -sRr @uri)&hd=1" 2>/dev/null)"
  v="$(printf '%s' "$j" | jq -r '.data.hdplay // .data.play // empty' 2>/dev/null)"
  [ -n "$v" ] && case "$v" in http*) ;; *) v="https://www.tikwm.com$v" ;; esac
  if [ -n "$v" ] && curl -fsSL --retry 3 -m 600 -A "Mozilla/5.0" -o "$out" "$v" && [ "$(stat -c %s "$out" 2>/dev/null || echo 0)" -gt 100000 ]; then
    echo "✅ Vidéo récupérée (tikwm) : $(du -h "$out" | cut -f1)"; return 0
  fi
  # ssstik.io : jeton de la page, puis formulaire
  h="$(curl -fsSL -m 30 -A "Mozilla/5.0" https://ssstik.io/fr 2>/dev/null)"
  tt="$(printf '%s' "$h" | grep -oE "s_tt *= *'[^']+'|tt: *'[^']+'" | head -1 | grep -oE "'[^']+'" | tr -d "'")"
  v="$(curl -fsSL -m 40 -A "Mozilla/5.0" -H "HX-Request: true" -e https://ssstik.io/fr \
        --data-urlencode "id=$u" --data "locale=fr" --data "tt=${tt:-0}" https://ssstik.io/abc?url=dl 2>/dev/null \
      | grep -oE 'href="https?://[^"]+"' | grep -viE 'mp3|music' | head -1 | cut -d'"' -f2)"
  if [ -n "$v" ] && curl -fsSL --retry 3 -m 600 -A "Mozilla/5.0" -o "$out" "$v" && [ "$(stat -c %s "$out" 2>/dev/null || echo 0)" -gt 100000 ]; then
    echo "✅ Vidéo récupérée (ssstik) : $(du -h "$out" | cut -f1)"; return 0
  fi
  rm -f "$out"; echo "⚠️  Services sans compte indisponibles pour cette vidéo."; return 1
}

TMP="$HOME/.yt2release"
noms=()
n=0
for URL in "$@"; do
  n=$((n + 1))
  rm -rf "$TMP" && mkdir -p "$TMP"
  echo "[$n/$#] Téléchargement de l'audio : $URL"
  # Facebook : les liens courts de l'appli (« /share/r/… ») ne sont pas reconnus → vrai lien d'abord
  FB=""; if printf '%s' "$URL" | grep -qiE '(facebook\.com|fb\.watch|fb\.com)/'; then
    [ -s ~/facebook_video.py ] || curl -fsSL -o ~/facebook_video.py "https://raw.githubusercontent.com/$REPO/main/facebook_video.py" || true
    FB=1; v="$(timeout 60 python ~/facebook_video.py lien "$URL" 2>/dev/null)"; case "$v" in http*) URL="$v" ;; esac
  fi
  if ! yt-dlp --js-runtimes node --no-playlist --restrict-filenames \
       -f "bestaudio[ext=m4a]/bestaudio/best" --retries 10 \
       -o "$TMP/yt-%(title).50B-%(id)s.%(ext)s" "$URL"; then
    if [ -n "$FB" ] && python ~/facebook_video.py telecharger "$URL" "$TMP/facebook-$(date +%H%M%S)-$n.mp4"; then
      ok_tiktok=1
    elif tiktok_sans_connexion "$URL" "$TMP/tiktok-$(date +%H%M%S)-$n.mp4"; then
      ok_tiktok=1   # récupérée sans compte : envoyée comme un fichier, plus bas
    elif ! printf '%s' "$URL" | grep -qiE 'youtu\.?be'; then
      # TikTok, Instagram, X… : le téléphone ne sait pas (protection anti-robot) ; GitHub, lui, sait → le LIEN part tel quel
      echo "↪  Téléchargement impossible sur le téléphone : GitHub le fera lui-même (lien transmis)."
      # (Facebook « watch/?v=123 » : le numéro est APRÈS le « ? », il ne faut surtout pas le couper)
      noms+=("$([ -n "$FB" ] && printf '%s' "$URL" || printf '%s' "$URL" | sed -E 's/[?#].*//')")
    else
      echo "⚠️  Échec pour ce lien, je passe au suivant."
    fi
    [ -n "${ok_tiktok:-}" ] || continue
    ok_tiktok=""
  fi
  f="$(find "$TMP" -type f | head -n1)"
  [ -n "$f" ] || { echo "⚠️  Aucun fichier pour ce lien."; continue; }
  nom="$(basename "$f")"
  echo "Envoi dans la Release 'videos' : $nom ($(du -h "$f" | cut -f1))"
  lien="$(printf '%s' "$URL" | sed -E 's/[?&]si=[^&]*//; s/[?&]feature=[^&]*//; s/#.*//')"
  if envoyer "$f" "$nom" "$lien"; then
    noms+=("$nom")
  else
    echo "⚠️  Envoi impossible pour $nom (vérifie ta connexion)."
  fi
done
rm -rf "$TMP"

[ ${#noms[@]} -gt 0 ] || { echo "Aucune source envoyée : rien à lancer."; exit 1; }
liste="$(printf '%s ; ' "${noms[@]}")"
liste="${liste% ; }"
# Lancement + vérification que GitHub a vraiment démarré le run
# (en cas de rejet au démarrage — « startup failure » — relance automatique)
lancer() {
  gh workflow run transcribe.yml -R "$REPO" -f source="$liste" \
    -f prompteur="$PROMPTEUR" -f duree_prompteur="$DUREE"
}
avant="$(gh run list -R "$REPO" -w transcribe.yml -L 1 --json databaseId -q '.[0].databaseId' 2>/dev/null)"
for essai in 1 2 3; do
  if ! lancer; then
    echo "⚠️  Lancement refusé (essai $essai), nouvel essai dans 20 s…"; sleep 20; continue
  fi
  id=""
  for _ in $(seq 1 12); do
    sleep 5
    id="$(gh run list -R "$REPO" -w transcribe.yml -L 1 --json databaseId -q '.[0].databaseId' 2>/dev/null)"
    [ -n "$id" ] && [ "$id" != "$avant" ] && break
  done
  if [ -z "$id" ] || [ "$id" = "$avant" ]; then
    echo "⚠️  Run introuvable (essai $essai), nouvel essai…"; continue
  fi
  sleep 20
  etat="$(gh run view "$id" -R "$REPO" --json status,conclusion -q '.status+" "+.conclusion' 2>/dev/null)"
  case "$etat" in
    *startup_failure*)
      echo "⚠️  GitHub a rejeté le run au démarrage ($etat), relance automatique…"
      avant="$id"; sleep 15; continue ;;
  esac
  echo "✅ Transcription lancée pour ${#noms[@]} source(s) : https://github.com/$REPO/actions/runs/$id"
  exit 0
done
echo "❌ GitHub refuse de démarrer le run après 3 essais. Réessaie plus tard (les fichiers sont déjà dans la Release 'videos' :"
echo "   lance « Transcription + Prompteur » depuis Actions avec source = $liste)"
exit 1
