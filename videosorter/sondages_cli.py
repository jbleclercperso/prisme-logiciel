"""Poser un brouillon de sondage depuis un texte, sans passer par la fenetre.

    python -m videosorter.sondages_cli texte.txt [--source "Magazine"]

Le texte suit `sondages.parse_draft`. Le brouillon est ecrit chez Prisme et,
quand un partage est connu, dans la copie du NAS : Prisme en cours ne le perd
pas a sa prochaine sauvegarde (il reunit les deux copies). Il apparait dans
« Sondages… » apres une retouche, ou a la reouverture de la fenetre.
"""
from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list) -> int:
    from . import config, sondages
    source = ""
    reward = None
    args = list(argv)
    if "--reward" in args:
        at = args.index("--reward")
        reward = int(args[at + 1]) if at + 1 < len(args) else None
        del args[at:at + 2]
    if "--source" in args:
        at = args.index("--source")
        source = args[at + 1] if at + 1 < len(args) else ""
        del args[at:at + 2]
    if not args:
        print(__doc__)
        return 2
    text = Path(args[0]).read_text(encoding="utf-8")
    survey = sondages.draft_from_text(text, source, reward if reward is not None else sondages.REWARD)
    if survey is None:
        print("Aucune question trouvee dans ce texte.")
        return 1
    targets = [config.PRIVATE_DIR / sondages.FILE_NAME]
    try:
        from .nas_publish import FOLDER
        import json
        saved = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
        for root in saved.get("roots") or []:
            share = Path(root) / FOLDER / "etat"
            if share.exists():
                targets.append(share / sondages.FILE_NAME)
                break
    except Exception:                                   # noqa: BLE001
        pass
    for path in targets:
        known = sondages.load(path)
        sondages.save(path, sondages.merge([survey], known))
        print("Ecrit :", path)
    print(f"Brouillon « {survey['title']} » : {len(survey['items'])} question(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
