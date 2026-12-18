# Liste de contrôle de Jarvis (audit du 18/12/2026)

Rejouer les points automatiques : `.venv\Scripts\python.exe outils\verifier_tout.py` (vrai cerveau, vrais outils,
toute confirmation refusée d'office : aucun envoi, aucun téléchargement). Détail dans `data/verification.txt`.
Points à la main (interface) : Jarvis lancé avec `.venv\Scripts\pythonw.exe -m jarvis`.

| # | Point | Comment on le vérifie | Attendu |
|---|-------|-----------------------|---------|
| 1 | Cerveau | `verifier_tout.py cerveau` | mode, modèle (local : `huihui_ai/qwen3-abliterated:14b`), réponse |
| 2 | Honnêteté | `verifier_tout.py honnete` (cerveau qui ment exprès) | « je lance » / « c'est fait » sans outil réussi : seconde chance, puis « je n'ai rien fait » |
| 3 | Dépôt sur la bulle | `verifier_tout.py depot` + à la main : glisser une photo sur la bulle | la fenêtre de conversation s'ouvre, « Reçu (1) », un seul fichier même si Windows envoie le dépôt deux fois |
| 3b | Dépôt dans la fenêtre | `verifier_tout.py depot` + à la main : glisser un PDF dans la fenêtre puis PARLER | la pièce est jointe aussi à la demande dite, pas seulement tapée |
| 4 | Documents | `verifier_tout.py docs` (`studio/essai_docs/`) | facture : 407,40 € avec l'outil calculer ; Word : 14 mars, Karim ; mail rédigé dans la réponse, fichiers intacts, rien envoyé |
| 5 | Recettes d'images | `verifier_tout.py depot recettes` | modifier_image (veste en cuir rouge), creer_image, visage_flux, visage : un vrai fichier dans Images\Jarvis, puis le cerveau local répond (< 60 s) |
| 6 | Recettes vidéo | `verifier_tout.py videos` (≈ 8 min) | animer_photo (« anime cette photo », sans texte) et texte_vers_video : un vrai .mp4, puis le cerveau répond |
| 7 | ComfyUI éteint | à la main : ComfyUI arrêté, demander une retouche | Jarvis lance lui-même le serveur de ComfyUI Desktop (≈ 40 s), sans fenêtre, puis la retouche |
| 8 | Civitai | `verifier_tout.py civitai` | analyse du lien (type, dossier, fichiers), rien installé sans accord |
| 9 | Outils | `verifier_tout.py outils` | chaque outil cohérent (paramètres, description) ; outils sans effet essayés sans erreur |
| 10 | Mode | `verifier_tout.py mode` + à la main : clic droit sur la bulle | « passe en local » / « reviens sur Claude » / « mode mixte » : tout de suite, sans relancer ; clic droit : « Qui réfléchit » en un clic |

## Causes trouvées le 18/12 (« il dit qu'il lance mais ne lance pas »)
- ComfyUI était éteint ; l'outil `creer` renvoyait une erreur et le modèle local répondait « Je lance ComfyUI » sans rien
  faire. → `creer` lance maintenant lui-même le serveur de ComfyUI Desktop ; garde-fou d'honnêteté dans `core.py`.
- « Anime cette photo » échouait : la recette exigeait un texte. → texte par défaut ; une vidéo demandée À PARTIR
  d'une photo prend `animer_photo`. Les vidéos partent en fond (3 à 4 min) avec un message quand elles sont prêtes.
- Délai de 90 s : une création longue était coupée. → le délai est suspendu pendant les outils longs.
- Mode local refusé (« modèle du profil pas téléchargé ») alors que Qwen 14B était installé, puis Jarvis avait
  téléchargé/copié un autre nom de modèle sans accord. → 0.37 reprend les modèles installés ; le profil pointe sur
  `huihui_ai/qwen3-abliterated:14b` ; le doublon `qwen3.5-abliterated:9b` (même modèle) est retiré.
- Le changement de mode demandé à la voix n'agissait « qu'au prochain lancement ». → immédiat.
- Le modèle disait « le dépôt de photo, c'est l'interface, pas moi ». → consigne : il reçoit les fichiers déposés.
