---
name: Лагода
description: Панель личного ИИ-помощника — спокойный рабочий интерфейс, светлая и тёмная тема
colors:
  bg-canvas: "#F4F4F2"
  bg-surface: "#FFFFFF"
  bg-subtle: "#EFEEEA"
  text-primary: "#111111"
  text-secondary: "#4A4843"
  text-muted: "#5C5A54"
  accent-primary: "#C2361A"
  accent-soft: "#F9E1D8"
  on-accent: "#FFFFFF"
  border-subtle: "#D9D6CF"
  border-focus: "#4A4843"
  field-border: "#6E6B64"
  status-success: "#137333"
  status-approval: "#A85300"
  status-approval-bg: "#FFF4D6"
  status-danger: "#B42318"
  dark-bg-canvas: "#0C0C0B"
  dark-bg-surface: "#181816"
  dark-bg-subtle: "#22221F"
  dark-text-primary: "#F4F4F2"
  dark-accent-primary: "#FF5A2D"
  dark-on-accent: "#111111"
typography:
  body:
    fontFamily: "Golos Ladeya, -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, system-ui, sans-serif"
    fontSize: "14.5px"
    lineHeight: 1.52
  title:
    fontSize: "18px"
    fontWeight: 600
    lineHeight: 1.33
    letterSpacing: "-0.01em"
  label:
    fontSize: "13px"
    fontWeight: 500
  caption:
    fontSize: "12px"
    fontWeight: 500
rounded:
  sm: "8px"
  md: "14px"
  lg: "20px"
spacing:
  xs: "4px"
  sm: "6px"
  md: "8px"
  lg: "12px"
  xl: "16px"
components:
  button-filled:
    backgroundColor: "{colors.accent-primary}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.sm}"
    height: "40px"
    padding: "0 16px"
  button-tonal:
    backgroundColor: "{colors.accent-soft}"
    textColor: "{colors.accent-primary}"
    rounded: "{rounded.sm}"
    height: "40px"
  button-outlined:
    backgroundColor: "{colors.bg-surface}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.sm}"
    height: "40px"
  icon-button:
    textColor: "{colors.text-secondary}"
    rounded: "{rounded.sm}"
    size: "40px"
  input:
    backgroundColor: "{colors.bg-surface}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.sm}"
    padding: "11px 12px"
  chip:
    rounded: "{rounded.sm}"
    padding: "2px 8px"
    typography: "{typography.caption}"
  sheet:
    backgroundColor: "{colors.bg-surface}"
    rounded: "{rounded.lg}"
---

# Design System: Лагода

## Overview

Панель, в которой человек отдаёт поручения и отвечает «да» или «нет». Ею пользуются пожилые люди и люди с
ограниченными возможностями, поэтому понятность и крупные цели нажатия важнее эффектов. Характер — рабочий
инструмент: тёплый белый, графит, один акцент, мало движения.

Это описание того, что есть в коде. Источник значений — токены в начале `<style>` файла
`src/gas_pult/web/index.html`; общие компоненты — `src/gas_pult/web/css/components.css`; знак и название —
`docs/BRAND.md`. Расходится с кодом — правьте этот файл в том же PR.

**Ключевые черты:** один акцент на экран; скругление элементов управления 8 px; значки `ic("имя")`, без эмодзи;
обе темы обязательны; движение короткое и только по делу.

## Colors

Тёплый нейтральный фон, графитовый текст, красный акцент. Синего нет нигде.

- **Фон:** холст `bg-canvas`, карточки и поля `bg-surface`, вторичные зоны `bg-subtle`.
- **Текст:** `text-primary`, `text-secondary`, `text-muted`. Все три проходят WCAG AA на всех трёх фонах.
- **Акцент** `accent-primary`: главное действие и выбранное состояние. Мягкий фон — `accent-soft`.
- **Статусы:** `status-success`, `status-approval` (ждёт человека, фон `status-approval-bg`), `status-danger`.
- **Тёмная тема:** те же имена токенов, значения `dark-*` выше.

**The One Accent Rule.** Залитая акцентом кнопка с подписью на экране одна — главное действие. Кнопка отправки
в поле ввода — часть поля, в этот счёт не входит.

**The Token Rule.** Цвет берётся из переменной `var(--…)`, не из hex в правиле компонента. Контраст проверяет
`tests/test_design_tokens_v2.py`.

