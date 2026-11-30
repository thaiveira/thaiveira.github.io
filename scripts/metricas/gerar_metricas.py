#!/usr/bin/env python3
"""
Gera as métricas da página metricas.html a partir da atividade pública no
GitHub e no Codeberg. Nada depende de preenchimento manual.

Saídas:
  - imagens/resumo.svg, commits.svg, dias_ativos.svg, linguagens.svg, quando.svg
  - scripts/metricas/metrics_summary.json (dados + frases de resumo dos dados para a página)
"""
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import pandas as pd
import requests
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import FancyBboxPatch

USUARIO_GITHUB = "thaiveira"
USUARIO_CODEBERG = "thaiveira"
JANELA_MESES = 6
FUSO_HORARIO = "America/Bahia"  
TOP_LINGUAGENS = 6
PRESERVADAS = ["JavaScript", "CSS"]  

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent.parent
PASTA_GRAFICOS = RAIZ / "imagens"
ARQ_RESUMO = BASE / "metrics_summary.json"
PASTA_FONTES = BASE / "fonts"

TEMA = {
    "card": "#1f1d28",
    "borda": "#504078",
    "texto": "#fbfbfb",
    "suave": "#a9a6b8",
    "lilas": "#8a6bd1",
    "rosa": "#ff9fc7",
    "vazio": "#2f2c3d",
    "tinta": "#17151f",
}

MESES = ["jan", "fev", "mar", "abr", "mai", "jun",
         "jul", "ago", "set", "out", "nov", "dez"]
MESES_LONGO = ["janeiro", "fevereiro", "março", "abril", "maio", "junho",
               "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
DIAS_CURTO = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
DIAS_LONGO = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
              "sexta-feira", "sábado", "domingo"]
FAIXAS = ["madrugada", "manhã", "tarde", "noite"]

EXTENSOES = {
    ".py": "Python", ".ipynb": "Python",
    ".js": "JavaScript", ".mjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "JavaScript", ".tsx": "JavaScript",
    ".css": "CSS", ".scss": "CSS", ".sass": "CSS",
    ".html": "HTML", ".htm": "HTML",
    ".sh": "Shell", ".bash": "Shell",
    ".yml": "YAML", ".yaml": "YAML",
    ".sql": "SQL",
    ".java": "Java",
    ".lua": "Lua",
    ".c": "C", ".h": "C", ".cpp": "C++",
    ".go": "Go", ".rs": "Rust", ".php": "PHP", ".rb": "Ruby",
}

plt.rcParams["svg.fonttype"] = "path" 
plt.rcParams["svg.hashsalt"] = "thaiveira-metricas"  


def obter_fuso():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(FUSO_HORARIO)
    except Exception:
        return timezone(timedelta(hours=-3))


FUSO = obter_fuso()

def carregar_fontes():
    achadas = {"titulo": None, "corpo": None, "negrito": None}
    if PASTA_FONTES.exists():
        for arq in sorted(PASTA_FONTES.rglob("*")):
            if arq.suffix.lower() not in (".ttf", ".otf"):
                continue
            nome = arq.name.lower().replace(" ", "").replace("-", "").replace("_", "")
            if "vt323" in nome:
                achadas["titulo"] = arq
            elif "spacemono" in nome and "italic" not in nome:
                if "bold" in nome:
                    achadas["negrito"] = arq
                elif "regular" in nome:
                    achadas["corpo"] = arq
    fontes = {}
    for chave, arq in achadas.items():
        if arq is None:
            print(f"::warning::fonte '{chave}' não encontrada em {PASTA_FONTES}; "
                  "usando a fonte padrão nos gráficos")
            fontes[chave] = fm.FontProperties(family="monospace")
        else:
            fontes[chave] = fm.FontProperties(fname=str(arq))
    return fontes


FONTES = carregar_fontes()


def fonte(tipo, tamanho):
    fp = FONTES[tipo].copy()
    fp.set_size(tamanho)
    return fp

