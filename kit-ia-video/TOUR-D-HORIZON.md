# Tour d'horizon — IA vidéo et face swap en local, fin novembre 2026

Recherche faite le 29/11/2026. **Fiabilité** : Reddit refuse les lectures automatiques, donc ce tour repose
sur les pages des modèles, la documentation, des discussions GitHub et des guides spécialisés. Plusieurs de
ces guides sont des sites commerciaux qui se contredisent sur les chiffres ; je signale les désaccords. Rien
n'a été essayé sur ta machine.

## Ce qui a changé depuis le premier kit

1. **MiniMax H3 est le meilleur modèle vidéo ouvert du moment**, mais il n'est pas fait pour 16 Go + 32 Go
   dans ComfyUI.
2. **Il existe un logiciel qui le fait tourner sur de petites configurations : WanGP.** C'est la vraie
   découverte de ce tour, et sans doute la porte d'entrée la plus simple pour toi.
3. **Le point faible de ta future machine est la RAM (32 Go), plus que la carte graphique.** Si tu peux
   encore choisir, prends 64 Go.

## Les modèles vidéo ouverts

| Modèle | Points forts | Sur 16 Go de mémoire vidéo | Remarques |
|---|---|---|---|
| **MiniMax H3** (août 2026) | Meilleure qualité mesurée parmi les modèles ouverts (3e au classement image-vers-vidéo d'Artificial Analysis, derrière deux modèles fermés) ; son intégré ; clips plus longs | Dans ComfyUI : prévu pour 24 à 32 Go, et environ 64 à 75 Go de RAM selon les guides. Via WanGP : 5 à 6 Go annoncés pour 5 s en 480p | En local, sortie plafonnée à 768p. Licence à lire : un guide indique qu'elle exclut l'Union européenne, à vérifier avant tout usage |
| **Wan 2.2** | Le plus éprouvé en local, le plus grand choix de flux et de LoRA, dont Wan Animate pour remplacer une personne | Confortable en version compacte GGUF | Aucun Wan 2.5 ou Wan 3 ouvert trouvé |
| **LTX-2.5** | Rapide ; son synchronisé avec l'image | Possible en GGUF Q3 ou Q4 (11,5 à 15,7 Go), avec un encodeur de 8,4 Go | Très gourmand en RAM : un essai sur carte 16 Go occupait plus de 92 % de 32 Go |
| **HunyuanVideo 1.5** | Bon généraliste | Plancher annoncé à 14 Go avec déchargement | Plusieurs guides le classent premier pour 16 Go, sans mesure publiée |

Les guides ne s'accordent pas sur le « meilleur pour 16 Go » : certains disent HunyuanVideo 1.5, d'autres
LTX-2.5, d'autres Wan 2.2. Le seul point stable : Wan 2.2 est le choix sans risque, H3 le plus beau si on
arrive à le faire tourner.

## WanGP : la voie simple

WanGP (anciennement Wan2GP, de DeepBeepMeep) se présente comme « un générateur vidéo rapide pour ceux qui ont
peu de mémoire vidéo ». Une seule interface, pas de schéma de nœuds, et il gère lui-même le découpage en
mémoire.

- Modèles annoncés : MiniMax H3, LTX-2.3 et 2.5, Wan 2.1 et 2.2, Qwen Image, Krea 2, Hunyuan Video, Flux.
- Pour H3 : 5 à 6 Go de mémoire vidéo pour 5 secondes en 832x480, 8 à 9 Go pour 15 secondes, d'après ses
  notes de version. Un utilisateur l'a fait tourner sur une carte 8 Go, en précisant que le réglage clé est
  le profil « beaucoup de RAM, peu de mémoire vidéo » et que c'est lent.
- Non confirmé par ma recherche : la prise en charge de Wan Animate, et les étapes d'installation sous
  Windows.

Conséquence pour toi : pour **animer une photo avec la meilleure qualité**, essaie H3 dans WanGP avant de te
battre avec le flux ComfyUI de Reddit. Ce flux Reddit reste la référence pour le **remplacement de visage
par masque**, que WanGP ne propose pas forcément.

## Face swap sur photo

- **Rapide et léger** : ReActor (dans ComfyUI) ou FaceFusion. Collage du visage, quelques secondes.
- **Plus fin, tête entière** : les LoRA **BFS** sur un modèle d'édition d'image. D'après leur page, ils
  marchent le mieux avec Qwen Image Edit 2509 (certains aussi avec 2511) et existent pour Flux.2 Klein.
  Attention à l'ordre des images, qui change selon la version.
- **Qwen 2511 ou Flux.2 Klein 9B ?** Les comparatifs se contredisent sur la fidélité du visage. Un test
  d'usage donne Qwen 2511 meilleur éditeur avec le moins de perte de ressemblance ; un autre donne Klein 9B
  plus fort en réalisme. À départager sur tes propres photos.

## Face swap sur vidéo

Par ordre de qualité attendue, du plus simple au plus exigeant :

1. FaceFusion ou ReActor, image par image : immédiat, peut scintiller.
2. Wan 2.2 Animate : remplace la personne en gardant le mouvement ; adapté à 16 Go.
3. Flux par masque avec MiniMax H3 + SAM 3.1 (celui de Reddit) : le plus abouti, le plus lourd.

## Gagner en vitesse sur une RTX 50

- **SageAttention** : sur une 5070 Ti, un essai rapporté dans le fil d'entraide ComfyUI passe de 38 s à 22 s,
  et à 16 s avec un modèle au format NVFP4. À activer flux par flux (nœud « Patch Sage Attention » de
  KJNodes) : le même fil signale des images noires avec certains flux Wan et Qwen.
- **Format NVFP4** : prévu pour les RTX 50, demande une version de ComfyUI en CUDA 13. NVIDIA annonce
  2,5 fois plus vite et 60 % de mémoire en moins ; ce sont ses propres chiffres.
- **GGUF** : le format compact à préférer quand le fichier officiel dépasse 16 Go.
- Option de lancement `--fast` de ComfyUI : citée par les guides, à essayer.

## La finition, après la génération

Ordre conseillé : restauration du visage (CodeFormer ou GFPGAN), puis agrandissement (**SeedVR2** pour la
qualité, **FlashVSR** pour la vitesse), puis interpolation d'images (RIFE) en dernier. Un agrandisseur image
par image fait scintiller la vidéo ; SeedVR2 et FlashVSR tiennent compte du mouvement. Cet ordre appliqué
après un face swap est ma déduction, aucun guide ne le traite explicitement.

## Ce que ça change dans mes conseils

1. **RAM** : passe à 64 Go si tu peux. C'est ce qui ouvre H3 et LTX-2.5.
2. **Pour démarrer** : inchangé. Profil essentiel du kit (Wan 2.2 + ReActor), plus FaceFusion pour le
   face swap simple.
3. **Pour la meilleure qualité en animation de photo** : installer WanGP à côté de ComfyUI et y essayer H3.
4. **Pour le meilleur face swap vidéo** : Wan Animate d'abord, le flux Reddit ensuite, de préférence avec
   64 Go de RAM.
5. **Pas encore dans le kit** : les fichiers de LTX-2.5, HunyuanVideo 1.5, Qwen Image Edit, Flux.2 Klein,
   SeedVR2 et FlashVSR. Je n'ai pas vérifié leurs liens ; ComfyUI et WanGP les téléchargent eux-mêmes quand
   on ouvre le flux ou le modèle correspondant.

## Sources

- WanGP : https://github.com/deepbeepmeep/WanGP et https://huggingface.co/DeepBeepMeep/MiniMax-H3
- H3 sur une carte 8 Go : https://mountainmeadowsystems.com/writing/minimax-h3-local-8gb-vram
- Besoins de H3 : https://willitrunai.com/blog/minimax-h3-vram-requirements et https://vdf.ai/blog/minimax-h3-local-comfyui/
- H3 contre Wan 2.2 : https://aivideosensei.com/compare/minimax-h3-vs-wan-2-2 et https://minimaxh3.app/posts/minimax-h3-vs-wan-2-2
- Classements des modèles locaux : https://vdf.ai/blog/best-local-video-generation-models/ , https://techsy.io/en/blog/best-ai-video-models , https://reapi.ai/blog/best-open-source-ai-video-models-local-gpu-2026 , https://insiderllm.com/guides/local-ai-video-generation/
- LTX-2.5 sur 5070 Ti : https://smeltcore.com/recipes/ltx-2-5-on-rtx-5070-ti-22b-audio-video-in-16-gb-and-the-decode-trap-three-owners-hit/ et https://www.runcomfy.com/comfyui-workflows/ltx-2-5-gguf-comfyui-image-to-video-with-synced-audio
- RTX 50 et SageAttention : https://github.com/Comfy-Org/ComfyUI/discussions/6643 et https://freakyjolly.com/speed-up-comfyui/
- Édition d'image et BFS : https://dev.to/ai-ksk/flux-2-klein-4b9b-vs-qwen-2511-a-single-and-multi-image-editing-stress-test-14dg , https://www.virse.ai/blog/qwen-image-edit-vs-flux-klein-commercial-image-editing , https://huggingface.co/Alissonerdx/BFS-Best-Face-Swap
- Face swap, panorama : https://www.facefusion.co/best-ai-face-swap-tools
- Agrandissement vidéo : https://docs.comfy.org/tutorials/utility/video-upscale et https://artokun.mintlify.app/blog/video-upscale-comfyui
