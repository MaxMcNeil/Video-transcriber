#!/data/data/com.termux/files/usr/bin/bash
# 📄 DOCUMENT À COMMENTER — lancé quand tu partages un PDF ou une PHOTO vers Termux (ou un lien direct de PDF / d'image).
#   1. le(s) fichier(s) vont dans GOOGLE DRIVE → « montage-joints » (plusieurs photos = les pages d'un même document :
#      partage la 1re, tape « a », partage la suivante… puis Entrée) ;
#   2. le prompteur (OSINT-teleprompter-, mode « 📄 document à commenter ») écrit ton script : citations les plus fortes
#      vérifiées mot pour mot, même style et mêmes règles qu'un commentaire de vidéo ;
#   3. le script s'ouvre tout seul dans le Prompteur ; tu t'enregistres en le lisant (les citations « ▶ 📄 » se lisent
#      mot pour mot : à l'image, le document s'affiche en grand, surligné au fil de ta voix) ;
#   4. lu jusqu'au bout → ton enregistrement part tout seul au montage (fond vert retiré s'il y en a, yeux, Montage) puis
#      à la publication (Première + miniature + fiche YouTube). Écran noir (objectif caché) = montage SANS VISAGE.
# Usage : bash ~/document.sh <fichier ou lien> — ou sans argument : la file d'attente en cours.
OSINT="MaxMcNeil/OSINT-teleprompter-"; JOINTS="montage-joints"; FILE="$HOME/.document_pages"
termux-wake-lock 2>/dev/null || true
notif() { command -v termux-notification >/dev/null && { timeout 5 termux-notification --id document --title "📄 Document" --content "$1" >/dev/null 2>&1 </dev/null & }; true; }
src="${1:-}"
touch "$FILE"
if [ -n "$src" ]; then
  if [ -f "$src" ]; then      # copie gardée hors de ~/downloads (Termux peut y écraser le fichier au partage suivant)
    mkdir -p ~/.documents-a-commenter
    # nom raccourci SANS jamais couper l'extension (27/12 : « …_2.jp » → document ignoré par le workflow)
    b=$(basename "$src"); e=""; case "$b" in *.*) e=".${b##*.}"; b="${b%.*}" ;; esac
    e=$(printf '%s' "$e" | tr -c 'A-Za-z0-9.' '_' | cut -c1-6 | tr '[:upper:]' '[:lower:]')
    if [ -z "$e" ] || [ "$e" = "." ]; then      # pas d'extension : type reconnu au contenu
      case "$(file -b --mime-type "$src" 2>/dev/null)" in application/pdf) e=.pdf ;; image/png) e=.png ;; image/webp) e=.webp ;; image/heic|image/heif) e=.heic ;; *) e=.jpg ;; esac
    fi
    n="$(printf '%s' "$b" | tr -c 'A-Za-z0-9._-' '_' | cut -c1-50)$e"
    case "$(printf '%s' "$n" | tr '[:upper:]' '[:lower:]')" in moi*) n="doc-$n" ;; esac
    dst="$HOME/.documents-a-commenter/$(date +%H%M%S)-$n"
    cp "$src" "$dst" && rm -f "$src"
    grep -qxF -- "$dst" "$FILE" || echo "$dst" >> "$FILE"
  else
    grep -qxF -- "$src" "$FILE" || echo "$src" >> "$FILE"      # lien direct (le workflow le télécharge)
  fi
fi
clear 2>/dev/null || true
echo "📄 DOCUMENT À COMMENTER"
echo
echo "🧭 LE PARCOURS : document → ton script au prompteur → tu t'enregistres en le lisant → montage et publication tout seuls."
echo "   (PDF, photo d'un rapport, d'une loi, d'un article, d'un courrier… — plusieurs photos = les pages d'un même document)"
echo
nb=$(grep -c . "$FILE")
echo "Fichiers / liens du document : $nb"
n=0; while IFS= read -r -u 3 l; do [ -n "$l" ] || continue; n=$((n + 1)); echo "  $n. $(basename "$l")"; done 3< "$FILE"
echo
echo "  Entrée       = C'EST TOUT : écrire mon script"
echo "  a  + Entrée  = attendre : je partage la page / photo suivante"
echo "  x  + Entrée  = annuler (rien n'est envoyé)"
read -r -t 120 choix || choix=""
case "$(printf '%s' "$choix" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')" in
  a) echo "✅ Gardé. Partage la page suivante vers Termux (bouton EDIT)."; sleep 3; exit 0 ;;
  x) rm -f "$FILE"; rm -rf ~/.documents-a-commenter; echo "🗑️  Annulé, rien n'a été envoyé."; sleep 3; exit 0 ;;
esac
# outils (une seule fois)
manque=(); command -v rclone >/dev/null || manque+=(rclone); command -v gh >/dev/null || manque+=(gh); command -v jq >/dev/null || manque+=(jq)
[ ${#manque[@]} -eq 0 ] || pkg install -y "${manque[@]}"
rem="$(rclone listremotes 2>/dev/null | grep -m1 -x 'gdrive:' || rclone listremotes 2>/dev/null | head -1)"; rem="${rem%:}"
gh auth status >/dev/null 2>&1 || gh auth login
langue=""
while [ -z "$langue" ]; do
  echo; echo "🌍 Langue de TON script ?  fr (Entrée) · ar · it · en   (le document peut être dans n'importe quelle langue)"
  read -r -t 60 rep || rep=""; rep="$(printf '%s' "$rep" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')"
  case "$rep" in ""|fr) langue=fr ;; ar|it|en) langue="$rep" ;; *) echo "❓ Tape fr, ar, it ou en." ;; esac
