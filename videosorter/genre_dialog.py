"""La fenetre « Du meme genre, sur le web » : on part d'une video du disque, et
Prisme cherche, sur la liste de sites de la recherche web, des videos qui lui
ressemblent -- des nouveautes, jamais ce que la bibliotheque possede.

Le travail est dans `genre.py` (sans Qt). Ici : choisir la video, les mots, lancer,
suivre, ouvrir ce qui est trouve.
"""
from __future__ import annotations

import multiprocessing
import queue
from pathlib import Path

import shiboken6
from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

STYLE = """
QWidget#genre { background: #0e1116; }
QWidget#genre QLabel { color: #b9c2cd; font-size: 13px; }
QLabel#gTitle { color: #ffffff; font-size: 17px; font-weight: 700; }
QLabel#gDim { color: #8b94a1; font-size: 12px; }
QLabel#gWarn { color: #d8c05a; font-size: 12px; }
QLineEdit { background: #151a21; border: 1px solid #262e39; border-radius: 6px;
            padding: 6px 9px; color: #e9eef4; font-size: 13px; }
QSpinBox { background: #151a21; border: 1px solid #262e39; border-radius: 6px;
           padding: 4px 6px; color: #e9eef4; }
QPushButton { background: #1b222c; border: 1px solid #2b3542; border-radius: 6px;
              padding: 6px 12px; color: #cdd5df; font-size: 12px; }
QPushButton:hover { background: #232c38; }
QPushButton#gGo { background: #2f6df0; border-color: #2f6df0; color: #ffffff; font-weight: 700; }
QPushButton:disabled { color: #5c6573; }
QListWidget { background: #0b0e13; border: 1px solid #1b222c; border-radius: 8px;
              color: #dfe6ee; font-size: 12px; }
QListWidget::item { padding: 6px; border-radius: 6px; }
QListWidget::item:selected { background: #1d2a40; }
QProgressBar { background: #151a21; border: none; border-radius: 3px; height: 6px; }
QProgressBar::chunk { background: #2f6df0; border-radius: 3px; }
"""

THUMB = QSize(176, 100)


def vocabulary(cfg) -> list:
    """Les mots que les images peuvent evoquer : ceux du dictionnaire de
    Prisme (en anglais, ce que les sites comprennent) et les mots-cles du Labo."""
    from .traduction import FR_EN
    words = {w for values in FR_EN.values() for w in values if len(w) >= 4}
    for tag in (cfg.get("labo_tags", []) if hasattr(cfg, "get") else []) or []:
        if isinstance(tag, str) and tag.strip():
            words.add(tag.strip())
    return sorted(words)


def title_words(path: str) -> list:
    """Les mots du titre, s'il dit quelque chose (pas une suite de lettres)."""
    from .tagging import fold, unreadable_name
    stem = Path(path).stem
    if unreadable_name(path):
        return []
    words = [w for w in fold(stem).replace("_", " ").replace("-", " ").replace(".", " ").split()
             if len(w) >= 3 and not w.isdigit()]
    return words[:4]


def queries_from(terms: list, title: list) -> list:
    """Quelques recherches : les mots du titre, puis les mots-images pris deux
    a deux et seuls. Peu, pour que chaque site ne soit pas parcouru dix fois."""
    out = []
    if title:
        out.append(" ".join(title))
    if len(terms) >= 2:
        out.append(f"{terms[0]} {terms[1]}")
    if terms:
        out.append(terms[0])
    if len(terms) >= 4:
        out.append(f"{terms[2]} {terms[3]}")
    return list(dict.fromkeys(q for q in out if q.strip()))