class ErroAPI(RuntimeError):
    pass


def requisitar(url, params=None, token=None):
    headers = {"Accept": "application/json", "User-Agent": "thaiveira-metricas"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    ultimo_erro = None
    for tentativa in range(3):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=30)
        except requests.RequestException as exc:
            ultimo_erro = exc
            time.sleep(2 * (tentativa + 1))
            continue
        if resp.status_code == 409:  
            return []
        if resp.status_code in (403, 429) and resp.headers.get("X-RateLimit-Remaining") == "0":
            raise ErroAPI("limite de requisições da API atingido "
                          "(defina GITHUB_TOKEN ou tente mais tarde)")
        if resp.status_code >= 500:
            ultimo_erro = ErroAPI(f"HTTP {resp.status_code} em {url}")
            time.sleep(2 * (tentativa + 1))
            continue
        if resp.status_code != 200:
            raise ErroAPI(f"HTTP {resp.status_code} em {url}: {resp.text[:200]}")
        return resp.json()
    raise ErroAPI(f"falha ao acessar {url}: {ultimo_erro}")


def paginar(url, params, token=None, por_pagina=100, nome_limite="per_page",
            ate_vazio=False, max_paginas=30):
    resultados = []
    for pagina in range(1, max_paginas + 1):
        p = dict(params)
        p["page"] = pagina
        p[nome_limite] = por_pagina
        dados = requisitar(url, p, token)
        if not dados:
            break
        resultados.extend(dados)
        if not ate_vazio and len(dados) < por_pagina:
            break
    return resultados


def parse_data(texto):
    if not texto:
        return None
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def iso_utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def linguagens_dos_arquivos(arquivos):
    achadas = set()
    for caminho in arquivos or []:
        lang = EXTENSOES.get(Path(caminho).suffix.lower())
        if lang:
            achadas.add(lang)
    return sorted(achadas)


def arquivos_do_commit_github(nome_completo, sha, token):
    dados = requisitar(f"https://api.github.com/repos/{nome_completo}/commits/{sha}",
                       None, token)
    if not isinstance(dados, dict):
        return []
    return [f.get("filename", "") for f in dados.get("files", [])]

def coletar_github(inicio, token):
    base = "https://api.github.com"
    repos, commits = [], []
    brutos = paginar(f"{base}/users/{USUARIO_GITHUB}/repos",
                     {"type": "owner", "sort": "pushed"}, token)
    for r in brutos:
        if r.get("fork"):
            continue
        repo = {
            "fonte": "GitHub",
            "nome": r["name"],
            "linguagem": r.get("language"),
            "criado_em": parse_data(r.get("created_at")),
        }
        repos.append(repo)
        ultimo_push = parse_data(r.get("pushed_at"))
        if ultimo_push and ultimo_push < inicio:
            continue 
        lista = paginar(f"{base}/repos/{r['full_name']}/commits",
                        {"since": iso_utc(inicio)}, token)
        for c in lista:
            autor = (c.get("author") or {}).get("login")
            if autor and autor.lower() != USUARIO_GITHUB.lower():
                continue
            quando = parse_data(c["commit"]["author"]["date"])
            if quando and quando >= inicio:
                arquivos = arquivos_do_commit_github(r["full_name"], c["sha"], token)
                commits.append({"fonte": "GitHub", "repo": r["name"],
                                "sha": c["sha"], "quando": quando,
                                "arquivos": arquivos})
    return repos, commits

