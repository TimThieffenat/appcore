"""Main window: the pages, and their navigation buttons.

- Phone in landscape (default): icon rail on the left, narrow (icon +
  short word); each page takes all the rest of the screen.
- Phone in portrait (ORIENTATION = "portrait" in app_info.py): navigation
  bar at the bottom, under the thumb; the home page's button
  (HOME_PAGE) stands out (in the middle of the bar, for example).
  `set_nav_visible(False)` hides the bar (a full-screen game…).

The window opens on the home page (HOME_PAGE: its position or its icon's
name; the first one by default).

Pages come from the app (main.py): a list of (label, icon, class),
the label marked N_() (translated here), the icon a name from appcore/icons.py
or from the app's icons.py. A page can have:
- app_paused() / app_resumed(): the app goes to the background / comes back;
- handle_key(event) -> bool: keys (Android Back, Esc, digits…),
  True if the page handled it. Otherwise Back returns to the home page;
- PRO = True (class attribute): reserved to the Pro version (pro.py), a gold
  padlock on its icon until Pro is bought (see pro_ui.gate).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from appcore import app, pro, sound
from appcore.app_signals import bus
from appcore.i18n import tr
from appcore.icons import nav_icon
from appcore.style import current_palette

log = logging.getLogger(__name__)


def settings_index(pages) -> int:
    """The settings page (the one whose class comes from appcore.page_settings),
    else the last one."""
    from appcore.page_settings import SettingsPage
    for i, (_, _, page_class) in enumerate(pages):
        if isinstance(page_class, type) and issubclass(page_class, SettingsPage):
            return i
    return max(0, len(pages) - 1)

# Android puts the app aside (screen off, Home button, another app): its
# drawing surface is destroyed. Nothing must draw or play any more.
PAUSED_STATES = (Qt.ApplicationState.ApplicationSuspended,
                 Qt.ApplicationState.ApplicationHidden)

RAIL_WIDTH = 84
NAV_HEIGHT = 62                   # bottom bar (portrait)
BUTTON_MIN, BUTTON_MAX = 32, 50   # height of a rail button (depends on the screen)
# Fewer pages: bigger buttons (at most BIG_BUTTON_MAX, PerfectPitch)
FEW_PAGES, BIG_BUTTON_MAX = 5, 64


class MainWindow(QMainWindow):
    def __init__(self, pages) -> None:
        super().__init__()
        self.pages = list(pages)
        self.portrait = app.portrait()
        self.home = app.home_page(self.pages)
        self.setWindowTitle(app.name())
        if self.portrait:
            self.resize(420, 860)
            self.setMinimumSize(320, 520)
        else:
            self.resize(1000, 480)
            self.setMinimumSize(560, 300)

        rail = QFrame()
        self.rail = rail
        if self.portrait:             # bottom bar
            rail.setObjectName("navBar")
            rail.setFixedHeight(NAV_HEIGHT)
            rail_layout = QHBoxLayout(rail)
            rail_layout.setContentsMargins(4, 4, 4, 6)
            rail_layout.setSpacing(2)
        else:                         # rail on the left
            rail.setObjectName("rail")
            rail.setFixedWidth(RAIL_WIDTH)
            rail_layout = QVBoxLayout(rail)
            rail_layout.setContentsMargins(6, 4, 6, 4)
            rail_layout.setSpacing(1)

        self.stack = QStackedWidget()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[tuple[QToolButton, str]] = []

        for index, (label, icon, page_class) in enumerate(self.pages):
            button = QToolButton()
            button.setObjectName("navButton")
            button.setText(tr(label))
            button.setToolTip(tr(label))
            button.setCheckable(True)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if self.portrait:
                home = index == self.home
                button.setObjectName("navHome" if home else "navButton")
                button.setIconSize(QSize(28, 28) if home else QSize(22, 22))
                button.setFixedHeight(NAV_HEIGHT - 10)
                # the same width for every button, whatever its label or icon
                # size: the bar is split into equal slots, the home page centred
                # when it is in the middle
                button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                button.setMinimumWidth(1)
                rail_layout.addWidget(button, 1)
            else:
                button.setIconSize(QSize(20, 20))
                button.setFixedSize(RAIL_WIDTH - 12, 41)  # adjusted to the screen height
                rail_layout.addWidget(button)
            self.group.addButton(button, index)
            self.buttons.append((button, icon))
            self.stack.addWidget(page_class())
        if not self.portrait:
            rail_layout.addStretch(1)

        self.group.idClicked.connect(self._show_page)
        self.group.button(self.home).setChecked(True)
        self.stack.setCurrentIndex(self.home)
        self._refresh_icons()
        bus.settings_changed.connect(self._refresh_icons)
        bus.pro_changed.connect(self._refresh_icons)

        central = QWidget()
        layout = QVBoxLayout(central) if self.portrait else QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        if self.portrait:
            layout.addWidget(self.stack, 1)
            layout.addWidget(rail)
        else:
            layout.addWidget(rail)
            layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self._app_paused = False

    def set_nav_visible(self, visible: bool) -> None:
        """Shows or hides the rail / the bottom bar (a full-screen game…)."""
        self.rail.setVisible(visible)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self.portrait:
            self._fit_rail(event.size().height())

    def _fit_rail(self, window_height: int) -> None:
        """The rail buttons share the screen height: every page stays
        visible from a small phone to a desktop. The height is the window's
        new one: the rail itself is only laid out after this event, and its
        former height made buttons too tall, which then overlapped."""
        count = len(self.buttons)
        if not count:
            return
        available = window_height - 8 - (count - 1)
        biggest = BIG_BUTTON_MAX if count <= FEW_PAGES else BUTTON_MAX
        height = int(max(BUTTON_MIN, min(biggest, available / count)))
        # the biggest icon that leaves room for the label under it (measured:
        # it depends on the phone's font); none fits: the icons alone
        style = Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        probe = self.buttons[0][0]
        probe.setToolButtonStyle(style)
        for icon in (24, 22, 20, 18, 16, 14):
            probe.setIconSize(QSize(icon, icon))
            if probe.sizeHint().height() <= height:
                break
        else:
            icon, style = 20, Qt.ToolButtonStyle.ToolButtonIconOnly
        for button, _ in self.buttons:
            button.setFixedSize(RAIL_WIDTH - 12, height)
            button.setIconSize(QSize(icon, icon))
            button.setToolButtonStyle(style)

    def _show_page(self, index: int) -> None:
        sound.playback().stop()  # a page's sound does not carry over to the next one
        self.stack.setCurrentIndex(index)
        log.info("page: %s", self.pages[index][0] if 0 <= index < len(self.pages) else index)

    def show_page(self, index: int) -> None:
        """Shows a page as if its button had been tapped (without sound)."""
        if 0 <= index < len(self.buttons):
            self.group.button(index).setChecked(True)
            self.stack.setCurrentIndex(index)

    # --- Keys: Back (Android), Esc, digits… --------------------------------------------
    def keyPressEvent(self, event) -> None:
        page = self.stack.currentWidget()
        if hasattr(page, "handle_key") and page.handle_key(event):
            event.accept()
            return
        if (event.key() in (Qt.Key.Key_Back, Qt.Key.Key_Escape)
                and self.stack.currentIndex() != self.home):
            self.show_page(self.home)    # Back from another page: the home page
            event.accept()
            return
        super().keyPressEvent(event)

    # --- Background (Android) ----------------------------------------------------------
    def on_app_state_changed(self, state) -> None:
        """Connected to QApplication.applicationStateChanged (see boot.py)."""
        log.info("app state: %s", getattr(state, "name", state))
        if state in PAUSED_STATES:
            self.pause_app()
        elif state == Qt.ApplicationState.ApplicationActive:
            self.resume_app()

    def _pages(self) -> list[QWidget]:
        return [self.stack.widget(i) for i in range(self.stack.count())]

    def pause_app(self) -> None:
        """The app goes to the background: stop the sound, the microphone and the
        timers that redraw the screen (otherwise Qt draws on a destroyed
        surface: "eglSwapBuffers failed", black screen when coming back)."""
        if self._app_paused:
            return
        self._app_paused = True
        sound.playback().stop(fade=False)   # right away: the app no longer runs
        for page in self._pages():
            if hasattr(page, "app_paused"):
                page.app_paused()

    def resume_app(self) -> None:
        """Back to the foreground: restart what needs it and
        redraw everything on the new surface."""
        if not self._app_paused:
            return
        self._app_paused = False
        pro.start()          # Pro purchase checked again (Java asks Google Play)
        for page in self._pages():
            if hasattr(page, "app_resumed"):
                page.app_resumed()
        self.update()
        # the Android surface can arrive right after the signal: second pass
        QTimer.singleShot(250, self.update)

    def _refresh_icons(self, *_) -> None:
        """Navigation icons in the theme's colours; a page reserved to the Pro
        version (page class with PRO = True, see pro_ui.py) carries a gold
        padlock until Pro is bought."""
        pal = current_palette()
        locked = not pro.is_pro()
        for index, (button, icon) in enumerate(self.buttons):
            if locked and self._is_pro_page(index):
                from appcore.pro_ui import locked_icon
                button.setIcon(locked_icon(icon, pal["muted"], pal["accent_text"]))
            else:
                button.setIcon(nav_icon(icon, pal["muted"], pal["accent_text"]))

    def _is_pro_page(self, index: int) -> bool:
        return getattr(self.pages[index][2], "PRO", False) is True

    def open_pro(self) -> None:
        """Shows what the Pro version opens (Settings › "Discover Pro"…): here,
        the first page reserved to Pro. An app with another place for it (a
        sheet…) overrides this method."""
        for index in range(len(self.pages)):
            if self._is_pro_page(index):
                self.show_page(index)
                return
