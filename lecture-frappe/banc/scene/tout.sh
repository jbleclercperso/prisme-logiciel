# juge toutes les conditions au fur et à mesure qu'elles sont prêtes
for c in android vivant cote60 sombre haut bas un messagerie plat redresse p360 i60 loin1080 pres1080 flou remue index gauche profil fonce i15 pire face p1080 p480 loin deplace; do while [ ! -f mob/$c.par ] || [ ! -f chi/$c.par ]; do sleep 15; done; sleep 3; nice -n 5 node juge.js $c; done
