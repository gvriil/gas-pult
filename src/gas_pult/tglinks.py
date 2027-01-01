"""Ссылки в ответах Claude: найти адреса (и без схемы) и сделать их нажимаемыми в Telegram.

Правила те же, что у панели (блок «link:start … link:end» в web/index.html, сверка — tests/test_chat_links.py):
только http(s); адрес без схемы (pult.example.su/x, claude.ai/…) — домен с известной зоной, ссылка на https://;
file.py, 1.2.3, v2.0, почта — не адреса; хвостовая пунктуация («.», «,», «)», «»») — не часть адреса.

Telegram сам находит адреса в простом тексте, но не внутри <code>/<pre> и не всякий адрес без схемы. Поэтому ответ
уходит HTML: текст экранирован, `код` — <code>, а адрес из него вынесен ссылкой; блок ```…``` — <pre>, а под ним —
строка «Ссылки: …» с адресами из блока. ``messages`` режет такой HTML на сообщения до 4096 знаков, не ломая теги.
"""

import html
import re

TLD = ("ru|su|com|net|org|io|ai|dev|app|me|co|рф|info|biz|xyz|tech|pro|site|online|cloud|page|tv|eu|de|uk|us|kz|by|"
       "ua|uz|gg|fm|club|shop|store|space|link|news|blog|team|tools|chat")
_LN = r"[^\W_]"                       # буква или цифра (в JS — \p{L}\p{N})
URL_RE = re.compile(r"\bhttps?://[^\s<>\"'`]+|(?:" + _LN + r"(?:" + _LN + r"|-){0,62}\.)+(?:" + TLD + r")(?!" + _LN
                    + r"|[_-]|\." + _LN + r")(?::\d{1,5})?(?:[/?#][^\s<>\"'`]*)?", re.I)
BEFORE = re.compile(r"[^\W]|[@./\\-]")
LIMIT = 4000                          # лимит Telegram — 4096; запас на «[окно]» и сущности
MAX_LINKS = 10                        # строка «Ссылки: …» под блоком кода — не больше


def trim(u: str) -> str:
    """Хвост «.», «,», «!», «?»… и непарная закрывающая скобка — не адрес."""
    while True:
        c = u[-1:]
        unbalanced = any(c == b and u.count(b) > u.count(a) for a, b in ("()", "[]", "{}"))
        if (c and c in ".,;:!?…»”’") or unbalanced:
            u = u[:-1]
        else:
            return u


def _href(u: str) -> str:
    from urllib.parse import urlsplit
    try:
        x = urlsplit(u)
    except ValueError:
        return ""
    return u if x.scheme.lower() in ("http", "https") and x.hostname else ""


def parts(text: str, code: bool = False) -> list:
    """Python-двойник linkParts панели: ``["см. ", {"url": "a.ru/x", "href": "https://a.ru/x"}, "."]``.
    ``code`` — текст из кода: адрес без схемы — только с путём, портом или поддоменом («self.app» — не адрес)."""
    out, last = [], 0
    for m in URL_RE.finditer(text):
        bare = not re.match(r"https?:", m.group(0), re.I)
        if bare and m.start() and BEFORE.match(text[m.start() - 1]):
            continue
        u = trim(m.group(0))
        href = _href("https://" + u if bare else u)
        if bare and code and not re.search(r"[/:]|\..*\.", u):
            continue
        if not href:
            continue
        if m.start() > last:
            out.append(text[last:m.start()])
        out.append({"url": u, "href": href})
        last = m.start() + len(u)
    if last < len(text):
        out.append(text[last:])
    return out


def _a(p: dict) -> str:
    return f'<a href="{html.escape(p["href"], quote=True)}">{html.escape(p["url"], quote=False)}</a>'


def _text(s: str, code: bool = False) -> str:
    """Строка → HTML: адреса — <a>, в коде — <code>, адрес из кода — вынесен из <code> ссылкой."""
    out = []
    for p in parts(s, code):
        if isinstance(p, dict):
            out.append(_a(p))
        elif p:
            out.append(f"<code>{html.escape(p, quote=False)}</code>" if code else html.escape(p, quote=False))
    return "".join(out)


INLINE = re.compile(r"`([^`\n]+)`")
FENCE = re.compile(r"^\s*```")


def _line(s: str) -> str:
    out, last = [], 0
    for m in INLINE.finditer(s):
        out.append(_text(s[last:m.start()]))
        out.append(_text(m.group(1), code=True))
        last = m.end()
    out.append(_text(s[last:]))
    return "".join(out)


def _units(text: str):
    """Ответ по строкам: ("t", строка) · ("pre", [строки блока]) · ("links", [адреса из блока])."""
    code, links = None, []
    for ln in str(text).split("\n"):
        if FENCE.match(ln):
            if code is None:
                code = []
                continue
            yield "pre", code
            if links:
                yield "links", links[:MAX_LINKS]
            code, links = None, []
            continue
        if code is None:
            yield "t", ln
            continue
        code.append(ln)
        for p in parts(ln, code=True):
            if isinstance(p, dict) and p["href"] not in {x["href"] for x in links}:
                links.append(p)
    if code is not None:                  # блок не закрыт — до конца ответа он код
        yield "pre", code
        if links:
            yield "links", links[:MAX_LINKS]


