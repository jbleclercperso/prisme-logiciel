"""Enregistrer un artefact (0.45) : PDF, Word (.docx) ou Markdown, dans Documents\\Jarvis.

Le PDF est la page de l'encadré elle-même (thème clair, mise en page d'impression), imprimée par Edge ou Chrome sans
fenêtre. Le Word est écrit ici, sans bibliothèque : titres, listes, tableaux, citations, code et cases à cocher y sont
de vrais styles Word. Aucun accès à Internet."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

DOSSIER: Path | None = None             # remplacé pendant les essais


def dossier() -> Path:
    if DOSSIER is not None:
        return DOSSIER
    try:
        from .tools.files import _known_folders
        base = Path(_known_folders()["documents"])
    except Exception:
        base = Path.home() / "Documents"
    return base / "Jarvis"


def nom_fichier(titre: str) -> str:
    """Un nom que Windows accepte, lisible : « A ou B ? » → « A ou B »."""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(titre or ""))
    n = re.sub(r"\s+", " ", n).strip(" .")[:80].strip(" .")
    if re.fullmatch(r"(?i)(?:con|prn|aux|nul|com\d|lpt\d)", n):
        n += " (Jarvis)"
    return n or time.strftime("Document du %d-%m-%Y")


def _libre(chemin: Path) -> Path:
    k, p = 2, chemin
    while p.exists():
        p = chemin.with_name(f"{chemin.stem} ({k}){chemin.suffix}")
        k += 1
    return p


def _lieu(lieu: str) -> tuple[Path, str]:
    """« sur mon bureau », « dans mes téléchargements » : le dossier, et comment le dire. D'origine : Documents, dossier Jarvis."""
    if lieu in ("bureau", "telechargements", "documents") and DOSSIER is None:
        try:
            from .tools.files import _known_folders
            return Path(_known_folders()[lieu]), {"bureau": "sur le bureau", "telechargements": "dans Téléchargements", "documents": "dans Documents"}[lieu]
        except (ImportError, KeyError):
            pass
    return dossier(), "dans Documents, dossier Jarvis"


def enregistrer(item: dict, fmt: str = "pdf", lieu: str = "") -> dict:
    from . import artefacts
    fmt = {"word": "docx", "doc": "docx", "markdown": "md", "texte": "md", "txt": "md"}.get(fmt.lower().strip(" ."), fmt.lower().strip(" ."))
    if fmt not in ("pdf", "docx", "md"):
        fmt = "pdf"
    md = artefacts.en_markdown(item)
    if not md:
        return {"ok": False, "message": "Cet encadré ne s'enregistre pas."}
    d, ou = _lieu(lieu)
    try:
        d.mkdir(parents=True, exist_ok=True)
        chemin = _libre(d / f"{nom_fichier(item.get('titre', ''))}.{fmt}")
        if fmt == "md":
            chemin.write_text(md.rstrip() + "\n", encoding="utf-8")
        elif fmt == "docx":
            ecrire_docx(md, chemin, item.get("titre", ""))
        else:
            erreur = ecrire_pdf(item, md, chemin)
            if erreur:                                      # pas de navigateur : le document n'est pas perdu
                chemin = _libre(d / f"{nom_fichier(item.get('titre', ''))}.docx")
                ecrire_docx(md, chemin, item.get("titre", ""))
                return {"ok": True, "chemin": str(chemin), "nom": chemin.name,
                        "message": f"{erreur} Je l'ai enregistré en Word, {ou}."}
    except OSError as e:
        return {"ok": False, "message": f"Je n'ai pas pu l'enregistrer : {e.strerror or e}."}
    nom = {"pdf": "en PDF", "docx": "en Word", "md": "en Markdown"}[fmt]
    return {"ok": True, "chemin": str(chemin), "nom": chemin.name, "message": f"Enregistré {nom} {ou}.", "ou": ou}


