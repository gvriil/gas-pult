"""Маршруты «Рабочий стол», ссылки сайтов и «Терминал» (MONOLITH-PLAN §3.2, шаг 7): ссылка — вкладкой в Chrome
рабочего стола, где открывать ссылки сайтов («Запомнить для этого сайта» / «Забыть»), окно «Терминал»
(``ubuntu-shell``), «Рабочий стол» (пропуск и одноразовая ссылка вкладки), мобильный вид сайтов и вкладки Chrome стола
на телефоне (развилка ``POST_P``).

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Функции стола — модуль ``gas_pult/desktop.py`` (раньше — верхний уровень ``webapp``): ``desktop_up``,
``desktop_tab``, ``shell_window`` берутся оттуда при каждом вызове (строка ``x = desktop.x`` — тело как было; тесты
подменяют их в ``desktop``). Права — до вызова, ``H.permit``: ``OWNER_ONLY``, код подтверждения нового входа
(``CONFIRM``) для «Рабочего стола» и «Терминала»; по фокус-ссылке — нет. Вход на стол — до ``permit``, в
``webapp.do_GET`` (``/api/gate/desktop``, ``/desktop-enter``). Таблицы и подписи — ``routes/__init__.py``.
"""

from gas_pult import deskmobile, desktabs, desktop, session_ops, webauth
from gas_pult.desktop import (
    DESKTOP_URL,
    SHELL_WINDOW,
    desk_cookie,
    desk_pass,
    desk_ticket,
    link_pref_set,
    link_prefs,
)


def links_get(self, q: dict):
    """GET /api/links/prefs — где открывать ссылки сайтов (только владелец)"""
    panel = self.panel
    return {"sites": link_prefs(panel.cfg.data)}


def desktop_url(self, b: dict):
    """POST /api/desktop/url — ссылка — вкладкой в Chrome рабочего стола (владелец 17.11)"""
    desktop_up = desktop.desktop_up
    desktop_tab = desktop.desktop_tab
    if not desktop_up():
        raise ValueError("рабочий стол не запущен на сервере (agent-desktop)")
    return desktop_tab(str(b.get("url") or ""))


def links_set(self, b: dict):
    """POST /api/links/prefs — «Запомнить для этого сайта» / «Забыть» в Настройках"""
    panel = self.panel
    return {"sites": link_pref_set(panel.cfg.data, str(b.get("host") or ""), b.get("open"))}


def shell_open(self, b: dict):
    """POST /api/shell/open — «Терминал» рядом с «Ubuntu»: окно ubuntu-shell"""
    panel = self.panel
    shell_window = desktop.shell_window
    with panel.tmux.scope(None):
        return {"id": shell_window(panel.tmux), "name": SHELL_WINDOW}


def desktop_open(self, b: dict):
    """POST /api/desktop/open — «Рабочий стол» (#206): код подтверждения — через CONFIRM"""
    desktop_up = desktop.desktop_up
    if not desktop_up():
        raise ValueError("рабочий стол не запущен на сервере (agent-desktop)")
    uid = self.who()[2]
    uid = uid if uid is not None else webauth.LEGACY
    return ("cookie", desk_cookie(desk_pass(uid)),
            {"url": DESKTOP_URL, "tab": "/desktop-enter?t=" + desk_ticket(uid)})


def desktop_mobile(self, b: dict):
    """POST /api/desktop/mobile — мобильный вид сайтов, пока стол смотрят с телефона (21.11)"""
    desktop_up = desktop.desktop_up
    on = bool(b.get("on"))
    if on and not desktop_up():
        raise ValueError("рабочий стол не запущен на сервере (agent-desktop)")
    return deskmobile.MOBILE.set(on, b.get("w"), b.get("h"), b.get("dpr"))


def desktop_tabs(self, path: str, b: dict):
    """POST_P /api/desktop/tabs, /api/desktop/tabs/shot|act — вкладки Chrome стола на телефоне"""
    desktop_up = desktop.desktop_up
    if not desktop_up():                      # вкладки Chrome стола на телефоне (desktabs.py, 22.11)
        raise ValueError("рабочий стол не запущен на сервере (agent-desktop)")
    if path == "/api/desktop/tabs":
        kw = {"desktop": True} if b.get("desktop") else {}
        return desktabs.TABS.list(b.get("idle"), **kw)
    if path == "/api/desktop/tabs/shot":
        return desktabs.TABS.shot(str(b.get("id") or ""))
    kw = {"ctx": str(b.get("context") or "")} if "context" in b else {}
    return desktabs.TABS.act(str(b.get("op") or ""), str(b.get("id") or ""), str(b.get("url") or ""), **kw)


def _hidden(panel) -> list[str]:
    return list((panel.pult.state() or {}).get("shell_hidden") or [])


def shell_list(self, q: dict):
    """GET /api/shell/list — вкладки терминала: окна ubuntu-shell*, занята ли, скрыта ли, проект и агент"""
    panel = self.panel
    with panel.tmux.scope(None):
        return {"tabs": desktop.shell_list(
            panel.tmux,
            _hidden(panel),
            project_of=lambda w: session_ops.project_name_of(
                panel.cfg.data, w.get("path") or "", getattr(panel.pult, "home", ""),
            ),
        )}


def shell_new(self, b: dict):
    """POST /api/shell/new — «+»: новая вкладка терминала (своё окно tmux)"""
    panel = self.panel
    with panel.tmux.scope(None):
        return {"id": desktop.shell_new(panel.tmux)}


def shell_hide(self, b: dict):
    """POST /api/shell/hide — скрыть или вернуть вкладку: только флаг, окно работает дальше"""
    panel = self.panel
    wid, on = str(b.get("id") or ""), b.get("on") is not False
    hid = [x for x in _hidden(panel) if x != wid] + ([wid] if on else [])
    with panel.tmux.scope(None):
        alive = {t["id"] for t in desktop.shell_list(panel.tmux)}
    panel.pult.set_state(shell_hidden=[x for x in hid if x in alive])
    return {"ok": True}


def shell_end(self, b: dict):
    """POST /api/shell/end — «Завершить вкладку»: закрыть окно терминала (после подтверждения в панели)"""
    panel = self.panel
    with panel.tmux.scope(None):
        return {"ok": desktop.shell_end(panel.tmux, str(b.get("id") or ""))}


GET = {"/api/links/prefs": links_get, "/api/shell/list": shell_list}
POST = {"/api/desktop/url": desktop_url, "/api/links/prefs": links_set, "/api/shell/open": shell_open,
        "/api/shell/new": shell_new, "/api/shell/hide": shell_hide, "/api/shell/end": shell_end,
        "/api/desktop/open": desktop_open, "/api/desktop/mobile": desktop_mobile}
POST_P = {("/api/desktop/tabs", "/api/desktop/tabs/shot", "/api/desktop/tabs/act"): desktop_tabs}
