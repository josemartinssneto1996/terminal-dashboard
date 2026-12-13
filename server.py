#!/usr/bin/env python3
"""Dashboard de terminais abertos: escaneia sessões de terminal desta máquina,
descobre em que projeto/assunto cada uma está trabalhando (via sessões do
Claude Code e do Codex CLI) e serve uma página HTTP com o resumo.

Uso: python3 server.py [porta]   (padrão: 8321)
"""
import base64
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import history
from ui import render, render_history

HOME = os.path.expanduser("~")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8321
CLAUDE_PROJECTS = os.path.join(HOME, ".claude", "projects")
CODEX_SESSIONS = os.path.join(HOME, ".codex", "sessions")
SCAN_LOCK = threading.Lock()

# o tty entra como argumento, nunca dentro do texto do script
FOCUS_SCRIPT = """on run argv
  set alvo to "/dev/" & item 1 of argv
  tell application "Terminal"
    repeat with w in windows
      try
        repeat with t in tabs of w
          if tty of t is alvo then
            set selected tab of w to t
            if miniaturized of w then set miniaturized of w to false
            set index of w to 1
            activate
            return "ok"
          end if
        end repeat
      end try
    end repeat
  end tell
  return "ausente"
end run"""
NO_PERMISSION = ("O macOS bloqueou. Libere em Ajustes do Sistema > Privacidade e Segurança "
                 "> Automação > python > Terminal.")


def run(cmd):
    try:
        # start_epoch lê datas em português; sob o launchd o locale vem vazio
        env = dict(os.environ, LC_ALL="pt_BR.UTF-8")
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env).stdout
    except Exception:
        return ""


def terminals():
    """Lista TTYs abertos com o shell e o agente rodando em cada um."""
    out = run(["ps", "-eo", "tty,pid,ppid,lstart,command"])
    if not out.strip():  # senão uma falha do ps fecharia todas as sessões
        raise RuntimeError("ps não respondeu")
    procs = []
    for line in out.splitlines()[1:]:
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        tty, pid, ppid = parts[0], parts[1], parts[2]
        lstart, cmd = " ".join(parts[3:8]), parts[8]
        if tty in ("??", "TT"):
            continue
        procs.append({"tty": tty, "pid": int(pid), "ppid": int(ppid),
                      "lstart": lstart, "cmd": cmd})
    sessions = {}
    for p in procs:
        sessions.setdefault(p["tty"], []).append(p)
    result = []
    for tty, ps in sorted(sessions.items()):
        shell = next((p for p in ps if p["cmd"].strip() in ("-zsh", "-bash", "zsh", "bash")), None)
        # agente = processo filho do shell que não é MCP/servidor auxiliar
        agent = None
        for p in ps:
            c = p["cmd"]
            if shell and p["ppid"] != shell["pid"]:
                continue
            if re.search(r"(^|/)(claude|codex|vibe|VIBE|gemini|aider)(\s|$)", c):
                agent = p
                break
        if not shell:
            continue
        entry = {
            "tty": tty,
            "agent": "desconhecido",
            "agent_cmd": "",
            "pid": shell["pid"],
            "started": shell["lstart"],
            "session_id": "",
            "cwd": "",
            "topic": [],
            "last_epoch": None,
        }
        if agent:
            c = agent["cmd"]
            entry["agent_cmd"] = c
            if re.search(r"(^|/)claude(\s|$)", c):
                entry["agent"] = "Claude Code"
            elif re.search(r"(^|/)codex(\s|$)", c):
                entry["agent"] = "Codex CLI"
            elif re.search(r"(^|/)(vibe|VIBE)", c):
                entry["agent"] = "Mistral Vibe"
                m = re.search(r"--resume\s+([0-9a-f-]+)", c)
                if m:
                    entry["session_id"] = m.group(1)
            entry["pid"] = agent["pid"]
            entry["started"] = agent["lstart"]
        result.append(entry)
    return result


MES = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
       "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12}


def start_epoch(lstart):
    """Converte 'qua 9 dez 18:48:52 2026' (locale do macOS) para epoch local."""
    try:
        parts = lstart.split()
        hh, mm, ss = (int(x) for x in parts[3].split(":"))
        return time.mktime((int(parts[4]), MES[parts[2][:3].lower()], int(parts[1]),
                            hh, mm, ss, 0, 0, -1))
    except Exception:
        return None


def first_user_texts(path, limit=3, max_chars=220, max_lines=4000):
    """Primeiras mensagens reais do usuário em uma sessão Claude (.jsonl)."""
    texts = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i > max_lines or len(texts) >= limit:
                    break
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") == "summary":
                    texts.append("📌 " + str(d.get("summary", ""))[:max_chars])
                    continue
                if d.get("type") != "user" or d.get("isMeta"):
                    continue
                msg = d.get("message", {})
                content = msg.get("content")
                text = ""
                if isinstance(content, str):
                    text = content
                elif isinstance(content, list):
                    parts = [c.get("text", "") for c in content
                             if isinstance(c, dict) and c.get("type") == "text"]
                    text = " ".join(parts)
                text = text.strip()
                if not text or text.startswith("<") or text.startswith("Caveat"):
                    continue
                if text.startswith("[Request interrupted"):
                    continue
                texts.append(text[:max_chars])
    except Exception:
        pass
    return texts


