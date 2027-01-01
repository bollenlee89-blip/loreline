<div align="center">

[English](../README.md) · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português](README.pt-BR.md) · **Русский**

# loreline

### `git blame` говорит **кто**. `loreline` говорит **почему**.

Local-first агент, который превращает любой git-репозиторий в живую базу знаний.<br>Укажите на любую строку, и он расскажет о решении, пул-реквесте, обсуждении и людях, которые за ней стоят.

[![CI](https://github.com/bollenlee89-blip/loreline/actions/workflows/ci.yml/badge.svg)](https://github.com/bollenlee89-blip/loreline/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/loreline)](https://pypi.org/project/loreline/)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

<img src="../docs/screenshot.jpg" alt="loreline" width="100%">

<sub>Веб-интерфейс (<code>loreline serve</code>) на реальном open source репозитории. Текст «Why it exists» пишет подключённая вами LLM.</sub>

</div>

---

## Зачем?

В любом коде полно строк, которые выглядят странно, но появились не просто так: `sleep(0.3)`, три повторные попытки, необычный особый случай для одного клиента. Причина спрятана в описании PR 2021 года, в комментарии на ревью, в ветке Slack или в чьей-то голове. Когда её никто не может найти, код либо боятся трогать, либо «чистят» и возвращают старый баг.

`loreline` связывает каждую строку кода с историей, которая за ней стоит.

### Реальный пример

Вот строка из [psf/requests](https://github.com/psf/requests), одного из самых скачиваемых пакетов Python. Это «особый случай» в коде, который решает, сохранится ли ваш пароль после перенаправления. Любой читатель может задуматься, безопасно ли её удалить.

`git blame` говорит, кто и когда:

```console
$ git blame -L 160,160 src/requests/sessions.py
857e9b7ac requests/sessions.py (Bruce Merry 2018-08-14 13:30:43 +0200 160)         # Special case: allow http -> https redirect when using the standard
```

`loreline` говорит, зачем:

```console
$ loreline why src/requests/sessions.py:160 --no-llm

⟡ src/requests/sessions.py:160
  │         # Special case: allow http -> https redirect when using the standard

[C1] introduced by 857e9b7a Rework authorization stripping logic as discussed
     Bruce Merry · 2018-08-14
     The exception for http->https upgrade now requires the standard HTTP(S)
     ports to be used, either implicitly (no port specified) or explicitly.
     PR #4718 Strip Authorization header whenever root URL changes  https://github.com/psf/requests/pull/4718
       Previously the header was stripped only if the hostname changed, but in
       an https -> http redirect that can leak the credentials on the wire
       (#4716). Based on with RFC 7235 section 2.2, the header is now stripped
       if the "canonical root URL" (scheme+authority) has changed.
       Closes #4716.
       issue #4716 Should Authorization header be cleared in https -> http redirect?
       💬 nateprewitt: [requests/sessions.py] We may want to do the explicit check on scheme, hostname, and port here. Otherwise a ur
       💬 nateprewitt: [tests/test_requests.py] We should be explicit here and validate that `Authorization` is not in the request he

file: 347 commits · created 2011-08-15 by Tom Hogans · Kenneth Reitz (97), Ian Cordasco (48), Cory Benfield (24), Nate Prewitt (22)
often changes with: src/requests/models.py, src/requests/utils.py, src/requests/help.py, src/requests/auth.py, src/requests/adapters.py
```

Вся история на одном экране. Строка появилась в исправлении безопасности: раньше requests сохранял заголовок `Authorization`, когда HTTPS-сайт перенаправлял на обычный HTTP на том же хосте, и учётные данные уходили по сети незашифрованными ([#4716](https://github.com/psf/requests/issues/4716)). Исправление в [PR #4718](https://github.com/psf/requests/pull/4718), позже зарегистрированное как CVE-2018-18074, убирает заголовок при любой смене источника. Переход с http на https на стандартных портах — единственное исключение, которое мейнтейнеры оставили намеренно, чтобы не сломать существующих пользователей. Удалите его, и вы сломаете этих пользователей. Ослабьте его, и утечка может вернуться.

Это настоящий вывод для requests на коммите `3c7baaa`, детали PR взяты с GitHub. Опущена только финальная подсказка по настройке. Чтобы повторить, клонируйте requests, задайте `GITHUB_TOKEN`, затем выполните `loreline init` и команду выше. С подключённой LLM `loreline` также пишет над доказательствами короткое резюме «Why it exists» со ссылками на источники.

## Возможности

- **`why` для любой строки, функции или файла.** Прослеживает строку по истории с помощью `git blame -w -M -C` и `git log -L`, пропуская перемещения и изменения пробелов (и учитывая `.git-blame-ignore-revs`).
- **Находит пул-реквест даже офлайн.** Читает номера PR из merge- и squash-коммитов и доходит до слияния, которое принесло коммит. С токеном GitHub также подтягивает описание PR, комментарии ревью и связанные issue.
- **Чат тоже часть истории.** Импортируйте экспорты Slack и Discord, JSONL или текстовые заметки. Сообщения, где упоминается коммит, PR или файл, автоматически связываются с этим кодом.
- **Спросите историю.** `loreline ask "why did we drop Redis?"` ищет по коммитам, PR, issue и чату (SQLite FTS5) и отвечает со ссылками на источники.
- **Всегда актуально.** `loreline init` ставит git-хуки, и индекс обновляется при каждом коммите, слиянии и ребейзе. Если удобнее опрос, есть `loreline watch`.
- **Карта знаний.** `loreline map -o LORE.md` пишет по одной строке на файл о том, зачем он существует. Кэшируется по файлам и пересоздаётся только при изменении файла.
- **Работает с любой LLM или без неё.** Ollama, LM Studio, llama.cpp, vLLM, любое OpenAI-совместимое API, Anthropic Claude. Без LLM вы всё равно видите всю цепочку доказательств.
- **Держит инструкции для агентов в актуальном виде.** `loreline context` проверяет AGENTS.md, CLAUDE.md, правила Cursor и инструкции Copilot на пути, скрипты `npm run`, цели `make` и рецепты `just`, которых больше нет, и называет коммит (и PR), который их удалил или переименовал. Если что-то найдено, завершается с кодом 1, поэтому подходит для CI; `--github` показывает каждую находку как предупреждение прямо в pull request.
- **Встраивается в вашего агента для кода.** `loreline mcp` это MCP-сервер, поэтому Claude Code, Cursor, Windsurf, Zed и другие могут спросить «зачем это здесь?» прежде чем что-то удалить.
- **Local-first и приватно по умолчанию.** Всё хранится в `.git/loreline/`. Ничего не покидает ваш компьютер, если вы не подключили облачную LLM, а e-mail авторов удаляется из промптов.
- **Ноль зависимостей.** Только стандартная библиотека Python и `git`. Устанавливается за секунды.

## Установка

Одна команда, тем инструментом, который у вас уже есть:

```bash
pipx install loreline
# or
uv tool install loreline
# or
pip install loreline
# or
curl -fsSL https://raw.githubusercontent.com/bollenlee89-blip/loreline/main/install.sh | sh
```

Нужны Python 3.9+ и git. Также устанавливается команда `git-why`, так что работает и `git why file.py:42`.

## Быстрый старт

```bash
cd your-repo
loreline init                       # index history + install auto-update hooks
loreline why src/server.py:120      # why does this line exist?
loreline why src/server.py:connect  # ...or this function?
loreline ask "why do we pin protobuf to 3.20?"
loreline serve                      # web UI at http://localhost:7777
```

### Подключение LLM (по желанию)

`loreline` выбирает автоматически: сначала запущенный **Ollama**, затем `ANTHROPIC_API_KEY`, затем `OPENAI_API_KEY`. Чтобы выбрать явно:

```bash
# Local, fully private
ollama pull qwen2.5-coder && loreline config set llm.provider ollama && loreline config set llm.model qwen2.5-coder

# Any OpenAI-compatible server (LM Studio, llama.cpp, vLLM, OpenRouter, Groq...)
loreline config set llm.provider openai
loreline config set llm.base_url http://localhost:1234/v1
loreline config set llm.model your-model

# Anthropic
export ANTHROPIC_API_KEY=...
```

Добавьте `--global`, чтобы настройка действовала для всех репозиториев. `loreline doctor` проверит конфигурацию.

### Контекст пул-реквестов (по желанию)

Для репозиториев на GitHub `loreline` использует `GITHUB_TOKEN`, `GH_TOKEN` или ваш вход через `gh auth`, чтобы получить описания PR, ревью и связанные issue, и кэширует их локально. Без токена номера PR всё равно находятся по истории.

### Командный чат (по желанию)

```bash
loreline import ./slack-export/          # Slack workspace export folder
loreline import discord-channel.json     # DiscordChatExporter JSON
loreline import decisions.md notes.txt   # meeting notes, ADRs, "date name: message" logs
loreline import messages.jsonl           # {"author","date","text","channel"} per line
```

### Использование из Claude Code, Cursor и других агентов

```bash
claude mcp add loreline -- loreline mcp
```

Для Cursor, Windsurf или другого MCP-клиента добавьте сервер с командой `loreline` и аргументами `["mcp"]`. Агенты получат три инструмента: `loreline_why`, `loreline_ask` и `loreline_context`.

## Команды

| Команда | Что делает |
| --- | --- |
| `loreline init` | Индексирует репозиторий и ставит git-хуки для автообновления |
| `loreline why <path>[:line\|:symbol]` | Объясняет, зачем существует строка, функция или файл |
| `loreline ask "<question>"` | Отвечает на вопросы по истории проекта со ссылками |
| `loreline map [-o LORE.md]` | Пишет карту знаний: зачем существует каждый файл |
| `loreline context [files...]` | Находит устаревшие пути, скрипты и make-цели в AGENTS.md, CLAUDE.md и правилах Cursor и показывает коммит, который их сломал (`--json`, `--github`, `--exit-zero`) |
| `loreline serve` | Локальный веб-интерфейс: просмотр файлов, клик по любой строке |
| `loreline import <path...>` | Импорт Slack, Discord, JSONL или текстовых заметок |
| `loreline mcp` | Запуск MCP-сервера для агентов |
| `loreline index` / `watch` / `hooks` | Ручная индексация, наблюдение опросом, управление хуками |
| `loreline config show\|set` / `doctor` | Настройки и диагностика |

## Как это работает

```
 git history ──┐
 PRs/reviews ──┼──► index (.git/loreline/lore.db, SQLite + FTS5) ──► evidence pack ──► LLM (optional) ──► answer with citations
 issues ───────┤        ▲ updated by git hooks / watch                   ▲
 chat/notes ───┘        └──────────────────────────────────── blame + git log -L for the line you asked about
```

1. **Индексация:** коммиты, изменённые файлы, номера PR, обсуждения PR, связанные issue и сообщения чата сохраняются в локальную базу SQLite с полнотекстовым поиском.
2. **Трассировка:** для выбранной строки `git blame` находит коммит, который её добавил, а `git log -L` все последующие коммиты, которые её меняли.
3. **Связывание:** каждый коммит привязывается к своему PR (по сообщению, merge-коммиту или через API GitHub), а PR к issue, ревью и чату.
4. **Объяснение:** доказательства показываются напрямую или передаются вашей LLM со строгой инструкцией подкреплять каждое утверждение источником и ничего не выдумывать.

## Приватность

- База данных лежит внутри `.git/`, поэтому никогда не попадает в коммиты и не видна в рабочей копии.
- Веб-интерфейс слушает только `127.0.0.1` и отклоняет запросы с другими именами хостов, что блокирует атаки DNS rebinding.
- С локальной моделью (Ollama, llama.cpp…) ничего не покидает ваш компьютер.
- E-mail авторов удаляется из всего, что отправляется в LLM (`privacy.redact_emails`, включено по умолчанию).

## Планы

- [ ] Merge request'ы GitLab / Gitea / Bitbucket
- [ ] Расширения для VS Code и JetBrains (наведите на строку → why)
- [ ] Поиск по эмбеддингам вместе с FTS5
- [ ] Оповещения «устаревшая причина»: когда причина существования строки больше не актуальна
- [ ] Общие карты `LORE.md`, которые генерирует CI

Идеи и PR очень приветствуются. См. [CONTRIBUTING.md](../CONTRIBUTING.md).

## Лицензия

[MIT](../LICENSE)
