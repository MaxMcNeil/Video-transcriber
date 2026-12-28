#!/usr/bin/env python3
"""Transcriptions (work/meta.json) → fichiers texte du dossier NotebookLM/ du moteur OSINT. Usage : matiere.py work DOSSIER"""
import json, os, re, sys

work, dest = sys.argv[1], sys.argv[2]
os.makedirs(dest, exist_ok=True)
for n in os.listdir(dest):                      # jamais de vieille matière mélangée à celle de ce run
    p = os.path.join(dest, n)
    if os.path.isfile(p) and n.lower() != "readme.md":
        os.remove(p)
meta = json.load(open(os.path.join(work, "meta.json"), encoding="utf-8"))
total = 0
for s in meta["sources"]:
    if not s["mots"]:
        continue
    with open(s["fichier"], encoding="utf-8") as f:
        texte = "\n".join(t for _, t in json.load(f)["paragraphes"])
    nom = re.sub(r"[^\w.-]+", "_", s["titre"]).strip("_.")[:60] or "video"
    with open(os.path.join(dest, f"{s['n']:02d}_{nom}.txt"), "w", encoding="utf-8") as f:
        f.write(texte + "\n")
    total += len(texte.split())
    print(f"matière : {nom} — {len(texte.split())} mots")
if total < 30:
    sys.exit("::error::Moins de 30 mots transcrits : pas assez de matière pour un script.")
