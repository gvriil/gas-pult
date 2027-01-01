# Сторонние компоненты

Чужой код здесь двух видов. Первый лежит прямо в репозитории: два шрифта, знаки сервисов и переработанные куски кода.
Второй ставится отдельно, на машину пользователя: менеджером пакетов или командами `gas-pult voices install`,
`gas-pult asr install` и «Подключить» у мессенджеров. У каждого компонента своя лицензия — соблюдайте её наравне
с лицензией gas-pult. Полноту списка проверяет `tests/test_notice.py`: пакет или шрифт без строки здесь — красный тест.

## Лежит в репозитории

| Что | Где | Лицензия |
|---|---|---|
| Шрифт [Inter](https://github.com/rsms/inter) 5.0.18 (из `@fontsource-variable/inter`), © 2020 The Inter Project Authors | `src/gas_pult/web/js/retailfont.js` | [SIL OFL 1.1](LICENSES/Inter-OFL-1.1.txt) |
| Шрифт [Golos Text](https://github.com/googlefonts/golos-text) 5.2.8 (из `@fontsource-variable/golos-text`), © 2019 The Golos Text Project Authors | `src/gas_pult/web/js/golosfont.js` | [SIL OFL 1.1](LICENSES/Golos-Text-OFL-1.1.txt) |
| Знаки сервисов [Simple Icons](https://simpleicons.org) 16.36.0 | `src/gas_pult/web/js/logos.js` | CC0 1.0 |
| Разбиение на фразы и жадный декодер из [T-one](https://github.com/voicekit-team/T-one), © 2025 T-Software DC — с изменениями | `src/gas_pult/asr/tone.py` | [Apache-2.0](LICENSES/T-one-Apache-2.0.txt) |
| Слепой проверяющий по мотивам [claude-pipeline](https://github.com/SilantevBitcoin/claude-pipeline), © 2026 Egor Silantev — переписан | `src/gas_pult/templates/agents/` | [MIT](LICENSES/claude-pipeline-MIT.txt) |

**Что изменено.** T-one (`tone/logprob_splitter.py` и `tone/decoder.py`): убраны зависимости kenlm, pyctcdecode
и huggingface_hub, числа и порядок шагов сохранены, понижение частоты 16 → 8 кГц добавлено. Слепой проверяющий (агенты
`slepaya-proverka*` и сторож `slepaya_proverka_storozh.py`, в основе — `agents/slepoy.md` и `hooks/slepoy_guard.py`):
текст и логика переписаны, сторож пускает только в пути из задания, добавлен режим «как налоговая / как банк».

Знаки сервисов — собственность их владельцев и показаны только как название сервиса.

## Ставится отдельно

### Озвучка

| Компонент | Зачем | Лицензия |
|---|---|---|
| [Piper](https://github.com/OHF-Voice/piper1-gpl) (`piper-tts`) | синтез речи | GPL-3.0-or-later |
| [Голоса Piper](https://huggingface.co/rhasspy/piper-voices) (irina, dmitri, denis, ruslan) | модели голоса | см. карточку каждого голоса |
| [Silero Models](https://github.com/snakers4/silero-models) (`v5_ru`) | синтез речи | CC BY-NC-SA 4.0 — **только некоммерческое использование** |
| [PyTorch](https://pytorch.org) (`torch`) | исполнение Silero | BSD-3-Clause, вложенные библиотеки — Apache-2.0, MIT, BSD-2-Clause, BSL-1.0, ISC, Zlib |
| [Pokka 1.0](https://github.com/bgub/pokka) (`pokka-tts`, веса `bgub/pokka`) | синтез речи RU/EN | Apache-2.0 |
| Голос Kyutai 3973 ([пресет `en-us-f`](https://github.com/bgub/pokka/blob/main/docs/voice-attribution.md), `kyutai/tts-voices`) | образец голоса | CC0-1.0 |
| [NumPy](https://numpy.org) (`numpy`), [SciPy](https://scipy.org) (`scipy`) | вычисления | BSD-3-Clause, вложенные части NumPy — 0BSD, MIT, Zlib, CC0-1.0 |

### Распознавание речи

| Компонент | Зачем | Лицензия |
|---|---|---|
| [T-one](https://huggingface.co/t-tech/T-one) (Т-Технологии, веса `model.onnx`) | распознавание по ходу диктовки, `gas-pult asr install` | Apache-2.0 |
| [GigaAM-v4](https://github.com/salute-developers/GigaAM) (веса [`istupakov/gigaam-v4-onnx`](https://huggingface.co/istupakov/gigaam-v4-onnx)) | точный пересчёт после «Стоп», `gas-pult asr install --giga` | MIT |
| [Silero VAD](https://github.com/snakers4/silero-vad) | где в записи речь, а где пауза | MIT |
| [onnx-asr](https://github.com/istupakov/onnx-asr) (`onnx-asr`) | запуск GigaAM | MIT |
| [ONNX Runtime](https://onnxruntime.ai) (`onnxruntime`) | исполнение T-one, GigaAM и Piper | MIT |
| [Hugging Face Hub](https://github.com/huggingface/huggingface_hub) (`huggingface-hub`) | загрузка весов | Apache-2.0 |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (`faster-whisper`) | запасное распознавание голосовых | MIT |
| [Whisper](https://github.com/openai/whisper) (веса моделей) | запасное распознавание голосовых | MIT |
| [CTranslate2](https://github.com/OpenNMT/CTranslate2), [PyAV](https://github.com/PyAV-Org/PyAV) | приходят с faster-whisper | MIT, BSD-3-Clause |
| [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) (`imageio-ffmpeg`) / FFmpeg | перекодирование аудио | BSD-2-Clause / LGPL-GPL |

### Вход по Face ID и ключу

| Компонент | Зачем | Лицензия |
|---|---|---|
| [py_webauthn](https://github.com/duo-labs/py_webauthn) (`webauthn`) | проверка подписи ключа | BSD-3-Clause |
| [cryptography](https://github.com/pyca/cryptography), [pyOpenSSL](https://github.com/pyca/pyopenssl) | приходят с `webauthn` | Apache-2.0 или BSD-3-Clause, Apache-2.0 |

### Мессенджеры

| Компонент | Зачем | Лицензия |
|---|---|---|
| [Telethon](https://codeberg.org/Lonami/Telethon) (`telethon`) | личный Telegram | MIT |
| [PyMax](https://github.com/MaxApiTeam/PyMax) (`maxapi-python`) | личный MAX | MIT |
| [Baileys](https://github.com/WhiskeySockets/Baileys) (`@whiskeysockets/baileys`), [Pino](https://github.com/pinojs/pino) (`pino`) | личный WhatsApp | MIT |
| [signal-cli](https://github.com/AsamK/signal-cli) (`signal-cli`) — отдельная программа | Signal | GPL-3.0 |

### Сервер, мост и проверки

| Компонент | Зачем | Лицензия |
|---|---|---|
| [Caddy](https://github.com/caddyserver/caddy) | HTTPS перед панелью ([docs/MINI_APP.md](docs/MINI_APP.md)) | Apache-2.0 |
| [Playwright MCP](https://github.com/microsoft/playwright-mcp) (`@playwright/mcp`) | браузер человека через мост ([docs/BRIDGE.md](docs/BRIDGE.md)) | Apache-2.0 |
| [Playwright](https://github.com/microsoft/playwright-python) (`playwright`) | браузерные тесты | Apache-2.0 |
| [pytest](https://pytest.org) (`pytest`, `pytest-xdist`, `pytest-cov`), [Ruff](https://github.com/astral-sh/ruff) (`ruff`) | тесты и проверка кода | MIT |

## Товарные знаки

Claude и Claude Code — товарные знаки Anthropic, PBC. Telegram — товарный знак Telegram FZ-LLC.
gas-pult не связан с этими компаниями.
