"""Общее ядро пульта: единые хранилища и tmux для бота (``Pult``) и панели (``Panel``).

Бот и панель — два входа в одно ядро (``docs/ARCHITECTURE.md``). Раньше ``Panel.__init__`` создавал
внутри себя ``Pult(cfg)``, подменял его ``tmux`` на ``spaces.Routed(...)`` уже после создания
``fallback.Switcher`` и заводил вторые экземпляры общих хранилищ (``People``, ``TgLogins``,
``emailcode.Service``, ``chatlog.Log``, ``Funnel``, ``TgDemos``, ``Tasks``, ``Focus``).

``Core`` держит по одному экземпляру этих хранилищ и ``tmux`` и передаётся в ``Pult`` и ``Panel``
через конструктор (композиция). Для ``Panel`` используйте ``Core.for_panel(cfg)`` (оборачивает
``tmux`` в ``spaces.Routed`` и подключает виртуальных пользователей ссылок пространств). Модуль —
нижний слой: не импортирует ни ``bot``, ни ``webapp`` (проверяется в ``tests/test_module_boundaries.py``).
"""

from __future__ import annotations

import os

from gas_pult import (
    chatlog,
    commands,
    emailcode,
    focus,
    funnel,
    offers,
    people,
    projects,
    setup,
    spaces,
    tasks,
    tmux,
    webauth,
)
from gas_pult.config import Config


class Core:
    """Единые хранилища и клиент tmux, разделяемые между ботом и панелью."""

    def __init__(self, cfg: Config, *, tmux_client=None, home: str | None = None, virtual_people: bool = False):
        self.cfg = cfg
        self.home = os.path.expanduser("~") if home is None else home
        self.tmux = tmux.Tmux(cfg.session) if tmux_client is None else tmux_client
        self.journal = commands.Journal(cfg.data / "commands-log.json")
        self.login = setup.Login(cfg.session, cfg.claude, home=self.home)
        self.people = people.People(cfg.data / "people.json", cfg.owners)
        self.logins = webauth.TgLogins(cfg.data / "tg_logins.json")
        self.email = emailcode.Service(cfg.email, self.people, cfg.data / "email_codes.json")
        self.events = chatlog.Log(cfg.data / "chat-events.jsonl")
        self.funnel = funnel.Funnel(cfg.data, cfg.events_keep_days)
        self.offer_tg = offers.TgDemos(cfg.data / "offer_tg.json")
        self.tasks = tasks.Tasks(cfg.data / "tasks.json")
        self.focus = focus.Focus(cfg.data / "focus.json")
        if virtual_people:
            # ссылка на пространство — «тестировщик» на срок ссылки (GAS-38); для Telegram-бота безопасно (uid > 0)
            self.people.virtual = self.focus.person
        self.projects = projects.Store(cfg.data / projects.FILE, self.home)

    @classmethod
    def for_panel(cls, cfg: Config, *, home: str | None = None) -> Core:
        """Сборка ядра для панели: ``spaces.Routed`` поверх ``tmux`` и виртуальные роли ссылок пространств."""
        return cls(cfg, tmux_client=spaces.Routed(tmux.Tmux(cfg.session)), home=home, virtual_people=True)