def coletar_codeberg(inicio):
    base = "https://codeberg.org/api/v1"
    repos, commits = [], []
    brutos = paginar(f"{base}/users/{USUARIO_CODEBERG}/repos", {},
                     por_pagina=50, nome_limite="limit", ate_vazio=True)
    for r in brutos:
        if r.get("fork"):
            continue
        repo = {
            "fonte": "Codeberg",
            "nome": r["name"],
            "linguagem": r.get("language") or None,
            "criado_em": parse_data(r.get("created_at")),
        }
        repos.append(repo)
        atualizado = parse_data(r.get("updated_at"))
        if r.get("empty") or (atualizado and atualizado < inicio):
            continue
        lista = paginar(f"{base}/repos/{r['full_name']}/commits",
                        {"since": iso_utc(inicio), "stat": "false",
                         "verification": "false", "files": "true"},
                        por_pagina=50, nome_limite="limit", ate_vazio=True,
                        max_paginas=20)
        for c in lista:
            autor = (c.get("author") or {}).get("login")
            if autor and autor.lower() != USUARIO_CODEBERG.lower():
                continue
            quando = parse_data(c["commit"]["author"]["date"])
            if quando and quando >= inicio:
                arquivos = [f.get("filename", "") for f in (c.get("files") or [])]
                commits.append({"fonte": "Codeberg", "repo": r["name"],
                                "sha": c["sha"], "quando": quando,
                                "arquivos": arquivos})
    return repos, commits

def calcular_janela(agora):
    meses = []
    ano, mes = agora.year, agora.month
    for _ in range(JANELA_MESES):
        meses.append((ano, mes))
        mes -= 1
        if mes == 0:
            mes, ano = 12, ano - 1
    meses.reverse()
    inicio = datetime(meses[0][0], meses[0][1], 1, tzinfo=FUSO)
    return meses, inicio


def normalizar_linguagem(lang):
    if not lang:
        return "Outras"
    mapa = {
        "Jupyter Notebook": "Python",
        "CSS": "CSS",
        "SCSS": "CSS",
        "JavaScript": "JavaScript",
        "TypeScript": "JavaScript",
    }
    return mapa.get(lang, lang)


def maior_sequencia(dias):
    melhor = atual = 0
    anterior = None
    for d in sorted(set(dias)):
        atual = atual + 1 if anterior and (d - anterior).days == 1 else 1
        melhor = max(melhor, atual)
        anterior = d
    return melhor


def pct_br(v):
    return f"{v:.1f}".replace(".", ",") + "%"


def plural(n, singular, plural_):
    return singular if n == 1 else plural_


