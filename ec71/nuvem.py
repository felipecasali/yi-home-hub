"""Fala com a nuvem da TP-Link conferindo o servidor.

Os servidores *.tplinkcloud.com usam certificados assinados por autoridades da
propria TP-Link, que nenhum sistema conhece. Elas estao em ca-tplink.pem. O nome
do servidor e a cadeia sao sempre conferidos.
"""
import ssl
from pathlib import Path
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter

CA = Path(__file__).with_name("ca-tplink.pem")
DOMINIOS = (".tplinkcloud.com", ".tplinknbu.com")


class Conferido(HTTPAdapter):
    def init_poolmanager(self, *a, **k):
        c = ssl.create_default_context()
        c.load_verify_locations(CA)
        # So dispensa detalhes de formato que os certificados antigos deles nao tem.
        c.verify_flags &= ~ssl.VERIFY_X509_STRICT
        super().init_poolmanager(*a, ssl_context=c, **k)

    def proxy_manager_for(self, *a, **k):
        raise requests.exceptions.ProxyError("a nuvem da TP-Link nao e acessada por proxy")


def post(url, **k):
    u = urlsplit(url)
    if u.scheme != "https" or not (u.hostname or "").endswith(DOMINIOS):
        raise RuntimeError(f"endereco inesperado, nada foi enviado: {u.hostname}")
    k.update(verify=True, allow_redirects=False)
    with requests.Session() as s:
        s.trust_env = False
        s.mount("https://", Conferido())
        return s.post(url, **k)
