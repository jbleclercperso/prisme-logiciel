# Audit vitesse de Jarvis — 20/12/2026 (0.43 → 0.44)

PC : RTX 5080 Laptop 16 Go, 32 Go de RAM, NVMe (0,9 Go/s), Ollama 0.40, ComfyUI (Studio, 8188).

## Où partaient les secondes (journal du 19-20/12)

| Étape | 0.43 mesuré | Cause | 0.44 |
|---|---|---|---|
| Rechargement du 14b | 32-44 s (« FROID ») | ComfyUI génère → le 14b est déchargé ; au retour, la demande attend le rechargement. RAM à 96-99 % : le fichier n'est plus en cache disque | la demande n'attend jamais : le résident (4b) répond, le 14b revient en fond |
| Repli 4b sur processeur | 47-88 s | relire 5 600 jetons de consigne sur le processeur | supprimé |
| Fenêtre qui change | 8192 ↔ 16384 | chaque changement fait recharger le modèle par Ollama | fixe à 8192 partout |
| Prompt local | 8 000 jetons | tous les outils décrits | outils choisis par demande (fenêtre 8192) : ~1 700-3 000 jetons |
| Enregistrement | 30 à 101 s | bruit de pièce au-dessus du seuil : le détecteur de fin n'était jamais consulté ; plafond 300 s | détecteur consulté dans le bruit, plafond 30 s |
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

## Non vérifié / reste

- Qualité de transcription de large-v3-turbo contre large-v3 (plus rapide, moitié de VRAM) : à mesurer.
- Exclusion Defender du dossier des modèles Ollama : demande l'accord de JB.
