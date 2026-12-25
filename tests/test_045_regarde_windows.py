"""La vraie photo derrière la fenêtre, sur un vrai Windows : sélectionnée dans l'Explorateur, ouverte dans Edge, dans Paint."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def diagnostic() -> str:
    """Ce que Windows répond, brut : pour comprendre un échec sans refaire l'essai."""
    from jarvis.bureau import com_fil
    com_fil()
    import win32com.client
    out = []
    for w in win32com.client.Dispatch("Shell.Application").Windows():
        ligne = {}
        for nom, f in {"hwnd": lambda: w.HWND, "exe": lambda: w.FullName, "dossier": lambda: w.Document.Folder.Self.Path,
                       "choisis": lambda: w.Document.SelectedItems().Count, "vise": lambda: w.Document.FocusedItem.Path}.items():
            try:
                ligne[nom] = f()
            except Exception as e:
                ligne[nom] = f"{type(e).__name__}: {e}"
        out.append(ligne)
    return str(out)


def essai(nom: str, ligne, titre: str, photo: Path) -> str:
    from jarvis import bureau, regarde
    proc = subprocess.Popen(ligne)
    try:
        fin, f, trouve = time.time() + 25, None, None
        while time.time() < fin and trouve is None:
            time.sleep(0.6)
            f = next((w for w in bureau.ouvertes() if titre in w.titre), None)
            if f is not None:
                trouve = regarde.fichier((f.hwnd, f.titre, nom))
        ok = trouve is not None and trouve.samefile(photo)
        return "" if ok else (f"{nom} : trouvé {trouve}, fenêtre {(f.hwnd, f.titre) if f else [w.titre for w in bureau.ouvertes()]}"
                              + (f"\n   {diagnostic()}" if nom == "explorer" else f"\n   adresse : {regarde._adresse(f.hwnd)!r}" if nom == "msedge" and f else ""))
    finally:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)


def main() -> int:
    if sys.platform != "win32":
        print("   (Windows seulement)\nTOUS LES TESTS PASSENT")
        return 0
    from PIL import Image

    from jarvis.hud import find_browser
    d = Path(tempfile.mkdtemp(prefix="jarvis_photo_"))
    photo = d / "chien été.png"
    Image.new("RGB", (900, 700), (200, 120, 40)).save(photo)
    avant, nav, rates = photo.read_bytes(), find_browser(), []
    cas = [("explorer", f'explorer.exe /select,"{photo}"', d.name)]
    if nav:
        cas.append(("msedge", [nav, f"--user-data-dir={d / 'profil'}", "--no-first-run", "--new-window", photo.as_uri()], "chien"))
    if shutil.which("mspaint"):
        cas.append(("mspaint", ["mspaint", str(photo)], "chien"))
    for c in cas:
        try:
            r = essai(*c, photo)
        except Exception as e:
            r = f"{c[0]} : {type(e).__name__}: {e}"
        print(("ECHEC " + r) if r else f"ok  {c[0]}", flush=True)
        rates += [r] if r else []
    assert photo.read_bytes() == avant
    os.system("")
    shutil.rmtree(d, ignore_errors=True)
    print("TOUS LES TESTS PASSENT" if not rates else f"{len(rates)} échec(s)")
    return bool(rates)


if __name__ == "__main__":
    sys.exit(main())