def calcular(repos_gh, commits_gh, repos_cb, commits_cb, agora):
    meses, inicio = calcular_janela(agora)
    chaves = [f"{a}-{m:02d}" for a, m in meses]

    repos = {}
    for r in repos_gh + repos_cb:
        repos.setdefault(r["nome"].lower(), r)
    if not repos:
        raise ErroAPI("nenhum repositório encontrado no GitHub nem no Codeberg")

    commits = pd.DataFrame(commits_gh + commits_cb)
    if commits.empty:
        raise ErroAPI("nenhum commit encontrado na janela (provável falha de API)")
    if "arquivos" not in commits:
        commits["arquivos"] = [[] for _ in range(len(commits))]
    commits = commits.drop_duplicates(subset="sha")
    commits["quando"] = pd.to_datetime(commits["quando"], utc=True).dt.tz_convert(FUSO)
    commits = commits[commits["quando"] >= pd.Timestamp(inicio)].copy()
    if commits.empty:
        raise ErroAPI("nenhum commit dentro da janela de meses")

    commits["ano_mes"] = commits["quando"].dt.strftime("%Y-%m")
    commits["dia"] = commits["quando"].dt.date
    commits["dia_semana"] = commits["quando"].dt.weekday
    commits["faixa"] = commits["quando"].dt.hour // 6
    commits["linguagem"] = commits["repo"].map(
        lambda nome: normalizar_linguagem(repos[nome.lower()]["linguagem"]))

    por_mes = commits.groupby("ano_mes").size().reindex(chaves, fill_value=0)
    dias_mes = commits.groupby("ano_mes")["dia"].nunique().reindex(chaves, fill_value=0)
    sequencia = maior_sequencia(commits["dia"])
    dias_total = commits["dia"].nunique()
    matriz = (pd.crosstab(commits["dia_semana"], commits["faixa"])
              .reindex(index=range(7), columns=range(4), fill_value=0))

    toques = Counter()
    for arquivos in commits["arquivos"]:
        for lang in linguagens_dos_arquivos(arquivos):
            toques[lang] += 1
    if not toques:
       
        toques = Counter(commits["linguagem"])
    total_toques = sum(toques.values())
    itens = [(lang, round(n / total_toques * 100, 1)) for lang, n in toques.items()]

    preservadas = [(n, v) for n, v in itens if n in PRESERVADAS]
    restantes = sorted((t for t in itens if t[0] not in PRESERVADAS),
                       key=lambda t: -t[1])
    vagas = max(TOP_LINGUAGENS - len(preservadas), 1)
    if len(restantes) > vagas:
        resto = round(sum(v for _, v in restantes[vagas - 1:]), 1)
        restantes = restantes[: vagas - 1] + [("Outras", resto)]

    somadas = {}
    for nome, v in restantes + preservadas:
        somadas[nome] = round(somadas.get(nome, 0) + v, 1)
    itens = sorted(somadas.items(), key=lambda t: (t[0] == "Outras", -t[1]))

    novos = sum(1 for r in repos.values()
                if r["criado_em"] and r["criado_em"] >= inicio)
    ativos = commits["repo"].str.lower().nunique()

    return {
        "meses": meses,
        "chaves": chaves,
        "inicio": inicio,
        "total_commits": int(len(commits)),
        "por_mes": por_mes,
        "dias_mes": dias_mes,
        "dias_total": int(dias_total),
        "sequencia": int(sequencia),
        "matriz": matriz,
        "linguagens": itens,
        "repos_total": len(repos),
        "repos_novos": int(novos),
        "repos_ativos": int(ativos),
    }

def nome_mes(chave):
    return MESES_LONGO[int(chave.split("-")[1]) - 1]

def montar_textos(m):
    meses_pico = m["por_mes"].idxmax()
    n_pico = int(m["por_mes"].max())
    faixa_pico = int(m["matriz"].sum(axis=0).idxmax())
    dia_pico = int(m["matriz"].sum(axis=1).idxmax())
    lider, pct_lider = m["linguagens"][0]
    tc = m["total_commits"]
    return {
        "resumo": (f"{tc} {plural(tc, 'commit', 'commits')} em {m['dias_total']} "
                   f"{plural(m['dias_total'], 'dia', 'dias')} diferentes, "
                   f"em {m['repos_ativos']} {plural(m['repos_ativos'], 'repositório', 'repositórios')} ativos."),
        "commits": (f"O mês mais movimentado foi {nome_mes(meses_pico)}, "
                    f"com {n_pico} {plural(n_pico, 'commit', 'commits')}."),
        "dias": (f"A maior sequência foi de {m['sequencia']} "
                 f"{plural(m['sequencia'], 'dia seguido', 'dias seguidos')} com atividade."),
        "linguagens": f"{lider} lidera, com {pct_br(pct_lider)} dos arquivos alterados nos commits.",
        "quando": (f"Programo mais de {FAIXAS[faixa_pico]}, "
                   f"e o dia mais movimentado é {DIAS_LONGO[dia_pico]}."),
    }

def criar_figura(largura, altura):
    dpi = 100
    fig = plt.figure(figsize=(largura / dpi, altura / dpi), dpi=dpi)
    fig.patch.set_alpha(0)
    fundo = fig.add_axes([0, 0, 1, 1])
    fundo.set_xlim(0, largura)
    fundo.set_ylim(altura, 0)
    fundo.axis("off")
    fundo.add_patch(FancyBboxPatch(
        (2, 2), largura - 4, altura - 4,
        boxstyle="round,pad=0,rounding_size=14",
        fc=TEMA["card"], ec=TEMA["borda"], lw=2))
    return fig, fundo

