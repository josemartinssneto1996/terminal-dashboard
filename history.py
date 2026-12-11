"""Registro das sessões de agente: as abertas e, depois de fechadas, o histórico."""
import json
import os
import threading

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "historico.json")
MAX_CLOSED = 500
FIELDS = ("tty", "agent", "pid", "start_epoch", "session_id", "cwd", "topic", "last_epoch")
_lock = threading.Lock()


def _load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d["open"], dict) and isinstance(d["closed"], list):
            return d
        raise ValueError("formato inesperado")
    except FileNotFoundError:
        pass
    except (ValueError, KeyError, TypeError):
        os.replace(path, path + ".corrompido")
    return {"open": {}, "closed": []}


def _save(path, d):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False)
    os.replace(tmp, path)


def sync(data, now, path=STORE):
    """Recebe a leitura atual; quem sumiu vira histórico. Devolve as fechadas."""
    with _lock:
        d = _load(path)
        current = {}
        for e in data:
            if e["agent"] == "desconhecido":  # shell sem agente
                continue
            key = f"{e['pid']}:{int(e.get('start_epoch') or 0)}"
            rec = d["open"].pop(key, {})
            # leitura incompleta não apaga o que já se sabia
            rec.update({f: e.get(f) for f in FIELDS if e.get(f) or f not in rec})
            current[key] = rec
        gone = [dict(r, closed_epoch=now) for r in d["open"].values()]
        reopened = {r["session_id"] for r in current.values() if r["session_id"]}
        closed_list = [r for r in gone + d["closed"] if r["session_id"] not in reopened]
        closed_list = closed_list[:MAX_CLOSED]
        _save(path, {"open": current, "closed": closed_list})
        return closed_list


def closed(path=STORE):
    with _lock:
        return _load(path)["closed"]
