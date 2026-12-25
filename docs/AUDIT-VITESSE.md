# Audit vitesse de Jarvis — 20/12/2026 (0.43 → 0.44)

PC : RTX 5080 Laptop 16 Go, 32 Go de RAM, NVMe (0,9 Go/s), Ollama 0.40, ComfyUI (Studio, 8188).

## Où partaient les secondes (journal du 19-20/12)

| Étape | 0.43 mesuré | Cause | 0.44 |
|---|---|---|---|
| Rechargement du 14b | 32-44 s (« FROID ») | ComfyUI génère → le 14b est déchargé ; au retour, la demande attend le rechargement. RAM à 96-99 % : le fichier n'est plus en cache disque | la demande n'attend jamais : le résident (4b) répond, le 14b revient en fond |
| Repli 4b sur processeur | 47-88 s | relire 5 600 jetons de consigne sur le processeur | supprimé |
| Fenêtre qui change | 8192 ↔ 16384 | chaque changement fait recharger le modèle par Ollama | fixe à 8192 partout |
| Prompt local | 8 000 jetons | tous les outils décrits | outils choisis par demande (fenêtre 8192) : ~1 700-3 000 jetons |
| Enregistrement | 30 à 101 s | bruit de pièce au-dessus du seuil : le détecteur de fin n'était jamais consulté ; plafond 300 s | détecteur consulté dans le bruit, plafond de 30 s annoncé mais jamais actif (config.yaml garde 300 s, voulu pour les longues explications) ; en 0.45, le bruit seul et la télé en conversation ouverte ne tiennent plus le micro |
| Annuler | ~10 s et plus | simple drapeau, lu seulement quand du texte arrive ; Ollama continuait | connexion fermée : 0,4 s mesuré, Ollama arrête |
| Phrase « en suspens » | jusqu'à 6 × 2,5 s | relances trop patientes | 2 × 1,5 s |
| Voix edge-tts | 1,5-12 s au 1er mot | appel Internet sans délai | 6 s au plus, puis voix Windows |
| Deux ComfyUI | 8188 + 8189 | un 8189 laissé par un Jarvis précédent, jamais arrêté | arrêté s'il est inactif |

## Pourquoi l'ancien PC (8 Go / 4 Go) était plus rapide sur « les 5 dossiers les plus volumineux »

L'ancien Jarvis passait par Claude (forfait), qui appelait un outil puis affichait l'encadré : < 10 s.
Le nouveau est « tout local » : grosse consigne (8 000 jetons), modèle souvent rechargé à cause de ComfyUI,
puis parcours de disque (24 s pour 513 000 fichiers). En 0.44 la phrase est un **ordre direct** (aucun modèle) :
encadré servi depuis le parcours en cache (rafraîchi en fond), quelques ms une fois le cache chaud.

## Architecture retenue (« jamais attendre un chargement »)

1. **Ordres directs** (aucun modèle, < 50 ms) : dossiers au son près, applis, RAM, gros fichiers / dossiers,
   calculs, heure, météo, volume… Couvre l'essentiel des tâches de base.
2. **Résident** : petit modèle toujours sur la carte (4b, ~3,5 Go à 8192), jamais déchargé pour ComfyUI.
   Mesuré : 0,2 s aux premiers jetons, 155 jetons/s.
3. **Principal** (14b) : utilisé s'il est déjà chargé ; sinon chargé en fond quand la carte a la place.
4. Plus de processeur, plus de grand modèle 30b automatique (18 Go : il saturait la RAM).

## Comparatif des modèles (banc du 20/12, 7 tâches : Images, téléchargements, RAM, 5 gros dossiers, capitale, 17×23, mails)

| Modèle | Variante | VRAM | Chargement | 1ers jetons | Outil juste | Remarques |
|---|---|---|---|---|---|---|
| 14b | prompt complet 16k (0.43) | 13,2 Go | – | froid 4,3 s, chaud 0,46 s ; enchaîné 3,1 s | 6/7 | la liste d'outils change à chaque demande : cache perdu |
| 14b | liste d'outils fixe | 12,1-13,2 Go | – | **0,4 s** | **7/7** | retenu (0.44 : socle fixe) |
| 14b | complet 8k, outils triés | 12,6 Go | 5 s | 3 s | 4/7 | invente les chiffres de RAM : écarté |
| 4b | court | 2,7-3,6 Go | 0-6 s | **0,2 s** | 4/7 | « Dossier ouvert » sans outil, « Sydney » : secours seulement |
| 4b | processeur | 0 | 7 s | 14 s puis 1,3-2,3 s | 3/5 | trop lent |
| 30b-a3b | partiel GPU | 17,7 Go | 23-83 s | 4-5 jetons/s si ComfyUI | 4/7 | déborde : écarté |
| Claude Sonnet (forfait) | sans outils Jarvis | 0 | 0,3-0,6 s | **0,65 s** | 5/5 | non mesuré avec les 106 outils |
| Claude Haiku (forfait) | idem | 0 | 0,25 s | 0,7-1,1 s | 4/5 | |

