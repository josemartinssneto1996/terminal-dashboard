"""Front-end do dashboard de terminais: transforma os dados do server.py em HTML."""
import html
import os
import re
import shlex
import time

HOME = os.path.expanduser("~")
LIVE_S = 5 * 60          # mexeu há menos disso: trabalhando agora
RECENT_S = 2 * 60 * 60   # mexeu há menos disso: recente

KINDS = {"Claude Code": ("claude", "Claude"), "Codex CLI": ("codex", "Codex"),
         "Mistral Vibe": ("vibe", "Vibe")}
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
def client_pattern():
    """Nomes de clientes ficam fora do git: um regex por linha em clientes.txt."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clientes.txt")
    try:
        with open(path, encoding="utf-8") as fh:
            return "".join(line.strip() + "|" for line in fh if line.strip())
    except FileNotFoundError:
        return ""


# palavras-chave que ganham cor nos títulos: clientes, plataformas, assuntos e links
KEYWORDS = re.compile(
    r"https?://\S+|\b(?:IA|(?i:" + client_pattern() +
    r"google|meta(?:\s+ads)?|instagram|tiktok|whatsapp|gmail|icloud|drive|chrome|"
    r"opencode|omniroute|lsa|gbp|seo|coi|coe|llms?|tokens?|e-?mails?|sites?|"
    r"v[ií]deos?|an[uú]ncios?|dashboard|front[- ]?end|deploy))\b")


def esc(s):
    return html.escape(str(s), quote=True)


def mark(text):
    """Escapa o texto e envolve as palavras-chave em <mark>."""
    out, end = [], 0
    for m in KEYWORDS.finditer(text):
        out += [esc(text[end:m.start()]), f"<mark>{esc(m.group(0))}</mark>"]
        end = m.end()
    return "".join(out) + esc(text[end:])


def ago(epoch, now):
    if not epoch:
        return "sem registro"
    s = max(0, now - epoch)
    if s < 60:
        return "agora"
    if s < 3600:
        return f"há {int(s // 60)} min"
    if s < 86400:
        return f"há {int(s // 3600)} h"
    d = int(s // 86400)
    return f"há {d} dia{'s' if d > 1 else ''}"


def opened(epoch, now):
    if not epoch:
        return ""
    t = time.localtime(epoch)
    same_day = time.strftime("%Y%m%d", t) == time.strftime("%Y%m%d", time.localtime(now))
    return time.strftime("aberto às %H:%M" if same_day else "aberto em %d/%m %H:%M", t)


def resume_cmd(e):
    sid = e.get("session_id", "")
    if not sid:
        return ""
    if e["agent"] == "Claude Code":
        cmd = f"claude --resume {shlex.quote(sid)}"
    elif e["agent"] == "Codex CLI":
        m = UUID.search(sid)
        if not m:
            return ""
        cmd = f"codex resume {m.group(0)}"
    elif e["agent"] == "Mistral Vibe":
        cmd = f"vibe --resume {shlex.quote(sid)}"
    else:
        return ""
    if e.get("cwd"):
        cmd = f"cd {shlex.quote(e['cwd'])} && {cmd}"
    return cmd


def short_path(p):
    return "~" + p[len(HOME):] if p == HOME or p.startswith(HOME + "/") else p


def tab_number(tty):
    m = re.search(r"\d+$", tty)
    return m.group(0) if m else tty


def row(e, now):
    kind, label = KINDS.get(e["agent"], ("shell", "Shell"))
    topic = [" ".join(t.split()) for t in e.get("topic", []) if t.strip()]
    title = topic[0] if topic else "Nenhum pedido registrado nesta sessão"
    path = short_path(e.get("cwd", ""))
    last = e.get("last_epoch")
    age = now - last if last else None
    state = "idle" if age is None or age >= RECENT_S else "live" if age < LIVE_S else "recent"
    closed = e.get("closed_epoch")
    when = f"fechado {ago(closed, now)}" if closed else ago(last, now)
    if closed:
        state = "idle"
    search = " ".join([e["tty"], label, path, e.get("session_id", "")] + topic)

    more = ""
    if len(topic) > 1:
        n = len(topic) - 1
        items = "".join(f"<li>{mark(t)}</li>" for t in topic[1:])
        more = (f'<details data-key="{esc(e["tty"])}-{esc(e["pid"])}"><summary>Ver mais {n} '
                f'pedido{"s" if n > 1 else ""}</summary><ol>{items}</ol></details>')

    cmd = resume_cmd(e)
    button = (f'<button type="button" class="copy" data-copy="{esc(cmd)}" title="{esc(cmd)}">'
              'Copiar comando para retomar</button>') if cmd else ""

    go = "" if closed else (
        f'<button type="button" class="go" data-tty="{esc(e["tty"])}" '
        f'aria-label="Trazer o terminal {esc(tab_number(e["tty"]))} para a frente">'
        'Ir para o terminal</button>')

    return f"""
  <li class="item row {kind} {state}{'' if closed else ' open'}" data-kind="{kind}" data-search="{esc(search)}">
    <div class="tab" title="{esc(e['tty'])}, pid {esc(e['pid'])}">
      <span class="who">{label}</span>
      {f'<span class="conta">{esc(e["conta"])}</span>' if e.get("conta") else ''}
    </div>
    <div class="what">
      <h2{'' if topic else ' class="none"'} title="{esc(title)}">{mark(title)}</h2>
      {f'<p class="path">{esc(path)}</p>' if path else ''}
      {more}
    </div>
    <div class="state">
      <span class="when">{when}</span>
      <span class="since">{opened(e.get('start_epoch'), now)}</span>
      {go}
      {button}
    </div>
  </li>"""


def filter_buttons(agents, n_shells=0):
    filters = [("all", "Todos", len(agents) + n_shells)]
    for name, (kind, label) in KINDS.items():
        n = sum(1 for e in agents if e["agent"] == name)
        if n:
            filters.append((kind, label, n))
    if n_shells:
        filters.append(("shell", "Shell", n_shells))
    return "".join(
        f'<button type="button" class="filter {k}" data-filter="{k}" '
        f'aria-pressed="{"true" if k == "all" else "false"}">{label} <b>{n}</b></button>'
        for k, label, n in filters)


def page(heading, current, n_closed, summary, filters, rows, free=""):
    links = [("/", "Abertos"), ("/historico", f"Histórico ({n_closed})")]
    nav = "".join(
        f'<a href="{href}"{" aria-current=page" if href == current else ""}>{text}</a>'
        for href, text in links)
    return (PAGE
            .replace("__HEADING__", heading)
            .replace("__NAV__", nav)
            .replace("__SUMMARY__", summary)
            .replace("__STAMP__", time.strftime("%H:%M:%S"))
            .replace("__FILTERS__", filters)
            .replace("__FREE__", free)
            # por último: o conteúdo das sessões pode conter os marcadores acima
            .replace("__ROWS__", rows))


def render_history(records):
    now = time.time()
    rows = "".join(row(r, now) for r in records) or (
        '<li class="blank">Nenhuma sessão fechada ainda. '
        'Quando você fechar uma, ela aparece aqui.</li>')
    n = len(records)
    summary = f"<b>{n}</b> {'sessão fechada' if n == 1 else 'sessões fechadas'}"
    return page("Histórico", "/historico", n, summary, filter_buttons(records), rows)


def render(data, n_closed=0):
    now = time.time()
    agents = [e for e in data if e["agent"] in KINDS]
    shells = [e for e in data if e["agent"] not in KINDS]
    agents.sort(key=lambda e: (-(e.get("last_epoch") or 0), e["tty"]))
    live = sum(1 for e in agents if e.get("last_epoch") and now - e["last_epoch"] < LIVE_S)

    rows = "".join(row(e, now) for e in agents)
    free = "".join(
        f'<li class="item chip" data-kind="shell" data-search="{esc(e["tty"])} shell" '
        f'title="{esc(e["tty"])}, pid {esc(e["pid"])}">'
        f'<button type="button" class="go" data-tty="{esc(e["tty"])}">'
        f'<b>{esc(tab_number(e["tty"]))}</b> {opened(e.get("start_epoch"), now)}</button></li>'
        for e in shells)
    free_block = (f'<section class="free"><h3>Terminais sem agente</h3><ul>{free}</ul></section>'
                  if shells else "")
    if not data:
        rows = '<li class="blank">Nenhum terminal aberto. Abra um e ele aparece aqui.</li>'

    summary = (f"<b>{len(data)}</b> aberto{'s' if len(data) != 1 else ''}, "
               f'<span class="on"><b>{live}</b> trabalhando agora</span>')
    return page("Terminais abertos", "/", n_closed, summary,
                filter_buttons(agents, len(shells)), rows, free_block)


PAGE = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<link rel="icon" href="data:,">
<title>__HEADING__</title>
<style>
  :root {
    --bg:#1a1e29; --raise:#232937; --line:#333b4e; --text:#eef1f7; --muted:#a2abbf;
    --live:#7ddc8b; --claude:#ee9b76; --codex:#63cbdc; --vibe:#f4bc4f; --shell:#98a2b8;
    --key:#ff8ac6;
    --mono:ui-monospace, "SF Mono", Menlo, monospace;
  }
  @media (prefers-color-scheme: light) {
    :root {
      --bg:#eef0f5; --raise:#fff; --line:#d5dae5; --text:#1b2030; --muted:#566077;
      --live:#17772c; --claude:#a64a22; --codex:#0b6c7e; --vibe:#835800; --shell:#566077;
      --key:#a8156a;
    }
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text);
    font:15px/1.45 -apple-system, system-ui, "Segoe UI", sans-serif; }
  .wrap { max-width:1040px; margin:0 auto; padding:0 20px 48px; }
  .top { position:sticky; top:0; z-index:1; background:var(--bg);
    padding:20px 0 12px; border-bottom:1px solid var(--line); }
  .title { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 16px; }
  h1 { margin:0; font-size:1.6rem; letter-spacing:-.02em; }
  #summary { color:var(--muted); font-size:1.05rem; }
  #summary b { color:var(--text); font-size:1.25rem; }
  #summary .on, #summary .on b { color:var(--live); }
  mark { background:none; color:var(--key); font-weight:750; }
  #status { margin-left:auto; color:var(--muted); font-size:.8rem; }
  #status.error { color:var(--vibe); }
  nav { display:flex; gap:6px; align-self:center; }
  nav a { color:var(--muted); text-decoration:none; font-size:.85rem; padding:4px 10px;
    border:1px solid var(--line); border-radius:8px; }
  nav a[aria-current] { background:var(--text); border-color:var(--text); color:var(--bg); }
  .tools { display:flex; flex-wrap:wrap; gap:10px; margin-top:14px; }
  input[type=search] { flex:1 1 260px; min-width:0; font:inherit; color:var(--text);
    background:var(--raise); border:1px solid var(--line); border-radius:8px; padding:8px 12px; }
  #filters { display:flex; flex-wrap:wrap; gap:6px; }
  button { font:inherit; color:var(--text); background:transparent;
    border:1px solid var(--line); border-radius:8px; cursor:pointer; }
  button:hover { background:var(--raise); }
  .filter { padding:8px 12px; font-size:.85rem; }
  .filter b { color:var(--muted); font-weight:500; margin-left:2px; }
  .filter[aria-pressed=true] { background:var(--text); border-color:var(--text); color:var(--bg); }
  .filter[aria-pressed=true] b { color:var(--bg); }
  :focus-visible { outline:2px solid var(--codex); outline-offset:2px; }
  [hidden] { display:none !important; }
  ul { list-style:none; margin:0; padding:0; }

  .claude { --agent:var(--claude); }
  .codex  { --agent:var(--codex); }
  .vibe   { --agent:var(--vibe); }
  .shell  { --agent:var(--shell); }

  .row { display:grid; grid-template-columns:300px minmax(0,1fr) 210px; gap:18px;
    padding:16px 0; border-bottom:1px solid var(--line); }
  .tab { align-self:start; display:flex; flex-direction:column; align-items:center; gap:4px;
    padding:14px 6px; border-radius:10px; text-align:center;
    color:var(--bg); background:var(--agent); }
  .who { font-size:1.35rem; font-weight:800; line-height:1.15; text-transform:uppercase; }
  .tab .conta { font-size:.88rem; font-weight:700; line-height:1.3; white-space:nowrap; }
  h2 { margin:0; font-size:1.15rem; font-weight:600; line-height:1.4; overflow-wrap:anywhere;
    display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
  h2.none { color:var(--muted); font-weight:400; }
  .path { margin:4px 0 0; color:var(--muted); font:.78rem var(--mono); overflow-wrap:anywhere; }
  details { margin-top:6px; font-size:.85rem; color:var(--muted); }
  summary { cursor:pointer; width:max-content; max-width:100%; }
  summary:hover { color:var(--text); }
  ol { margin:6px 0 0; padding-left:20px; }
  ol li { margin-bottom:4px; overflow-wrap:anywhere; }
  .state { display:flex; flex-direction:column; align-items:flex-end; gap:3px; text-align:right; }
  .when { font-weight:600; display:flex; align-items:center; gap:7px; }
  .idle .when { color:var(--muted); font-weight:400; }
  .live .when { color:var(--live); }
  .live .when::before, .recent .when::before { content:""; width:8px; height:8px;
    border-radius:50%; background:var(--live); }
  .recent .when::before { background:transparent; border:2px solid var(--live); }
  .since { color:var(--muted); font-size:.78rem; }
  .row.open { cursor:pointer; }
  .row.open:hover { background:color-mix(in srgb, var(--raise) 60%, transparent); }
  .row .go { margin-top:6px; padding:7px 14px; font-size:.85rem; font-weight:650;
    border-color:var(--agent); background:var(--agent); color:var(--bg); }
  .row .go:hover { filter:brightness(1.1); }
  .copy { margin-top:2px; padding:3px 8px; font-size:.72rem; color:var(--muted); }

  .free { margin-top:24px; }
  h3 { margin:0 0 10px; font-size:.95rem; }
  .free ul { display:flex; flex-wrap:wrap; gap:8px; }
  .chip button { padding:6px 12px; border:1px dashed var(--line); color:var(--muted);
    font-size:.82rem; }
  .chip b { color:var(--text); font-family:var(--mono); margin-right:4px; }
  .blank, #nomatch { padding:32px 0; color:var(--muted); }

  @media (max-width:860px) {
    .wrap { padding:0 14px 32px; }
    .top { position:static; }
    .row { grid-template-columns:minmax(0,1fr); gap:6px 12px; }
    .who { font-size:.95rem; }
    .state { grid-column:1; flex-direction:row; flex-wrap:wrap; align-items:center;
      text-align:left; gap:4px 12px; }
    .row .go { margin-top:2px; }
    #filters { flex-wrap:nowrap; overflow-x:auto; max-width:100%; }
    .filter { flex:none; }
  }
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <div class="title">
      <h1>__HEADING__</h1>
      <nav id="nav">__NAV__</nav>
      <span id="summary">__SUMMARY__</span>
      <span id="status" role="status">Atualizado às __STAMP__</span>
    </div>
    <div class="tools">
      <input id="q" type="search" placeholder="Buscar por assunto ou pasta (tecla /)"
        aria-label="Buscar terminais" autocomplete="off">
      <div id="filters" role="group" aria-label="Filtrar por agente">__FILTERS__</div>
    </div>
  </header>
  <main id="list">
    <ul>__ROWS__</ul>
    __FREE__
  </main>
  <p id="nomatch" hidden>Nenhum terminal corresponde. Apague a busca ou escolha "Todos".</p>
</div>
<script>
(() => {
  const $ = id => document.getElementById(id);
  const q = $("q");
  let filter = "all";
  const norm = s => s.normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLowerCase();

  function apply() {
    const words = norm(q.value).split(/\\s+/).filter(Boolean);
    let shown = 0;
    document.querySelectorAll(".item").forEach(el => {
      const text = norm(el.dataset.search);
      el.hidden = !((filter === "all" || el.dataset.kind === filter) &&
                    words.every(w => text.includes(w)));
      if (!el.hidden) shown++;
    });
    const free = document.querySelector(".free");
    if (free) free.hidden = !free.querySelector(".item:not([hidden])");
    $("nomatch").hidden = shown > 0 || !document.querySelector(".item");
    document.querySelectorAll(".filter").forEach(b =>
      b.setAttribute("aria-pressed", b.dataset.filter === filter));
  }

  document.addEventListener("click", async ev => {
    const f = ev.target.closest(".filter");
    if (f) { filter = f.dataset.filter; apply(); return; }
    let go = ev.target.closest(".go");
    const card = ev.target.closest(".row.open");
    // clique em qualquer parte do cartão, menos em controles ou ao selecionar texto
    if (!go && card && !ev.target.closest("button, details, a") && !String(getSelection()))
      go = card.querySelector(".go");
    if (go) { focusTerminal(go); return; }
    const c = ev.target.closest(".copy");
    if (!c) return;
    try {
      await navigator.clipboard.writeText(c.dataset.copy);
      c.textContent = "Comando copiado";
    } catch {
      prompt("Copie o comando:", c.dataset.copy);
      return;
    }
    setTimeout(() => c.textContent = "Copiar comando para retomar", 1800);
  });

  async function focusTerminal(b) {
    if (b.disabled) return;
    b.disabled = true;
    try {
      const r = await fetch("/focar?tty=" + encodeURIComponent(b.dataset.tty),
        { method: "POST", headers: { "X-Painel": "1" }, signal: AbortSignal.timeout(65000) });
      const msg = await r.text();
      $("status").textContent = msg;
      $("status").className = r.ok ? "" : "error";
      if (!r.ok) alert(msg);
    } catch {
      alert("Sem resposta do servidor.");
    } finally {
      b.disabled = false;
    }
  }

  q.addEventListener("input", apply);
  document.addEventListener("keydown", ev => {
    if (ev.key === "/" && document.activeElement !== q) { ev.preventDefault(); q.focus(); }
    if (ev.key === "Escape" && document.activeElement === q) { q.value = ""; apply(); }
  });

  // atualiza só a lista, sem perder busca, filtro, rolagem ou itens abertos
  let busy = false;
  async function refresh() {
    if (document.hidden || busy) return;
    busy = true;
    try {
      const r = await fetch(location.pathname, { cache: "no-store", signal: AbortSignal.timeout(20000) });
      if (!r.ok) throw new Error(r.status);
      const next = new DOMParser().parseFromString(await r.text(), "text/html");
      // o visual mudou no servidor: recarrega a página inteira (só a lista não traz o CSS novo)
      if (next.querySelector("style").textContent !== document.querySelector("style").textContent) return location.reload();
      const open = [...document.querySelectorAll("details[open]")].map(d => d.dataset.key);
      for (const id of ["nav", "summary", "filters", "list", "status"])
        $(id).replaceChildren(...next.getElementById(id).childNodes);
      document.querySelectorAll("details").forEach(d => d.open = open.includes(d.dataset.key));
      $("status").className = "";
      apply();
    } catch {
      $("status").textContent = "Sem resposta do servidor. Os dados podem estar velhos.";
      $("status").className = "error";
    } finally {
      busy = false;
    }
  }
  // avisa o servidor mesmo com a aba escondida, para o terminal novo não abrir outra
  const ping = () => fetch("/ping", { cache: "no-store" }).catch(() => {});
  ping();
  setInterval(ping, 30000);
  setInterval(refresh, 30000);
  document.addEventListener("visibilitychange", refresh);
})();
</script>
</body>
</html>"""
