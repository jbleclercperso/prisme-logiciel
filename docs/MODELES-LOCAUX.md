# L'IA locale sur ton PC : ce que tu peux en attendre

Relevé le 25/12/2026 pour une RTX 5080 Laptop 16 Go et 32 Go de mémoire. **Rien ici n'a été mesuré chez toi** : « installe le
meilleur modèle » le fait et range le tableau dans `data/essai-modeles.txt`.

## Les deux modèles retenus

| | Gemma 4 26b | Qwen 3.8 27b compressé en 3 bits |
|---|---|---|
| Pour | parler, écrire, chercher, voir une image | code, calculs, problèmes durs |
| Français, votes à l'aveugle de Français [1] | 1072 points | 977 points |
| Exercices de code | 77 % (éditeur) [2] | 85 % ; 86 % sans compression (auteurs de la compression) [3] |
| Sur ta carte | déborde de 2 à 4 Go, devrait rester vif : 4 milliards de poids sur 26 servent à chaque mot | entier, mais seul |

ComfyUI fermé, ou au repos depuis trois minutes : le gros a toute la carte. Dès qu'il s'ouvre ou génère, le gros s'en va et le petit
répond ; jamais au milieu d'une réponse. Le gros revient en fond.

## Ce que tu peux lui demander

| | Attends-toi à | Limite |
|---|---|---|
| Discuter, un avis, un conseil | des réponses naturelles et développées | face aux meilleures IA en ligne (1176 à 1179 points), Gemma serait préféré environ une fois sur trois |
| Chercher une solution sur Internet | un bon résumé des pages, avec les sources | si la réponse n'y est pas, il peut se tromper avec assurance |
| Agir sur le PC | fiable avec un ou deux outils | 89 % sur un appel isolé, 45 % sur les longs échanges avec outils [4] |
| Culture générale | bonne | la compression abîme un peu les connaissances du 27b [5] ; pour un fait précis, dis « cherche » |
| Longue discussion, gros document | environ 12 000 mots en tête | au-delà, le début s'efface ; la mémoire de Jarvis garde l'important |

En clair : proche d'une IA en ligne pour le quotidien, nettement en dessous dès que c'est difficile ou pointu.

## Coder : jusqu'où ?

Le niveau d'un développeur « junior à intermédiaire, je ne lui confierais pas un gros projet », dit un utilisateur de carte de 16 Go [6].
Dis « passe en mode développement », et essaie toujours le résultat avant de t'y fier.

- **Faisable** : renommer, trier, convertir des fichiers par lots ; une page qui fait un petit outil (convertisseur, suivi de dépenses,
  minuteur, quiz, petit jeu 2D) ; un petit programme Windows à une fenêtre ; une macro Excel ; un petit nœud ComfyUI ; corriger une
  erreur à partir de son message.
- **Avec ton aide, morceau par morceau** : quelques fichiers, un millier de lignes en tout. Chez d'autres, avec un vrai logiciel de code et
  bien plus de mémoire de travail : 7 fichiers modifiés et 5 tests en 14 minutes [7] ; un programme débogué seul en 2 à 3 heures [8].
- **Pas raisonnable** : une application avec comptes, paiements ou synchronisation ; reprendre seul un gros projet ; un jeu 3D ; tout ce qui
  touche à l'argent ou à la sécurité sans relecture.

## La place et la vitesse

| Sur les 16 303 Mo de ta carte | Mo |
|---|---|
| Windows, écran, Whisper | 2 600 (estimation) |
| vide gardé par le moteur | 1 024 |
| Qwen 3.8 27b : poids, conversation de 16 000 jetons, calcul [9] | 9 959 + 1 180 + 700 |
| ce qui reste, pour son brouillon | 840 ; environ 1 000 chez d'autres, avec bien plus de conversation [10] ; l'installateur s'adapte |
| le petit modèle toujours prêt | 3 000 à 6 000 : impossible à côté d'un 27b |

| Jetons par seconde (12 suffisent à la voix), mesurés par d'autres | |
|---|---|
| ce 27b, RTX 5080 de bureau | 52 [9], 60 avec le brouillon [8] |
| ce 27b, RTX 5060 Ti 16 Go | 30, puis 43 avec le brouillon [11] |
| un 27b moins compressé, RTX 5090 Laptop | 37, puis 51 avec le brouillon [10] |
| Gemma 4 26b sans la vue, RTX 5070 Ti | 170 [12] ; moins chez toi, il déborde |

Le brouillon devine plusieurs mots d'avance, puis vérifie. 8 000, 16 000 ou 32 000 jetons de conversation prennent 0,5, 1 ou 2 Go au 27b,
0,2, 0,3 ou 0,6 Go au 26b ; moitié moins avec le cache 8 bits (`Installer-local.bat --reglages`).

## Mesuré, annoncé, inconnu

- **Vérifié** : ces modèles se tirent dans Ollama (catalogue interrogé), et Ollama 0.40 gère leurs outils et leur réflexion (code lu).
  Pris sur Hugging Face, ils arrivent mal réglés : l'installateur en fait une copie corrigée.
- **Annoncé, sans contre-mesure complète** : les scores de code [2] [3].
- **Inconnu** : la vitesse sur une RTX 5080 *Laptop* (aucune mesure trouvée), le français du 27b une fois compressé.

Écartés : Qwen 3.8 27b d'origine (18 Go, déborde, donc très lent), Qwen 4 35b (mots chinois), GPT-OSS 20b et Qwen 3.5 35b (derniers en
français). Facultatifs (`--tous`) : Muse Glimmer 1.5 30b, sorti il y a une semaine ; Bonsai 2 27b (8 Go), sans essai indépendant.
« Installe le meilleur modèle sans filtre » prend les mêmes, débridés.

## Sources

[1] https://arene.comparia.beta.gouv.fr/ranking (lu par extraits) · [2] https://huggingface.co/google/gemma-4-26B-A4B-it ·
[3] https://huggingface.co/ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF, et ses discussions 29 [5], 59 [6], 26 [8], 6 [11] ·
[4] https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF/discussions/42 ·
[7] https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/discussions/121 · [9] https://huggingface.co/Jfish123/Qwen3.8-27B-16GB-GGUF ·
[10] https://github.com/sudoingX/qwen38-mtp · [12] https://huggingface.co/google/gemma-4-12B-it/discussions/52
