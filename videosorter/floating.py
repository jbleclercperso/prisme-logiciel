"""Le lecteur flottant : la video continue, par-dessus tout le reste.

On trie, on ouvre un dossier ou une page web -- et la video disparaissait
derriere. Le lecteur flottant prend le relais, a l'instant ou elle en etait :
une fenetre toujours au premier plan, sans cadre, ou toute la place va a
l'image. Elle se redimensionne par ses bords et se deplace par son titre,
pose discretement en haut a gauche ; la taille choisie reste d'une video a
l'autre (elle prenait les proportions de chacune, et sautait a chaque fois).

C'est le meme lecteur que la fiche (`SinglePlayer`), sans sa pellicule : le
clic met en pause, la molette avance, clic maintenu + molette zoome, le temps
restant et le trait d'avancement sont la, le bandeau de gestes parait au
survol, et le clic droit ouvre les destinations autour du pointeur, comme
partout ailleurs.

Il s'ouvre de deux facons : le bouton ⧉ du bandeau de la fiche (Ctrl+L), ou
tout seul quand Prisme est reduit ou recouvert par une autre application
pendant qu'une video joue (reglage « Lecteur flottant automatique », menu ⋯).
Revenir dans Prisme le referme, et la fiche reprend au meme instant.
"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEvent, QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .icons import icon
from .floatguard import GuardedLabel
from .widgets import OverBar, SinglePlayer, STYLESHEET, app_icon, elide

FLOAT_STYLE = """
QWidget#floatingPlayer { background: #000000; }
"""


def _on_top(widget) -> None:
    """Une fenetre-outil du lecteur (bandeau, trait, pastille) doit passer
    devant lui, donc etre elle aussi au premier plan."""
    widget.setWindowFlag(Qt.WindowStaysOnTopHint, True)


class _TitleChip(QLabel):
    """Le nom de la video, discret, pose sur l'image : on l'attrape pour
    deplacer la fenetre, qui n'a pas de barre de titre."""

    def __init__(self, owner):
        super().__init__(owner, Qt.Tool | Qt.FramelessWindowHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowStaysOnTopHint)
        self.owner = owner
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setStyleSheet(
            "QLabel { background: rgba(0,0,0,110); color: rgba(255,255,255,0.80);"
            " padding: 2px 8px; font-size: 12px; border-radius: 0; }")
        self.setCursor(Qt.SizeAllCursor)
        self.setToolTip("Glisser pour déplacer · double-clic : plein écran")
        self.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            handle = self.owner.windowHandle()
            if handle is not None:
                handle.startSystemMove()
        elif event.button() == Qt.RightButton:
            self.owner.player.radialRequested.emit()

    def mouseDoubleClickEvent(self, event):
        self.owner.toggle_full()


