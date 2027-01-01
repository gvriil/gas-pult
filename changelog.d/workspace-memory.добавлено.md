[общее] «Рабочая память» (docs/WORKSPACE.md), по умолчанию выключена: большой ответ MCP-сервера сохраняется в базе
своего пространства, модель видит паспорт и достаёт нужное (`search_artifact`, `slice_artifact`,
`get_artifact_summary`); `workspace_kb_search` отвечает по файлам точной цитатой или `insufficient_evidence`. Для
Claude Code — хук, для других агентов — обёртка `gas-pult workspace wrap`. Изоляция — тест с процессами двух пространств.