# --------------------------------------------------------------------------- PDF
def ecrire_pdf(item: dict, md: str, chemin: Path) -> str:
    """Imprime la page de l'artefact en PDF. Renvoie « » si le fichier est là, sinon pourquoi."""
    from . import artefacts
    from .hud import find_browser
    exe = find_browser()
    if not exe:
        return "Je n'ai pas trouvé Edge ni Chrome pour faire le PDF."
    if item.get("genre") != "document":
        item = {**item, "genre": "document", "donnees": {"md": md, "coches": (item.get("donnees") or {}).get("coches")}}
    page = artefacts.page_autonome([item]).replace("<head>", "<head><script>window.IMPRESSION = true;</script>", 1)
    with tempfile.TemporaryDirectory(prefix="jarvis-pdf-", ignore_cleanup_errors=True) as tmp:
        src, sortie = Path(tmp) / "page.html", Path(tmp) / "sortie.pdf"
        src.write_text(page, encoding="utf-8")
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
               "--disable-background-networking", "--disable-component-update", "--disable-sync", "--no-pings",      # rien ne sort du PC
               f"--user-data-dir={Path(tmp) / 'profil'}", "--no-pdf-header-footer", "--virtual-time-budget=3000",
               f"--print-to-pdf={sortie}", src.as_uri()]
        if hasattr(os, "geteuid") and os.geteuid() == 0:    # essais sous Linux, en root
            cmd.insert(1, "--no-sandbox")
        try:
            subprocess.run(cmd, timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=0x08000000 if sys.platform == "win32" else 0)
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"[document] PDF : {type(e).__name__}")
        for _ in range(20):                                 # Edge rend parfois la main avant d'avoir fini d'écrire
            if sortie.exists() and sortie.stat().st_size > 800:
                break
            time.sleep(0.25)
        if not sortie.exists() or sortie.stat().st_size < 800:
            return "Le PDF n'a pas pu être fait."
        chemin.write_bytes(sortie.read_bytes())
    return ""


# --------------------------------------------------------------------------- lecture du markdown (blocs)
def blocs(md: str) -> list[dict]:
    """[{"t": h|p|ul|ol|table|quote|code, …}] : les mêmes blocs que la page (artefacts_document.js)."""
    out: list[dict] = []
    lignes = str(md or "").replace("\r", "").split("\n")
    i = 0
    while i < len(lignes):
        x = lignes[i]
        s = x.strip()
        if not s:
            i += 1
            continue
        if s.startswith("```"):
            j = i + 1
            while j < len(lignes) and not lignes[j].strip().startswith("```"):
                j += 1
            out.append({"t": "code", "lang": s[3:].strip(), "texte": "\n".join(lignes[i + 1:j])})
            i = j + 1
            continue
        m = re.match(r"(#{1,6})\s*(\S.*?)\s*#*$", s)
        if m:
            out.append({"t": "h", "n": min(4, len(m.group(1))), "texte": m.group(2)})
            i += 1
            continue
        if re.fullmatch(r"(?:[-*_]\s*){3,}", s):
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lignes) and re.fullmatch(r"\|?[\s:|-]*-[\s:|-]*\|?", lignes[i + 1].strip() or "x"):
            rows = []
            while i < len(lignes) and lignes[i].strip().startswith("|"):
                rows.append([c.strip() for c in re.split(r"(?<!\\)\|", lignes[i].strip().strip("|"))])
                i += 1
            n = len(rows[0])
            out.append({"t": "table", "tete": rows[0], "lignes": [(r + [""] * n)[:n] for r in rows[2:]]})
            continue
        if s.startswith(">"):
            q = []
            while i < len(lignes) and lignes[i].strip().startswith(">"):
                if q and re.match(r">\s*(?:\*\*)?(?:à retenir|astuce|conseil|attention|important|verdict|note|en bref)\b", lignes[i].strip(), re.I):
                    break
                q.append(lignes[i].strip().lstrip("> ").rstrip())
                i += 1
            out.append({"t": "quote", "texte": "\n".join(q)})
            continue
        m = re.match(r"(\s*)([-*•+]|\d{1,3}[.)])\s+(.*)$", x)
        if m:
            ordre = m.group(2)[0].isdigit()
            debut = int(m.group(2)[:-1]) if ordre else 1        # « 4. » après un bloc de code : la liste continue
            items = []
            while i < len(lignes):
                y = lignes[i]
                k = re.match(r"(\s*)([-*•+]|\d{1,3}[.)])\s+(.*)$", y)
                if k and (len(k.group(1)) >= 2 or k.group(2)[0].isdigit() == ordre):
                    c = re.match(r"\[([ xX])\]\s*(.*)$", k.group(3))
                    items.append({"n": 1 if len(k.group(1)) >= 2 and items else 0, "texte": c.group(2) if c else k.group(3),
                                  "case": None if not c else c.group(1) != " "})
                elif y.strip() and items and y.startswith("  "):
                    items[-1]["texte"] += " " + y.strip()
                elif not y.strip() and i + 1 < len(lignes) and re.match(r"(\s*)([-*•+]|\d{1,3}[.)])\s+", lignes[i + 1]) \
                        and re.match(r"\s*(\S)", lignes[i + 1]).group(1).isdigit() == ordre:
                    pass
                else:
                    break
                i += 1
            out.append({"t": "ol" if ordre else "ul", "items": items, "debut": debut})
            continue
        p = [s]
        i += 1
        while i < len(lignes) and lignes[i].strip() and not (len(p[-1]) > 110 and re.search(r"[.!?…»]$", p[-1])) and not re.match(r"\s*(?:#{1,6}\s*\S|```|>|\||[-*•+]\s+|\d{1,3}[.)]\s+)", lignes[i]):
            p.append(lignes[i].strip())
            i += 1
        out.append({"t": "p", "texte": "\n".join(p)})
    return out