def eixo(fig, largura, altura, x, y, w, h):
    ax = fig.add_axes([x / largura, 1 - (y + h) / altura, w / largura, h / altura])
    ax.set_facecolor("none")
    for lado in ax.spines.values():
        lado.set_visible(False)
    return ax

def texto(ax, x, y, conteudo, tipo, tamanho, cor, ha="left", va="top"):
    ax.text(x, y, conteudo, fontproperties=fonte(tipo, tamanho),
            color=cor, ha=ha, va=va)

_MEDIDOR = {}

def largura_texto(conteudo, tipo, tamanho):
    if "fig" not in _MEDIDOR:
        _MEDIDOR["fig"] = plt.figure(figsize=(1, 1), dpi=100)
    fig = _MEDIDOR["fig"]
    t = fig.text(0, 0, conteudo, fontproperties=fonte(tipo, tamanho))
    largura = t.get_window_extent(renderer=fig.canvas.get_renderer()).width
    t.remove()
    return largura

def altura_linha(tamanho):
    return tamanho * 100 / 72 * 1.25

def quebrar_texto(conteudo, tipo, tamanho, largura_max):
    linhas, atual = [], ""
    for trecho in conteudo.split(" · "):
        if largura_texto(trecho, tipo, tamanho) > largura_max:
            if atual:
                linhas.append(atual)
            parcial = ""
            for palavra in trecho.split(" "):
                teste = (parcial + " " + palavra).strip()
                if parcial and largura_texto(teste, tipo, tamanho) > largura_max:
                    linhas.append(parcial)
                    parcial = palavra
                else:
                    parcial = teste
            atual = parcial
            continue
        teste = f"{atual} · {trecho}" if atual else trecho
        if atual and largura_texto(teste, tipo, tamanho) > largura_max:
            linhas.append(atual)
            atual = trecho
        else:
            atual = teste
    if atual:
        linhas.append(atual)
    return linhas

def preparar_cabecalho(periodo, largura):
    linhas = quebrar_texto(periodo, "corpo", 10, largura - 48)
    topo = max(84, int(round(52 + altura_linha(10) * len(linhas) + 16)))
    return linhas, topo

def cabecalho(fundo, titulo, linhas):
    texto(fundo, 24, 18, titulo, "titulo", 24, TEMA["texto"])
    for i, linha in enumerate(linhas):
        texto(fundo, 24, 52 + i * altura_linha(10), linha, "corpo", 10, TEMA["suave"])

def salvar(fig, nome):
    PASTA_GRAFICOS.mkdir(parents=True, exist_ok=True)
    fig.savefig(PASTA_GRAFICOS / nome, format="svg", metadata={"Date": None})
    plt.close(fig)

def grafico_barras(nome, titulo, periodo, rotulos, valores):
    L = 640
    linhas, topo = preparar_cabecalho(periodo, L)
    A = topo + 216
    fig, fundo = criar_figura(L, A)
    cabecalho(fundo, titulo, linhas)
    ax = eixo(fig, L, A, 24, topo, 592, 170)
    maximo = max(valores) if max(valores) > 0 else 1
    cores = [TEMA["rosa"] if v == max(valores) and v > 0 else TEMA["lilas"] for v in valores]
    ax.bar(range(len(valores)), valores, width=0.62, color=cores)
    ax.set_ylim(0, maximo * 1.25)
    for i, v in enumerate(valores):
        ax.text(i, v + maximo * 0.04, str(int(v)), ha="center", va="bottom",
                fontproperties=fonte("negrito", 11), color=TEMA["texto"])
    ax.set_xticks(range(len(rotulos)))
    ax.set_xticklabels(rotulos, fontproperties=fonte("corpo", 11), color=TEMA["suave"])
    ax.tick_params(axis="x", length=0, pad=8)
    ax.set_yticks([])
    salvar(fig, nome)

