# Frappe filmée

Mesure, sur soi-même, ce qu'une caméra placée de trois quarts face retrouve de ce qu'on tape sur son téléphone (lettres et pavé numérique), par les seuls mouvements des doigts : ni l'écran ni le clavier ne sont visibles.

- `page/` : la page (téléphone et ordinateur), sans étape de construction.
  - `app.js` : parcours et rapport ; `travail.js` : calculs en arrière-plan.
  - `moteur/` : stabilisation (`cale.js`), appuis et positions (`doigts.js`), français (`langue.js`), points et intervalles de confiance (`mesures.js`), lecture des vidéos (`demux.js`), réseau (`reseau.js`), calcul rapide (`calcul.js`, compilé depuis `calcul.c`).
  - `donnees/` : mots et suites de mots du français.
- `banc/` : contrôles. `unites.js` (rapide), `scene/` (mains 3D filmées sous différents angles et qualités, puis lues par le vrai parcours : `juge.js`), `page/` (page testée de bout en bout), `francais/` (fabrication des suites de mots).

## Principe

1. L'utilisateur recopie des phrases et des chiffres sur son téléphone pendant qu'il est filmé : le programme apprend ses gestes.
2. Il tape ensuite des textes secrets. Le programme n'en reçoit que le début et la fin, les lit sur la vidéo, puis les compare à la vérité.

Rien n'est préappris : le modèle ne vaut que pour la personne, la position et la vidéo du calibrage. La vidéo ne quitte pas le navigateur.

## Sources

Fréquences de mots : sous-titres français. Suites de mots comptées sur [ParaCrawl v9](https://paracrawl.eu).