# --------------------------------------------------------------------------- Word
_INLINE = re.compile(r"(`[^`]+`|\*\*\*.+?\*\*\*|\*\*.+?\*\*|__.+?__|(?<![\w*])\*(?!\s)[^*\n]+?\*(?!\w)|(?<!\w)_(?!\s)[^_\n]+?_(?!\w)|!?\[[^\]]*\]\([^)\s]*\))")


def _runs(texte: str, gras: bool = False, ital: bool = False, extra: str = "") -> str:
    out = []
    for k, ligne in enumerate(texte.split("\n")):
        if k:
            out.append("<w:r><w:br/></w:r>")
        for m in _INLINE.split(ligne):
            if not m:
                continue
            g, i, mono, t = gras, ital, False, m
            if m.startswith("`") and m.endswith("`") and len(m) > 2:
                mono, t = True, m[1:-1]
            elif m.startswith("***") and m.endswith("***") and len(m) > 6:
                g = i = True
                t = m[3:-3]
            elif (m.startswith("**") and m.endswith("**") or m.startswith("__") and m.endswith("__")) and len(m) > 4:
                g, t = True, m[2:-2]
            elif re.fullmatch(r"!?\[[^\]]*\]\([^)\s]*\)", m):
                a, b = re.match(r"!?\[([^\]]*)\]\(([^)\s]*)\)", m).groups()
                t = a if m.startswith("!") or not b.startswith("http") or a == b else f"{a} ({b})"
            elif m[0] in "*_" and m[-1] == m[0] and len(m) > 2:
                i, t = True, m[1:-1]
            pr = ("<w:b/>" if g else "") + ("<w:i/>" if i else "")
            if mono:
                pr = '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>' + pr + '<w:sz w:val="20"/><w:shd w:val="clear" w:color="auto" w:fill="F1F1F4"/>'
            t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t)
            out.append(f"<w:r><w:rPr>{pr}{extra}</w:rPr><w:t xml:space=\"preserve\">{escape(t)}</w:t></w:r>")
    return "".join(out)


def _para(texte: str, style: str = "", pr: str = "", **k) -> str:
    st = f'<w:pStyle w:val="{style}"/>' if style else ""
    return f"<w:p><w:pPr>{st}{pr}</w:pPr>{_runs(texte, **k)}</w:p>"


_BORD = '<w:{0} w:val="single" w:sz="{1}" w:space="0" w:color="{2}"/>'


