<div align="center">

[English](../README.md) · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · **Deutsch** · [Português](README.pt-BR.md) · [Русский](README.ru.md)

# loreline

### `git blame` sagt dir, **wer**. `loreline` sagt dir, **warum**.

Ein Local-first-Agent, der jedes git-Repository in eine lebendige Wissensdatenbank verwandelt.<br>Zeig auf eine beliebige Zeile, und er nennt dir die Entscheidung, den Pull Request, die Diskussion und die Menschen dahinter.

[![CI](https://github.com/bollenlee89-blip/loreline/actions/workflows/ci.yml/badge.svg)](https://github.com/bollenlee89-blip/loreline/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/loreline)](https://pypi.org/project/loreline/)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

<img src="../docs/screenshot.jpg" alt="loreline" width="100%">

<sub>Die Web-Oberfläche (<code>loreline serve</code>) auf einem echten Open-Source-Repository. Den Text unter „Why it exists“ schreibt das LLM, das du anbindest.</sub>

</div>

---

## Warum?

Jede Codebasis ist voller Zeilen, die falsch aussehen, aber einen Grund haben: ein `sleep(0.3)`, drei Wiederholungsversuche, ein seltsamer Sonderfall für einen Kunden. Der Grund steckt in einer PR-Beschreibung von 2021, einem Review-Kommentar, einem Slack-Thread oder im Kopf einer Person. Findet ihn niemand, traut sich entweder keiner mehr an den Code, oder jemand „räumt auf“ und bringt den alten Bug zurück.

`loreline` verbindet jede Codezeile mit der Geschichte dahinter.

### Ein echtes Beispiel

Hier ist eine Zeile aus [psf/requests](https://github.com/psf/requests), einem der meistgeladenen Python-Pakete. Es ist ein „Sonderfall“ in dem Code, der entscheidet, ob dein Passwort eine Weiterleitung übersteht. Jeder, der sie liest, fragt sich, ob man sie gefahrlos entfernen kann.

`git blame` sagt dir, wer und wann:

```console
$ git blame -L 160,160 src/requests/sessions.py
857e9b7ac requests/sessions.py (Bruce Merry 2018-08-14 13:30:43 +0200 160)         # Special case: allow http -> https redirect when using the standard
```

`loreline` sagt dir, warum:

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

Das ist die ganze Geschichte auf einem Bildschirm. Die Zeile stammt aus einem Sicherheitsfix: requests behielt früher deinen `Authorization`-Header, wenn eine HTTPS-Seite auf demselben Host auf einfaches HTTP weiterleitete, und schickte die Zugangsdaten so unverschlüsselt übers Netz ([#4716](https://github.com/psf/requests/issues/4716)). Der Fix in [PR #4718](https://github.com/psf/requests/pull/4718), später als CVE-2018-18074 geführt, entfernt den Header, sobald sich der Ursprung ändert. Das Upgrade von http auf https auf den Standardports ist die eine Ausnahme, die die Maintainer bewusst behalten haben, damit bestehende Nutzer nicht kaputtgehen. Entfernst du sie, brichst du diese Nutzer. Lockerst du sie, kann das Leck wieder aufgehen.

Das ist echte Ausgabe von requests auf Commit `3c7baaa`, mit PR-Details von GitHub. Nur der abschließende Setup-Hinweis fehlt. Zum Nachstellen: requests klonen, `GITHUB_TOKEN` setzen, dann `loreline init` und den Befehl oben ausführen. Mit einem verbundenen LLM schreibt `loreline` zusätzlich eine kurze, belegte Zusammenfassung „Why it exists“ über die Belege.

## Funktionen

- **`why` für jede Zeile, Funktion oder Datei.** Verfolgt die Zeile mit `git blame -w -M -C` und `git log -L` durch die Historie und überspringt Verschiebungen und reine Whitespace-Änderungen (inklusive `.git-blame-ignore-revs`).
- **Findet den Pull Request, auch offline.** Liest PR-Nummern aus Merge- und Squash-Commits und geht zurück bis zu dem Merge, der einen Commit eingebracht hat. Mit einem GitHub-Token holt es zusätzlich PR-Beschreibung, Review-Kommentare und verknüpfte Issues.
- **Chat gehört zur Historie.** Importiere Slack- und Discord-Exporte, JSONL oder Textnotizen. Nachrichten, die einen Commit, einen PR oder eine Datei erwähnen, werden automatisch mit dem Code verknüpft.
- **Frag die Historie.** `loreline ask "why did we drop Redis?"` durchsucht Commits, PRs, Issues und Chat (SQLite FTS5) und antwortet mit Quellenangaben.
- **Immer aktuell.** `loreline init` installiert git-Hooks, damit der Index bei jedem Commit, Merge und Rebase aktualisiert wird. Wer Polling bevorzugt, nimmt `loreline watch`.
- **Wissenskarte.** `loreline map -o LORE.md` schreibt pro Datei eine Zeile, warum sie existiert. Pro Datei gecacht und nur neu erzeugt, wenn sich die Datei ändert.
- **Funktioniert mit jedem LLM, oder ganz ohne.** Ollama, LM Studio, llama.cpp, vLLM, jede OpenAI-kompatible API, Anthropic Claude. Ohne LLM bekommst du trotzdem die komplette Beweiskette.
- **Hält Agent-Anweisungen aktuell.** `loreline context` prüft AGENTS.md, CLAUDE.md, Cursor-Regeln und Copilot-Anweisungen auf Pfade, `npm run`-Skripte, `make`-Targets und `just`-Rezepte, die es nicht mehr gibt, und nennt den Commit (und PR), der sie entfernt oder umbenannt hat. Bei Funden endet es mit Exit-Code 1 und eignet sich so für CI; `--github` zeigt jeden Fund als Warnung direkt im Pull Request.
- **Passt in deinen Coding-Agenten.** `loreline mcp` ist ein MCP-Server, damit Claude Code, Cursor, Windsurf, Zed und andere fragen können „warum steht das hier?“, bevor sie etwas löschen.
- **Local-first und standardmäßig privat.** Alles liegt in `.git/loreline/`. Nichts verlässt deinen Rechner, außer du nutzt ein gehostetes LLM, und Autoren-E-Mails werden aus Prompts entfernt.
- **Keine Abhängigkeiten.** Nur die Python-Standardbibliothek und `git`. In Sekunden installiert.

## Installation

Ein Befehl, mit dem Tool, das du schon hast:

```bash
pipx install loreline
# or
uv tool install loreline
# or
pip install loreline
# or
curl -fsSL https://raw.githubusercontent.com/bollenlee89-blip/loreline/main/install.sh | sh
```

Benötigt Python 3.9+ und git. Zusätzlich wird ein `git-why`-Befehl installiert, also funktioniert auch `git why file.py:42`.

## Schnellstart

```bash
cd your-repo
loreline init                       # index history + install auto-update hooks
loreline why src/server.py:120      # why does this line exist?
loreline why src/server.py:connect  # ...or this function?
loreline ask "why do we pin protobuf to 3.20?"
loreline serve                      # web UI at http://localhost:7777
```

### Ein LLM anbinden (optional)

`loreline` wählt automatisch: zuerst ein laufendes **Ollama**, dann `ANTHROPIC_API_KEY`, dann `OPENAI_API_KEY`. Explizit festlegen:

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

Mit `--global` gilt eine Einstellung für alle Repositories. `loreline doctor` prüft dein Setup.

### Pull-Request-Kontext (optional)

Bei GitHub-Repositories nutzt `loreline` `GITHUB_TOKEN`, `GH_TOKEN` oder deinen `gh auth`-Login, um PR-Beschreibungen, Reviews und verknüpfte Issues zu holen, und cacht sie lokal. Ohne Token findet es PR-Nummern trotzdem in der Historie.

### Team-Chat (optional)

```bash
loreline import ./slack-export/          # Slack workspace export folder
loreline import discord-channel.json     # DiscordChatExporter JSON
loreline import decisions.md notes.txt   # meeting notes, ADRs, "date name: message" logs
loreline import messages.jsonl           # {"author","date","text","channel"} per line
```

### Aus Claude Code, Cursor und anderen Agenten nutzen

```bash
claude mcp add loreline -- loreline mcp
```

Für Cursor, Windsurf oder andere MCP-Clients einen Server mit dem Befehl `loreline` und den Argumenten `["mcp"]` hinzufügen. Agenten bekommen drei Tools: `loreline_why`, `loreline_ask` und `loreline_context`.

## Befehle

| Befehl | Funktion |
| --- | --- |
| `loreline init` | Repo indexieren und git-Hooks für automatische Updates installieren |
| `loreline why <path>[:line\|:symbol]` | Erklärt, warum eine Zeile, Funktion oder Datei existiert |
| `loreline ask "<question>"` | Beantwortet Fragen aus der Projekthistorie, mit Quellen |
| `loreline map [-o LORE.md]` | Schreibt eine Wissenskarte: warum jede Datei existiert |
| `loreline context [files...]` | Findet veraltete Pfade, Skripte und Make-Targets in AGENTS.md, CLAUDE.md und Cursor-Regeln, mit dem Commit, der sie kaputt gemacht hat (`--json`, `--github`, `--exit-zero`) |
| `loreline serve` | Lokale Web-Oberfläche: Dateien durchsuchen, auf jede Zeile klicken |
| `loreline import <path...>` | Slack, Discord, JSONL oder Textnotizen importieren |
| `loreline mcp` | Als MCP-Server für Coding-Agenten laufen |
| `loreline index` / `watch` / `hooks` | Manuelles Indexieren, Polling-Watcher, Hook-Verwaltung |
| `loreline config show\|set` / `doctor` | Konfiguration und Diagnose |

## So funktioniert es

```
 git history ──┐
 PRs/reviews ──┼──► index (.git/loreline/lore.db, SQLite + FTS5) ──► evidence pack ──► LLM (optional) ──► answer with citations
 issues ───────┤        ▲ updated by git hooks / watch                   ▲
 chat/notes ───┘        └──────────────────────────────────── blame + git log -L for the line you asked about
```

1. **Indexieren:** Commits, geänderte Dateien, PR-Nummern, PR-Diskussionen, verknüpfte Issues und Chat-Nachrichten landen in einer lokalen SQLite-Datenbank mit Volltextsuche.
2. **Verfolgen:** Für die gefragte Zeile findet `git blame` den Commit, der sie eingeführt hat, und `git log -L` jeden späteren Commit, der sie geändert hat.
3. **Verknüpfen:** Jeder Commit wird seinem PR zugeordnet (über die Nachricht, den Merge-Commit oder die GitHub-API), der PR seinen Issues, Reviews und Chats.
4. **Erklären:** Die Belege werden direkt angezeigt oder an dein LLM übergeben, mit der strikten Anweisung, jede Aussage zu belegen und nichts zu erfinden.

## Datenschutz

- Die Datenbank liegt in `.git/`, wird also nie committet und taucht nie im Arbeitsverzeichnis auf.
- Die Web-Oberfläche lauscht nur auf `127.0.0.1` und lehnt Anfragen für andere Hostnamen ab, was DNS-Rebinding-Angriffe blockiert.
- Mit einem lokalen Modell (Ollama, llama.cpp…) verlässt nichts deinen Rechner.
- Autoren-E-Mails werden aus allem entfernt, was an ein LLM geht (`privacy.redact_emails`, standardmäßig an).

## Roadmap

- [ ] Merge Requests für GitLab / Gitea / Bitbucket
- [ ] Erweiterungen für VS Code und JetBrains (über eine Zeile hovern → why)
- [ ] Embedding-Suche zusätzlich zu FTS5
- [ ] „Veralteter Grund“-Warnungen: wenn der Grund für eine Zeile nicht mehr gilt
- [ ] Teilbare `LORE.md`-Karten, von der CI erzeugt

Ideen und PRs sind sehr willkommen. Siehe [CONTRIBUTING.md](../CONTRIBUTING.md).

## Lizenz

[MIT](../LICENSE)
