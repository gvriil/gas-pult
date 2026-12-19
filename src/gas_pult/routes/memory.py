"""Маршруты «Что пульт помнит обо мне» (GAS-122 PR2, ``personal_memory.py``): список личных сведений человека,
«Запомнить это», правка, удаление в корзину, «Вернуть», «Выключить память». Свои — по ``terms_uid`` (фокус-ссылка без
аккаунта памяти не имеет). Права — ``access.py``: человек с чатом, в том числе в пространстве."""

from gas_pult import personal_memory as pm


def _uid(self):
    if self.active_focus() is not None:
        raise ValueError("у гостевой ссылки своей памяти нет — войдите в свой аккаунт")
    return self.terms_uid()


def memory_get(self, q: dict):
    """GET /api/memory — «Что пульт помнит обо мне»: включена ли память, сведения и корзина (только свои)"""
    return pm.get(self.panel.cfg.data, _uid(self))


def memory_add(self, b: dict):
    """POST /api/memory/add — «Запомнить это»: новое сведение (до 500 знаков; пароли и ключи не принимаются)"""
    return pm.add(self.panel.cfg.data, _uid(self), b.get("text"), str(b.get("src") or "me"))


def memory_edit(self, b: dict):
    """POST /api/memory/edit — исправить текст сведения"""
    return pm.edit(self.panel.cfg.data, _uid(self), str(b.get("id", "")), b.get("text"))


def memory_delete(self, b: dict):
    """POST /api/memory/delete — удалить сведение в корзину (не стирание; «Вернуть» — обратно)"""
    return pm.delete(self.panel.cfg.data, _uid(self), str(b.get("id", "")))


def memory_restore(self, b: dict):
    """POST /api/memory/restore — вернуть сведение из корзины"""
    return pm.restore(self.panel.cfg.data, _uid(self), str(b.get("id", "")))


def memory_toggle(self, b: dict):
    """POST /api/memory/toggle — выключить или включить память: ничего не стирается, не читается и не пишется"""
    return pm.toggle(self.panel.cfg.data, _uid(self), b.get("on") is not False)


GET = {"/api/memory": memory_get}
POST = {"/api/memory/add": memory_add, "/api/memory/edit": memory_edit, "/api/memory/delete": memory_delete,
        "/api/memory/restore": memory_restore, "/api/memory/toggle": memory_toggle}