def _table(b: dict) -> str:
    n = max(1, len(b["tete"]))
    total = 9360
    poids = [max(15, min(40, max(len(r[c]) if c < len(r) else 0 for r in [b["tete"]] + b["lignes"]))) for c in range(n)]
    larg = [max(900, total * p // sum(poids)) for p in poids]
    num = [bool(b["lignes"]) and all(re.fullmatch(r"[\s\d.,%€$+\-–/]*\d[\s\d.,%€$+\-–/]*(?:\w{1,3})?", (r[c] or "").replace("*", "")) for r in b["lignes"] if (r[c] or "").strip())
           and any((r[c] or "").strip() for r in b["lignes"]) for c in range(n)]

    def cellule(t: str, c: int, tete: bool) -> str:
        bords = _BORD.format("bottom", 8 if tete else 4, "3F3F46" if tete else "E4E4E7")
        return (f'<w:tc><w:tcPr><w:tcW w:w="{larg[c]}" w:type="dxa"/><w:tcBorders>{bords}</w:tcBorders><w:vAlign w:val="center"/></w:tcPr>'
                + _para(re.sub(r"<br\s*/?>", "\n", t).replace("\\|", "|"), "Cellule", '<w:keepNext/>' if tete else "" + ('<w:jc w:val="right"/>' if num[c] else ""), gras=tete) + "</w:tc>")
    rows = ['<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>' + "".join(cellule(t, c, True) for c, t in enumerate(b["tete"])) + "</w:tr>"]
    for r in b["lignes"]:
        rows.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>' + "".join(cellule(t, c, False) for c, t in enumerate(r)) + "</w:tr>")
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(larg)}" w:type="dxa"/><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="100" w:type="dxa"/>'
            '<w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>' + "".join(f'<w:gridCol w:w="{x}"/>' for x in larg)
            + "</w:tblGrid>" + "".join(rows) + '</w:tbl><w:p><w:pPr><w:spacing w:after="80"/></w:pPr></w:p>')


def _style(ident: str, nom: str, ppr: str, rpr: str, base: str = "Normal", suite: str = "") -> str:
    b = f'<w:basedOn w:val="{base}"/>' if ident != "Normal" else ""
    s = f'<w:next w:val="{suite}"/>' if suite else ""
    d = ' w:default="1"' if ident == "Normal" else ""
    return f'<w:style w:type="paragraph"{d} w:styleId="{ident}"><w:name w:val="{nom}"/>{b}{s}<w:qFormat/><w:pPr>{ppr}</w:pPr><w:rPr>{rpr}</w:rPr></w:style>'


_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_POLICE = '<w:rFonts w:ascii="Segoe UI" w:hAnsi="Segoe UI" w:cs="Segoe UI" w:eastAsia="Segoe UI"/>'


def _titre_style(n: int, taille: int, avant: int, apres: int, coul: str = "18181B") -> str:
    return _style(f"Titre{n}", f"heading {n}", f'<w:keepNext/><w:spacing w:before="{avant}" w:after="{apres}" w:line="264" w:lineRule="auto"/><w:outlineLvl w:val="{n - 1}"/>',
                  f'<w:b/><w:color w:val="{coul}"/><w:sz w:val="{taille}"/>', suite="Normal")


def _styles() -> str:
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {_W}><w:docDefaults><w:rPrDefault><w:rPr>{_POLICE}<w:color w:val="27272A"/>'
            '<w:sz w:val="22"/><w:lang w:val="fr-FR"/></w:rPr></w:rPrDefault><w:pPrDefault/></w:docDefaults>'
            + _style("Normal", "Normal", '<w:spacing w:after="140" w:line="300" w:lineRule="auto"/>', "")
            + _titre_style(1, 44, 0, 80) + _titre_style(2, 28, 360, 100) + _titre_style(3, 24, 240, 60) + _titre_style(4, 22, 200, 40)
            + _style("SousTitre", "Subtitle", '<w:spacing w:after="320"/>', '<w:color w:val="71717A"/><w:sz w:val="23"/>')
            + _style("Encadre", "Quote", '<w:pBdr><w:left w:val="single" w:sz="18" w:space="12" w:color="A1A1AA"/></w:pBdr><w:shd w:val="clear" w:color="auto" w:fill="F6F6F8"/>'
                     '<w:spacing w:before="200" w:after="200"/><w:ind w:left="284" w:right="120"/>', '<w:color w:val="3F3F46"/>')
            + _style("Code", "Code", '<w:shd w:val="clear" w:color="auto" w:fill="F4F4F6"/><w:spacing w:after="0" w:line="264" w:lineRule="auto"/><w:ind w:left="170" w:right="170"/>',
                     '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:noProof/><w:sz w:val="19"/>')
            + _style("Liste", "List Paragraph", '<w:spacing w:after="80"/>', "")
            + _style("Cellule", "Cellule", '<w:spacing w:before="60" w:after="60" w:line="264" w:lineRule="auto"/>', '<w:sz w:val="20"/>') + "</w:styles>")


