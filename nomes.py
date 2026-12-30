"""Muda o nome de uma camera sem perder o historico dela.

Gravacoes, movimentos e fotos ficam guardados pelo nome. estado/nomes.json lembra qual endereco
tinha cada nome; quando o nome muda, o instalar.sh para o hub e leva os arquivos para o novo.
"""
import json
import os
import re


def chave(c):
    """O que identifica a camera quando so o nome muda; vazio na de demonstracao."""
    return "" if c.get("demo") else f"{c['ip']} {c['caminho_alta']}"


def ler(raiz):
    try:
        return json.loads((raiz / "estado" / "nomes.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"cameras": None, "pendentes": []}


def gravar(raiz, dados):
    arquivo = raiz / "estado" / "nomes.json"
    arquivo.parent.mkdir(exist_ok=True)
    _trocar(arquivo, json.dumps(dados, indent=2) + "\n")


def _trocar(arquivo, texto):
    # Troca de uma vez: uma queda de luz no meio nao deixa o arquivo pela metade.
    tmp = arquivo.with_name(arquivo.name + ".tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, arquivo)


def comparar(antes, cameras):
    """Devolve (pares [antigo, novo] no mesmo endereco, sumidas sem par, novas sem par)."""
    agora = {c["nome"]: chave(c) for c in cameras}
    pares, novas = [], []
    for nome, k in agora.items():
        if nome in antes:
            continue
        antigo = next((a for a, ka in antes.items() if k and ka == k and agora.get(a) != k), None)
        pares.append([antigo, nome]) if antigo else novas.append(nome)
    levadas = {a for a, _ in pares}
    return pares, [a for a, k in antes.items() if k and a not in agora and a not in levadas], novas


def conferir(raiz, cameras, perguntar):
    """Percebe nomes trocados a mao no cameras.toml. perguntar(antigo, novo) decide se leva."""
    dados = ler(raiz)
    if dados["cameras"] is not None:
        pares, sumidas, novas = comparar(dados["cameras"], cameras)
        dados["pendentes"] += [p for p in pares if perguntar(*p)]
        if sumidas and novas:
            print(f"Aviso: {', '.join(sumidas)} saiu e {', '.join(novas)} entrou, com outro endereco. Se for a "
                  f"mesma camera, rode ./hub.py renomear {sumidas[0]} {novas[0]} e ./instalar.sh de novo.")
    dados["cameras"] = {c["nome"]: chave(c) for c in cameras}
    gravar(raiz, dados)


def renomear_no_toml(texto, antigo, novo):
    """Troca so a linha do nome; devolve None se nao achar exatamente uma."""
    texto, n = re.subn(rf"""^(\s*nome\s*=\s*)(["']){re.escape(antigo)}\2""",
                       rf"\g<1>\g<2>{novo}\g<2>", texto, flags=re.M)
    return texto if n == 1 else None


def pedir(raiz, antigo, novo):
    dados = ler(raiz)
    dados["pendentes"].append([antigo, novo])
    if dados["cameras"] and antigo in dados["cameras"]:
        dados["cameras"][novo] = dados["cameras"].pop(antigo)
    gravar(raiz, dados)


def _mover(de, para):
    """Move sem nunca escrever por cima. O cron pode apagar um arquivo antigo no meio."""
    if para.exists():
        return
    try:
        de.rename(para)
    except FileNotFoundError:
        pass


def levar(raiz, gravacoes, antigo, novo):
    """Leva tudo de um nome para o outro. Pode ser repetido se parar no meio."""
    de, para = gravacoes / antigo, gravacoes / novo
    if de.is_dir():
        if para.exists():
            for f in list(de.iterdir()):
                _mover(f, para / f.name)
            if not any(de.iterdir()):
                de.rmdir()
        else:
            de.rename(para)
    eventos = raiz / "estado" / "eventos"
    for dia in eventos.glob("*.txt"):
        linhas = [linha.split(" ") for linha in dia.read_text(encoding="utf-8").splitlines()]
        if any(p[1:2] == [antigo] for p in linhas):
            data = dia.stat()  # a validade de cada dia conta pela data do arquivo
            _trocar(dia, "".join(" ".join([p[0], novo, *p[2:]] if p[1:2] == [antigo] else p) + "\n"
                                 for p in linhas))
            os.utime(dia, ns=(data.st_atime_ns, data.st_mtime_ns))
    # Fotos e pedidos de clipe se chamam <horario>_<camera>; o nome pode ter _.
    clipes = raiz / "estado" / "clipes"
    for f in [*eventos.glob("*/*.jpg"), *clipes.glob("*.json")]:
        horario, _, nome = f.stem.partition("_")
        if nome != antigo:
            continue
        if f.suffix == ".json":
            try:
                pedido = {**json.loads(f.read_text(encoding="utf-8")), "nome": novo}
            except ValueError:
                continue
            _trocar(f, json.dumps(pedido))
        _mover(f, f.with_name(f"{horario}_{novo}{f.suffix}"))
    segredos = raiz / "ec71" / "segredos"  # a camera nova pede outra chave se faltar
    if (segredos / f"chave-{antigo}.json").exists():
        _mover(segredos / f"chave-{antigo}.json", segredos / f"chave-{novo}.json")


def levar_pendentes(raiz, gravacoes):
    dados = ler(raiz)
    while dados["pendentes"]:
        antigo, novo = dados["pendentes"][0]
        levar(raiz, gravacoes, antigo, novo)
        dados["pendentes"].pop(0)
        gravar(raiz, dados)
        print(f"Historico de {antigo} levado para {novo}.")
