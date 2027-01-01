"""Notion для пульта по ключу интеграции (internal integration): поиск, чтение страниц и баз — сразу; запись
(дописать текст в страницу, создать страницу) — только черновиком и после «Да» человека.

Не зависит от harness и от OAuth claude.ai: ключ интеграции — в файле ``~/.config/gastech-mcp/notion.token``
(0600; путь — ``GAS_NOTION_KEY_FILE``). Ключ создаётся в notion.so/profile/integrations → «New integration» (Internal):
секрет вида ``ntn_…`` или ``secret_…``. Интеграция видит только страницы, которыми с ней поделились
(страница → «…» → «Connections» → добавить интеграцию) — клиент сам решает, что открыть. Версия API
``2022-06-28`` (поддерживается Notion); адрес — ``GAS_NOTION_BASE``. Контракт — docs/CONNECTORS.md, описание —
docs/connectors/notion.md.
Источник: developers.notion.com/reference/intro (сверено 20.12.2026).
"""

from __future__ import annotations

import re
import sys

if __package__:
    from . import _core
else:                                                  # запуск файлом: python3 notion_mcp.py
    import _core

SVC = "notion"
NAME = "Notion"
VERSION_HDR = "2022-06-28"
THROTTLE = _core.Throttle(3, 1.0)                      # лимит Notion — в среднем 3 запроса/с
_ID = re.compile(r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$")
_KEY = re.compile(r"^(ntn_|secret_)\S{20,}$")
TEXT_MAX = 20_000                                      # знаков одной страницы в ответе
APPEND_MAX = 6_000                                     # знаков одной записи
BLOCKS_MAX = 200


def _key() -> str:
    key = _core.read_secret(SVC)
    if not _KEY.match(key):
        raise _core.ToolError("в файле notion.token должен быть ключ интеграции (начинается с ntn_ или secret_) "
                              "— см. docs/connectors/notion.md")
    return key


def check(key: str) -> str:
    """Ключ рабочий? Возвращает название интеграции или ``ToolError`` с понятной причиной (для «Подключения»)."""
    if not _KEY.match(key):
        raise _core.ToolError("ключ интеграции Notion начинается с ntn_ или secret_ — скопируйте его целиком")
    r = _core.http("GET", _core.base_url(SVC, "https://api.notion.com/v1") + "/users/me",
                   headers={"Authorization": f"Bearer {key}", "Notion-Version": VERSION_HDR}, keys=[key], service=NAME)
    return str((r or {}).get("name") or "интеграция Notion")


def _keys() -> list[str]:
    try:
        return [_key()]
    except _core.ToolError:
        return []


def _api(method: str, path: str, *, query: dict | None = None, body: dict | None = None):
    key = _key()
    r = _core.http(method, _core.base_url(SVC, "https://api.notion.com/v1") + path, query=query, body=body,
                   headers={"Authorization": f"Bearer {key}", "Notion-Version": VERSION_HDR}, keys=[key],
                   throttle=THROTTLE, service=NAME)
    if not isinstance(r, dict):
        raise _core.ToolError(f"{NAME}: неожиданный ответ сервиса")
    return r


def _id(v, what: str = "page_id") -> str:
    s = str(v or "").strip().rstrip("/").rsplit("-", 1)[-1] if "notion.so" in str(v) else str(v or "").strip()
    if not _ID.match(s):
        raise _core.ToolError(f"{what}: нужен id из notion_search (32 знака или с дефисами)")
    return s


def _plain(rich: list | None) -> str:
    return "".join(x.get("plain_text", "") for x in rich or [])


def _title(o: dict) -> str:
    if o.get("object") == "database":
        return _plain(o.get("title")) or "Без названия"
    for p in (o.get("properties") or {}).values():
        if p.get("type") == "title":
            return _plain(p.get("title")) or "Без названия"
    return "Без названия"


def _row(o: dict) -> dict:
    return {"id": o.get("id"), "type": o.get("object"), "title": _title(o), "url": o.get("url", ""),
            "edited": (o.get("last_edited_time") or "")[:16]}


def _limit(a: dict, default: int = 20) -> int:
    return max(1, min(int(a.get("limit", default)), 100))


def search(a: dict):
    body = {"page_size": _limit(a), "sort": {"direction": "descending", "timestamp": "last_edited_time"}}
    if a.get("query"):
        body["query"] = str(a["query"])[:200]
    if a.get("kind") in ("page", "database"):
        body["filter"] = {"property": "object", "value": a["kind"]}
    rows = [_row(o) for o in _api("POST", "/search", body=body).get("results") or []]
    return rows or "ничего не найдено: интеграция видит только страницы, которыми с ней поделились (Connections)"


def _block_text(b: dict) -> str:
    t = b.get("type", "")
    d = b.get(t) or {}
    if t in ("paragraph", "heading_1", "heading_2", "heading_3", "quote", "callout", "toggle"):
        s = _plain(d.get("rich_text"))
        return {"heading_1": "# ", "heading_2": "## ", "heading_3": "### ", "quote": "> "}.get(t, "") + s
    if t in ("bulleted_list_item", "numbered_list_item"):
        return "- " + _plain(d.get("rich_text"))
    if t == "to_do":
        return ("[x] " if d.get("checked") else "[ ] ") + _plain(d.get("rich_text"))
    if t == "code":
        return "```\n" + _plain(d.get("rich_text")) + "\n```"
    if t == "child_page":
        return f"[страница: {d.get('title', '')}]"
    if t in ("image", "file", "pdf", "video", "bookmark", "embed"):
        return f"[{t}]"
    return ""


def get_page(a: dict):
    pid = _id(a.get("page_id"))
    page = _api("GET", f"/pages/{pid}")
    lines, cursor = [], None
    while len(lines) < BLOCKS_MAX:
        r = _api("GET", f"/blocks/{pid}/children", query={"page_size": 100, "start_cursor": cursor})
        lines += [x for x in (_block_text(b) for b in r.get("results") or []) if x]
        cursor = r.get("next_cursor")
        if not r.get("has_more") or not cursor:
            break
    text = "\n".join(lines)
    cut = len(text) > TEXT_MAX
    return {**_row(page), "text": text[:TEXT_MAX] + ("… (обрезано)" if cut else "")}


def query_database(a: dict):
    did = _id(a.get("database_id"), "database_id")
    r = _api("POST", f"/databases/{did}/query", body={"page_size": _limit(a)})
    return [_row(o) for o in r.get("results") or []]


RICH, KIDS = 1000, 100       # пределы Notion: 2000 знаков UTF-16 в одном куске текста, 100 абзацев в одном запросе


def _rich(text: str) -> list[dict]:
    """Текст → куски rich_text без потерь: человек подтвердил его целиком — и записать нужно целиком."""
    return [{"type": "text", "text": {"content": text[i:i + RICH]}} for i in range(0, len(text), RICH)]


def _para(text: str) -> list[dict]:
    return [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": _rich(ln)}}
            for ln in text.split("\n") if ln.strip()]


def _append(pid: str, blocks: list[dict], done: int = 0):
    """Дописать абзацы порциями по ``KIDS``. Сбой посередине — честно: сколько уже записано, чтобы не задвоить."""
    for i in range(done, len(blocks), KIDS):
        try:
            _api("PATCH", f"/blocks/{pid}/children", body={"children": blocks[i:i + KIDS]})
        except _core.ToolError as e:
            if not i:
                raise
            raise _core.ToolError(f"записано {i} абзацев из {len(blocks)}, дальше ошибка: {e}") from e


def _prep(a: dict, action: str):
    text = str(a.get("text") or "").strip()
    if not text:
        raise _core.ToolError("пустой текст: text")
    if len(text) > APPEND_MAX:
        raise _core.ToolError(f"текст длиннее {APPEND_MAX} знаков")
    if action in ("append", "comment"):
        pid = _id(a.get("page_id"))
        verb = "ДОПИСАТЬ в страницу" if action == "append" else "ОСТАВИТЬ КОММЕНТАРИЙ к странице"
        p, what = {"page_id": pid, "text": text}, f"{verb} «{_title(_api('GET', f'/pages/{pid}'))}»"
    else:
        parent = _id(a.get("parent_id"), "parent_id")
        title = " ".join(str(a.get("title") or "").split())[:200]
        if not title:
            raise _core.ToolError("укажите название: title")
        p, what = {"parent_id": parent, "title": title, "text": text}, f"СОЗДАТЬ страницу «{title}»"
    return _core.propose(SVC, action, p, f"{what}: {text[:300]}{'…' if len(text) > 300 else ''}")


def propose_append(a: dict):
    return _prep(a, "append")


def propose_comment(a: dict):
    return _prep(a, "comment")


def propose_page(a: dict):
    return _prep(a, "page")


def apply(a: dict):
    rec = _core.take_confirmed(SVC, str(a.get("id", "")))
    p = rec["params"]
    if rec["action"] == "append":
        _append(p["page_id"], _para(p["text"]))
        return {"done": rec["summary"]}
    if rec["action"] == "comment":
        _api("POST", "/comments", body={"parent": {"page_id": p["page_id"]}, "rich_text": _rich(p["text"])})
        return {"done": rec["summary"]}
    if rec["action"] == "page":
        blocks = _para(p["text"])
        r = _api("POST", "/pages", body={"parent": {"page_id": p["parent_id"]}, "children": blocks[:KIDS],
                                         "properties": {"title": {"title": [{"text": {"content": p["title"]}}]}}})
        if len(blocks) > KIDS:
            _append(_id(r.get("id")), blocks, KIDS)
        return {"done": rec["summary"], "id": r.get("id"), "url": r.get("url", "")}
    raise _core.ToolError("неизвестное действие черновика")


_PAGE = {"page_id": {"type": "string", "description": "id страницы из notion_search"}}
_TEXT = {"text": {"type": "string", "description": "текст: абзацы — через перевод строки"}}
SERVER = {
    "name": f"gas-pult-{SVC}",
    "instructions": "Notion по ключу интеграции: поиск и чтение — сразу, запись — только черновиком: покажите его "
                    "человеку, после «Да» в пульте — notion_apply. Видны только страницы, которыми поделились.",
    "keys": _keys,
    "tools": [
        {"name": "notion_search", "description": "Поиск страниц и баз, доступных интеграции. Ничего не меняет.",
         "inputSchema": {"type": "object", "properties": {
             "query": {"type": "string"}, "kind": {"type": "string", "enum": ["page", "database"]},
             "limit": {"type": "integer", "default": 20, "maximum": 100}}}, "fn": search},
        {"name": "notion_get_page", "description": "Страница: название, адрес и текст блоков. Ничего не меняет.",
         "inputSchema": {"type": "object", "properties": {**_PAGE}, "required": ["page_id"]}, "fn": get_page},
        {"name": "notion_query_database", "description": "Записи базы данных (название и адрес). Ничего не меняет.",
         "inputSchema": {"type": "object", "properties": {
             "database_id": {"type": "string"}, "limit": {"type": "integer", "default": 20}},
             "required": ["database_id"]}, "fn": query_database},
        {"name": "notion_propose_append",
         "description": "Черновик: дописать текст в конец страницы. Сам НЕ пишет — ждёт «Да» человека в пульте.",
         "inputSchema": {"type": "object", "properties": {**_PAGE, **_TEXT}, "required": ["page_id", "text"]},
         "fn": propose_append},
        {"name": "notion_propose_comment",
         "description": "Черновик: комментарий к странице. Сам НЕ пишет — ждёт «Да» человека в пульте.",
         "inputSchema": {"type": "object", "properties": {**_PAGE, **_TEXT}, "required": ["page_id", "text"]},
         "fn": propose_comment},
        {"name": "notion_propose_page",
         "description": "Черновик: создать страницу внутри страницы. Сам НЕ создаёт — ждёт «Да» человека в пульте.",
         "inputSchema": {"type": "object", "properties": {
             "parent_id": {"type": "string"}, "title": {"type": "string"}, **_TEXT},
             "required": ["parent_id", "title", "text"]}, "fn": propose_page},
        {"name": "notion_apply", "description": "Выполнить черновик, подтверждённый человеком. Без «Да» — ошибка.",
         "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
         "fn": apply}],
}

if __name__ == "__main__":
    sys.exit(_core.main(SERVER, SVC))