def _numerotation(debuts: list) -> str:
    def niv(k, fmt, txt, police=""):
        return (f'<w:lvl w:ilvl="{k}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/><w:lvlText w:val="{txt}"/><w:lvlJc w:val="left"/>'
                f'<w:pPr><w:ind w:left="{425 + 425 * k}" w:hanging="340"/></w:pPr><w:rPr>{police}<w:color w:val="71717A"/></w:rPr></w:lvl>')
    out = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {_W}>',
           '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>' + niv(0, "bullet", "•") + niv(1, "bullet", "–") + "</w:abstractNum>",
           '<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>' + niv(0, "decimal", "%1.") + niv(1, "bullet", "–") + "</w:abstractNum>",
           '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>']
    out += [f'<w:num w:numId="{k + 2}"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="{d}"/></w:lvlOverride></w:num>' for k, d in enumerate(debuts)]
    return "".join(out) + "</w:numbering>"


def ecrire_docx(md: str, chemin: Path, titre: str = "") -> None:
    corps, nums, deb = [], [], True
    bl = blocs(md)
    if not any(b["t"] == "h" and b["n"] == 1 for b in bl) and titre:
        bl.insert(0, {"t": "h", "n": 1, "texte": titre})
    for k, b in enumerate(bl):
        t = b["t"]
        if t == "h":
            corps.append(_para(re.sub(r"\*\*", "", b["texte"]), f"Titre{b['n']}"))
        elif t == "p":
            sous = deb and k and bl[k - 1]["t"] == "h" and bl[k - 1]["n"] == 1 and re.fullmatch(r"[*_][^*_].*[*_]", b["texte"])
            corps.append(_para(b["texte"].strip("*_") if sous else b["texte"], "SousTitre" if sous else ""))
            deb = False
        elif t == "quote":
            corps.append(_para(b["texte"], "Encadre"))
        elif t == "code":
            corps += [_para("", "Code")] + ['<w:p><w:pPr><w:pStyle w:val="Code"/></w:pPr><w:r><w:t xml:space="preserve">' + escape(re.sub(r"[\x00-\x08\x0b-\x1f]", "", x)) + "</w:t></w:r></w:p>"
                                            for x in b["texte"].split("\n")] + [_para("", "Code"), _para("")]
        elif t == "table":
            corps.append(_table(b))
        else:
            if t == "ol":
                nums.append(b["debut"])
            for it in b["items"]:
                if it["case"] is not None:
                    corps.append(_para(it["texte"], "Liste", '<w:tabs><w:tab w:val="left" w:pos="425"/></w:tabs><w:ind w:left="425" w:hanging="340"/>').replace(
                        "</w:pPr>", '</w:pPr><w:r><w:rPr><w:rFonts w:ascii="Segoe UI Symbol" w:hAnsi="Segoe UI Symbol" w:eastAsia="Segoe UI Symbol"/></w:rPr>'
                        f'<w:t>{"☑" if it["case"] else "☐"}</w:t></w:r><w:r><w:tab/></w:r>', 1))
                else:
                    n = len(nums) + 1 if t == "ol" else 1
                    corps.append(_para(it["texte"], "Liste", f'<w:numPr><w:ilvl w:val="{it["n"]}"/><w:numId w:val="{n}"/></w:numPr>'))
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_W}><w:body>' + "".join(corps)
           + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1300" w:right="1270" w:bottom="1300" w:left="1270" w:header="600" w:footer="600" w:gutter="0"/></w:sectPr></w:body></w:document>')
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ct = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    fichiers = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                               f'<Override PartName="/word/document.xml" ContentType="{ct}.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="{ct}.styles+xml"/>'
                               f'<Override PartName="/word/numbering.xml" ContentType="{ct}.numbering+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="word/document.xml"/>'
                       '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>',
        "word/_rels/document.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                        f'<Relationship Id="rId1" Type="{rel}/styles" Target="styles.xml"/><Relationship Id="rId2" Type="{rel}/numbering" Target="numbering.xml"/></Relationships>',
        "docProps/core.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                             'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                             f'<dc:title>{escape(titre)}</dc:title><dc:creator>Jarvis</dc:creator><dcterms:created xsi:type="dcterms:W3CDTF">{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}</dcterms:created></cp:coreProperties>',
        "word/document.xml": doc, "word/styles.xml": _styles(), "word/numbering.xml": _numerotation(nums)}
    with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, contenu in fichiers.items():
            z.writestr(nom, contenu)


