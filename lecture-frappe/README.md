# Lecture de frappe

Expérience à faire sur soi : retrouver ce qu'on tape à partir du bruit des touches et du mouvement des doigts,
et reconnaître une phrase articulée sans voix. Une seule page, sans installation, sans connexion.
Projet indépendant de Prisme, simplement rangé ici.

## Utiliser

1. Ouvrir `lecture-frappe.html` avec Chrome ou Edge.
2. Calibrer (30 phrases à recopier), en direct ou en important une vidéo filmée au téléphone.
3. Taper sans affichage, ou importer une vidéo de test : l'outil écrit ce qu'il a lu et se note.

L'outil ne lit que la personne et le clavier du calibrage : chaque clavier a son propre bruit.

## Fabriquer la page

Dans un dossier `dl/` :

- `npm pack @mediapipe/tasks-vision@1.5.0`, extrait dans `dl/mp/`
- `hand_landmarker.task` et `face_landmarker.task` (storage.googleapis.com/mediapipe-models)

Puis `node build.js dl lecture-frappe.html`.

## Méthode

- Son : spectrogramme autour de chaque bruit, petit réseau entraîné sur la personne.
- Image : position et déplacement des bouts de doigts (MediaPipe), second réseau.
- Poids son / image réglés sur des phrases mises de côté pendant le calibrage.
- Français : lexique et paires de mots, recherche en faisceau.
- Vidéo importée : calée automatiquement sur les touches relevées pendant la recopie.
- Lèvres : comparaison (DTW) des points de la bouche à quelques phrases apprises.

## Essais

- `tests/simul.js` : décodage, avec de vrais bruits de touches et des mains simulées.
- `tests/film.js` puis `tests/sync.js` : calage d'une vidéo.
- `tests/levres.js` : lèvres, trajectoires simulées.
- `tests/page.js` : page entière dans Chromium, caméra et micro factices.

Aucun essai n'a été fait avec une vraie personne qui tape devant une vraie caméra.

## Sources

- MediaPipe Tasks Vision et modèles (Apache 2.0)
- FrequencyWords, hermitdave (CC BY-SA 4.0) : lexique
- google-books-ngram-frequency, orgtre (CC BY 3.0) : paires de mots
- Keystroke-Datasets, Harrison et al. 2023 : bruits de touches, pour les essais seulement