def proc_home(pid, var):
    """Valor de uma variável de ambiente do processo (CLAUDE_CONFIG_DIR, CODEX_HOME)."""
    m = re.search(r"(?:^|\s)" + var + r"=(\S+)", run(["ps", "eww", "-p", str(pid)]))
    return m.group(1) if m else ""


def claude_root(entry):
    """Pasta de projetos do perfil que abriu este Claude (padrão: ~/.claude)."""
    home = proc_home(entry["pid"], "CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
    return home, os.path.join(home, "projects")


def codex_home(entry):
    return proc_home(entry["pid"], "CODEX_HOME") or os.path.join(HOME, ".codex")


def vibe_account():
    """O Vibe não grava e-mail: vale ~/.vibe/conta.txt; sem ele, só o plano."""
    try:
        with open(os.path.join(HOME, ".vibe", "conta.txt"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        pass
    try:
        with open(os.path.join(HOME, ".vibe", "whoami_cache.json"), encoding="utf-8") as fh:
            last = max(json.load(fh).values(), key=lambda v: str(v.get("stored_at_timestamp", "")))
        return "plano " + last["payload"]["plan_name"]
    except Exception:
        return ""


def account_email(kind, home):
    """E-mail da conta do perfil. Lê só o e-mail: token nunca sai do arquivo."""
    try:
        if kind == "claude":
            for f in (os.path.join(home, ".claude.json"), os.path.join(HOME, ".claude.json")):
                if os.path.exists(f):
                    with open(f, encoding="utf-8") as fh:
                        return (json.load(fh).get("oauthAccount") or {}).get("emailAddress", "")
        else:
            with open(os.path.join(home, "auth.json"), encoding="utf-8") as fh:
                tok = (json.load(fh).get("tokens") or {}).get("id_token", "")
            part = tok.split(".")[1]
            part += "=" * (-len(part) % 4)
            return json.loads(base64.urlsafe_b64decode(part)).get("email", "")
    except Exception:
        pass
    return ""


def claude_sessions_index(root=CLAUDE_PROJECTS):
    """Índice de sessões recentes do Claude Code: (ts_inicial, ts_final, cwd, arquivo)."""
    idx = []
    for f in glob.glob(os.path.join(root, "*", "*.jsonl")):
        try:
            if time.time() - os.path.getmtime(f) > 60 * 60 * 48:
                continue
        except Exception:
            continue
        first_ts, cwd, last_ts = None, "", None
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if cwd and first_ts and last_ts:
                        break
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if not cwd:
                        cwd = d.get("cwd", "")
                    ts = d.get("timestamp")
                    if ts and not first_ts:
                        first_ts = ts
                    if ts:
                        last_ts = ts
        except Exception:
            continue
        if first_ts:
            idx.append({"first": first_ts, "last": last_ts or "", "cwd": cwd, "file": f})
    return idx


UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


def resume_id(cmd):
    """UUID explícito na linha de comando (--resume/-r/--session-id), se houver."""
    m = re.search(r"(?:--resume|--session-id|\s-r)[ =](" + UUID_RE + ")", cmd or "")
    return m.group(1) if m else None


def match_claude_session(entry, idx, used=()):
    """Casa um processo `claude` com a sessão: por id explícito; senão pela hora
    de início, sem repetir uma sessão já ligada a outro terminal."""
    rid = resume_id(entry.get("agent_cmd"))
    if rid:
        for s in idx:
            if os.path.basename(s["file"]) == rid + ".jsonl":
                return s
    st = start_epoch(entry["started"])
    if st is None:
        return None
    best, best_delta = None, 10**9
    for s in idx:
        if s["file"] in used:
            continue
        try:
            # timestamp da sessão é UTC: epoch local = mktime(naive) - offset (tz oeste positivo aqui)
            t = time.mktime(time.strptime(s["first"][:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
        except Exception:
            continue
        delta = abs(t - st)
        if delta < best_delta:
            best, best_delta = s, delta
    if best and best_delta < 60 * 60 * 2:
        return best
    return None


def codex_session(entry, used=(), home=None):
    """Acha o rollout do Codex com timestamp do nome de arquivo ≈ início do processo,
    sem repetir um rollout já ligado a outro terminal."""
    st = start_epoch(entry["started"])
    if st is None:
        return None, []
    best, best_delta, texts = None, 10**9, []
    root = os.path.join(home, "sessions") if home else CODEX_SESSIONS
    for f in glob.glob(os.path.join(root, "*", "*", "*", "rollout-*.jsonl")):
        m = re.search(r"rollout-(\d{4})-(\d{2})-(\d{2})T(\d{2})-(\d{2})-(\d{2})", os.path.basename(f))
        if not m or f in used:
            continue
        try:
            t = time.mktime(tuple(int(x) for x in m.groups()) + (0, 0, 0))
        except Exception:
            continue
        if abs(t - st) < best_delta:
            best, best_delta = f, abs(t - st)
    if not best or best_delta > 60 * 60 * 2:
        return None, []
    try:
        with open(best, encoding="utf-8", errors="replace") as fh:
            n = 0
            for line in fh:
                if n >= 3:
                    break
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                p = d.get("payload", {})
                if not isinstance(p, dict):
                    continue
                if p.get("role") == "user" or p.get("type") == "user_message":
                    content = p.get("content") or p.get("message") or ""
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") for c in content if isinstance(c, dict))
                    text = str(content).strip()
                    if not text or text.startswith("<") or text.startswith("# AGENTS.md"):
                        continue
                    texts.append(text[:220])
                    n += 1
    except Exception:
        pass
    return best, texts


def mtime(path):
    """Última atividade real da sessão: quando o arquivo foi escrito."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def codex_cwd(path):
    """Pasta da sessão Codex, gravada na primeira linha (session_meta)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return json.loads(fh.readline())["payload"].get("cwd", "")
    except Exception:
        return ""


def build_data():
    idx_by_root = {}
    data = []
    used = set()
    # mais antigo primeiro: cada sessão fica com um terminal só
    for e in sorted(terminals(), key=lambda x: start_epoch(x["started"]) or 0):
        e["start_epoch"] = start_epoch(e["started"])
        if e["agent"] == "Mistral Vibe":
            e["conta"] = vibe_account()
        if e["agent"] == "Claude Code":
            home, root = claude_root(e)
            if root not in idx_by_root:
                idx_by_root[root] = claude_sessions_index(root)
            e["conta"] = account_email("claude", home)
            s = match_claude_session(e, idx_by_root[root], used)
            if s:
                used.add(s["file"])
                e["session_id"] = os.path.basename(s["file"]).replace(".jsonl", "")
                e["cwd"] = s["cwd"]
                e["last_epoch"] = mtime(s["file"])
                e["topic"] = first_user_texts(s["file"])
        elif e["agent"] == "Codex CLI":
            home = codex_home(e)
            e["conta"] = account_email("codex", home)
            f, texts = codex_session(e, used, home)
            if f:
                used.add(f)
                e["session_id"] = os.path.basename(f)
                e["topic"] = texts
                e["last_epoch"] = mtime(f)
                e["cwd"] = codex_cwd(f)
        data.append(e)
    data.sort(key=lambda x: x["tty"])
    return data


def snapshot():
    """Lê os terminais e atualiza o registro. Devolve (abertos, fechadas)."""
    with SCAN_LOCK:
        data = build_data()
        return data, history.sync(data, time.time())


def watch(every=30):
    """Registra sessões novas e fechadas mesmo sem ninguém com a página aberta."""
    while True:
        try:
            snapshot()
        except Exception as exc:
            print(f"leitura falhou: {exc}", file=sys.stderr, flush=True)
        time.sleep(every)


def focus_terminal(tty):
    """Traz para a frente a aba do Terminal.app daquele tty. Devolve (status, mensagem)."""
    if not re.fullmatch(r"ttys\d+", tty):
        return 400, "Terminal inválido."
    try:
        r = subprocess.run(["osascript", "-e", FOCUS_SCRIPT, tty],
                           capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return 500, NO_PERMISSION
    if r.returncode:
        if "-1743" in r.stderr:
            return 500, NO_PERMISSION
        print(f"osascript: {r.stderr.strip()}", file=sys.stderr, flush=True)
        return 500, "Não consegui abrir o terminal."
    if r.stdout.strip() != "ok":
        return 404, "Esse terminal não está mais aberto."
    return 200, "Terminal trazido para a frente."


def from_this_page(headers):
    """Só a própria página pode pedir ação: outro site não envia X-Painel sem preflight."""
    return (headers.get("X-Painel") == "1"
            and headers.get("Host") in (f"localhost:{PORT}", f"127.0.0.1:{PORT}"))


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        url = urlsplit(self.path)
        if url.path != "/focar":
            status, msg = 404, "Endereço desconhecido."
        elif not from_this_page(self.headers):
            status, msg = 403, "Pedido recusado."
        else:
            status, msg = focus_terminal(parse_qs(url.query).get("tty", [""])[0])
        body = msg.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # /ping: a aba aberta avisa que existe; /aberto: 1 se existe, 0 se é para abrir
        if self.path in ("/ping", "/aberto"):
            now = time.time()
            seen = now - getattr(Handler, "seen", 0) < 150
            Handler.seen = now
            body = b"1" if seen else b"0"
            self.send_response(200)
            self.send_header("Content-Length", "1")
            self.end_headers()
            self.wfile.write(body)
            return
        data, closed = snapshot()
        if self.path.split("?")[0] == "/historico":
            page = render_history(closed)
        else:
            page = render(data, len(closed))
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"Dashboard de terminais em http://localhost:{PORT}")
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=watch, daemon=True).start()
    httpd.serve_forever()
