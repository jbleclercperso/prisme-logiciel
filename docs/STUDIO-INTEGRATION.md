# Studio de création dans Jarvis — 19/12/2026

Le Studio = l'application locale http://127.0.0.1:8190 (dossier `C:\Users\JB\ComfyStudio`, API : son `docs/API.md`).
À ne pas confondre avec l'ancien « Studio de ComfyUI » (`jarvis/tools/studio.py`, page /studio de ComfyUI), qui ne
change pas.

## Ce qui a été ajouté
| Fichier | Rôle |
|---|---|
| `jarvis/cartes.py` (nouveau) | **Cartes de choix génériques** : fenêtre au premier plan, cartes numérotées (image, titre, sous-titre), choix au clic, au clavier (1-9, Échap), au numéro dit (« la 3 », « la troisième », « la dernière ») ou par un mot de la carte. Images nettes d'origine (flou possible en option : `studio_app.flou: true` dans `config.yaml`). Jamais de nom de fichier affiché. |
| `jarvis/tools/comfystudio.py` (nouveau) | Outil `studio_app` : ouvrir le Studio (prérempli), choisir un LoRA en cartes, créer, suivre, démarrer ComfyUI. Lance le serveur du Studio s'il ne répond pas. |
| `jarvis/direct.py` | Ordres directs (sans passer par le cerveau), voir ci-dessous. |
| `jarvis/tools/registry.py` | `studio_app` donné au modèle local quand la phrase parle d'image, vidéo, LoRA, **studio**… |
| `jarvis/tools/__init__.py` | Chargement du nouvel outil. |
| `tests/test_studio_app.py` (nouveau) | 5 tests (résolution, page et jeton, clic / voix / annulation, ordres directs, URL). |

Sauvegardes : `*.avant-studioapp.bak` à côté des trois fichiers modifiés. Rien touché dans `creation/` ni dans
`jarvis/tools/creation.py`, ni dans ComfyStudio.

## Comment s'en servir
| Phrase | Effet |
|---|---|
| « ouvre le studio » (« … pour une vidéo ») | ouvre le Studio dans le navigateur (le lance s'il est éteint) |
| « fais-moi une vidéo » / « une image » | ouvre le Studio sur vidéo / image |
| « fais-moi une image d'un chat dans le studio » | ouvre le Studio prérempli avec « un chat » |
| « quel LoRA ? » / « quel LoRA pour la vidéo ? » / « montre-moi les LoRA » | cartes au premier plan ; on clique ou on dit « la 3 », « la v3 en LTX », « échange de personnage »… ; puis le Studio s'ouvre avec ce LoRA |
| « où en est ma vidéo ? » | résumé des créations en cours |
| « démarre ComfyUI » | démarre ComfyUI par le Studio (≈ 35 s, sans fenêtre) |

Le cerveau peut aussi appeler `studio_app` lui-même (ex. « fais-moi une vidéo d'un voilier avec un LoRA » →
`choisir_lora` puis `ensuite: creer`) : la création part dans la file du Studio (`source: jarvis`) et Jarvis prévient
quand elle est prête (ou en erreur).

Pour une autre fonction de Jarvis : `from jarvis import cartes; carte = cartes.choisir("Titre ?", liste)` (voir
l'en-tête de `cartes.py`).

## Vérifié (sur ce PC, Studio en marche)
- Studio joignable, 11 cartes vidéo / 10 image récupérées, aucun nom de fichier dans la page.
- Clic réel dans la page → carte 3 reçue par Jarvis ; jeton faux refusé (403).
- Voix simulée : « la v3 en LTX » → `LTX-2.3\DR34ML4Y_LT3X_V3.safetensors` ; « missionnaire » → demande laquelle ;
  « annule » → rien. Outil complet → URL du Studio préremplie (want, lora, prompt).
- Lancement automatique du serveur s'il ne répond pas (essayé sur un faux Studio, 4 s).
- `POST /studio-api/jobs` accepté puis annulé aussitôt ; `suivi` et `demarrer_comfy` répondent.
- Tests : `tests/test_studio_app.py` passe ; `tests/test_core.py` : 3 échecs déjà liés au `config.yaml` de JB (mode
  local) et à la taille d'écran, aucun lié à ce travail.

## Non vérifié / reste à faire
- **Pas vu à la voix sur le vrai Jarvis** (fenêtre Chrome `--app` au premier plan, micro qui écoute le numéro).
  Si le clic arrive avant la voix, le micro peut rester ouvert jusqu'à 10 s : une phrase dite pendant ce temps
  serait prise comme réponse.
- Le Studio qui tourne n'a pas encore la route `/studio-api/choices` (404 : serveur non relancé depuis l'ajout) ;
  Jarvis construit alors les mêmes cartes depuis `/catalog`. Rien à faire quand le Studio sera relancé.
- Les titres viennent du Studio (« DR34ML4Y v3 · positions (LTX) ») : à la voix Jarvis dit « la carte 3,
  positions (LTX) ». Des titres plus parlants se règlent dans la bibliothèque du Studio.
- **`C:\Jarvis` n'est pas un dépôt Git** : ces changements ne sont que sur ce PC. Une « mise à jour » de Jarvis
  remettrait `direct.py`, `registry.py`, `tools/__init__.py` d'origine (la fonction disparaîtrait sans casser
  Jarvis). À reporter dans le dépôt (branche de travail) par une session qui y a accès.
- « fais-moi une vidéo de X » sans le mot « studio » reste au cerveau (outil `creer` existant ou `studio_app`).