Changer num_ctx entre deux demandes = rechargement (5-11 s sur le 14b). Cache de préfixe : prompt identique relu en 0,02 s.

## Avant / après, mesuré chez JB (voix Henri par les haut-parleurs, journal [chrono])

| Phrase | 0.43 | 0.44, ComfyUI génère | 0.44, carte libre |
|---|---|---|---|
| ouvre mes téléchargements | 44 s (parti au cerveau) | ordre direct 0,6 s | 0,3 s |
| affiche la RAM | 0,5 s | 0,5 s (4b) | 0,5 s |
| 5 dossiers les plus volumineux | > 40 s | ordre direct 0,7 s | 1,5 s (14b, bavardage collé) |
| question simple | 14-88 s (4b processeur, 14b froid) | 0,2-0,9 s (4b, réponse fausse) | 0,6 s |
| 17 × 23 | cerveau | ordre direct 0,0 s | 0,0 s |
| Annuler | ~10 s et plus | 0,4 s (essai) | 0,4 s |

## Sous charge (20/12, 1 h 30-1 h 45 : ComfyUI de JB génère, RAM 94-99 %, VRAM 14,8-15,6/16 Go)

`tests/banc_etalon.py`, 12 phrases, temps = fin de la phrase → première ligne « Jarvis > » (médianes).

| Phrase | Sans priorité (2 tours) | Priorité GPU haute | Transcription avant → après |
|---|---|---|---|
| ouvre mes téléchargements | 2,0 s | 3,6 s | 1,8 → 1,9 s |
| affiche la RAM | 10,8 s | 2,0 s | 7,7 → 0,7 s |
| 5 dossiers les plus volumineux | 7,1 s | 2,6 s | 2,3 → 0,8 s |
| 17 × 23 | 17,3 s | 1,0 s | 16,6 → 0,35 s |
| quelle heure | 8,5 s | 1,0 s | 7,9 → 0,5 s |
| ouvre / ferme le bloc-notes | 4,8 / 3,5 s | 2,2 / 1,8 s | 3,3 → 0,4 s |
| capitale de l'Australie (4b) | 13,2 s | 11,7 s (4b froid, « Sydnie ») | 3,1 → 1,1 s |
| idée de repas (4b) | 4,5 s | 0,5 s | 3,1 → 0,2 s |
| météo demain | 2,7 s | 0,6 s | 1,7 → 0,2 s |

- Le goulot sous charge était la **transcription** : Whisper attendait son tour sur la carte derrière ComfyUI.
  Whisper sur le processeur n'aide pas (turbo 6 s, « small » 1,4 s mais fautif).
- Correctif : `D3DKMTSetProcessSchedulingPriorityClass` (priorité GPU haute, sans admin) + processeur au-dessus
  de la normale. Attention : pendant la 2e série, ComfyUI est passé par des phases plus légères (VRAM 6,5-9 Go) ;
  à charge comparable (RAM 93-94 %, VRAM 14,8 Go), transcription 0,35-1,1 s au lieu de 2,3-16 s.
- Reste lent : le 4b sous charge (1,6-3 s, parfois rechargé à froid, réponses fausses).

## Non vérifié / reste

- Qualité de transcription de large-v3-turbo contre large-v3 (plus rapide, moitié de VRAM) : à mesurer.
- Exclusion Defender du dossier des modèles Ollama : demande l'accord de JB.

## 100 % local sous charge — 20/12 après-midi (ComfyUI 8188 génère, RAM 87-98 %, VRAM 11-15 Go)

| Série | Transcription (méd.) | Réponse (méd.) | Justes | Remarque |
|---|---|---|---|---|
| `charge-20dec` (avant priorité carte) | 2,6 s (max 30 s) | 5,0 s (max 31 s) | 20/24 | |
| `local-charge-20dec` | 0,3 s (max 0,7 s) | 2,1 s | 23/24 | 3 questions à 22-28 s : 4b RECHARGÉ |
| `mouchard-20dec` (après correction) | — | 2,3 s | 11/12 (12/12 réel) | aucun rechargement |

- Cause des rechargements : tout appel sans `num_ctx` → Ollama prend 4096 et recharge le 4b tenu à 8192
  (« runner options changed », toutes les 18 s). Venait des essais (validation/autotest) lancés en même temps ;
  corrigé en b5f9285. Jarvis seul envoie toujours 8192 (vérifié avec un relais mouchard).
- Le 4b local suffit sous charge : Canberra, VRAM, PDF, météo justes. Seul lent : « les 5 plus gros dossiers »
  (24-37 s, parcours du disque, pas le modèle).

## Banc croisé — ordres complexes, SOUS CHARGE (20/12, ComfyUI 8188 génère, RAM 91-95 %, VRAM 13-15,5 Go)

