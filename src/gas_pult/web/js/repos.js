// Шторка «Репозитории сессии» (задача 43, repos.py): список GitHub владельца, поиск, ссылка. Вынесена из index.html
// 16.12 — нужна редко. Всё, что принадлежит ядру (sessions, api, repoOff, sSheet…), — общая область страницы.

export async function open(id) {
  const s = sessions.find((x) => x.id === id); if (!s) return;
  const bg = sSheet(hv("sheet.repos"), "Репозитории сессии", `<div data-rp-added></div>
    <div class="field"><label for="rpQ">Добавить репозиторий</label><input id="rpQ" type="search" autocomplete="off" spellcheck="false" placeholder="Поиск или ссылка: github.com/владелец/имя"></div>
    <div data-rp-note><p class="note">${ic("wait", "s16")} Загружаю список репозиториев…</p></div><div class="rp-list" data-rp-list></div>`, (b) => {
    if (b.dataset.rpAdd) return repoAdd(id, b.dataset.rpAdd, b, bg);
    if (b.dataset.rpOff) return repoOff(id, b.dataset.rpOff, b).then(() => paintAdded());
    if (b.dataset.rpUrl) return openUrl(b.dataset.rpUrl);
  });
  let list = [];
  const paintAdded = () => {
    const a = sessions.find((x) => x.id === id)?.repos || [];
    bg.querySelector("[data-rp-added]").innerHTML = a.length ? `<p class="note">Подключены к этой сессии — Claude видит их папки:</p>` + a.map((r) => `<div class="ss-row"><b>${esc(r.name)}</b><small>${esc(r.path)}</small>
      <div class="scn-opts">${sChip(false, `data-rp-off="${esc(r.path)}"`, "Отключить", ic("x"))}</div></div>`).join("") + `<p class="note">«Отключить» убирает репозиторий только из сессии, папка остаётся.</p>` : "";
  };
  const paintList = () => {
    const q = bg.querySelector("#rpQ").value.trim(), ql = q.toLowerCase(), have = new Set((sessions.find((x) => x.id === id)?.repos || []).map((r) => r.name.toLowerCase()));
    const rows = list.filter((r) => !ql || r.full.toLowerCase().includes(ql) || (r.about || "").toLowerCase().includes(ql)).slice(0, 60);
    const link = /github\.com[/:][^/\s]+\/[^/\s]+|^[\w.-]+\/[\w.-]+$/.test(q) && !rows.some((r) => r.full.toLowerCase() === ql);
    bg.querySelector("[data-rp-list]").innerHTML = (link ? `<button class="rp-pick" type="button" data-rp-add="${esc(q)}"><b>${ic("plus", "s16")} Добавить по ссылке</b><small>${esc(q)}</small></button>` : "")
      + rows.map((r) => `<button class="rp-pick" type="button" data-rp-add="${esc(r.full)}"${have.has(r.full.split("/")[1].toLowerCase()) ? " disabled" : ""}><b>${esc(r.full)}${r.private ? " · закрытый" : ""}</b>${r.about ? `<small>${esc(r.about)}</small>` : ""}</button>`).join("")
      + (!rows.length && !link && list.length ? `<p class="note">Ничего не нашлось — вставьте ссылку на репозиторий.</p>` : "");
  };
  paintAdded();
  bg.querySelector("#rpQ").addEventListener("input", paintList);
  let d; try { d = await api("/api/repos?w=" + encodeURIComponent(id)); } catch (e) { d = { repos: [], error: e.message }; }
  if (!bg.isConnected) return;
  list = d.repos || [];
  const h = d.hint;
  bg.querySelector("[data-rp-note]").innerHTML = h ? `<div class="result bad">${ic("key")}<span><b>${esc(h.text)}</b></span></div><ol class="s-notes">${h.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>
      <div class="scn-opts">${sChip(false, `data-rp-url="${esc(h.url)}"`, "Создать токен на GitHub", ic("ext"))}</div>`
    : d.error ? `<p class="note">${esc(d.error)}</p>` : `<p class="note">${list.length ? "Выберите из списка или вставьте ссылку. Папка уже есть — вместо клона будет pull." : "Список пуст — вставьте ссылку на репозиторий."}</p>`;
  paintList();
}
async function repoAdd(id, repo, btn, bg) {
  await busy(btn, "Клонирую…", async () => {
    try {
      const d = await api("/api/repos/add", { w: id, repo });
      bg.remove();
      toast(`${d.full}: ${d.action === "pull" ? "папка уже была — обновлена (pull)" : "склонирован"}. ${d.sent ? "Claude получил /add-dir — папка уже в сессии" : "Подключится при перезапуске сессии"}`, 6000);
      await refresh();
      if (d.dialog && current === id) { toast("Claude спрашивает подтверждение — ответьте на экране", 5000); setTab("screen"); }
    } catch (e) { toast(e.message, 6000); }
  });
}
