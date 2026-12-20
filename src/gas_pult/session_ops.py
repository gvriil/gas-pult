"""Общий слой операций над сессиями для веб-панели и Telegram-бота («Лагода» v2, PR 2).

Не зависит от ``Panel``: инстанцируется и в веб-панели, и в автономном процессе Telegram-бота ``Pult``.
Содержит:
- ``project_name_of`` / ``format_chat_badge`` — единое определение проекта из ``projects.json`` и подпись чата;
- ``BotModelMenu`` — 4-уровневое инлайн-меню Telegram ``Исполнитель → Поставщик → Модель → Усилие`` с короткими
  токенами (``callback_data`` всегда ≤ 32 байт ASCII при лимите Telegram 64 байта UTF-8);
- ``apply_bot_choice`` — переключение исполнителя/поставщика/модели/усилия для конкретного окна без глобального
  ``/model`` (не перезаписывает ``~/.claude/settings.json``) и с безопасным переносом контекста через ``handoff.py``.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import shlex
import threading
import time
import uuid
from pathlib import Path

from gas_pult import (
    executors,
    fallback,
    gate,
    guest_agents,
    harness,
    lab,
    models,
    notifylevel,
    projects,
    repos,
    setup,
    transcripts,
)
from gas_pult import (
    handoff as chat_handoff,
)
from gas_pult.continuation import WARN

try:
    from gas_pult import agy_journal as _agy
except ImportError:  # pragma: no cover
    _agy = None

# Смена модели закрывает прежнее окно: у него фоновые задачи — спрашиваем; ответ прервался — новое окно его закончит.
BACKGROUND = "У чата есть фоновые задачи — например, сервер или сборка. Перезапуск их остановит."
# Записка агенту (``transcripts.note``): в ленте её нет — до 17.12 она стояла там, будто её написал человек.
CONTINUE_TURN = transcripts.note(
    "Пульт перезапустил окно (сменили модель или поставщика), и твой ответ прервался. Закончи ответ на последнее "
    "сообщение человека. Если последнее действие (команда, запрос во внешний сервис) могло успеть выполниться — "
    "сначала проверь его, не повторяй вслепую; проверить нельзя — спроси человека. О перезапуске и об этой записке не "
    "пиши.")


class NeedForce(ValueError):
    """Действие можно сделать только принудительно (фоновые задачи сессии): человека спросят и повторят с ``force``."""


CLAUDE_EFFORTS = ("auto", "low", "medium", "high", "xhigh", "max")
AGY_EFFORTS = tuple(getattr(_agy, "EFFORTS", ("none", "low", "medium", "high", "xhigh", "max")))
EFFORT_RU = {
    "auto": "Авто",
    "low": "Низкое",
    "medium": "Среднее",
    "high": "Высокое",
    "xhigh": "Очень высокое",
    "max": "Максимум",
}


def project_name_of(data_dir: Path, path: str, home: str = "") -> str:
    """Название проекта из ``projects.json`` для папки окна (или пусто, если папка не в проекте)."""
    if not path:
        return ""
    f = Path(data_dir) / projects.FILE
    if not f.is_file():
        return ""
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    projs = d.get("projects")
    if not isinstance(projs, dict):
        return ""
    norm = os.path.realpath(os.path.expanduser(path))
    for p in projs.values():
        if not isinstance(p, dict) or p.get("deleted_at"):
            continue
        raws = [p.get("path", ""), *(p.get("paths") or ())]
        for raw in raws:
            if not raw:
                continue
            cand = raw.replace("~", home, 1) if home and raw.startswith("~") else os.path.expanduser(raw)
            if os.path.realpath(cand) == norm:
                return str(p.get("name") or "")
    return ""


def format_chat_badge(project_name: str, chat_label: str) -> str:
    """Подпись чата с проектом для шапок и уведомлений Telegram-бота."""
    if project_name and chat_label and project_name.lower() != chat_label.lower():
        return f"📁 {project_name} / {chat_label}"
    return chat_label or project_name or "Чат"


def efforts_for(executor: str, provider: str = "") -> tuple[str, ...]:
    """Доступные уровни усилий для выбранного исполнителя."""
    if executor == "claude" and provider in ("", "claude"):
        return CLAUDE_EFFORTS
    if executor == "antigravity":
        return AGY_EFFORTS
    return ()


def models_for(executor: str, provider: str, cfg_models: list[str] | tuple[str, ...]) -> list[str]:
    """Список моделей для пары (исполнитель, поставщик)."""
    if executor == "claude":
        if provider == "openrouter":
            return list(models.OPENROUTER_APPROVED)
        if provider in ("", "claude"):
            return list(cfg_models or ("fable", "opus", "sonnet", "haiku"))
        prof = models.BY_ID.get(provider)
        if prof and getattr(prof, "models", None):
            return list(prof.models)
        return [""]
    if executor == "antigravity":
        return ["default"]
    if executor == "codex":
        return ["default"]
    return ["default"]


def _dot(x: dict) -> str:
    """✅ готов; ⚠️ выбрать можно, но не проверен; ⛔ недоступен."""
    return "✅" if x.get("status") == "available" else ("⚠️" if x.get("usable") else "⛔")


class BotModelMenu:
    """Хранилище коротких сессий 4-уровневого меню выбора модели в Telegram (TTL 15 мин, callback_data ≤ 32 B)."""

    TTL = 900.0
    MAX = 128

    def __init__(self):
        self._lock = threading.Lock()
        self._items: dict[str, dict] = {}

    def _prune(self, now: float) -> None:
        dead = [k for k, v in self._items.items() if now - v["t"] > self.TTL]
        for k in dead:
            self._items.pop(k, None)
        while len(self._items) > self.MAX:
            oldest = min(self._items, key=lambda k: self._items[k]["t"])
            self._items.pop(oldest, None)

    def start(self, wid: str, reg: dict, cfg_models: list[str] | tuple[str, ...], label: str) -> tuple[str, str, list]:
        now = time.time()
        tok = secrets.token_hex(3)  # 6 ASCII hex chars → mx:<tok>:e:00 <= 15 bytes
        exs = [x for x in (reg.get("executors") or []) if x.get("status") != "missing"]
        if not exs:
            exs = list(reg.get("executors") or [])
        provs = list(reg.get("providers") or [])
        entry = {
            "t": now,
            "wid": wid,
            "label": label,
            "executors": exs,
            "providers": provs,
            "cfg_models": list(cfg_models or ()),
            "step": "exec",
            "exec": "",
            "prov": "",
            "model": "",
            "effort": "",
        }
        with self._lock:
            self._prune(now)
            self._items[tok] = entry
        return (tok, *self._render(tok, entry))

    def get(self, tok: str) -> dict | None:
        with self._lock:
            now = time.time()
            self._prune(now)
            it = self._items.get(tok)
            if it:
                it["t"] = now
            return it

    def step(self, tok: str, action: str, val: str) -> tuple[str, list, dict | None]:
        """Обрабатывает клик меню; возвращает (текст, строки кнопок, готовый выбор или None)."""
        it = self.get(tok)
        if not it:
            return "Меню устарело — откройте выбор исполнителя ещё раз.", [], None

        if action == "back":
            order = ["exec", "prov", "model", "effort", "go"]
            idx = order.index(it["step"]) if it["step"] in order else 0
            while idx > 0:
                idx -= 1
                cand = order[idx]
                if cand == "prov" and it["exec"] != "claude":
                    continue
                if cand == "effort" and not efforts_for(it["exec"], it["prov"]):
                    continue
                if cand == "model" and len(models_for(it["exec"], it["prov"], it["cfg_models"])) <= 1:
                    continue
                it["step"] = cand
                break
            txt, rows = self._render(tok, it)
            return txt, rows, None

        if action == "e" and val.isdigit() and int(val) < len(it["executors"]):
            ex = it["executors"][int(val)]
            it["exec"] = str(ex["id"])
            it["prov"] = "" if it["exec"] == "claude" else it["exec"]
            it["model"] = ""
            it["effort"] = ""
            if it["exec"] == "claude":
                it["step"] = "prov"
            else:
                ms = models_for(it["exec"], it["prov"], it["cfg_models"])
                if len(ms) > 1:
                    it["step"] = "model"
                else:
                    it["model"] = ms[0] if ms and ms[0] != "default" else ""
                    it["step"] = "effort" if efforts_for(it["exec"], it["prov"]) else "go"
            txt, rows = self._render(tok, it)
            return txt, rows, None

        if action == "p" and val.isdigit() and int(val) < len(it["providers"]):
            it["prov"] = str(it["providers"][int(val)]["id"])
            it["model"] = ""
            it["effort"] = ""
            ms = models_for(it["exec"], it["prov"], it["cfg_models"])
            if len(ms) > 1:
                it["step"] = "model"
            else:
                it["model"] = ms[0] if ms and ms[0] != "default" else ""
                it["step"] = "effort" if efforts_for(it["exec"], it["prov"]) else "go"
            txt, rows = self._render(tok, it)
            return txt, rows, None

        if action == "m" and val.isdigit():
            ms = models_for(it["exec"], it["prov"], it["cfg_models"])
            if int(val) < len(ms):
                m = ms[int(val)]
                it["model"] = "" if m == "default" else m
                it["step"] = "effort" if efforts_for(it["exec"], it["prov"]) else "go"
            txt, rows = self._render(tok, it)
            return txt, rows, None

        if action == "f":
            effs = efforts_for(it["exec"], it["prov"])
            if val in effs:
                it["effort"] = val
                it["step"] = "go"
            txt, rows = self._render(tok, it)
            return txt, rows, None

        if action == "go" and val in ("0", "1", "0f", "1f"):     # «f» — остановить фоновые задачи окна
            choice = {
                "wid": it["wid"],
                "executor": it["exec"],
                "provider": it["prov"] or it["exec"],
                "model": it["model"],
                "effort": it["effort"],
                "keep": val[0] == "1",
                "force": val[1:] == "f",
            }
            return "", [], choice

        txt, rows = self._render(tok, it)
        return txt, rows, None

    def _render(self, tok: str, it: dict) -> tuple[str, list]:
        head = f"🎛 {it['label']}"
        st = it["step"]
        rows: list[list[tuple[str, str]]] = []
        if st == "exec":
            for i, x in enumerate(it["executors"]):
                dot = _dot(x)
                title = str(x.get("title") or x.get("id"))
                rows.append([(f"{dot} {title}", f"mx:{tok}:e:{i}")])
            return f"{head}\nШаг 1 — выберите исполнителя:", rows

        if st == "prov":
            for i, p in enumerate(it["providers"]):
                dot = _dot(p)
                title = str(p.get("title") or p.get("id"))
                rows.append([(f"{dot} {title}", f"mx:{tok}:p:{i}")])
            rows.append([("‹ Назад", f"mx:{tok}:back")])
            return f"{head}\nИсполнитель: {it['exec']}\nШаг 2 — выберите поставщика:", rows

        if st == "model":
            ms = models_for(it["exec"], it["prov"], it["cfg_models"])
            row: list[tuple[str, str]] = []
            for i, m in enumerate(ms):
                lbl = m.split("/")[-1] if "/" in m else (m or "По умолчанию")
                row.append((lbl, f"mx:{tok}:m:{i}"))
                if len(row) == 2:
                    rows.append(row)
                    row = []
            if row:
                rows.append(row)
            rows.append([("‹ Назад", f"mx:{tok}:back")])
            return f"{head}\nИсполнитель: {it['exec']} ({it['prov']})\nШаг 3 — выберите модель:", rows

        if st == "effort":
            effs = efforts_for(it["exec"], it["prov"])
            row = []
            for lvl in effs:
                row.append((EFFORT_RU.get(lvl, lvl), f"mx:{tok}:f:{lvl}"))
                if len(row) == 3:
                    rows.append(row)
                    row = []
            if row:
                rows.append(row)
            rows.append([("‹ Назад", f"mx:{tok}:back")])
            return f"{head}\nМодель: {it['model'] or 'по умолчанию'}\nШаг 4 — выберите усилие (Effort):", rows

        summary = [f"Исполнитель: {it['exec']}"]
        if it["prov"] and it["prov"] != it["exec"]:
            summary.append(f"Поставщик: {it['prov']}")
        if it["model"]:
            summary.append(f"Модель: {it['model']}")
        if it["effort"]:
            summary.append(f"Усилие: {EFFORT_RU.get(it['effort'], it['effort'])}")
        rows = [
            [("🔄 Продолжить с контекстом", f"mx:{tok}:go:1")],
            [("🆕 Начать заново", f"mx:{tok}:go:0")],
            [("‹ Назад", f"mx:{tok}:back")],
        ]
        return f"{head}\n" + "\n".join(summary) + "\nКак переключить чат?", rows


def keep_choice(pult, old: str, new: str, model: str = "", effort: str = "", active: bool = False):
    """Окно чата пересоздано (``old`` → ``new``): его модель, усилие и уровень уведомлений — за ним. Пустые модель и
    усилие — выбора нет: записанное под номером ``new`` — от другого чата (после перезагрузки сервера номера окон
    начинаются заново). ``active`` — сделать окно активным в боте; прежнее было активным — остаётся."""
    def change(st: dict) -> dict:
        out: dict = {"notify_levels": notifylevel.moved(st, old, new)}
        for k, v in (("window_models", model), ("window_efforts", effort)):
            out[k] = {i: x for i, x in (st.get(k) or {}).items() if i not in (old, new)} | ({new: v} if v else {})
        if active or st.get("active") == old:            # чужое окно активным не делаем
            out["active"] = new
        return out
    pult.edit_state(change)


BOT_MENU = BotModelMenu()


def registry_for_bot(pult, uid=None) -> dict:
    """Срез реестра исполнителей и поставщиков для Telegram-бота без зависимости от Panel."""
    owners = pult.cfg.owners
    who = uid if uid is not None else owners[0]
    st = {**setup.status(pult.cfg.claude), "at": time.time()}
    state = lab.of(pult.cfg).mine(pult.state(), who in owners)
    return executors.registry(state=state, countries=pult.countries(who), owner=who in owners, setup_st=st,
                              data=pult.cfg.data, names=list(pult.cfg.models))


def apply_bot_choice(
    pult,
    w: dict,
    *,
    executor: str,
    provider: str,
    model: str = "",
    effort: str = "",
    keep: bool = True,
    uid=None,
    force: bool = False,
) -> dict:
    """Переключает конкретное окно из Telegram-бота без глобального ``/model`` (не трогает ``settings.json``).
    Фоновые задачи окна без ``force`` не останавливает (``NeedForce``). Под замком чата: в это же время модель могли
    сменить в панели (``Pult.switching``)."""
    with pult.switching(w) as now:
        return _apply_bot_choice(pult, now or w, executor, provider, model, effort, keep, uid, force)


def take_over(pult, w: dict, to: str) -> dict:
    """Чат сам продолжает на другой подписке — нынешняя не отвечает (``Pult.lab_next``). Новый агент сразу отвечает на
    оставшееся без ответа. Замок чата — у вызывающего."""
    return _apply_bot_choice(pult, w, to, to, "", "", True, None, False, answer=True)


def _apply_bot_choice(pult, w: dict, executor: str, provider: str, model: str, effort: str, keep: bool, uid,
                      force: bool, answer: bool = False) -> dict:
    target_profile = provider if executor == "claude" else executor
    if uid is not None and not models.allowed(gate.vendor(target_profile), pult.countries(uid)):
        raise ValueError("этот поставщик запрещён настройками страны")
    if uid is not None and uid not in pult.cfg.owners and (
            no := gate.why(target_profile, person=uid, state=pult.state())):
        raise ValueError(no)
    if target_profile == "openrouter" and model and model not in models.OPENROUTER_APPROVED:
        raise ValueError("эта модель не разрешена для OpenRouter")

    chat = pult.as_chat(w)                               # чей разговор продолжаем: агент окна мог не успеть начать свой
    src_h = harness.of(chat)
    dst_is_agent = target_profile in harness.JOURNAL_ONLY
    home = pult.home_of(w)
    st = pult.state()
    path = w["path"]

    hfile, hprompt, go, plan = None, "", None, None
    old_sid, src_title = str(chat.get("sid") or ""), src_h.title or src_h.name
    chats = projects.Store(pult.cfg.data / projects.FILE, pult.home).read
    rules = lab.of(pult.cfg)                             # чат тестового профиля — без подключений владельца
    mine = rules.of_window(getattr(pult, "focus", None), w)

    if dst_is_agent:
        h_dst = harness.HARNESSES[target_profile]
        new_sid = str(uuid.uuid4()) if target_profile == "pi" else ""
        kw = {}
        if target_profile == "antigravity" and effort in AGY_EFFORTS:
            kw["effort"] = effort
        kw.update(guest_agents.kw(target_profile, getattr(pult, "focus", None), w, cfg=pult.cfg))   # гость или владелец
        cmd = h_dst.launch(new_sid, resume=False, path=path, **kw)
        mark = target_profile
    else:
        models.check_model(target_profile, model or "")
        cmd = models.command(pult.cfg.claude, target_profile, st, home=home, path=path, model=model)
        cmd += repos.flags(st, path)                     # подключённые папки — как у панели
        if model:
            cmd += f" --model {shlex.quote(model)}"
        if target_profile == "claude" and effort in CLAUDE_EFFORTS and effort != "auto":
            cmd += f" --effort {effort}"
        if keep and src_h.name == "claude" and old_sid:  # та же сессия или новая с контекстом — решает одно место
            go = pult.go_on(chat, home, target_profile, model)
            new_sid = go.sid
            cmd = models.join(getattr(go, "env", ""), cmd, go.tail)
        elif keep and old_sid:                           # чат вёл другой агент
            plan = pult.carry.from_agent(old_sid, home, target_profile, st)
            new_sid = plan.sid
            rules.seal(mine, new_sid)
            tail = pult.carry.rights(old_sid, new_sid, projects.chat_id_of(chats(), old_sid))
            cmd = models.join("", cmd, tail + plan.flags())
        else:
            new_sid = str(uuid.uuid4())
            rules.seal(mine, new_sid)
            cmd = models.join("", cmd, f"{pult.carry.rights(old_sid, new_sid)} --session-id {new_sid}")
        mark = target_profile

    # Штатно закрываем старый процесс (одно правило с панелью) и открываем новое окно с теми же метаданными
    interrupted, draft = pult.left_open(w, keep)
    interrupted = interrupted or answer
    if w.get("stopped") or w.get("sleep"):               # агента в окне уже нет — закрываем оболочку
        with contextlib.suppress(RuntimeError, OSError):
            pult.tmux.kill(w["id"])
    elif pult.leave(w, force) == "background":
        raise NeedForce(BACKGROUND)

    rep = {}
    if go:                                               # прежний процесс закрыт — журнал дописан
        rep = go.carry(uid=uid, interrupted=interrupted)
    elif plan:
        rep = pult.carry.write(plan, chats(), chat, home, profile=target_profile, model=model, state=st,
                               interrupted=interrupted, by=str(uid or ""))
    elif keep and old_sid:
        hfile, rep = pult.carry.for_agent(chats(), chat, home, target_profile, state=st, interrupted=interrupted,
                                          by=str(uid or ""),
                                          google_ok=target_profile == "codex" and not w.get("focus") and not home
                                          and not answer)         # сам пульт данные Google другой модели не отдаёт
        hprompt = chat_handoff.prompt(hfile, from_title=src_title, answer=interrupted) if hfile else ""
    if interrupted and not hprompt and not rep.get("error"):
        hprompt = CONTINUE_TURN
    wid = pult.open_next(draft, w["name"], path, cmd, mark=mark, by=str(w.get("by") or ""), sid=new_sid)
    if go:
        go.join()
    elif keep and old_sid and new_sid:
        pult.chat_moved(path, old_sid, new_sid, str(w.get("focus") or "").split())
    elif keep and old_sid:
        pult.tmux.set_prev(wid, old_sid)                 # сессию агент назовёт сам — свяжет панель (join_prev)
    if w.get("focus"):
        with contextlib.suppress(OSError, LookupError):
            pult.tmux.set_focus(wid, str(w["focus"]))
    pult.focus.move(w["id"], wid)
    getattr(pult, "note_moved", lambda *a: None)(w["id"], wid)
    if routes := getattr(pult, "routes", None):
        routes.moved(w["id"], wid)

    if target_profile == "claude":                       # выбор человека (или «Авто» профиля): после сна — подписка
        pult.edit_state(lambda now: {"claude_pinned": fallback.pin(now, new_sid)})
    keep_choice(pult, w["id"], wid, model, effort, active=not answer)
    pult.carry.lead(new_sid or (old_sid if keep else ""), target_profile, model, effort, own=not answer)

    if hprompt:
        threading.Thread(target=pult.say_when_ready, args=(wid, hprompt, "handoff"), daemon=True).start()

    warn = WARN if rep.get("error") else pult.carry.off_warning(old_sid, h_dst.title) if dst_is_agent else ""
    return {"id": wid, "executor": executor, "provider": target_profile, "model": model, "effort": effort,
            "handoff": bool(hfile or plan) and not rep.get("error"), **({"warn": warn} if warn else {}),
            **({"draft": draft} if draft else {})}