class GenreWindow(QWidget):
    def __init__(self, window, source: str = ""):
        super().__init__()
        self.setObjectName("genre")
        self.setStyleSheet(STYLE)
        self.setWindowTitle("Du même genre, sur le web")
        self.resize(980, 720)
        self.window = window
        self.cfg = window.cfg
        self.source = ""
        self._running = False
        self._process = None
        self._requests = self._answers = None
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(120)
        self._poll_timer.timeout.connect(self._poll)
        self._rows: dict = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(9)
        title = QLabel("Des vidéos du même genre, sur le web", self)
        title.setObjectName("gTitle")
        lay.addWidget(title)
        hint = QLabel("Prisme regarde plusieurs images de la vidéo choisie, interroge vos sites, "
                      "compare les vignettes, puis ouvre les plus proches et avance dedans pour "
                      "vérifier. Ce que la bibliothèque a déjà est écarté : ne reste que du neuf.",
                      self)
        hint.setObjectName("gDim")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        row = QHBoxLayout()
        self.source_label = QLabel("", self)
        row.addWidget(self.source_label, 1)
        pick = QPushButton("Choisir une autre vidéo…", self)
        pick.clicked.connect(self._pick)
        row.addWidget(pick)
        lay.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Mots à chercher (séparés par des virgules) :", self))
        self.suggest = QPushButton("✦  Les trouver d'après les images", self)
        self.suggest.setToolTip("Le Labo IA regarde la vidéo et propose des mots que les sites "
                                "comprendront. Vous pouvez les corriger.")
        self.suggest.clicked.connect(self._suggest)
        row.addStretch(1)
        row.addWidget(self.suggest)
        lay.addLayout(row)
        self.words = QLineEdit(self)
        self.words.setPlaceholderText("ex. : outdoor couple, beach")
        lay.addWidget(self.words)

        row = QHBoxLayout()
        self.pages = QSpinBox(self)
        self.pages.setRange(1, 10)
        self.pages.setValue(3)
        self.minutes = QSpinBox(self)
        self.minutes.setRange(0, 120)
        self.minutes.setValue(2)
        row.addWidget(QLabel("Pages par site :", self))
        row.addWidget(self.pages)
        row.addSpacing(16)
        row.addWidget(QLabel("Durée minimum (min) :", self))
        row.addWidget(self.minutes)
        row.addSpacing(16)
        self.sites_label = QLabel("", self)
        self.sites_label.setObjectName("gDim")
        row.addWidget(self.sites_label, 1)
        edit = QPushButton("Modifier les sites…", self)
        edit.clicked.connect(lambda: window.open_web_search())
        row.addWidget(edit)
        lay.addLayout(row)

        row = QHBoxLayout()
        self.go = QPushButton("Chercher", self)
        self.go.setObjectName("gGo")
        self.go.clicked.connect(self._toggle)
        row.addWidget(self.go)
        self.say = QLabel("", self)
        self.say.setObjectName("gDim")
        self.say.setWordWrap(True)
        row.addWidget(self.say, 1)
        lay.addLayout(row)
        self.bar = QProgressBar(self)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1)
        lay.addWidget(self.bar)

        self.list = QListWidget(self)
        self.list.setViewMode(QListWidget.ListMode)
        self.list.setIconSize(THUMB)
        self.list.setSpacing(2)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemDoubleClicked.connect(lambda item: self._open(item))
        lay.addWidget(self.list, 1)
        self.footer = QLabel("", self)
        self.footer.setObjectName("gDim")
        lay.addWidget(self.footer)
        self.set_source(source)

    # -- la video de depart ---------------------------------------------------
    def set_source(self, path: str) -> None:
        self.source = str(path or "")
        self.source_label.setText(
            f"Vidéo de départ : <b>{Path(self.source).name}</b>" if self.source
            else "Aucune vidéo choisie : ouvrez-en une, ou choisissez-la ici.")
        self.words.setText(", ".join(queries_from([], title_words(self.source))))
        sites = self._sites()
        self.sites_label.setText(f"{len(sites)} site(s) de la recherche web"
                                 if sites else "Aucun site : ajoutez-en dans la recherche web.")
        self.go.setEnabled(bool(self.source and sites))

    def _pick(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Vidéo de départ", "",
                                              "Vidéos (*.mp4 *.mkv *.avi *.mov *.wmv *.webm *.m4v)")
        if path:
            self.set_source(path)

    def _sites(self) -> list:
        text = self.cfg.get("web_search_sites", "") or ""
        return [line.strip() for line in text.splitlines() if line.strip()]

    # -- l'IA -----------------------------------------------------------------
    def _ready(self) -> bool:
        from . import ia
        if ia.missing():
            self._say("Le Labo IA n'est pas encore prêt : ouvrez-le une fois (le bouton ✦) "
                      "pour qu'il s'installe.")
            return False
        name = self.cfg.get("labo_engine", ia.DEFAULT_ENGINE)
        if not ia.model_on_disk(name):
            self._say("Le modèle du Labo IA n'est pas encore téléchargé : ouvrez le Labo une fois.")
            return False
        return True

    def _duration(self) -> float:
        from .index import INDEX
        try:
            return float((INDEX.probe(self.source) or {}).get("duration") or 0) or 120.0
        except Exception:                               # noqa: BLE001
            return 120.0

    def _suggest(self) -> None:
        if not self.source or not self._ready() or self._running:
            return
        self.suggest.setEnabled(False)
        self._say("Le Labo IA regarde la vidéo…")
        from .media import Tools
        self._send("suggest", {
            "engine": self.cfg.get("labo_engine", ""), "ffmpeg": Tools.ffmpeg,
            "source": self.source, "duration": self._duration(),
            "vocabulary": vocabulary(self.cfg)})

    def _terms(self, found: list) -> None:
        if not shiboken6.isValid(self):
            return
        self.suggest.setEnabled(True)
        if not found:
            self._say("Rien de net dans les images : écrivez vos propres mots.")
            return
        self.words.setText(", ".join(queries_from(found, title_words(self.source))))
        self._say("Mots proposés d'après les images : corrigez-les si besoin, puis Chercher.")

    # -- la recherche ---------------------------------------------------------
    def _toggle(self) -> None:
        if self._running:
            self._send("stop", None)
            self.go.setEnabled(False)
            self._say("Arrêt en cours…")
            return
        self._start()

    def _start(self) -> None:
        queries = [q.strip() for q in self.words.text().split(",") if q.strip()]
        sites = self._sites()
        if not (self.source and queries and sites) or not self._ready():
            if not queries:
                self._say("Écrivez au moins un mot à chercher.")
            return
        from .media import Tools
        self._running = True
        self.go.setText("Arrêter")
        self.suggest.setEnabled(False)
        self.list.clear()
        self._rows = {}
        self.footer.setText("")
        self.bar.setRange(0, 0)
        self._send("run", {
            "engine": self.cfg.get("labo_engine", ""), "ffmpeg": Tools.ffmpeg,
            "ffprobe": Tools.ffprobe, "source": self.source, "duration": self._duration(),
            "sites": sites, "queries": queries,
            "names": [Path(str(v)).name for v in self.window._videos_from_items()],
            "templates": dict(self.cfg.get("web_search_templates", {}) or {}),
            "browser": self.cfg.get("web_download_browser", "") or "",
            "min_duration_s": self.minutes.value() * 60, "pages": self.pages.value()})

    # -- le processus de travail ------------------------------------------------
    def _send(self, kind: str, payload) -> None:
        if self._process is None or not self._process.is_alive():
            from . import genre
            context = multiprocessing.get_context("spawn")
            self._requests, self._answers = context.Queue(), context.Queue()
            # Pas « daemon » : il lance lui-meme le processus du modele.
            self._process = context.Process(target=genre.genre_child, daemon=False,
                                            args=(self._requests, self._answers),
                                            name="prisme-genre")
            self._process.start()
        self._poll_timer.start()
        self._requests.put((kind, payload))

    def _poll(self) -> None:
        while self._answers is not None:
            try:
                kind, value = self._answers.get_nowait()
            except (queue.Empty, OSError, EOFError):
                break
            if kind == "status":
                self._say(value)
            elif kind == "entry":
                self._entry(value)
            elif kind == "terms":
                self._terms(value)
            elif kind == "done":
                if value.get("kind") == "run":
                    self._finished(value.get("report"))
                else:
                    self.suggest.setEnabled(True)
        if (self._process is not None and not self._process.is_alive()
                and (self._running or not self.suggest.isEnabled())):
            self._say("Le processus de recherche s'est arrêté : relancez.")
            self._finished(None)
            self.suggest.setEnabled(True)

    def _say(self, text: str) -> None:
        if shiboken6.isValid(self):
            self.say.setText(text)

    def _finished(self, report) -> None:
        if not shiboken6.isValid(self):
            return
        self._running = False
        self.go.setText("Chercher")
        self.go.setEnabled(bool(self.source and self._sites()))
        self.suggest.setEnabled(True)
        self.bar.setRange(0, 1)
        if report:
            self.footer.setText(
                f"{report.get('found', 0)} résultats lus · {report.get('kept', 0)} proches · "
                f"{report.get('verified', 0)} parcourus · {report.get('owned', 0)} déjà dans la "
                f"bibliothèque écartés · {report.get('same', 0)} copie(s) de la vidéo de départ.")
            if report.get("templates"):
                self.cfg["web_search_templates"] = dict(report["templates"])
                self.cfg.save_soon()
        if not self.list.count():
            self._say("Rien de neuf et de ressemblant pour l'instant : essayez d'autres mots, "
                      "plus de pages, ou d'autres sites.")

    # -- les resultats --------------------------------------------------------
    def _entry(self, entry) -> None:
        if not shiboken6.isValid(self):
            return
        video = entry["video"]
        key = video.page_url
        item = self._rows.get(key)
        if entry.get("dropped"):
            if item is not None:
                self.list.takeItem(self.list.row(item))
                self._rows.pop(key, None)
            return
        if item is None:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, video.page_url)
            self._rows[key] = item
            self.list.addItem(item)
        mark = "✓ vidéo parcourue" if entry["stage"] == 2 else (entry.get("note") or "vignette seule")
        item.setText(f"{round(100 * entry['score'])} %   {video.title}\n"
                     f"{video.source_domain} · {video.duration_label}   —   {mark}")
        item.setData(Qt.UserRole + 1, entry["score"])
        item.setToolTip(video.page_url + "\n\nDouble-clic : ouvrir la page")
        frames = entry.get("frames") or []
        if frames:
            pix = QPixmap(frames[len(frames) // 2] if entry["stage"] == 2 else frames[0])
            if not pix.isNull():
                item.setIcon(QIcon(pix.scaled(THUMB, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        self._sort()
        self._say(f"{self.list.count()} vidéo(s) du même genre, nouvelles pour votre bibliothèque.")

    def _sort(self) -> None:
        items = [self.list.takeItem(0) for _ in range(self.list.count())]
        items.sort(key=lambda it: -float(it.data(Qt.UserRole + 1) or 0))
        for item in items:
            self.list.addItem(item)

    def _open(self, item) -> None:
        if item is not None:
            QDesktopServices.openUrl(QUrl(item.data(Qt.UserRole)))

    def _menu(self, point) -> None:
        item = self.list.itemAt(point)
        if item is None:
            return
        menu = QMenu(self)
        menu.addAction("Ouvrir la page", lambda: self._open(item))
        menu.addAction("Copier le lien",
                       lambda: QGuiApplication.clipboard().setText(item.data(Qt.UserRole)))
        menu.exec(self.list.mapToGlobal(point))

    def closeEvent(self, event):                        # noqa: N802
        self._poll_timer.stop()
        if self._process is not None and self._process.is_alive():
            try:
                self._requests.put(("stop", None))
                self._requests.put(("quit", None))
            except OSError:
                pass
        super().closeEvent(event)
