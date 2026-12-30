import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hub  # noqa: E402
import nomes  # noqa: E402

BASE = '[hub]\nsenha="x"\n'
CAM = '[[camera]]\nnome="entrada"\nip="10.0.0.1"\nusuario="u"\nsenha="p@:/# ç"\n'


class Testes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def carregar(self, texto):
        arq = self.dir / "c.toml"
        arq.write_text(texto, encoding="utf-8")
        return hub.carregar(arq)

    def test_senha_com_simbolos_e_escapada(self):
        _, cams = self.carregar(BASE + CAM)
        self.assertEqual(hub.url_rtsp(cams[0], "alta"),
                         "rtsp://u:p%40%3A%2F%23%20%C3%A7@10.0.0.1/ch0_0.h264")

    def test_ao_vivo_usa_baixa_e_gravacao_a_escolhida(self):
        h, cams = self.carregar(BASE + CAM + CAM.replace("entrada", "sala") + 'gravar="nao"\n')
        self.assertTrue(hub.config_go2rtc(h, cams)["streams"]["entrada"].endswith("ch0_1.h264"))
        caminhos = hub.config_mediamtx(h, cams)["paths"]
        self.assertEqual(list(caminhos), ["entrada"])
        self.assertTrue(caminhos["entrada"]["source"].endswith("ch0_0.h264"))

    def test_conexao_unica_abre_so_um_fluxo(self):
        for gravar, fim in (("alta", "stream1"), ("baixa", "stream2"), ("nao", "stream2")):
            h, cams = self.carregar(BASE + CAM + f'modelo="tapo"\nconexao_unica=true\ngravar="{gravar}"\n')
            self.assertTrue(hub.config_go2rtc(h, cams)["streams"]["entrada"].endswith(fim))
            for p in hub.config_mediamtx(h, cams)["paths"].values():
                self.assertEqual(p["source"], "rtsp://127.0.0.1:8554/entrada")

    def test_ec71_fica_num_go2rtc_separado(self):
        h, cams = self.carregar(BASE + CAM + CAM.replace("entrada", "sala") + 'modelo="kasa"\n')
        self.assertNotIn("kasa://", str(hub.config_go2rtc(h, cams)))
        separado = hub.config_go2rtc_ec71(hub.cameras_kasa(cams))["streams"]
        self.assertEqual(list(separado), ["sala"])
        self.assertTrue(separado["sala"].startswith("kasa://127.0.0.1:19444/"))

    def test_modelos_com_rtsp_proprio(self):
        _, (tapo, outra) = self.carregar(
            BASE + CAM + 'modelo="tapo"\n' + CAM.replace("entrada", "b")
            + 'modelo="outra"\ncaminho_alta="/a?x=1"\ncaminho_baixa="b"\n')
        self.assertTrue(hub.url_rtsp(tapo, "alta").endswith("@10.0.0.1/stream1"))
        self.assertTrue(hub.url_rtsp(outra, "alta").endswith("@10.0.0.1/a?x=1"))
        self.assertEqual(tapo["movimento"], "hub")
        with self.assertRaises(hub.Erro):
            self.carregar(BASE + CAM + 'modelo="outra"\n')

    def test_camera_incluida_volta_igual(self):
        raiz, hub.RAIZ = hub.RAIZ, self.dir
        self.addCleanup(setattr, hub, "RAIZ", raiz)
        (self.dir / "cameras.toml").write_text(BASE + CAM, encoding="utf-8")
        nova = {"nome": "patio", "modelo": "tapo", "ip": "10.0.0.2", "usuario": "casa", "senha": 'a"\\ç#1'}
        hub.incluir_camera(nova)
        self.assertEqual({k: hub.carregar()[1][1][k] for k in nova}, nova)

    def test_exemplo_vira_demo_com_senha_propria(self):
        raiz, hub.RAIZ = hub.RAIZ, self.dir
        self.addCleanup(setattr, hub, "RAIZ", raiz)
        exemplo = (raiz / "cameras.exemplo.toml").read_text(encoding="utf-8")
        (self.dir / "cameras.exemplo.toml").write_text(exemplo, encoding="utf-8")
        hub.iniciar()
        antes = (self.dir / "cameras.toml").read_text(encoding="utf-8")
        hub.iniciar()  # nao pode sobrescrever o que o usuario editou
        self.assertEqual(antes, (self.dir / "cameras.toml").read_text(encoding="utf-8"))
        h, cams = hub.carregar()
        self.assertEqual(hub.config_go2rtc(h, cams)["streams"], {"demo": hub.DEMO})
        self.assertEqual(hub.config_mediamtx(h, cams)["paths"]["demo"]["source"],
                         "rtsp://127.0.0.1:8554/demo")

    def test_recusa_configuracao_invalida(self):
        for texto in (CAM, '[hub]\nsenha="troque-esta-senha"\n' + CAM, BASE, BASE + CAM + CAM,
                      BASE + CAM.replace("entrada", "../x"), BASE + CAM + 'gravar="4k"\n',
                      BASE + "[[camera"):
            with self.subTest(texto), self.assertRaises(hub.Erro):
                self.carregar(texto)

    def test_limpar_apaga_so_as_antigas_ate_ter_espaco(self):
        (self.dir / "entrada").mkdir()
        for i, idade in enumerate((9000, 8000, 7000, 0)):
            p = self.dir / "entrada" / f"{i}.mp4"
            p.write_bytes(b"x")
            os.utime(p, (time.time() - idade,) * 2)
        conta = lambda: len(list(self.dir.glob("entrada/*.mp4")))  # noqa: E731
        h = {"pasta_gravacoes": str(self.dir), "espaco_livre_gb": 2}
        hub.limpar(h, livre=lambda: (4 - conta()) * 1e9)
        self.assertEqual(sorted(p.name for p in self.dir.glob("entrada/*")), ["2.mp4", "3.mp4"])
        hub.limpar(h, livre=lambda: 0)
        self.assertEqual([p.name for p in self.dir.glob("entrada/*")], ["3.mp4"])

    def casa(self, texto):
        """Pasta com o historico de duas cameras, uma delas de nome parecido."""
        raiz, hub.RAIZ = hub.RAIZ, self.dir
        self.addCleanup(setattr, hub, "RAIZ", raiz)
        (self.dir / "cameras.toml").write_text(texto, encoding="utf-8")
        for f, t in {"gravacoes/sala/a.mp4": "sala", "gravacoes/a_sala/a.mp4": "a_sala",
                     "estado/eventos/2026-01-01.txt": "1 sala pessoa\n2 a_sala pessoa\n3 sala movimento\n",
                     "estado/eventos/2026-01-01/1_sala.jpg": "sala", "estado/eventos/2026-01-01/2_a_sala.jpg": "x",
                     "estado/clipes/1_sala.json": '{"nome": "sala", "inicio": 1}',
                     "ec71/segredos/chave-sala.json": "{}"}.items():
            (self.dir / f).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / f).write_text(t)
        os.utime(self.dir / "estado/eventos/2026-01-01.txt", (1000, 1000))

    def arquivos(self):
        return {str(p.relative_to(self.dir)): p.read_text() for p in self.dir.rglob("*") if p.is_file()}

    DUAS = (BASE + CAM.replace("entrada", "sala") + "# comentario\n"
            + CAM.replace("entrada", "a_sala").replace("0.1", "0.2"))

    def test_renomear_leva_tudo_e_so_da_camera_certa(self):
        self.casa(self.DUAS)
        nomes.conferir(self.dir, hub.carregar()[1], None)
        hub.renomear("sala", "quarto")
        self.assertIn("# comentario", (self.dir / "cameras.toml").read_text())
        nomes.conferir(self.dir, hub.carregar()[1], None)  # nao pergunta de novo
        nomes.levar_pendentes(self.dir, self.dir / "gravacoes")
        a = self.arquivos()
        self.assertEqual([f for f in a if "/sala/" in f or f.endswith(("_sala.json", "-sala.json", "1_sala.jpg"))], [])
        self.assertEqual((a["gravacoes/quarto/a.mp4"], a["gravacoes/a_sala/a.mp4"]), ("sala", "a_sala"))
        self.assertEqual(a["estado/eventos/2026-01-01.txt"], "1 quarto pessoa\n2 a_sala pessoa\n3 quarto movimento\n")
        self.assertEqual((self.dir / "estado/eventos/2026-01-01.txt").stat().st_mtime, 1000)
        self.assertIn("estado/eventos/2026-01-01/1_quarto.jpg", a)
        self.assertIn("estado/eventos/2026-01-01/2_a_sala.jpg", a)
        self.assertEqual(json.loads(a["estado/clipes/1_quarto.json"])["nome"], "quarto")
        self.assertIn("ec71/segredos/chave-quarto.json", a)
        self.assertEqual(nomes.ler(self.dir)["pendentes"], [])

    def test_nome_que_ja_tem_gravacao_junta_sem_apagar(self):
        self.casa(self.DUAS)
        for f, t in (("a.mp4", "do quarto"), ("b.mp4", "b")):
            (self.dir / "gravacoes/quarto").mkdir(exist_ok=True)
            (self.dir / "gravacoes/quarto" / f).write_text(t)
        nomes.levar(self.dir, self.dir / "gravacoes", "sala", "quarto")
        a = self.arquivos()
        self.assertEqual((a["gravacoes/quarto/a.mp4"], a["gravacoes/sala/a.mp4"]), ("do quarto", "sala"))

    def test_nome_trocado_a_mao(self):
        cam = lambda nome, ip: {"nome": nome, "ip": ip, "caminho_alta": "x"}  # noqa: E731
        antes = {"sala": "1 x", "fundos": "2 x"}
        for agora, espera in (
                ([cam("sala", "1"), cam("fundos", "2")], ([], [], [])),
                ([cam("quarto", "1"), cam("fundos", "2")], ([["sala", "quarto"]], [], [])),
                ([cam("sala", "2"), cam("fundos", "1")], ([], [], [])),  # so trocaram os enderecos
                ([cam("quarto", "1"), cam("sala", "3"), cam("fundos", "2")], ([["sala", "quarto"]], [], [])),
                ([cam("quarto", "9"), cam("fundos", "2")], ([], ["sala"], ["quarto"])),
                ([cam("sala", "1"), cam("fundos", "2"), cam("outra", "3")], ([], [], ["outra"]))):
            with self.subTest(agora):
                self.assertEqual(nomes.comparar(antes, agora), espera)

    def test_primeira_vez_e_recusa_do_dono_nao_levam_nada(self):
        self.casa(self.DUAS)
        nomes.conferir(self.dir, hub.carregar()[1], None)
        (self.dir / "cameras.toml").write_text(self.DUAS.replace('"sala"', '"quarto"'))
        nomes.conferir(self.dir, hub.carregar()[1], lambda a, b: False)
        self.assertEqual(nomes.ler(self.dir)["pendentes"], [])
        with self.assertRaises(hub.Erro):
            hub.renomear("quarto", "a_sala")


if __name__ == "__main__":
    unittest.main()
