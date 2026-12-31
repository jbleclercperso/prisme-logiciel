# file.sh <part> <total> <conditions...> : rend sa part ; la dernière part finie stabilise puis libère la place
p=$1; t=$2; shift 2; for c in "$@"; do node rendu_m.js plan_m.json $c mob $p/$t; touch mob/$c/fini$p; if [ $(ls mob/$c/fini* | wc -l) = $t ] && mkdir mob/$c/verrou 2>/dev/null; then node caler.js mob/$c && [ $c != vivant ] && rm -rf mob/$c/*.gray; fi; done