# --------------------------------------------------------------------------- presse-papiers
def texte_simple(md: str) -> str:
    """Le document en texte propre, sans dièses ni étoiles : ce qui se colle dans un mail ou un bloc-notes."""
    net = lambda t: re.sub(r"!?\[([^\]]*)\]\(([^)\s]*)\)", lambda m: m.group(1) if not m.group(2).startswith("http") else f"{m.group(1)} ({m.group(2)})", t)      # noqa: E731
    net2 = lambda t: re.sub(r"\*\*|__|`|(?<![\w*])\*(?=\S)|(?<=\S)\*(?![\w*])", "", re.sub(r"<br\s*/?>", " ", net(t)))        # noqa: E731
    out = []
    for b in blocs(md):
        t = b["t"]
        if t == "h":
            out.append(net2(b["texte"]))
        elif t in ("p", "quote"):
            out.append(net2(b["texte"]).strip("_"))
        elif t == "code":
            out.append(b["texte"])
        elif t == "table":
            out.append("\n".join("\t".join(net2(c) for c in r) for r in [b["tete"]] + b["lignes"]))
        else:
            k, lignes = b["debut"], []
            for it in b["items"]:
                marque = ("[x] " if it["case"] else "[ ] ") if it["case"] is not None else "   – " if it["n"] else f"{k}. " if t == "ol" else "• "
                k += t == "ol" and not it["n"]
                lignes.append(marque + net2(it["texte"]))
            out.append("\n".join(lignes))
    return "\n\n".join(x for x in out if x.strip())


def html_simple(md: str) -> str:
    """Le document en HTML sobre : collé dans Word ou Outlook, il garde ses titres, son gras et ses tableaux."""
    def ligne(t: str) -> str:
        out = []
        for m in _INLINE.split(t):
            if not m:
                continue
            k = re.fullmatch(r"!?\[([^\]]*)\]\(([^)\s]*)\)", m)
            if len(m) > 2 and m[0] == m[-1] == "`":
                out.append(f"<code>{escape(m[1:-1])}</code>")
            elif len(m) > 6 and m.startswith("***") and m.endswith("***"):
                out.append(f"<b><i>{escape(m[3:-3])}</i></b>")
            elif len(m) > 4 and m[:2] == m[-2:] and m[:2] in ("**", "__"):
                out.append(f"<b>{escape(m[2:-2])}</b>")
            elif k:
                u = k.group(2)
                out.append(f'<a href="{escape(u, {chr(34): "&quot;"})}">{escape(k.group(1))}</a>' if re.match(r"https?://", u) and not m.startswith("!") else escape(k.group(1)))
            elif len(m) > 2 and m[0] in "*_" and m[-1] == m[0]:
                out.append(f"<i>{escape(m[1:-1])}</i>")
            else:
                out.append(escape(re.sub(r"<br\s*/?>", " ", m)))
        return "".join(out).replace("\n", "<br>")
    out = []
    for b in blocs(md):
        t = b["t"]
        if t == "h":
            out.append(f"<h{b['n']}>{ligne(b['texte'].replace('**', ''))}</h{b['n']}>")
        elif t == "p":
            out.append(f"<p>{ligne(b['texte'])}</p>")
        elif t == "quote":
            out.append(f"<blockquote>{ligne(b['texte'])}</blockquote>")
        elif t == "code":
            out.append(f"<pre>{escape(b['texte'])}</pre>")
        elif t == "table":
            c = lambda tag, r: "<tr>" + "".join(f'<{tag} style="border:1px solid #ccc;padding:4px 8px;text-align:left">{ligne(x)}</{tag}>' for x in r) + "</tr>"     # noqa: E731
            out.append('<table style="border-collapse:collapse">' + c("th", b["tete"]) + "".join(c("td", r) for r in b["lignes"]) + "</table>")
        else:
            tag = "ol" if t == "ol" else "ul"
            out.append(f"<{tag}{' start=' + chr(34) + str(b['debut']) + chr(34) if t == 'ol' and b['debut'] != 1 else ''}>"
                       + "".join(f"<li>{('☑ ' if it['case'] else '☐ ') if it['case'] is not None else ''}{ligne(it['texte'])}</li>" for it in b["items"]) + f"</{tag}>")
    return "\n".join(out)