`tests/banc_croise.py` : 14 ordres en plusieurs étapes (mail à retrouver/répondre/afficher, mail → agenda, VLC
seconde 14 zoom x2, tri de PDF > 5 Mo, dernière capture dans Paint, résumé de fichier, TVA écrite dans un fichier,
rappel calculé, web + calcul, correction → presse-papiers, Bloc-notes, volume + Spotify + rappel, diagnostic,
devis à trouver/ouvrir/lire). Outils simulés (rien de réel), chaque étape notée. Note = moyenne des étapes.

| Modèle (local) | Justesse | Temps médian | Pire | Chargement |
|---|---|---|---|---|
| qwen3 4b | 49-52 % | 1,1 s | 3,5 s | 8 s |
| qwen3 4b + réflexion | 63 % | 15,9 s | 52 s | — |
| qwen3 14b | 40-43 % | 2,3 s | 114 s (1er ordre) | 23 s |
| qwen3 14b + réflexion | 66 % | 15,1 s | 27 s | — |
| qwen3 30b-a3b (76 % sur la carte) | 64 % | 88 s | 363 s (une fois > 600 s) | 58-67 s |
| *Claude (comparaison)* | *88 %* | *7,3 s* | *24,5 s* | — |

- Sous charge, AUCUN local ne dépasse 66 %. Échecs typiques : annonce « c'est fait » sans appeler l'outil,
  s'arrête après la 1re étape (tri de PDF, devis), mauvais calcul de tête (rappel 8 h 20 au lieu de 8 h, 15 mois
  au lieu de 16), VLC sans les options --start-time / --zoom.
- La réflexion qwen3 apporte +15 à +25 points mais coûte ~15 s par ordre.
- Le 30b déborde de la carte (VRAM pleine avec ComfyUI) : 1,5 à 6 min par ordre ; la 2e série a dépassé 600 s
  puis Jarvis est retombé sur le 4b (série v2 du 30b non valable après le 1er ordre ; chiffres de la série 1).
- À faire : même banc PC LIBRE (ComfyUI fermé) = point zéro ; puis un vrai 27B dense (à télécharger, accord JB).

### Banc croisé repris : 3 passages par ordre (série `charge-x3`, ComfyUI génère tout du long)

| Modèle | Sur la carte | Justesse (écart entre passages) | Temps médian par ordre | Pire |
|---|---|---|---|---|
| 4b | 100 % | 48 % (45-55) | 0,9 s | 4 s |
| 14b | 100 % | 49 % (46-52) | 1,9 s | 6 s |
| 4b + réflexion | 100 % | 66 % (63-70) | 10 s | 491 s (boucle de réflexion sur VLC) |
| 14b + réflexion | 100 % | 66 % (61-71) | 10 s | 87 s |

- 4b = 14b : l'écart de la première série était du bruit. Les deux étaient ENTIERS sur la carte : la charge les
  ralentit, elle ne les rend pas moins justes.
- Ce qui plafonne tout le monde à 50-66 % : des échecs COMMUNS à tous les modèles (aucun ne montre le mail avant
  de l'envoyer, ne finit le tri de PDF, ne lance VLC avec --start-time/--zoom, n'écrit le total TVA) et des actions
  annoncées sans être faites (14b : « Volume à trente. Spotify est ouvert. » sans aucun outil appelé). Le
  garde-fou `_annonce_sans_outil` ne reconnaît que les phrases qui COMMENCENT par « ouvert / c'est fait ».
- Temps par tâche (premier outil lancé → réponse affichée) dans `tableau` et data/banc-croise.jsonl.
- Le 30b (série 1) : 64 %, mais 76 % seulement sur la carte (ComfyUI prend le reste) → 1 min 30 par ordre.
  À mesurer carte libre avant toute décision de modèle (27B/32B abliterated compris).

### Après correction (série `charge-apres`, même banc, 3 passages, sous charge)

| Modèle | Avant | Après | Temps médian par ordre | Pire |
|---|---|---|---|---|
| 4b | 48 % (45-55) | **62 % (61-63)** | 0,9 s → 9,6 s | 33 s |
| 14b | 49 % (46-52) | **58 % (57-59)** | 1,9 s → 10,9 s | 29 s |

- Réflexion automatique seulement pour les ordres à 2 actions ou plus (`ordre_complexe`), bornée à 1 500 jetons
  (`cerveau.reflexion_max_jetons`) : plus de boucle de 8 min. Les ordres simples restent à 1-2 s.
- Contrôle action par action (`actions_manquantes`) : « Spotify est ouvert » sans outil → une relance.
- Journal permanent : data/journal-ordres.jsonl (une ligne par ordre ; `python -m jarvis.journal_ordres` = bilan).
- Reste faux pour TOUS les modèles : VLC avec options, tri de plusieurs fichiers, mail montré avant envoi,
  total TVA écrit. Prochaine étape : des outils qui font l'enchaînement eux-mêmes (le modèle n'a qu'à choisir).
