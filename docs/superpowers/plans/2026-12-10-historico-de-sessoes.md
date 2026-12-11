# Histórico de sessões Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Registrar sozinho toda sessão de agente; ao fechar, ela sai da tela inicial e aparece em `/historico`.

**Architecture:** Uma thread do servidor faz uma leitura a cada 30 s e entrega a `history.sync`, que mantém `historico.json` (abertas e fechadas). Um LaunchAgent mantém o servidor no ar, para registrar mesmo sem aba aberta.

**Tech Stack:** Python 3.12 só com stdlib (também precisa rodar no 3.9 do `terminais()` do `.zshrc`), launchd.

**Spec:** pedido de 10/12/2026: "automatize sempre nova sessao auditar - ao fechar vai pra uma lista de historico mas nao fica mais na tela inicial". "Auditar" = registrar, sem LLM.

## Global Constraints

- Sem dependência nova, sem serviço pago, sem chamada a LLM.
- Servidor só em `127.0.0.1:8321`.
- `historico.json` contém trechos de pedidos: permissão `0600`, fica nesta pasta.
- A pasta não é repositório git: backup `.bak-historico-20261210` no lugar de commit.

## Review Focus

- `ps` falha ou volta vazio: nenhuma sessão pode ser dada como fechada.
- Servidor iniciado pelo launchd, sem locale pt_BR: horário de início continua sendo lido.
- `historico.json` corrompido: guardado como `.corrompido`, servidor segue.
- Sessão retomada: sai do histórico enquanto está aberta.
- Leitura em que o casamento com o arquivo da sessão falha: não apaga pasta nem pedidos já gravados.

---

### Task 1: Registro (`history.py`)

**Files:** Create `history.py`, `test_history.py`.

**Interfaces:**
- Produces: `history.sync(data: list, now: float, path: str = history.STORE) -> list` e `history.closed(path: str = history.STORE) -> list`, fechadas da mais nova para a mais velha. Registro: `tty, agent, pid, start_epoch, session_id, cwd, topic, last_epoch, closed_epoch`. Chave de uma sessão aberta: `pid:start_epoch`. Máximo de 500 fechadas.

- [ ] Testes: sessão nova não aparece em `closed`; some da leitura, aparece com `closed_epoch == now`; shell sem agente (`agent == "desconhecido"`) nunca entra; leitura com `topic == []` preserva o anterior; mesmo `session_id` reaberto sai de `closed`; arquivo corrompido vira `.corrompido`; arquivo tem modo `0600`.
- [ ] Rodar `python3.12 test_history.py`: falha por módulo inexistente.
- [ ] Implementar com `threading.Lock` e escrita atômica (`os.replace`).
- [ ] Rodar de novo: passa.

### Task 2: Leitura periódica (`server.py`)

**Files:** Modify `server.py`; Test `test_history.py`.

**Interfaces:**
- Consumes: Task 1.
- Produces: `GET /historico`; `terminals()` levanta `RuntimeError` se o `ps` voltar vazio.

- [ ] Testes: com `server.run` devolvendo `""`, `server.terminals()` levanta `RuntimeError`; com `LC_ALL=C` no ambiente, `server.start_epoch(server.run(["ps","-o","lstart=","-p",str(os.getpid())]))` não é `None`.
- [ ] `run()` passa `LC_ALL=pt_BR.UTF-8` ao subprocesso.
- [ ] `snapshot()` = `build_data()` + `history.sync`; thread daemon a cada 30 s, iniciada depois do bind da porta; o GET de `/` usa `snapshot()`.
- [ ] Testes passam.

### Task 3: Tela (`ui.py`)

**Files:** Modify `ui.py`; Test `test_history.py`.

**Interfaces:**
- Produces: `ui.render(data, n_closed=0) -> str`, `ui.render_history(records) -> str`.

- [ ] Teste: `render_history` com pedido `<script>` sai escapado, contém "fechado" e o botão de retomar; `render` contém `href="/historico"`.
- [ ] Navegação "Abertos" / "Histórico" no topo; histórico usa a mesma linha, busca e filtros, com "fechado há X". Atualização automática passa a buscar `location.pathname`.
- [ ] Testes passam.

### Task 4: Sempre ligado (launchd)

**Files:** Create `~/Library/LaunchAgents/com.jose.terminal-dashboard.plist` (`RunAtLoad`, `KeepAlive`, Python 3.12 do uv).

- [ ] Parar o servidor manual, `launchctl bootstrap gui/$(id -u) <plist>`.
- [ ] Verificar: `curl` 200 em `/` e `/historico`; matar o PID e conferir que volta.
- [ ] Ponta a ponta: abrir um processo falso de agente num pty, ver na tela inicial, encerrar, ver em `/historico`.

Reverter: `launchctl bootout gui/$(id -u)/com.jose.terminal-dashboard`, apagar o plist e restaurar os `.bak-historico-20261210`.