class FloatingPlayer(QWidget):
    """Une fenetre a part, toujours devant, qui lit la video de la fiche."""

    returnRequested = Signal()        # ⏏, Echap : revenir dans Prisme
    dismissRequested = Signal()       # ✕ : se retirer, sans ramener Prisme
    stepRequested = Signal(int)       # ◂ ▸ : la precedente, la suivante
    revealRequested = Signal(str)     # ⌸ : le fichier dans l'explorateur
    radialRequested = Signal()        # clic droit : les destinations
    favoriteRequested = Signal(str)   # ☆ : en favori, ou retire
    keyForwarded = Signal(object)     # une touche de tri, pour la fenetre
    # Les interrupteurs de la fiche, les memes ici : Prisme les tient.
    ultraToggled = Signal(bool)       # ⚡ l'ultra tri
    stayToggled = Signal(bool)        # rester dans ce dossier
    similarToggled = Signal(bool)     # ✦ que des videos qui ressemblent
    # La taille, la place ou le plein ecran choisis : Prisme les retient tout
    # de suite. Retenus seulement a la fermeture, un lecteur referme puis
    # rouvert tout seul (Prisme reduit, puis recouvert) reprenait l'ancienne
    # taille -- on l'avait agrandi pour rien.
    layoutChosen = Signal()
    # 📌 : devant toutes les fenetres, ou une fenetre comme les autres.
    onTopToggled = Signal(bool)
    # 🔊 : couper ou rendre le son ; le volume voulu (0 a 100). Le meme son
    # que Prisme : il n'y avait aucun moyen de le regler d'ici.
    muteRequested = Signal()
    volumeRequested = Signal(int)

    WATCH_MS = 120
    BORDER = 4                        # la marge ou l'on saisit un bord

    def __init__(self, scroll_seconds: int = 5):
        flags = (Qt.Window | Qt.Tool | Qt.WindowStaysOnTopHint
                 | Qt.FramelessWindowHint)
        super().__init__(None, flags)
        self.setObjectName("floatingPlayer")
        self.setWindowTitle("Prisme — lecteur flottant")
        self.setWindowIcon(app_icon())
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(STYLESHEET + FLOAT_STYLE)
        self.setMinimumSize(240, 140)
        self.setMouseTracking(True)
        # Survoler l'image y montre le bandeau meme quand on travaille dans
        # une autre application : c'est tout l'interet de la fenetre.
        self.hover_anytime = True

        layout = QVBoxLayout(self)
        border = self.BORDER
        layout.setContentsMargins(border, border, border, border)
        layout.setSpacing(0)
        self.player = SinglePlayer(5, scroll_seconds, self)
        # Toute la place a l'image : ni pellicule, ni hauteur minimale.
        self.player.hide_strip()
        self.player.video_area.setMinimumHeight(60)
        layout.addWidget(self.player, 1)
        self.player.radialRequested.connect(self.radialRequested)
        self.player.nextRequested.connect(lambda: self.stepRequested.emit(1))
        self.player.cinemaRequested.connect(self.toggle_full)
        for deck in self.player.decks:
            deck.player.mediaStatusChanged.connect(
                lambda status, d=deck: self._when_loaded(d, status))

        self.bar = OverBar(self)
        for text, tip, slot in (
            ("◂", "Précédente   (←)", lambda: self.stepRequested.emit(-1)),
            ("⏯", "Pause, ou reprendre   (Entrée)", self.player.toggle_pause),
            ("▸", "Suivante   (→)", lambda: self.stepRequested.emit(1)),
            ("⌸", "Montrer ce fichier dans l'explorateur", self._reveal),
            ("⛶", "Plein écran, ou revenir   (double-clic)", self.toggle_full),
            ("⏏", "Revenir dans Prisme   (Échap)", self.returnRequested.emit),
            ("✕", "Fermer le lecteur flottant : la vidéo s'arrête, "
                  "Prisme reste où il est", self.dismissRequested.emit),
        ):
            self.bar.add_gesture(text, tip, slot)
        self.bar.add_star(self._star)
        # 📌 : toujours devant, ou pas. Le lecteur reste ouvert et joue ;
        # epingle defait, les autres fenetres peuvent passer par-dessus -- il
        # cachait ce sur quoi l'on travaillait, sans moyen de le faire passer
        # derriere.
        self.on_top = True
        self.pin_button = self.bar.add_gesture("📌", "", self._toggle_on_top)
        # Juste avant ✕, qui reste le dernier, comme partout.
        self.bar.buttons.removeWidget(self.pin_button)
        self.bar.buttons.insertWidget(
            self.bar.buttons.indexOf(self.bar.by_glyph["✕"]), self.pin_button)
        self._dress_pin()
        # 🔊 : un clic coupe ou rend le son, la molette le regle, le survol
        # montre le curseur -- comme le haut-parleur de Prisme. Prisme donne
        # le volume (`volume_of`, `muted_of`).
        self.volume_of = lambda: 100
        self.muted_of = lambda: False
        self.sound_button = self.bar.add_gesture("🔊", "", self.muteRequested.emit)
        self.bar.buttons.removeWidget(self.sound_button)
        self.bar.buttons.insertWidget(
            self.bar.buttons.indexOf(self.pin_button), self.sound_button)
        self.sound_button.installEventFilter(self)
        from .volume import VolumeFlyout
        self.volume_flyout = VolumeFlyout(
            self.sound_button, lambda: self.volume_of(), lambda: self.muted_of(),
            lambda value: self.volumeRequested.emit(int(value)), above=True)
        self._sound_shown = None
        self.refresh_sound()
        # Tout ce que porte le bandeau de la fiche : on trie aussi d'ici.
        self.bar.add_stay(
            "Rester dans ce dossier : ◂ ▸ ne sortent plus du dossier de la vidéo",
            False, self.stayToggled.emit)
        self.bar.add_ultra(
            "Ultra tri (Ctrl+U) : clic gauche sur l'image, on garde et on passe à la "
            "suivante ; clic droit, on la supprime (corbeille de séance, Ctrl+Z).",
            self.ultraToggled.emit)
        self.bar.add_similar(
            "Similaires : ▸ et Espace ne proposent plus que les vidéos qui ressemblent "
            "à celle-ci (l'index du Labo IA), tous dossiers confondus.",
            self.similarToggled.emit)
        # Lecteur retreci : les gestes s'effacent, du moins utile au plus
        # utile, plutot que de deborder de l'image. Pause et ✕ restent ; l'ultra
        # tri part juste avant ▸.
        glyphs = self.bar.by_glyph
        self.bar.spare = ([self.bar.similar, self.bar.stay]
                          + [glyphs[g] for g in ("⌸", "⛶", "◂", "⏏", "☆", "📌", "🔊")]
                          + [self.bar.ultra, glyphs["▸"]])
        self.bar.scrub_source = self.player.scrub_source
        self.bar.seekRequested.connect(self.player.seek_fraction)
        self.player.progressed.connect(self.bar.set_progress)
        # Au repos, le temps restant en haut a droite, comme sur le mur.
        self.player.marks.with_left = True
        self.title = _TitleChip(self)
        for widget in (self.bar, self.player.marks, self.player.marks.left):
            _on_top(widget)

        self.path = ""
        self.name = ""
        self.favorite_of = lambda _path: False
        self.position_text = lambda: ""        # « 12 / 340 », donne par Prisme
        # (rester, ultra, similaires) : l'etat des interrupteurs, donne par Prisme.
        self.switches = lambda: (False, False, False)
        self.note = None              # le bandeau de Prisme, ici (`say`)
        self.auto = False             # ouvert tout seul (Prisme recouvert)
        self._pending_ms = 0

        self.watch = QTimer(self)
        self.watch.setInterval(self.WATCH_MS)
        self.watch.timeout.connect(self._watch)

    # -- ouverture ------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self.isVisible() and bool(self.path)

    def open(self, path: str, name: str, start_ms: int = 0, muted: bool = True,
             geometry=None, full: bool = False) -> None:
        """Montre la fenetre sur cette video, a cet instant -- a la taille et
        a la place retenues, en plein ecran s'il y etait."""
        if not self.isVisible():
            self._opening = True
            self._place(geometry)
            # Ouvert tout seul, il ne prend pas le clavier : on est en train
            # de taper ailleurs. Demande (⧉, Ctrl+L), il le prend.
            self.setAttribute(Qt.WA_ShowWithoutActivating, self.auto)
            if full:
                self.showFullScreen()
            else:
                self.show()
            self._opening = False
            if not self.on_top:
                self._apply_on_top()
            if not self.auto:
                self.raise_()
                self.activateWindow()
        self.player.set_muted(muted)
        self.load(path, name, start_ms)
        self.watch.start()

    def load(self, path: str, name: str, start_ms: int = 0) -> None:
        """Une autre video dans la fenetre deja ouverte (◂ ▸, un tri)."""
        self.path = path
        self.name = name
        self._pending_ms = max(0, int(start_ms))
        # Le nom une seule fois : le titre pose en haut a gauche (qui sert
        # aussi de poignee). Le bandeau le repetait, sur une petite fenetre.
        self.title.setText(elide(name, 70))
        self.title.adjustSize()
        self.setWindowTitle(f"{name} — Prisme")
        self.player.set_item(path, "…")
        deck = self.player.decks[self.player._active]
        self._when_loaded(deck, deck.player.mediaStatus())

    def _when_loaded(self, deck, status) -> None:
        """Des la video chargee : l'instant demande."""
        if deck is not self.player.decks[self.player._active]:
            return
        if os.path.normcase(deck.path) != os.path.normcase(self.path):
            return
        if status not in (QMediaPlayer.MediaStatus.LoadedMedia,
                          QMediaPlayer.MediaStatus.BufferingMedia,
                          QMediaPlayer.MediaStatus.BufferedMedia):
            return
        if self._pending_ms:
            wanted, self._pending_ms = self._pending_ms, 0
            deck.player.setPosition(wanted)

    def position(self) -> int:
        """L'instant atteint, en millisecondes -- ou celui qu'on attend encore."""
        if self._pending_ms:
            return self._pending_ms
        return max(0, self.player.player.position())

    def playing(self) -> bool:
        return (self.player.player.playbackState()
                == QMediaPlayer.PlaybackState.PlayingState)

    def geometry_to_keep(self) -> list:
        rect = self.normalGeometry() if self.isFullScreen() else self.geometry()
        return [rect.x(), rect.y(), rect.width(), rect.height()]

    def _place(self, geometry) -> None:
        """La place retenue, si elle tient encore sur un ecran ; sinon, en bas
        a droite de l'ecran principal, a un quart de sa largeur."""
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1280, 720)
        if geometry and len(geometry) == 4:
            rect = QRect(*[int(v) for v in geometry])
            for candidate in QGuiApplication.screens():
                if candidate.availableGeometry().intersects(rect):
                    self.setGeometry(rect)
                    return
        width = max(420, area.width() // 4)
        height = int(width * 9 / 16) + 2 * self.BORDER
        self.setGeometry(area.right() - width - 24, area.bottom() - height - 48,
                         width, height)

    # -- les bords : on les saisit pour agrandir ------------------------------
    def _edges(self, point) -> Qt.Edges:
        grip = self.BORDER + 4
        edges = Qt.Edges()
        if point.x() <= grip:
            edges |= Qt.LeftEdge
        if point.x() >= self.width() - grip:
            edges |= Qt.RightEdge
        if point.y() <= grip:
            edges |= Qt.TopEdge
        if point.y() >= self.height() - grip:
            edges |= Qt.BottomEdge
        return edges

    def mouseMoveEvent(self, event):
        edges = self._edges(event.position().toPoint())
        if edges in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeFDiagCursor)
        elif edges in (Qt.RightEdge | Qt.TopEdge, Qt.LeftEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeBDiagCursor)
        elif edges & (Qt.LeftEdge | Qt.RightEdge):
            self.setCursor(Qt.SizeHorCursor)
        elif edges & (Qt.TopEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeVerCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            edges = self._edges(event.position().toPoint())
            handle = self.windowHandle()
            if edges and handle is not None:
                handle.startSystemResize(edges)
                return
        super().mousePressEvent(event)

    # -- fermeture ------------------------------------------------------------
    def release(self, target=None) -> None:
        self.player.release(target)

    def close_quietly(self) -> None:
        """Se retire : la video est rendue, les fichiers laches."""
        self.watch.stop()
        self.bar.hide()
        self.title.hide()
        self.player.marks.hide()
        self.player.hide_tally()
        if self.note is not None:
            self.note.hide()
        # Sortir du plein ecran pour se retirer n'est pas un choix : il ne
        # s'oublie pas (`_chosen`).
        self._opening = True
        if self.isFullScreen():
            self.showNormal()
        self._opening = False
        self.player.release()
        self.path = ""
        self.auto = False
        self.hide()

    def closeEvent(self, event):
        # Alt+F4 : on revient dans Prisme, on ne detruit rien.
        event.ignore()
        self.returnRequested.emit()

    # -- gestes ---------------------------------------------------------------
    def _reveal(self) -> None:
        if self.path:
            self.revealRequested.emit(self.path)

    def _star(self) -> None:
        if self.path:
            self.favoriteRequested.emit(self.path)

    def _sync_switches(self) -> None:
        """Les coches suivent celles de Prisme, sans les renvoyer."""
        for box, on in zip((self.bar.stay, self.bar.ultra, self.bar.similar),
                           self.switches()):
            if box.isChecked() != bool(on):
                box.blockSignals(True)
                box.setChecked(bool(on))
                box.blockSignals(False)

    def say(self, text: str, color: str, seconds: int = 4) -> None:
        """Le bandeau de Prisme, sur l'image : Prisme est reduit ou recouvert,
        et « supprimée », « tour complet » ne se lisaient nulle part."""
        if not self.active:
            return
        note = self.note
        if note is None:
            note = self.note = GuardedLabel(
                "", self, Qt.Tool | Qt.FramelessWindowHint
                | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput
                | Qt.WindowStaysOnTopHint)
            note.setAttribute(Qt.WA_ShowWithoutActivating, True)
            note.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            note.setWordWrap(True)
            if not self.on_top:
                note.setWindowFlag(Qt.WindowStaysOnTopHint, False)
            self._note_timer = QTimer(self)
            self._note_timer.setSingleShot(True)
            self._note_timer.timeout.connect(note.hide)
        note.setStyleSheet(
            f"QLabel {{ background: {color}; color: #e9eef4; border-radius: 6px;"
            " padding: 6px 12px; font-weight: 600; font-size: 13px; }")
        note.setText(text)
        self._place_note()
        note.show()
        note.raise_()
        self._note_timer.start(max(1, int(seconds)) * 1000)

    def _place_note(self) -> None:
        area = self.player.video_area
        width = max(160, min(520, area.width() - 24))
        height = self.note.heightForWidth(width)
        if height <= 0:
            height = self.note.sizeHint().height()
        corner = area.mapToGlobal(QPoint((area.width() - width) // 2,
                                         max(8, area.height() - height - 56)))
        self.note.setGeometry(corner.x(), corner.y(), width, height)

    def toggle_full(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    # -- le son -------------------------------------------------------------------
    def refresh_sound(self) -> None:
        """L'icone et l'infobulle du 🔊 d'apres le son de Prisme."""
        from .icons import dress
        volume, muted = int(self.volume_of()), bool(self.muted_of())
        if self._sound_shown == (volume, muted):
            return
        self._sound_shown = (volume, muted)
        silent = muted or volume <= 0
        dress(self.sound_button, "volume-x" if silent else "volume-2", 20,
              color="#ff8a8a" if silent else "#e6edf3")
        self.sound_button.setToolTip(
            ("Son coupé" if muted else f"Volume : {volume} %")
            + " — clic : couper / rendre le son · molette : régler (Ctrl+M, ↑ ↓)")
        if self.volume_flyout.isVisible():
            self.volume_flyout.sync()

    def eventFilter(self, watched, event):
        if watched is getattr(self, "sound_button", None) and event.type() == QEvent.Wheel:
            notches = event.angleDelta().y() / 120.0
            if notches:
                self.volumeRequested.emit(int(self.volume_of()) + int(round(notches * 5)))
            return True
        return super().eventFilter(watched, event)

    # -- devant tout, ou non ----------------------------------------------------
    def set_on_top(self, on: bool) -> None:
        self.on_top = bool(on)
        self._dress_pin()
        self._apply_on_top()

    def _toggle_on_top(self) -> None:
        self.set_on_top(not self.on_top)
        self.onTopToggled.emit(self.on_top)
        self.say("📌 Toujours devant les autres fenêtres" if self.on_top else
                 "Une fenêtre comme les autres : cliquez ailleurs pour passer devant elle",
                 "#8fb4ff")

    def _dress_pin(self) -> None:
        from .icons import dress
        dress(self.pin_button, "pin", 20, color="#f5c542" if self.on_top else "#5c6672")
        self.pin_button.setToolTip(
            "Toujours devant : activé — cliquer pour que les autres fenêtres "
            "puissent passer par-dessus" if self.on_top else
            "Toujours devant : désactivé — cliquer pour qu'il repasse devant tout")

    def _apply_on_top(self) -> None:
        """Le lecteur et ses petites fenetres (bandeau, titre, trait,
        pastilles) devant tout, ou dans l'ordre ordinaire des fenetres."""
        on = self.on_top
        chips = (self.bar, self.title, self.note, self.player.marks,
                 getattr(self.player.marks, "left", None), self.player.tally_chip)
        for chip in chips:
            if chip is None or bool(chip.windowFlags() & Qt.WindowStaysOnTopHint) == on:
                continue
            shown = chip.isVisible()
            chip.setWindowFlag(Qt.WindowStaysOnTopHint, on)
            if shown:
                chip.show()
        # La fenetre elle-meme par Windows, sans changer ses drapeaux Qt :
        # les changer recree la fenetre, et l'image native passait au noir.
        if sys.platform == "win32" and self.isVisible():
            try:
                import ctypes
                topmost, normal = -1, -2
                keep = 0x0001 | 0x0002 | 0x0010     # ni taille, ni place, ni focus
                ctypes.windll.user32.SetWindowPos(
                    ctypes.c_void_p(int(self.winId())),
                    ctypes.c_void_p(topmost if on else normal), 0, 0, 0, 0, keep)
            except (OSError, AttributeError, ValueError):
                pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._chosen()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._chosen()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self._chosen()
            if not self.on_top:
                # Plein ecran ou retour : Qt le reposait devant tout.
                QTimer.singleShot(0, self._apply_on_top)

    def _chosen(self) -> None:
        """La taille ou la place a change : a retenir, si c'est l'utilisateur
        (et non la pose a l'ouverture, ou la fermeture)."""
        if self.isVisible() and self.path and not getattr(self, "_opening", False):
            self.layoutChosen.emit()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            if self.isFullScreen():
                self.showNormal()
            else:
                self.returnRequested.emit()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                self.player.toggle_pause()
            return
        if (key in (Qt.Key_Left, Qt.Key_Right)
                and event.modifiers() & Qt.ShiftModifier):
            # Maj+← / Maj+→ : 10 s en arriere ou en avant.
            self.player.jump(10 if key == Qt.Key_Right else -10)
            return
        if key == Qt.Key_Left and not event.modifiers():
            self.stepRequested.emit(-1)
            return
        if key == Qt.Key_Right and not event.modifiers():
            self.stepRequested.emit(1)
            return
        if key == Qt.Key_F11:
            self.toggle_full()
            return
        if key == Qt.Key_Shift:
            # Maj seule ouvre la mosaique de la fiche, que son relachement
            # referme -- relachement qui n'arrive jamais jusqu'a Prisme :
            # elle restait ouverte, cachee, et la fiche sans bandeau.
            return
        # Le reste (destinations, Suppr, notes, Ctrl+M…) : la fenetre de
        # Prisme sait deja quoi en faire, sur la meme video.
        self.keyForwarded.emit(event)

    # -- bandeau --------------------------------------------------------------
    def _watch(self) -> None:
        """Le bandeau au survol de l'image, le trait fin le reste du temps ;
        le titre toujours, discret, en haut a gauche."""
        if not self.isVisible() or self.isMinimized() or not self.path:
            self.bar.hide()
            self.title.hide()
            self.player.marks.hide()
            self.player.hide_tally()
            return
        area = self.player.video_area
        corner = area.mapToGlobal(QPoint(0, 0))
        spot = QPoint(corner.x() + 6, corner.y() + 6)
        if self.title.pos() != spot:
            self.title.move(spot)
        if self.title.isHidden():
            self.title.show()
            self.title.raise_()
        # La pastille de l'ultra tri, sous le titre.
        self.player.tally_drop = self.title.height() + 2
        self.player.place_tally()
        if self.note is not None and self.note.isVisible():
            self._place_note()
        over = QRect(corner.x(), corner.y(), area.width(),
                     area.height()).contains(QCursor.pos())
        if over:
            self.player.marks.hide()
            self.bar.set_favorite(self.favorite_of(self.path))
            self.bar.set_position(self.position_text())
            self.refresh_sound()
            self._sync_switches()
            wanted = "pause" if self.playing() else "play"
            button = self.bar.pause_button
            if button.property("glyph") != wanted:
                button.setProperty("glyph", wanted)
                button.setIcon(icon(wanted))
            self.bar.place_on(area)
            self.bar.reveal()
        else:
            self.bar.fade_out()
            self.player.marks.set_favorite(self.favorite_of(self.path))
            self.player.marks.place_on(area)


# ---------------------------------------------------------------------------
# Prisme est-il encore visible ?
# ---------------------------------------------------------------------------
def covered(widget, samples: int = 5) -> bool:
    """Vrai si la zone de `widget` est recouverte par une autre application.

    Qt ne sait pas si une fenetre est cachee par une autre. Windows, lui,
    dit quelle fenetre se trouve sous un point de l'ecran : on sonde le
    centre et quelques points autour. Une fenetre de Prisme (bandeau, lecteur
    flottant, dialogue) ne compte pas -- seules celles d'un autre programme.
    """
    if sys.platform != "win32" or widget is None or not widget.isVisible():
        return False
    if QGuiApplication.platformName() != "windows":
        # Hors ecran (les tests), la fenetre n'est pas sur le bureau : ce
        # qu'on trouverait sous ses coordonnees serait une autre fenetre.
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        mine = os.getpid()
        ratio = widget.devicePixelRatioF() or 1.0
        width, height = widget.width(), widget.height()
        points = [(0.5, 0.5), (0.25, 0.25), (0.75, 0.25), (0.25, 0.75),
                  (0.75, 0.75)][:max(1, samples)]
        foreign = 0
        for fx, fy in points:
            spot = widget.mapToGlobal(QPoint(int(width * fx), int(height * fy)))
            point = wintypes.POINT(int(spot.x() * ratio), int(spot.y() * ratio))
            hwnd = user32.WindowFromPoint(point)
            if not hwnd:
                continue
            root = user32.GetAncestor(hwnd, 2) or hwnd       # GA_ROOT
            owner = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(root, ctypes.byref(owner))
            if owner.value != mine:
                foreign += 1
        # La majorite des points : une petite fenetre posee dans un coin ne
        # cache pas la video.
        return foreign * 2 > len(points)
    except (OSError, AttributeError, ValueError):
        return False


