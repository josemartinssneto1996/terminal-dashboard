"""Testes do histórico de sessões. Uso: python3.12 test_history.py"""
import json
import os
import stat
import tempfile
import unittest

import history
import server
import ui


def sessao(**kw):
    e = {"tty": "ttys001", "agent": "Claude Code", "pid": 100, "start_epoch": 1000.0,
         "session_id": "abc", "cwd": "/tmp/x", "topic": ["audite o site"], "last_epoch": 1100.0}
    e.update(kw)
    return e


class Historico(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "historico.json")

    def tearDown(self):
        self.dir.cleanup()

    def sync(self, data, now=2000.0):
        return history.sync(data, now, self.path)

    def test_sessao_aberta_nao_aparece_no_historico(self):
        self.assertEqual(self.sync([sessao()]), [])

    def test_sessao_que_some_vai_para_o_historico(self):
        self.sync([sessao()])
        fechadas = self.sync([], now=3000.0)
        self.assertEqual(len(fechadas), 1)
        self.assertEqual(fechadas[0]["closed_epoch"], 3000.0)
        self.assertEqual(fechadas[0]["topic"], ["audite o site"])
        self.assertEqual(history.closed(self.path), fechadas)

    def test_shell_sem_agente_nao_entra(self):
        self.sync([sessao(agent="desconhecido")])
        self.assertEqual(self.sync([]), [])

    def test_leitura_incompleta_nao_apaga_dados(self):
        self.sync([sessao()])
        self.sync([sessao(topic=[], cwd="", session_id="", last_epoch=None)])
        r = self.sync([])[0]
        self.assertEqual((r["topic"], r["cwd"], r["session_id"], r["last_epoch"]),
                         (["audite o site"], "/tmp/x", "abc", 1100.0))

    def test_sessao_retomada_sai_do_historico(self):
        self.sync([sessao()])
        self.sync([])
        self.assertEqual(self.sync([sessao(pid=200, start_epoch=5000.0)]), [])

    def test_mais_nova_primeiro(self):
        a, b = sessao(), sessao(pid=101, session_id="def")
        self.sync([a, b])
        self.sync([b], now=3000.0)
        self.assertEqual([r["session_id"] for r in self.sync([], now=4000.0)], ["def", "abc"])

    def test_arquivo_corrompido_e_preservado(self):
        with open(self.path, "w") as fh:
            fh.write("{quebrado")
        self.assertEqual(self.sync([sessao()]), [])
        with open(self.path + ".corrompido") as fh:
            self.assertEqual(fh.read(), "{quebrado")
        with open(self.path) as fh:
            json.load(fh)

    def test_arquivo_so_o_dono_le(self):
        self.sync([sessao()])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)


class Servidor(unittest.TestCase):
    def test_ps_vazio_nao_vira_zero_terminais(self):
        original = server.run
        server.run = lambda cmd: ""
        try:
            with self.assertRaises(RuntimeError):
                server.terminals()
        finally:
            server.run = original

    def test_le_inicio_mesmo_sem_locale_em_portugues(self):
        antes = os.environ.get("LC_ALL")
        os.environ["LC_ALL"] = "C"
        try:
            saida = server.run(["ps", "-o", "lstart=", "-p", str(os.getpid())])
        finally:
            if antes is None:
                del os.environ["LC_ALL"]
            else:
                os.environ["LC_ALL"] = antes
        self.assertIsNotNone(server.start_epoch(saida), saida)


class TrazerParaFrente(unittest.TestCase):
    def test_recusa_tty_estranho(self):
        self.assertEqual(server.focus_terminal('ttys1" & do shell script "x')[0], 400)

    def test_so_aceita_pedido_da_propria_pagina(self):
        host = f"localhost:{server.PORT}"
        self.assertTrue(server.from_this_page({"X-Painel": "1", "Host": host}))
        self.assertFalse(server.from_this_page({"Host": host}))
        self.assertFalse(server.from_this_page({"X-Painel": "1", "Host": "site.example"}))

    def test_botao_so_em_sessao_aberta(self):
        e = sessao(pid=1)
        self.assertIn('class="go" data-tty="ttys001"', ui.render([e]))
        self.assertNotIn('class="go" data-tty', ui.render_history([dict(e, closed_epoch=2000.0)]))


class Tela(unittest.TestCase):
    def test_historico_escapa_e_permite_retomar(self):
        r = sessao(topic=["<script>x</script>"], closed_epoch=2000.0)
        page = ui.render_history([r])
        self.assertNotIn("<script>x", page)
        self.assertIn("fechado", page)
        self.assertIn("claude --resume abc", page)

    def test_historico_vazio(self):
        self.assertIn("Nenhuma sessão fechada ainda", ui.render_history([]))

    def test_tela_inicial_liga_para_o_historico(self):
        self.assertIn('href="/historico"', ui.render([], 3))


if __name__ == "__main__":
    unittest.main()