done
echo; echo "⚡ En SHORT (1 minute, vertical) ?  Entrée = NON (vidéo normale)  ·  o + Entrée = OUI"
read -r -t 60 rep || rep=""; fmt=(); duree=""
case "$(printf '%s' "$rep" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')" in o|oui|y|s|si) fmt=(-f format=short); duree=1 ;; esac
if [ -z "$duree" ]; then
  echo; echo "⏱  Durée de ton commentaire en minutes ? (Entrée = 12)"
  read -r -t 60 duree || duree=""; duree="$(printf '%s' "$duree" | tr -cd '0-9')"; [ -n "$duree" ] || duree=12
fi
noms=(); lien=""
stamp=$(date +%Y%m%d-%H%M); k=0
while IFS= read -r -u 3 l; do
  [ -n "$l" ] || continue
  case "$l" in
    http*) lien="$l" ;;
    *) [ -f "$l" ] || continue
       [ -n "$rem" ] || { echo "❌ Google Drive n'est pas relié à Termux (rclone config)."; read -r -t 60 _ || true; exit 1; }
       k=$((k + 1)); nom="document-$stamp-$(printf '%02d' $k)-$(basename "$l" | cut -d- -f2-)"
       echo "☁️  Dépôt dans ton Drive « $JOINTS » : $nom"
       ok=""; for i in 1 2 3; do rclone copyto "$l" "$rem:$JOINTS/$nom" --retries 3 -q && { ok=1; break; }; sleep 8; done
       [ -n "$ok" ] || { echo "❌ Envoi Drive impossible (connexion ?). Partage à nouveau."; read -r -t 60 _ || true; exit 1; }
       noms+=("$nom") ;;
  esac
done 3< "$FILE"
if [ ${#noms[@]} -gt 0 ]; then champ="$(IFS='|'; echo "${noms[*]}")"; else champ="$lien"; fi
[ -n "$champ" ] || { echo "❌ Rien à commenter."; read -r -t 30 _ || true; exit 1; }
rm -f "$FILE"; rm -rf ~/.documents-a-commenter
echo; echo "🚀 Lancement du prompteur (📄 document à commenter, script en $langue, ≈ $duree min)…"
avant="$(gh run list -R "$OSINT" -w generate.yml -L 1 --json databaseId -q '.[0].databaseId' 2>/dev/null)"
id=""
for i in 1 2 3; do
  if gh workflow run generate.yml -R "$OSINT" -f mode="📄 document à commenter (PDF / photo)" -f video_commentee="$champ" \
       -f langue="$langue" -f duree="$duree" "${fmt[@]}"; then
    for _ in $(seq 1 12); do sleep 5; id="$(gh run list -R "$OSINT" -w generate.yml -L 1 --json databaseId -q '.[0].databaseId' 2>/dev/null)"
      [ -n "$id" ] && [ "$id" != "$avant" ] && break; done
    [ -n "$id" ] && [ "$id" != "$avant" ] && break
  fi
  echo "⚠️  Lancement non confirmé (essai $i/3), nouvel essai dans 15 s…"; sleep 15; id=""
done
[ -n "$id" ] || { echo "❌ GitHub n'a pas démarré le prompteur. Lance « Générer le script » à la main (mode 📄 document à commenter, video_commentee = $champ)."; read -r -t 120 _ || true; exit 1; }
echo "✅ C'est lancé : https://github.com/$OSINT/actions/runs/$id"
echo "⏳ J'attends ton script (≈ 5 à 10 min), puis je l'ouvre dans le Prompteur…"
notif "Script en cours d'écriture…"
if gh run watch "$id" -R "$OSINT" --exit-status --interval 30 >/dev/null 2>&1; then
  dos="$(gh api "repos/$OSINT/contents/prompter" -q '[.[]|select(.type=="dir" and (.name|test("_commentaire-doc-")))|.name]|sort|last' 2>/dev/null)"
  f="$HOME/storage/downloads/commentaire-doc-$(date +%Y%m%d-%H%M).txt"
  [ -d ~/storage/downloads ] || f="$HOME/commentaire-doc-$(date +%Y%m%d-%H%M).txt"
  if [ -n "$dos" ] && gh api -H "Accept: application/vnd.github.raw" "repos/$OSINT/contents/prompter/$dos/script_teleprompter.txt" > "$f" 2>/dev/null && [ -s "$f" ]; then
    am start -a android.intent.action.SEND -t text/plain -n com.tele.prompteur/com.tele.prompter.MainActivity \
       --es android.intent.extra.TEXT "$(cat "$f")" >/dev/null 2>&1 \
      && echo "✅ Script ouvert dans le Prompteur (copie : $(basename "$f"))." || echo "✅ Script prêt : $f (importe-le dans le Prompteur)."
    notif "Script prêt et chargé dans le Prompteur ✓"
    echo
    echo "👉 À TOI, et c'est tout : lance l'enregistrement de la caméra, puis ▶ dans le Prompteur, et lis jusqu'au bout."
    echo "   Les citations « ▶ 📄 » se lisent MOT POUR MOT : à l'image, le document s'affiche en grand, surligné au fil de ta voix."
    echo "   À la fin, arrête l'enregistrement : il part tout seul au montage puis à la publication."
  else
    echo "⚠️  Script écrit mais pas récupéré : il est dans OSINT-teleprompter-, dossier prompter/ (…_commentaire-doc-…)."
  fi
else
  echo "❌ L'écriture du script a échoué : https://github.com/$OSINT/actions/runs/$id"
fi
read -r -t 300 _ || true
