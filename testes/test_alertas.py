import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import alertas  # noqa: E402
import hub  # noqa: E402

CFG = {"token": "1:x", "chat": -5, "mqtt_senha": "", "usuario": "hub", "senha": "x",
       "horario": "22:00-06:00", "intervalo_segundos": 120, "tolerancia_segundos": 0,
       "cameras": [{"nome": "sala", "gravar": "alta", "movimento": "camera", "area_movimento": 1}]}


def hora(texto):
    return datetime.fromisoformat(f"2026-12-29 {texto}").timestamp()


class Testes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.a = self.novo()

    def novo(self, **k):
        return alertas.Alertas({**CFG, **k}, self.dir, self.dir)

    def textos(self):
        return [self.a.saida.get()[0] for _ in range(self.a.saida.qsize())]

    def test_horario_que_passa_da_meia_noite(self):
        for h, esperado in (("21:59", 0), ("22:00", 1), ("03:00", 1), ("06:00", 0), ("12:00", 0)):
            self.a.ultimo.clear()
            antes = self.a.fotos.qsize()
            self.a.evento("sala", "human", hora(h))
            self.assertEqual(self.a.fotos.qsize() - antes, esperado, h)

    def test_intervalo_e_por_tipo(self):
        for seg, tipo in (("00", "motion_start"), ("30", "motion_start"), ("40", "human")):
            self.a.evento("sala", tipo, hora(f"23:00:{seg}"))
        self.assertEqual(self.a.fotos.qsize(), 2)  # pessoa nao espera o intervalo do movimento
        self.a.evento("sala", "motion_start", hora("23:02:01"))
        self.assertEqual(self.a.fotos.qsize(), 3)

    def test_anota_movimento_mesmo_desligado(self):
        self.a.comando("/desligar")
        for s in ("00", "10", "30"):
            self.a.evento("sala", "human", hora(f"12:00:{s}"))
        self.assertTrue(self.a.fotos.empty())
        linhas = (Path(self.dir) / "eventos/2026-12-29.txt").read_text().splitlines()
        self.assertEqual([x.split()[1:] for x in linhas], [["sala", "human"]] * 2)

    def test_guarda_uma_foto_por_minuto_e_apaga_com_o_dia(self):
        self.a._go2rtc = lambda *a: b"jpeg"
        for h in ("12:00:00", "12:00:30", "12:01:05"):
            self.a.evento("sala", "human", hora(h))
        self.assertEqual(self.a.miniaturas.qsize(), 2)
        self.a.tarefa_miniaturas()
        dia = Path(self.dir) / "eventos/2026-12-29"
        self.assertEqual([f.name for f in dia.iterdir()], [f"{int(hora('12:00:00'))}_sala.jpg"])
        os.utime(dia.with_suffix(".txt"), (hora("12:00:00"),) * 2)
        self.a.evento("sala", "human", hora("12:00:00") + 30 * 86400)
        self.assertFalse(dia.exists())

    def test_um_clipe_por_movimento_e_a_fila_sobrevive(self):
        self.a.comando("/ligar")
        for s, tipo in (("00", "motion_start"), ("05", "human"), ("25", "vehicle")):
            self.a.evento("sala", tipo, hora(f"12:00:{s}"))
        self.assertEqual(self.a.fotos.qsize(), 3)
        novo, enviados = self.novo(), []
        novo.cortar = lambda p: (b"v", {})
        respostas = [False, True, True]
        novo.enviar_clipe = lambda texto, *_: enviados.append(texto) or respostas.pop(0)
        with mock.patch("alertas.time.time", return_value=hora("12:00:44")), mock.patch("alertas.time.sleep"):
            novo.tarefa_clipes()  # o segundo ainda esta sendo gravado
            self.assertEqual(enviados, ["🎬 Movimento: sala\n29/12 12:00:00"])
        with mock.patch("alertas.time.sleep"):
            novo.tarefa_clipes()
        self.assertEqual(enviados[1:], [enviados[0], "🎬 Veículo: sala\n29/12 12:00:25"])
        self.assertEqual(list(novo.clipes.glob("*.json")), [])

    def test_sem_clipes_quando_desligado(self):
        self.a = self.novo(clipe_segundos=0)
        self.a.evento("sala", "human", hora("23:00:00"))
        self.assertFalse(self.a.clipes.exists())

    def test_ignora_mensagem_retida_desconhecida_e_de_outra_camera(self):
        self.a.comando("/ligar")
        for topico, msg, retida in (("sala/motion_detection", "motion_start", True),
                                    ("sala/motion_detection", "motion_stop", False),
                                    ("outra/motion_detection", "motion_start", False)):
            self.a.ao_receber(topico, msg, retida)
        self.assertTrue(self.a.fotos.empty())
        self.a.ao_receber("sala/motion_detection", "motion_start", False)
        self.assertEqual(self.a.fotos.qsize(), 1)

    def test_modo_sobrevive_a_reinicio_e_troca_de_grupo_zera(self):
        self.a.comando("/desligar@MeuBot")
        self.assertFalse(self.novo().ativo(datetime(2026, 12, 29, 23)))
        self.assertTrue(self.novo(chat=-6).ativo(datetime(2026, 12, 29, 23)))
        self.a.comando("/ligar")
        self.assertTrue(self.novo().ativo(datetime(2026, 12, 29, 12)))

    def test_problema_avisa_uma_vez_e_avisa_a_volta_mesmo_desligado(self):
        self.a.comando("/desligar")
        self.textos()
        self.a.tem_imagem = lambda n: False
        self.a.conferir()
        self.a.conferir()
        self.a.tem_imagem = lambda n: True
        self.a.conectadas["sala"] = True
        self.a.conferir()
        t = self.textos()
        self.assertEqual(len(t), 2)
        self.assertIn("sem imagem", t[0])
        self.assertIn("voltou", t[1])

    def test_so_obedece_ao_grupo_configurado(self):
        self.a.proximo = 0
        self.a.tg.chamar = lambda *x, **k: [
            {"update_id": 7, "message": {"chat": {"id": 99}, "text": "/desligar"}},
            {"update_id": 8, "edited_message": {}}]
        self.a.tarefa_comandos()
        self.assertEqual((self.a.estado["modo"], self.a.proximo), ("auto", 9))

    def test_grupo_que_virou_supergrupo(self):
        enviados = []

        def chamar(metodo, campos, foto=None, espera=0):
            enviados.append(campos["chat_id"])
            if campos["chat_id"] == -5:
                raise alertas.ErroTelegram(400, "x", {"migrate_to_chat_id": -100})
        self.a.tg.chamar = chamar
        self.a.avisar("oi")
        self.a.tarefa_saida()
        self.assertEqual(enviados, [-5, -100])
        self.assertEqual(self.novo().estado["chat"], -100)

    def test_sinal_ao_vigia_so_quando_saudavel(self):
        self.assertFalse(self.a.saudavel())
        self.a.ao_conectar()
        self.assertTrue(self.a.saudavel())
        self.a.conferido -= 700  # a conferencia das cameras travou
        self.assertFalse(self.a.saudavel())

    def test_movimento_na_imagem(self):
        n = alertas.LARGURA * alertas.ALTURA

        def cena(claros, base=60, valor=200):
            return bytes([valor] * claros + [base] * (n - claros))
        d = alertas.Detector(1.0)  # minimo de 51,84 pixels
        parada = [d.quadro(cena(0)) for _ in range(5)]
        self.assertFalse(any(parada))
        self.assertFalse(any(d.quadro(cena(20)) for _ in range(5)))  # relogio na imagem
        self.assertEqual([d.quadro(cena(300)) for _ in range(2)], [False, True])
        d = alertas.Detector(1.0)
        d.quadro(cena(0))
        self.assertFalse(any(d.quadro(cena(0, base=180)) for _ in range(4)))  # luz acesa
        d = alertas.Detector(1.0)  # alguem bem perto, cobrindo e descobrindo a lente
        self.assertEqual([d.quadro(cena(0, base=b)) for b in (90, 200, 90, 200, 90)][-1], True)

    def test_configuracao_de_horario_invalida(self):
        arq = Path(self.dir) / "c.toml"
        for h, ok in (("22:00-06:00", True), ("22h-6h", False), ("25:00-06:00", False)):
            arq.write_text(f'[hub]\nsenha="x"\n[alertas]\nhorario="{h}"\n'
                           '[[camera]]\nnome="demo"\ndemo=true\n')
            if ok:
                self.assertEqual(hub.carregar(arq)[0]["alertas"]["horario"], h)
            else:
                with self.assertRaises(hub.Erro):
                    hub.carregar(arq)


if __name__ == "__main__":
    unittest.main()