## Typography

Golos, при отсутствии — системный шрифт. Кегль умножается на `--fz` (настройка размера текста):
`calc(14px * var(--fz, 1))`. Цифры табличные.

- **Title** — 18 px, 600: заголовок экрана.
- **Body** — 14.5 px / 1.52: основной текст.
- **Label** — 13–14 px, 500–600: подписи, кнопки.
- **Caption** — 12 px, 500: чипы и метки.

Для нового кода — только эти ступени и 16 px. В старом коде есть 11, 11.5, 12.5, 13.5, 15, 17, 19–24 px; это
долг, новые промежуточные значения не добавляются.

## Layout

Шаг — 4 px, основные расстояния 6, 8 и 12 px. Телефон — одна колонка, панель чатов выезжает слева. От 900 px —
две колонки. Каркас не прокручивается, прокручивается только лента (`#scroller`). Высота кнопок и полей —
не меньше 40 px, на сенсорном экране 44 px. Проверочные ширины — 390 и 1366 px.

## Elevation & Depth

Глубину задаёт тон фона и тонкая рамка `border-subtle`. Тень — только у того, что лежит поверх: шторка,
всплывающее меню, уведомление.

- `--shadow-sm` — `0 1px 2px rgba(31,31,31,.06)`, в тёмной теме нет.
- `--shadow-lg` — `0 -6px 24px rgba(31,31,31,.10)`: нижние панели.
- Всплывающее меню — `0 8px 28px rgba(0,0,0,.18)`.

## Shapes

Кнопки, поля и чипы — прямоугольник с `var(--radius-sm)` (8 px). Карточки и меню — `--radius-md` (14 px),
шторки — `--radius-lg` (20 px). Круглые — только точки, индикаторы и переключатели.

**The No Pill Rule.** Пилюль нет (решение владельца 20.11).

Исключения:
- поле ввода сообщения (`.composer`) — 26 px, пузырь своего сообщения — 22 px с углом 6 px, как в чатах с ИИ;
- сегмент внутри переключателя — 6–9 px (внутренний радиус меньше внешнего на величину отступа);
- крупная плитка выбора (вариант ответа, плитка меню, сводки) — `--radius-md`: это карточка, а не кнопка.

## Components

- **Кнопки** — `.btn-filled`, `.btn-tonal`, `.btn-outlined`, `.btn-text`, `.icon-btn`. Прежняя `.btn` (около 250 мест) — те же роли:
  основная `.btn`, вторичная `.btn.ghost`, тихая `.btn.quiet`, опасная `.btn.danger`; высота 44 px (`.sm` — 36), радиус 8 px, 14 px / 500. Нажатие сжимает кнопку
  до 0.97. Выключенная — прозрачность 0.5. Фокус с клавиатуры — контур 2 px `border-focus`.
- **Поля** — рамка `border-subtle`, в фокусе `border-focus`.
- **Чипы** — 12 px, 500, отступы 2×8 px.
- **Меню строки** (`.pop`) — появляется у своей кнопки и растёт из неё.
- **Шторка** (`.sheet`) — на телефоне снизу, на широком экране по центру.

## Motion

Основа — правила Emil Kowalski (design engineering).

- Сначала спросить, нужно ли движение. Частое действие и действие с клавиатуры — без анимации.
- Вход, выход и перемещение — `var(--ease-out)`. Выезжающие панели — `var(--ease-drawer)`.
- Цвет и прозрачность фона — `ease`. Крутилки и полосы — `linear`.
- Длительность: нажатие 80–160 мс, меню 120–150 мс, шторка и панель 150–200 мс. Не больше 300 мс.
  Исключение — заставка входа: человек видит её редко.
- Двигать только `transform` и `opacity`. Появление — от `scale(0.97)` или сдвига, не от нуля.
- `prefers-reduced-motion` отключает движение (`components.css`).

## Do's and Don'ts

### Do:
- **Do** берите цвет, радиус и кривую из токенов.
- **Do** проверяйте светлую и тёмную тему на 390 и 1366 px, консоль без ошибок.
- **Do** оставляйте человека там же, где он был, после действия.

### Don't:
- **Don't** пишите `transition: all`, `ease-in` и `scale(0)`.
- **Don't** вводите новый радиус или кегль вне перечисленных.
- **Don't** добавляйте системные эмодзи, градиенты «под ИИ» и синий цвет.