def format_html(fragment: str) -> bytes:
    """Le format « HTML Format » du presse-papiers de Windows : des positions en octets, puis la page."""
    tete = "Version:0.9\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\nStartFragment:{:010d}\r\nEndFragment:{:010d}\r\n"
    avant, apres = "<html><body>\r\n<!--StartFragment-->", "<!--EndFragment-->\r\n</body></html>"
    n0 = len(tete.format(0, 0, 0, 0).encode())
    n1 = n0 + len(avant.encode())
    n2 = n1 + len(fragment.encode("utf-8"))
    return (tete.format(n0, n2 + len(apres.encode()), n1, n2) + avant + fragment + apres).encode("utf-8")


def presse_papiers(texte: str, html: str = "") -> bool:
    """Texte simple et version mise en forme, ensemble : chaque logiciel prend ce qu'il sait coller."""
    if sys.platform != "win32" or not html:
        from . import presse
        presse.copier(texte)
        return True
    import ctypes
    from ctypes import wintypes as w
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [w.UINT, ctypes.c_size_t], ctypes.c_void_p
    k.GlobalLock.argtypes, k.GlobalLock.restype = [ctypes.c_void_p], ctypes.c_void_p
    k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [ctypes.c_void_p]
    u.SetClipboardData.argtypes, u.SetClipboardData.restype = [w.UINT, ctypes.c_void_p], ctypes.c_void_p
    u.OpenClipboard.argtypes = [ctypes.c_void_p]
    u.CreateWindowExW.restype = ctypes.c_void_p
    u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [ctypes.c_void_p] * 4
    u.DestroyWindow.argtypes = [ctypes.c_void_p]
    # une fenêtre à nous, invisible : sans propriétaire, EmptyClipboard ne garde pas les données
    fen = u.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    try:
        for _ in range(20):                                 # un autre logiciel s'en sert : on insiste un quart de seconde
            if u.OpenClipboard(fen):
                break
            time.sleep(0.015)
        else:
            return False
        try:
            u.EmptyClipboard()
            fait = False
            for fmt, donnees in ((13, texte.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le", "replace") + b"\0\0"),
                                 (u.RegisterClipboardFormatW("HTML Format"), format_html(html) + b"\0")):
                h = k.GlobalAlloc(0x0002, len(donnees))
                p = k.GlobalLock(h) if h else None
                if not p:
                    continue
                ctypes.memmove(p, donnees, len(donnees))
                k.GlobalUnlock(h)
                if u.SetClipboardData(fmt, h):              # la mémoire appartient alors à Windows
                    fait = True
                else:
                    k.GlobalFree(h)
            return fait
        finally:
            u.CloseClipboard()
    finally:
        if fen:
            u.DestroyWindow(fen)
