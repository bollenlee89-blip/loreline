<div align="center">

[English](../README.md) · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · **Español** · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português](README.pt-BR.md) · [Русский](README.ru.md)

# loreline

### `git blame` te dice **quién**. `loreline` te dice **por qué**.

Un agente local-first que convierte cualquier repositorio git en una base de conocimiento viva.<br>Señala cualquier línea y te cuenta la decisión, el pull request, la discusión y las personas detrás de ella.

[![CI](https://github.com/bollenlee89-blip/loreline/actions/workflows/ci.yml/badge.svg)](https://github.com/bollenlee89-blip/loreline/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/loreline)](https://pypi.org/project/loreline/)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

<img src="../docs/screenshot.jpg" alt="loreline" width="100%">

<sub>La interfaz web (<code>loreline serve</code>) sobre un repositorio open source real. El texto de "Why it exists" lo escribe el LLM que conectes.</sub>

</div>

---

## ¿Por qué?

Todo código está lleno de líneas que parecen incorrectas pero existen por una razón: un `sleep(0.3)`, un reintento de 3 veces, un caso especial raro para un cliente. La razón vive en la descripción de un PR de 2021, en un comentario de revisión, en un hilo de Slack o en la cabeza de alguien. Cuando nadie la encuentra, o nadie se atreve a tocar ese código, o alguien lo "limpia" y vuelve a introducir el bug.

`loreline` conecta cada línea de código con la historia que hay detrás.

### Un ejemplo real

Esta es una línea de [psf/requests](https://github.com/psf/requests), uno de los paquetes de Python más descargados. Es un «caso especial» en el código que decide si tu contraseña sobrevive a una redirección. Cualquiera que la lea se preguntará si se puede quitar sin riesgo.

`git blame` te dice quién y cuándo:

```console
$ git blame -L 160,160 src/requests/sessions.py
857e9b7ac requests/sessions.py (Bruce Merry 2018-08-14 13:30:43 +0200 160)         # Special case: allow http -> https redirect when using the standard
```

`loreline` te dice por qué:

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

Ahí está toda la historia en una pantalla. La línea viene de una corrección de seguridad: requests conservaba tu cabecera `Authorization` cuando un sitio HTTPS redirigía a HTTP plano en el mismo host, y así enviaba las credenciales sin cifrar ([#4716](https://github.com/psf/requests/issues/4716)). La corrección de [PR #4718](https://github.com/psf/requests/pull/4718), registrada después como CVE-2018-18074, elimina la cabecera siempre que cambia el origen. El paso de http a https en los puertos estándar es la única excepción que los mantenedores conservaron a propósito para no romper a los usuarios existentes. Si la quitas, rompes a esos usuarios. Si la relajas, puedes reabrir la fuga.

Es la salida real de requests en el commit `3c7baaa`, con los detalles del PR obtenidos de GitHub. Solo se omite el consejo de configuración del final. Para reproducirlo, clona requests, define `GITHUB_TOKEN` y ejecuta `loreline init` y el comando de arriba. Con un LLM conectado, `loreline` escribe además un breve resumen «Why it exists» con citas encima de la evidencia.

## Funcionalidades

- **`why` para cualquier línea, función o archivo.** Sigue la línea a través del historial con `git blame -w -M -C` y `git log -L`, ignorando movimientos y cambios de espacios (y respetando `.git-blame-ignore-revs`).
- **Encuentra el pull request, incluso sin conexión.** Lee los números de PR de los commits de merge y squash, y retrocede hasta el merge que introdujo cada commit. Con un token de GitHub también trae la descripción del PR, los comentarios de revisión y los issues vinculados.
- **El chat también es parte del registro.** Importa exportaciones de Slack o Discord, JSONL o notas en texto. Los mensajes que mencionan un commit, un PR o un archivo se vinculan automáticamente a ese código.
- **Pregúntale al historial.** `loreline ask "why did we drop Redis?"` busca en commits, PRs, issues y chat (SQLite FTS5) y responde con citas.
- **Siempre al día.** `loreline init` instala hooks de git para que el índice se actualice en cada commit, merge y rebase. También está `loreline watch` si prefieres sondeo periódico.
- **Mapa de conocimiento.** `loreline map -o LORE.md` escribe una línea por archivo explicando por qué existe. Se guarda en caché por archivo y solo se regenera cuando ese archivo cambia.
- **Funciona con cualquier LLM, o sin ninguno.** Ollama, LM Studio, llama.cpp, vLLM, cualquier API compatible con OpenAI, Anthropic Claude. Sin LLM igual ves todo el rastro de evidencias.
- **Mantiene al día las instrucciones de los agentes.** `loreline context` revisa AGENTS.md, CLAUDE.md, las reglas de Cursor y las instrucciones de Copilot en busca de rutas, scripts `npm run`, targets de `make` y recetas de `just` que ya no existen, y nombra el commit (y el PR) que los eliminó o renombró. Sale con código 1 si encuentra alguno, así que sirve en CI; `--github` muestra cada hallazgo como aviso en el pull request.
- **Se integra con tu agente de código.** `loreline mcp` es un servidor MCP, así que Claude Code, Cursor, Windsurf, Zed y otros pueden preguntar "¿por qué está esto aquí?" antes de borrar algo.
- **Local-first y privado por defecto.** Todo vive en `.git/loreline/`. Nada sale de tu máquina salvo que uses un LLM alojado, y los emails de los autores se eliminan de los prompts.
- **Cero dependencias.** Solo la biblioteca estándar de Python más `git`. Se instala en segundos.

## Instalación

Un solo comando, con la herramienta que ya tengas:

```bash
pipx install loreline
# or
uv tool install loreline
# or
pip install loreline
# or
curl -fsSL https://raw.githubusercontent.com/bollenlee89-blip/loreline/main/install.sh | sh
```

Necesitas Python 3.9+ y git. También se instala un comando `git-why`, así que `git why file.py:42` funciona.

## Inicio rápido

```bash
cd your-repo
loreline init                       # index history + install auto-update hooks
loreline why src/server.py:120      # why does this line exist?
loreline why src/server.py:connect  # ...or this function?
loreline ask "why do we pin protobuf to 3.20?"
loreline serve                      # web UI at http://localhost:7777
```

### Conectar un LLM (opcional)

`loreline` elige uno automáticamente: primero un **Ollama** en ejecución, luego `ANTHROPIC_API_KEY`, luego `OPENAI_API_KEY`. Para elegir explícitamente:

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

Añade `--global` para guardar un ajuste para todos los repositorios. Ejecuta `loreline doctor` para revisar tu configuración.

### Contexto de pull requests (opcional)

En repositorios de GitHub, `loreline` usa `GITHUB_TOKEN`, `GH_TOKEN` o tu sesión de `gh auth` para obtener descripciones de PR, revisiones e issues vinculados, y lo guarda en caché localmente. Sin token, igual encuentra los números de PR en el historial.

### Chat del equipo (opcional)

```bash
loreline import ./slack-export/          # Slack workspace export folder
loreline import discord-channel.json     # DiscordChatExporter JSON
loreline import decisions.md notes.txt   # meeting notes, ADRs, "date name: message" logs
loreline import messages.jsonl           # {"author","date","text","channel"} per line
```

### Úsalo desde Claude Code, Cursor y otros agentes

```bash
claude mcp add loreline -- loreline mcp
```

En Cursor, Windsurf u otro cliente MCP, añade un servidor con el comando `loreline` y los argumentos `["mcp"]`. Los agentes obtienen tres herramientas: `loreline_why`, `loreline_ask` y `loreline_context`.

## Comandos

| Comando | Qué hace |
| --- | --- |
| `loreline init` | Indexa el repo e instala hooks de git de actualización automática |
| `loreline why <path>[:line\|:symbol]` | Explica por qué existe una línea, función o archivo |
| `loreline ask "<question>"` | Responde preguntas con el historial del proyecto, con citas |
| `loreline map [-o LORE.md]` | Escribe un mapa de por qué existe cada archivo |
| `loreline context [files...]` | Encuentra rutas, scripts y targets de make obsoletos en AGENTS.md, CLAUDE.md y reglas de Cursor, con el commit que rompió cada uno (`--json`, `--github`, `--exit-zero`) |
| `loreline serve` | Interfaz web local: explora archivos y haz clic en cualquier línea |
| `loreline import <path...>` | Importa Slack, Discord, JSONL o notas de texto |
| `loreline mcp` | Ejecuta un servidor MCP para agentes de código |
| `loreline index` / `watch` / `hooks` | Indexado manual, vigilancia por sondeo, gestión de hooks |
| `loreline config show\|set` / `doctor` | Configuración y diagnóstico |

## Cómo funciona

```
 git history ──┐
 PRs/reviews ──┼──► index (.git/loreline/lore.db, SQLite + FTS5) ──► evidence pack ──► LLM (optional) ──► answer with citations
 issues ───────┤        ▲ updated by git hooks / watch                   ▲
 chat/notes ───┘        └──────────────────────────────────── blame + git log -L for the line you asked about
```

1. **Indexar:** commits, archivos tocados, números de PR, discusiones de PR, issues vinculados y mensajes de chat se guardan en una base SQLite local con búsqueda de texto completo.
2. **Rastrear:** para la línea que preguntas, `git blame` encuentra el commit que la introdujo y `git log -L` cada commit posterior que la cambió.
3. **Vincular:** cada commit se asocia a su PR (por el mensaje, el commit de merge o la API de GitHub), y el PR a sus issues, comentarios de revisión y chat.
4. **Explicar:** esa evidencia se muestra directamente, o se entrega a tu LLM con instrucciones estrictas de citar cada afirmación y nunca inventar datos.

## Privacidad

- La base de datos vive dentro de `.git/`, así que nunca se commitea ni aparece en tu árbol de trabajo.
- La interfaz web escucha solo en `127.0.0.1` y rechaza peticiones para otros hostnames, lo que bloquea ataques de DNS rebinding.
- Con un modelo local (Ollama, llama.cpp…) nada sale de tu máquina.
- Los emails de los autores se eliminan de todo lo que se envía a un LLM (`privacy.redact_emails`, activado por defecto).

## Hoja de ruta

- [ ] Soporte de merge requests de GitLab / Gitea / Bitbucket
- [ ] Extensiones para VS Code y JetBrains (pasa el cursor sobre una línea → why)
- [ ] Búsqueda por embeddings junto a FTS5
- [ ] Alertas de "razón caducada": cuando la razón de una línea ya no aplica
- [ ] Mapas `LORE.md` compartibles generados por CI

Las ideas y los PRs son muy bienvenidos. Consulta [CONTRIBUTING.md](../CONTRIBUTING.md).

## Licencia

[MIT](../LICENSE)