def _plain(raw: str, limit: int) -> list[str]:
    """Строка длиннее сообщения — без разметки, кусками (экранирование растит текст не больше чем в 5 раз)."""
    n = max(1, limit // 5)
    return [html.escape(raw[i:i + n], quote=False) for i in range(0, len(raw), n)] or [""]


def _pieces(text: str, limit: int) -> list[str]:
    """Цельные куски HTML (каждый не длиннее limit): строка текста, блок <pre> или его часть, строка «Ссылки»."""
    out = []
    for kind, v in _units(text):
        if kind == "t":
            h = _line(v)
            out += [h] if len(h) <= limit else _plain(v, limit)
        elif kind == "links":
            h = "Ссылки: " + ", ".join(_a(p) for p in v)
            out += [h] if len(h) <= limit else _plain("Ссылки: " + ", ".join(p["url"] for p in v), limit)
        else:
            cur: list[str] = []
            for ln in v:
                for e in ([html.escape(ln, quote=False)] if len(ln) * 5 <= limit - 11 else _plain(ln, limit - 11)):
                    if cur and len("\n".join(cur)) + 1 + len(e) > limit - 11:
                        out.append("<pre>" + "\n".join(cur) + "</pre>")
                        cur = []
                    cur.append(e)
            out.append("<pre>" + "\n".join(cur) + "</pre>")
    return out


def _cost(s: str) -> int:
    """Длина в HTML-сообщении: Telegram считает единицы UTF-16 (эмодзи — две), «<», «>», «&» экранируются."""
    return len(html.escape(s, quote=False).encode("utf-16-le")) // 2


def pieces(text: str, limit: int = LIMIT) -> list[str]:
    """Простой текст → куски не длиннее ``limit``, без потерь: склеенные куски — тот же текст. Режем по строке, нет
    строки — по пробелу, нет и его — по знаку."""
    out, rest = [], str(text)
    while _cost(rest) > limit:
        n = used = 0
        for ch in rest:
            used += _cost(ch)
            if used > limit:
                break
            n += 1
        at = next((k for k in (rest.rfind("\n", 0, n) + 1, rest.rfind(" ", 0, n) + 1) if k > n // 2), max(n, 1))
        out.append(rest[:at])
        rest = rest[at:]
    return [*out, rest]


_HTML_TOKEN = re.compile(r"<(/?)([a-zA-Z][\w-]*)[^>]*>|&(?:#\d+|#x[0-9a-fA-F]+|\w+);|.", re.S)


def split_html(text: str, limit: int = LIMIT) -> list[str]:
    """Готовый HTML → сообщения не длиннее ``limit`` с целыми тегами: открытый тег закрывается в конце куска и
    открывается снова в начале следующего. Режем по строке, нет строки — по пробелу, нет и его — по знаку. Видимый
    текст не теряется (раньше длинное сообщение резалось посреди тега, и Telegram его не принимал)."""
    size = lambda s: len(s.encode("utf-16-le")) // 2                      # noqa: E731
    text = str(text)
    if size(text) <= limit:
        return [text]
    toks = [(m.group(0), m.group(2), bool(m.group(1))) for m in _HTML_TOKEN.finditer(text)]
    out, i, opened = [], 0, []                                             # opened — [(имя, открывающий тег)]
    while i < len(toks):
        head, tags, cuts = "".join(t for _, t in opened), list(opened), {}
        used, j = size(head), i
        while j < len(toks):
            tok, name, close = toks[j]
            nxt = tags
            if name and close:
                nxt = tags[:-1] if tags and tags[-1][0] == name else tags
            elif name:
                nxt = [*tags, (name, tok)]
            if used + size(tok) + sum(len(n) + 3 for n, _ in nxt) > limit and j > i:
                break
            used, tags, j = used + size(tok), nxt, j + 1
            if tok in "\n ":
                cuts[tok] = (j, tags)
        if j < len(toks):
            j, tags = next((cuts[k] for k in "\n " if k in cuts and cuts[k][0] - i > (j - i) // 2), (j, tags))
        body = "".join(t for t, _, _ in toks[i:j])
        if any(not n and t.strip() for t, n, _ in toks[i:j]):              # одни теги и пробелы — не сообщение
            out.append(head + body + "".join(f"</{n}>" for n, _ in reversed(tags)))
        i, opened = j, tags
    return out or [text[:limit]]


def quoted(head: str, text: str, note: str = "", limit: int = LIMIT) -> list[str]:
    """«Вот что уйдёт» → сообщения Telegram (HTML): заголовок, ВЕСЬ текст цитатой, пометка. Ничего не режется и не
    сворачивается (владелец 30.12: «нужно иметь возможность его полностью прочитать»): не влез — следующим."""
    def quote(s: str) -> str:
        return f"<blockquote>{html.escape(s, quote=False)}</blockquote>"

    blocks = [html.escape(p, quote=False) for p in pieces(head, limit)]
    if text.strip():
        blocks += [quote(p) for p in pieces(text.strip(), limit - len(quote("")))]
    if note:
        blocks.append(html.escape(note, quote=False))
    out = blocks[:1]
    for b in blocks[1:]:
        if (len(out[-1].encode("utf-16-le")) + len(b.encode("utf-16-le"))) // 2 + 1 <= limit:
            out[-1] += "\n" + b
        else:
            out.append(b)
    return out


def answer_html(text: str) -> str:
    """Ответ Claude (markdown как есть) → HTML для Telegram (parse_mode=HTML), одной строкой."""
    return "\n".join(_pieces(text, 10 ** 9))


def messages(text: str, head: str = "", limit: int = LIMIT) -> list[str]:
    """Ответ → сообщения Telegram (HTML) не длиннее limit; разрез — только между цельными кусками, теги не рвутся.
    ``head`` — заголовок («[окно]»), простой текст: экранируется здесь."""
    pieces = ([html.escape(head, quote=False)] if head else []) + _pieces(text, limit)
    out, cur = [], ""
    for p in pieces:
        if cur and len(cur) + 1 + len(p) > limit:
            out.append(cur)
            cur = p
        else:
            cur = cur + "\n" + p if cur else p
    if cur or not out:
        out.append(cur or "—")
    return out