def grafico_linguagens(nome, periodo, itens):
    n = len(itens)
    L = 640
    linhas, topo = preparar_cabecalho(periodo + " · por arquivos alterados nos commits", L)
    A = topo + 12 + 34 * n
    fig, fundo = criar_figura(L, A)
    cabecalho(fundo, "linguagens", linhas)
    ax = eixo(fig, L, A, 150, topo, 450, 34 * n)
    nomes = [i[0] for i in itens]
    valores = [i[1] for i in itens]
    cores = [TEMA["rosa"] if i == 0 else TEMA["lilas"] for i in range(n)]
    ax.barh(range(n), valores, height=0.62, color=cores)
    ax.set_xlim(0, max(valores) * 1.2)
    ax.set_ylim(n - 0.5, -0.5)
    for i, v in enumerate(valores):
        ax.text(v + max(valores) * 0.02, i, pct_br(v), va="center",
                fontproperties=fonte("negrito", 11), color=TEMA["texto"])
    ax.set_yticks(range(n))
    ax.set_yticklabels(nomes, fontproperties=fonte("corpo", 11), color=TEMA["texto"])
    ax.tick_params(axis="y", length=0, pad=8)
    ax.set_xticks([])
    salvar(fig, nome)

def grafico_quando(nome, periodo, matriz):
    L = 640
    linhas, topo = preparar_cabecalho(periodo + " · horário de Brasília", L)
    legenda = quebrar_texto(
        "madrugada 0h–6h · manhã 6h–12h · tarde 12h–18h · noite 18h–24h",
        "corpo", 9, L - 48)
    h_leg = altura_linha(9)
    x0, larg, alt, gap = 120, 112, 24, 6
    y0 = topo + 28
    fim_linhas = y0 + 7 * (alt + gap) - gap
    topo_legenda = fim_linhas + 26
    A = int(round(topo_legenda + len(legenda) * h_leg + 20))
    fig, fundo = criar_figura(L, A)
    cabecalho(fundo, "quando eu programo", linhas)
    mapa = LinearSegmentedColormap.from_list("calor", ["#4a3d78", TEMA["lilas"], TEMA["rosa"]])
    maximo = max(int(matriz.values.max()), 1)
    for j, faixa in enumerate(FAIXAS):
        texto(fundo, x0 + j * (larg + gap) + larg / 2, y0 - 8, faixa, "corpo", 10,
              TEMA["suave"], ha="center", va="bottom")
    for i, dia in enumerate(DIAS_CURTO):
        y = y0 + i * (alt + gap)
        texto(fundo, x0 - 14, y + alt / 2, dia, "corpo", 11, TEMA["suave"], ha="right", va="center")
        for j in range(4):
            v = int(matriz.iloc[i, j])
            cor = TEMA["vazio"] if v == 0 else mapa(v / maximo)
            fundo.add_patch(plt.Rectangle((x0 + j * (larg + gap), y), larg, alt, fc=cor, ec="none"))
            if v > 0:
                cor_txt = TEMA["tinta"] if v / maximo > 0.55 else TEMA["texto"]
                texto(fundo, x0 + j * (larg + gap) + larg / 2, y + alt / 2, str(v),
                      "negrito", 10, cor_txt, ha="center", va="center")
    for i, linha in enumerate(legenda):
        texto(fundo, 24, topo_legenda + i * h_leg, linha, "corpo", 9, TEMA["suave"])
    salvar(fig, nome)

def grafico_resumo(nome, periodo, m):
    L = 640
    linhas, topo = preparar_cabecalho(periodo, L)
    cartoes = [
        (m["total_commits"], "commits"),
        (m["dias_total"], "dias com atividade"),
        (m["sequencia"], "maior sequência (dias)"),
        (m["repos_ativos"], "repositórios ativos"),
        (m["repos_total"], "repositórios públicos"),
        (m["repos_novos"], "repositórios novos"),
    ]
    h_rot = altura_linha(10)
    rotulos = [quebrar_texto(r, "corpo", 10, 176) for _, r in cartoes]
    passo = 44 + max(len(r) for r in rotulos) * h_rot + 16
    A = int(round(topo + 2 * passo + 14))
    fig, fundo = criar_figura(L, A)
    cabecalho(fundo, "resumo", linhas)
    for i, (valor, _) in enumerate(cartoes):
        x = 24 + (i % 3) * 200
        y = topo + (i // 3) * passo
        texto(fundo, x, y, str(valor), "titulo", 34, TEMA["rosa"])
        for k, linha in enumerate(rotulos[i]):
            texto(fundo, x, y + 44 + k * h_rot, linha, "corpo", 10, TEMA["suave"])
    salvar(fig, nome)

def gerar_graficos(m):
    ini, fim = m["meses"][0], m["meses"][-1]
    periodo = f"últimos {JANELA_MESES} meses · {MESES[ini[1]-1]}/{ini[0]} a {MESES[fim[1]-1]}/{fim[0]}"
    rotulos = [MESES[mes - 1] for _, mes in m["meses"]]
    grafico_resumo("resumo.svg", periodo, m)
    grafico_barras("commits.svg", "commits por mês", periodo, rotulos,
                   [int(v) for v in m["por_mes"]])
    grafico_barras("dias_ativos.svg", "dias com atividade por mês", periodo, rotulos,
                   [int(v) for v in m["dias_mes"]])
    grafico_linguagens("linguagens.svg", periodo, m["linguagens"])
    grafico_quando("quando.svg", periodo, m["matriz"])

def escrever_resumo(m, textos, agora):
    dados = {
        "atualizado_em": agora.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "atualizado_em_br": agora.strftime("%d/%m/%Y"),
        "janela": {
            "inicio": m["inicio"].strftime("%Y-%m-%d"),
            "meses": m["chaves"],
        },
        "totais": {
            "commits": m["total_commits"],
            "dias_com_atividade": m["dias_total"],
            "maior_sequencia_dias": m["sequencia"],
            "repositorios_ativos": m["repos_ativos"],
            "repositorios_publicos": m["repos_total"],
            "repositorios_novos": m["repos_novos"],
        },
        "commits_por_mes": {k: int(v) for k, v in m["por_mes"].items()},
        "dias_ativos_por_mes": {k: int(v) for k, v in m["dias_mes"].items()},
        "linguagens_pct": {nome: pct for nome, pct in m["linguagens"]},
        "quando": {
            "por_dia_da_semana": {DIAS_CURTO[i]: int(v) for i, v in m["matriz"].sum(axis=1).items()},
            "por_faixa": {FAIXAS[i]: int(v) for i, v in m["matriz"].sum(axis=0).items()},
        },
        "textos": textos,
    }
    with open(ARQ_RESUMO, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
        f.write("\n")

def processar(repos_gh, commits_gh, repos_cb, commits_cb, agora):
    m = calcular(repos_gh, commits_gh, repos_cb, commits_cb, agora)
    textos = montar_textos(m)
    gerar_graficos(m)
    escrever_resumo(m, textos, agora)
    return m


def main():
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    agora = datetime.now(FUSO)
    _, inicio = calcular_janela(agora)
    try:
        repos_gh, commits_gh = coletar_github(inicio, token)
        repos_cb, commits_cb = coletar_codeberg(inicio)
        m = processar(repos_gh, commits_gh, repos_cb, commits_cb, agora)
    except ErroAPI as exc:
        sys.exit(f"ERRO: {exc}\nNenhum arquivo foi alterado.")
    print(f"Métricas atualizadas: {m['total_commits']} commits em "
          f"{m['repos_ativos']} repositórios, {m['dias_total']} dias ativos.")


if __name__ == "__main__":
    main()