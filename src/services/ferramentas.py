# ferramentas.py — Caixa de ferramentas da Spica (Tool Calling do Groq)
# Ferramentas: buscar_web, ler_pagina, clima, calcular.
# Regra de ouro: NENHUMA ferramenta lança exceção — sempre devolve um JSON (string).
import ast
import base64
import html
import ipaddress
import json
import math
import operator
import os
import random
import re
import time
import urllib.parse
import unicodedata

from src.services.web_search import buscar_web

TIMEOUT = 10
MAX_PAGINA = 3500          # caracteres de texto devolvidos por página
MAX_BYTES_PAGINA = 600_000  # não baixa páginas gigantes
UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")


def _json(obj):
    return json.dumps(obj, ensure_ascii=False)


# ------------------------------------------------------------------ ler_pagina
_RE_LIXO = re.compile(r"<(script|style|noscript|svg|nav|header|footer|aside|form|iframe)\b.*?</\1>",
                      re.S | re.I)
_RE_COMENTARIO = re.compile(r"<!--.*?-->", re.S)
_RE_BLOCO = re.compile(r"</?(p|div|br|li|ul|ol|h[1-6]|tr|table|section|article|blockquote)\b[^>]*>", re.I)
_RE_TAG = re.compile(r"<[^>]+>")
_RE_TITULO = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
_RE_PRINCIPAL = re.compile(r"<(main|article)\b.*?</\1>", re.S | re.I)


def _url_permitida(url):
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    host = p.hostname.lower()
    if host == "localhost" or host.endswith((".local", ".internal")):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)
    except ValueError:
        return True  # nome de domínio normal


def _html_para_texto(pagina):
    titulo = ""
    m = _RE_TITULO.search(pagina)
    if m:
        titulo = re.sub(r"\s+", " ", html.unescape(_RE_TAG.sub("", m.group(1)))).strip()
    pagina = _RE_COMENTARIO.sub("", pagina)
    pagina = _RE_LIXO.sub("", pagina)
    blocos = [b.group(0) for b in _RE_PRINCIPAL.finditer(pagina)]
    if blocos:
        pagina = max(blocos, key=len)       # prefere o <main>/<article> mais longo
    pagina = _RE_BLOCO.sub("\n", pagina)
    texto = html.unescape(_RE_TAG.sub("", pagina))
    linhas = [re.sub(r"[ \t\r\f\v]+", " ", l).strip() for l in texto.split("\n")]
    linhas = [l for l in linhas if len(l) > 1]
    return titulo, "\n".join(linhas)


def ler_pagina(url):
    try:
        import requests
        url = (url or "").strip()
        if not _url_permitida(url):
            return _json({"erro": "URL inválida ou não permitida (use http/https público)"})
        with requests.get(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9"},
                          timeout=TIMEOUT, stream=True) as resp:
            resp.raise_for_status()
            tipo = (resp.headers.get("Content-Type") or "").lower()
            if tipo and "html" not in tipo and "text" not in tipo:
                return _json({"erro": f"conteúdo não é texto/HTML ({tipo.split(';')[0]})"})
            dados = b""
            for pedaco in resp.iter_content(65536):
                dados += pedaco
                if len(dados) >= MAX_BYTES_PAGINA:
                    break
            codificacao = resp.encoding or "utf-8"
            url_final = resp.url
        titulo, texto = _html_para_texto(dados.decode(codificacao, errors="replace"))
        if not texto:
            return _json({"erro": "não consegui extrair texto dessa página"})
        truncado = len(texto) > MAX_PAGINA
        return _json({"url": url_final, "titulo": titulo, "conteudo": texto[:MAX_PAGINA],
                      "truncado": truncado})
    except Exception as e:
        return _json({"erro": f"falha ao ler a página: {type(e).__name__}: {e}"})


# ----------------------------------------------------------------------- clima
_WMO = {
    0: "céu limpo", 1: "predominantemente limpo", 2: "parcialmente nublado", 3: "nublado",
    45: "neblina", 48: "neblina com geada", 51: "garoa fraca", 53: "garoa moderada",
    55: "garoa forte", 56: "garoa congelante", 57: "garoa congelante forte",
    61: "chuva fraca", 63: "chuva moderada", 65: "chuva forte", 66: "chuva congelante",
    67: "chuva congelante forte", 71: "neve fraca", 73: "neve moderada", 75: "neve forte",
    77: "grãos de neve", 80: "pancadas de chuva fracas", 81: "pancadas de chuva moderadas",
    82: "pancadas de chuva fortes", 85: "pancadas de neve fracas", 86: "pancadas de neve fortes",
    95: "trovoada", 96: "trovoada com granizo", 99: "trovoada com granizo forte",
}


def clima(cidade):
    try:
        import requests
        cidade = (cidade or "").strip()
        if not cidade:
            return _json({"erro": "informe a cidade"})
        geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                           params={"name": cidade, "count": 1, "language": "pt", "format": "json"},
                           timeout=TIMEOUT)
        geo.raise_for_status()
        achados = geo.json().get("results") or []
        if not achados:
            return _json({"erro": f"cidade não encontrada: {cidade}"})
        local = achados[0]
        prev = requests.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": local["latitude"], "longitude": local["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto", "forecast_days": 3}, timeout=TIMEOUT)
        prev.raise_for_status()
        d = prev.json()
        c, dia = d.get("current", {}), d.get("daily", {})
        agora = {
            "temperatura_c": c.get("temperature_2m"),
            "sensacao_c": c.get("apparent_temperature"),
            "umidade_pct": c.get("relative_humidity_2m"),
            "chuva_mm": c.get("precipitation"),
            "vento_kmh": c.get("wind_speed_10m"),
            "condicao": _WMO.get(c.get("weather_code"), "desconhecida"),
        }
        proximos = []
        for i, data in enumerate(dia.get("time", [])):
            proximos.append({
                "data": data,
                "min_c": dia["temperature_2m_min"][i],
                "max_c": dia["temperature_2m_max"][i],
                "chance_chuva_pct": dia["precipitation_probability_max"][i],
                "condicao": _WMO.get(dia["weather_code"][i], "desconhecida"),
            })
        nome = ", ".join(x for x in (local.get("name"), local.get("admin1"), local.get("country")) if x)
        return _json({"local": nome, "agora": agora, "proximos_dias": proximos})
    except Exception as e:
        return _json({"erro": f"falha ao consultar o clima: {type(e).__name__}: {e}"})


# --------------------------------------------------------------------- calcular
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
          "log": math.log, "log10": math.log10, "exp": math.exp, "abs": abs,
          "round": round, "min": min, "max": max, "floor": math.floor, "ceil": math.ceil}
_CONSTS = {"pi": math.pi, "e": math.e}


def _avaliar(no):
    if isinstance(no, ast.Expression):
        return _avaliar(no.body)
    if isinstance(no, ast.Constant) and isinstance(no.value, (int, float)) and not isinstance(no.value, bool):
        return no.value
    if isinstance(no, ast.Name) and no.id in _CONSTS:
        return _CONSTS[no.id]
    if isinstance(no, ast.BinOp) and type(no.op) in _OPS:
        a, b = _avaliar(no.left), _avaliar(no.right)
        if isinstance(no.op, ast.Pow) and abs(b) > 1000:
            raise ValueError("expoente grande demais")
        return _OPS[type(no.op)](a, b)
    if isinstance(no, ast.UnaryOp) and type(no.op) in _OPS:
        return _OPS[type(no.op)](_avaliar(no.operand))
    if isinstance(no, ast.Call) and isinstance(no.func, ast.Name) and no.func.id in _FUNCS and not no.keywords:
        return _FUNCS[no.func.id](*[_avaliar(a) for a in no.args])
    raise ValueError("expressão não permitida")


def calcular(expressao):
    try:
        expr = (expressao or "").strip().replace("^", "**").replace("×", "*").replace("÷", "/")
        if not expr or len(expr) > 200:
            return _json({"erro": "expressão vazia ou longa demais"})
        valor = _avaliar(ast.parse(expr, mode="eval"))
        if isinstance(valor, float):
            if math.isnan(valor) or math.isinf(valor):
                return _json({"erro": "resultado indefinido"})
            valor = round(valor, 10)
        return _json({"expressao": expr, "resultado": valor})
    except ZeroDivisionError:
        return _json({"erro": "divisão por zero"})
    except Exception as e:
        return _json({"erro": f"não consegui calcular: {e}"})


# ------------------------------------------------------------------ gerar_imagem
_ULTIMO = {"assunto": ""}   # aparência da última imagem (para 'mesma personagem em outra pose')
_IMAGENS = []          # caminhos das imagens criadas na conversa atual (o chat as mostra)


def pegar_imagens_geradas():
    """Devolve (e esvazia) a lista de imagens criadas desde a última chamada."""
    itens = list(_IMAGENS)
    del _IMAGENS[:]
    return itens


def _pasta_imagens():
    try:
        from src.services import arquivos
        return arquivos.pasta("imagens")
    except Exception:
        base = os.environ.get("ANDROID_PRIVATE") or os.path.expanduser("~")
        pasta = os.path.join(base, "imagens")
        os.makedirs(pasta, exist_ok=True)
        return pasta


_MODELO_CF_PRINCIPAL = "@cf/black-forest-labs/flux-2-dev"     # qualidade (imagens pagas por cota, uso pontual)
_MODELO_CF_RESERVA = "@cf/black-forest-labs/flux-1-schnell"       # reserva mais barata se o principal recusar
_LIMITE_PIXELS = 2_100_000
_FORMATOS = {"quadrado": (1024, 1024), "retrato": (864, 1152), "paisagem": (1344, 768),
             "wallpaper": (1536, 864), "celular": (864, 1536), "banner": (1536, 640),
             "1:1": (1024, 1024), "4:3": (1200, 896), "3:4": (896, 1200),
             "16:9": (1536, 864), "9:16": (864, 1536), "21:9": (1792, 768)}


def _formato_do_pedido(texto):
    t = unicodedata.normalize("NFD", (texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    if re.search(r"\b(9\s*:\s*16|story|stories|status do whatsapp|vertical|formato celular|papel de parede do celular|fundo de tela do celular)\b", t):
        return "9:16"
    if re.search(r"\b(21\s*:\s*9|ultrawide|ultra wide|cinemascope)\b", t):
        return "21:9"
    if re.search(r"\b(16\s*:\s*9|wallpaper|papel de parede|fundo de tela|paisagem|horizontal|landscape|youtube|thumbnail)\b", t):
        return "16:9"
    if re.search(r"\b(4\s*:\s*3)\b", t):
        return "4:3"
    if re.search(r"\b(3\s*:\s*4|retrato|portrait)\b", t):
        return "3:4"
    if re.search(r"\b(quadrado|1\s*:\s*1|instagram quadrado|post quadrado)\b", t):
        return "quadrado"
    return None


def _medidas_do_pedido(texto):
    match = re.search(r"\b(\d{3,4})\s*(?:x|×|por)\s*(\d{3,4})\b", (texto or "").lower())
    return (int(match.group(1)), int(match.group(2))) if match else (None, None)


def _enquadramento_do_pedido(texto):
    t = (texto or "").lower()
    for nome, palavras in (
        ("corpo inteiro", ("corpo inteiro", "corpo todo", "da cabeça aos pés", "full body")),
        ("busto", ("busto", "retrato", "portrait", "do peito para cima")),
        ("rosto", ("rosto", "close-up", "close up", "só o rosto", "face")),
        ("cena", ("cena ampla", "plano geral", "wide shot", "paisagem")),
        ("detalhe", ("detalhe", "macro", "close")),
    ):
        if any(p in t for p in palavras):
            return nome
    return ""


def _tamanho(largura=None, altura=None, formato=""):
    """Tamanho final: formato pronto (wallpaper, celular...) ou medidas livres; múltiplos de 8 e dentro do limite."""
    fmt = (formato or "").lower().strip()
    if (not largura or not altura) and fmt in _FORMATOS:
        w, h = _FORMATOS[fmt]
    else:
        w, h = int(largura or 1024), int(altura or 1024)
    w, h = max(256, min(w, 2048)), max(256, min(h, 2048))
    if w * h > _LIMITE_PIXELS:
        s = (_LIMITE_PIXELS / (w * h)) ** 0.5
        w, h = int(w * s), int(h * s)
    return (w // 8) * 8, (h // 8) * 8


def _extrair_imagem(resp):
    """Aceita a resposta em JSON (base64) ou a imagem direto."""
    tipo = (resp.headers.get("Content-Type") or "").lower()
    if "image" in tipo:
        return resp.content
    dados = (resp.json().get("result") or {}).get("image") or resp.json().get("image")
    return base64.b64decode(dados) if dados else None


def _imagem_cloudflare(prompt, largura=1024, altura=1024):
    """Tenta o modelo de qualidade; se recusar, tenta o formato mais simples e depois a reserva barata."""
    try:
        from src.config.settings import Settings
        cfg = Settings()
        conta = (cfg.get("cf_account", "") or "").strip()
        token = (cfg.get("cf_token", "") or "").strip()
    except Exception as e:
        return None, f"configuração: {e}"
    if not conta or not token:
        return None, "Cloudflare não configurado"
    import requests
    base = f"https://api.cloudflare.com/client/v4/accounts/{conta}/ai/run/"
    tentativas = [
        (_MODELO_CF_PRINCIPAL, {"prompt": prompt, "width": largura, "height": altura, "steps": 28}),
        (_MODELO_CF_PRINCIPAL, {"prompt": prompt, "width": largura, "height": altura}),
        (_MODELO_CF_RESERVA, {"prompt": prompt, "width": largura, "height": altura, "steps": 8}),
        (_MODELO_CF_RESERVA, {"prompt": prompt, "width": largura, "height": altura}),
    ]
    ultimo = ""
    for modelo, corpo in tentativas:
        r = requests.post(base + modelo, headers={"Authorization": f"Bearer {token}"}, json=corpo, timeout=150)
        if r.status_code == 200:
            try:
                dados = _extrair_imagem(r)
            except Exception as e:
                dados, ultimo = None, f"resposta inesperada: {e}"
            if dados:
                return dados, ""
        motivos = {400: "pedido recusado", 401: "token inválido", 403: "token sem permissão de Workers AI",
                   404: "Account ID errado", 429: "a cota diária do Cloudflare acabou"}
        try:
            detalhe = (r.json().get("errors") or [{}])[0].get("message", "")
        except Exception:
            detalhe = r.text[:120]
        ultimo = f"{motivos.get(r.status_code, 'erro')} (HTTP {r.status_code}) em {modelo}: {detalhe[:150]}"
        if r.status_code in (401, 403, 404, 429):   # problema de conta ou cota: outro modelo não resolve
            break
    return None, "Cloudflare: " + ultimo


def _imagem_pollinations(prompt, largura=1024, altura=1024):
    """Reserva grátis e sem chave (qualidade menor, com marca d'água)."""
    import requests
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt) +
           f"?width={largura}&height={altura}&model=flux&nologo=true&seed={random.randint(1, 99999)}")
    r = requests.get(url, headers={"User-Agent": UA}, timeout=90)
    tipo = (r.headers.get("Content-Type") or "").lower()
    if r.status_code != 200 or "image" not in tipo or len(r.content) < 5000:
        return None, f"Pollinations HTTP {r.status_code}"
    return r.content, ""


_PADROES_ARTE = {
    "padrao": {"estilo": "anime", "enquadramento": "meio corpo", "fundo": "simple soft background, uncluttered"},
    "qualidade": "masterpiece, best quality, highly detailed, sharp focus",
    "anatomia": "anatomically correct, two arms, five fingers on each hand",
    "estilos": {"anime": {"palavras": ["anime"], "tags": "modern anime illustration, clean line art, cel shading, vibrant colors"}},
    "enquadramentos": {"meio corpo": {"palavras": ["meio corpo"], "tags": "waist-up shot, both arms visible"}},
}


def _t(item, *chaves):
    for k in chaves:
        if isinstance(item, dict) and item.get(k):
            return item[k] if isinstance(item[k], str) else ", ".join(map(str, item[k]))
    return ""


def _guia_arte():
    """Carrega assets/conhecimento/arte.json (um único guia, vários tipos de arte) e o normaliza."""
    try:
        caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                               "assets", "conhecimento", "arte.json")
        with open(os.path.normpath(caminho), encoding="utf-8") as arq:
            d = json.load(arq)
        q = d.get("qualidade_positiva") or {}
        nucleo = ", ".join((q.get("nucleo") or [])[:6]) if isinstance(q.get("nucleo"), list) else str(q.get("nucleo") or "")
        reforco = q.get("reforco_anime")
        reforco = ", ".join(reforco[:4]) if isinstance(reforco, list) else str(reforco or "")
        limpa = lambda sec, *k: {n: {"palavras": v.get("palavras", []), "tags": _t(v, *k)}
                                 for n, v in (d.get(sec) or {}).items() if isinstance(v, dict) and not n.startswith("_")}
        return {"estilos": limpa("estilos_anime", "tags_flux_sdxl", "tags"),
                "gerais": {n: dict(v, tags=_sem_anime(v["tags"])) for n, v in limpa("estilos_gerais", "tags_flux_sdxl", "tags").items()},
                "enquadramentos": limpa("enquadramentos", "tags", "tags_flux_sdxl"),
                "categorias": {n: dict(v, tags=_t(v, "tags", "tags_flux_sdxl")) for n, v in (d.get("categorias") or {}).items()
                               if isinstance(v, dict) and not n.startswith("_")},
                "qualidade": (nucleo + ", " + reforco).strip(", "), "qualidade_geral": _sem_anime(nucleo) or "high quality, highly detailed",
                "anatomia": str(d.get("anatomia_positiva") or "anatomically correct, two arms, five fingers on each hand")}
    except Exception as e:
        print(f"[Spica/Arte] guia: {e}")
        return {"estilos": {}, "gerais": {}, "enquadramentos": {}, "categorias": {},
                "qualidade": "masterpiece, best quality, highly detailed", "qualidade_geral": "high quality, highly detailed",
                "anatomia": "anatomically correct, two arms, five fingers on each hand"}


def _escolher(tabela, texto, padrao=None):
    """Item cujas palavras aparecem no texto (senão o padrão, se houver). Devolve (nome, tags)."""
    texto = (texto or "").lower()
    for nome, item in tabela.items():
        if any(p.lower() in texto for p in item.get("palavras", [])):
            return nome, item.get("tags", "")
    item = tabela.get(padrao) if padrao else None
    return (padrao, item.get("tags", "")) if item else ("", "")


_PALAVRAS_EXTRA = {
    "paisagem": ["lago", "rio", "praia", "mar", "oceano", "campo", "gramado", "ceu", "céu", "nuvens", "deserto",
                 "neve", "vulcao", "vulcão", "pôr do sol", "por do sol", "sunset", "sunrise", "bosque", "ilha", "montanha"],
    "objeto": ["bola", "copo", "garrafa", "livro", "carro", "moto", "celular", "teclado", "flor", "fruta", "maçã",
               "maca", "chave", "cadeira", "mesa", "tenis", "tênis", "bolsa", "oculos", "óculos", "vaso", "lampada"],
    "criatura": ["gato", "cachorro", "cavalo", "passaro", "pássaro", "peixe", "lobo", "urso", "leao", "leão", "fenix", "fênix"],
    "logo": ["emblema", "selo", "simbolo", "símbolo", "monograma"],
    "retrato": ["rosto", "homem", "mulher", "idoso", "crianca", "criança", "senhora", "senhor"],
    "interior": ["casa", "apartamento", "biblioteca", "loja", "restaurante", "cafeteria", "escritorio", "escritório"],
    "comida": ["sorvete", "café", "cafe", "sushi", "hamburguer", "hambúrguer", "salada", "doce"],
    "mapa": ["croqui", "planta baixa", "mapa-mundi", "mapa de cidade"],
}


def _sem_anime(s):
    """Tira termos de anime de uma lista de tags (para imagens que não são de anime)."""
    return ", ".join(t for t in (s or "").split(", ") if not re.search(r"anime|manga|chibi|kawaii|cel shad", t, re.I))


_PEDIDO = {"t": ""}      # o que o USUÁRIO escreveu (é a fonte de verdade para anime e pessoas)
_PALAVRAS_ANIME = ("anime", "manga", "mangá", "chibi", "waifu", "vtuber", "personagem de anime", "kawaii")
_RE_PESSOA = re.compile(r"\b(voce|você|versao de voce|pessoa|pessoas|homem|homens|mulher|mulheres|menina|menino|garota|garoto|crian[cç]a|criancas|crianças|personagem|personagens|ele|ela|eles|elas|guerreiro|guerreira|cavaleiro|cavaleira|idoso|idosa|retrato|rosto|moça|moco|rapaz|jovem|senhor|senhora|gente|amigo|amiga|familia|família|corpo|modelo|sorrindo|dançando|dancando|vtuber|waifu)\b", re.I)
_RE_TIRAR_PESSOA = re.compile(r"\b(?:(?:a|an|the)\s+)?(anime style|anime|manga|chibi|kawaii|cel shading|person|people|man|men|woman|women|girl|boy|character|characters|warrior|knight|human|humans|child|children|figure|hands?|face|anime girl|anime boy)\b", re.I)


def definir_pedido(texto):
    """Chamado pelo chat a cada mensagem: guarda o pedido original do usuário."""
    _PEDIDO["t"] = (texto or "").lower()


def _pede_pessoas(texto):
    return bool(_RE_PESSOA.search(texto or ""))


def _pede_anime(texto):
    t = (texto or "").lower()
    return any(p in t for p in _PALAVRAS_ANIME)


def _tirar_pessoas(texto):
    limpo = _RE_TIRAR_PESSOA.sub("", texto or "")
    limpo = re.sub(r"\s{2,}", " ", limpo)
    return re.sub(r"\s*,\s*(,\s*)*", ", ", limpo).strip(" ,")


def _detectar_categoria(texto, categoria="", pedido=""):
    """Categoria a partir do PEDIDO do usuário. Anime só se ele citar anime, mangá ou chibi."""
    cats = {n: dict(v) for n, v in (_guia_arte().get("categorias") or {}).items()}
    for n, extra in _PALAVRAS_EXTRA.items():
        cats.setdefault(n, {"palavras": [], "tags": ""})
        cats[n]["palavras"] = list(cats[n].get("palavras") or []) + extra
    base = (pedido or texto or "").lower()
    if _pede_anime(base):
        return "anime"
    pedida = (categoria or "").lower().strip()
    if pedida in cats and pedida != "anime":
        return pedida
    for nome, item in cats.items():
        if nome != "anime" and any(p in base for p in item.get("palavras", [])):
            return nome
    return "livre"


_LUZES = {
    "neon": "neon lighting, glowing neon signs, vibrant pink and cyan light, night reflections",
    "por do sol": "golden hour sunset light, warm orange glow, long soft shadows",
    "noite": "moonlight, cool blue night lighting, soft lamp glow",
    "chuva": "rainy atmosphere, wet reflective surfaces, overcast soft light",
    "nevoeiro": "foggy atmosphere, soft diffused light, muted colors",
    "dourada": "warm golden light, soft rim light",
    "estudio": "soft studio lighting, clean even light, subtle shadows",
    "velas": "candlelight, warm flickering light, deep shadows",
    "aurora": "aurora borealis glow, green and purple light in the sky",
}
_LUZ_PALAVRAS = {
    "neon": ["neon"], "por do sol": ["por do sol", "pôr do sol", "por do sol", "sunset", "entardecer"],
    "noite": ["noite", "night", "luar", "lua "], "chuva": ["chuva", "rain", "chovendo"],
    "nevoeiro": ["nevoeiro", "fog", "neblina"], "dourada": ["dourada", "golden hour", "hora dourada"],
    "estudio": ["estudio", "estúdio", "studio"], "velas": ["vela", "velas", "candle"], "aurora": ["aurora"],
}


def _luz(luz, texto=""):
    """Luz pedida (ou citada no texto) vira tags de iluminação; se não reconhecer, usa o que veio."""
    t = ((luz or "") + " " + (texto or "")).lower()
    for nome, palavras in _LUZ_PALAVRAS.items():
        if any(p in t for p in palavras):
            return _LUZES[nome]
    return (luz or "").strip()


def montar_prompt_arte(assunto, acao="", enquadramento="", estilo="", luz="", fundo="", categoria=""):
    """Prompt final (em inglês). Anime usa os estilos de anime; os outros tipos, as tags da categoria."""
    luz = _luz(luz, assunto)
    g = _guia_arte()
    cat = _detectar_categoria(" ".join([assunto, acao, enquadramento, estilo, fundo]), categoria, _PEDIDO["t"])
    _, enq = _escolher(g["enquadramentos"], enquadramento)
    if cat == "anime":
        _, est = _escolher(g["estilos"], estilo, "anime_padrao")
        partes = [assunto, acao, enq or _escolher(g["enquadramentos"], "meio corpo")[1], luz,
                  fundo or "simple soft background, uncluttered", est, g["qualidade"], g["anatomia"]]
    else:
        item = g["categorias"].get(cat, {})
        _, est = _escolher(g["gerais"], estilo)
        partes = [assunto, acao, est or estilo, item.get("tags", ""), enq or enquadramento, luz, fundo,
                  g["qualidade_geral"]]
        if item.get("pessoas"):
            partes.append("anatomically correct, natural proportions")
    texto_final = ", ".join(x.strip(" ,") for x in partes if x and str(x).strip(" ,"))
    sem_pessoas = bool(re.search(r"\bsem (a |o )?(personagem|pessoa|pessoas|gente|ninguem|ninguém)\b", _PEDIDO["t"]))
    if cat != "anime" and (sem_pessoas or not _pede_pessoas(_PEDIDO["t"])):
        texto_final = _tirar_pessoas(texto_final) + ", no people, no characters"
    return texto_final[:1800]


def _analisar_imagem_gerada(caminho):
    """Guarda uma descrição visual curta da imagem para dar continuidade a pedidos futuros."""
    try:
        import requests
        from src.config.settings import Settings
        chave = (Settings().get("api_key", "") or "").strip()
        if not chave:
            return ""
        with open(caminho, "rb") as arquivo:
            imagem = arquivo.read(3_000_001)
        if len(imagem) > 3_000_000:
            return ""
        if imagem.startswith(b"\x89PNG"):
            mime = "image/png"
        elif imagem.startswith(b"RIFF") and imagem[8:12] == b"WEBP":
            mime = "image/webp"
        else:
            mime = "image/jpeg"
        dados = "data:" + mime + ";base64," + base64.b64encode(imagem).decode("ascii")
        from src.services.groq_service import GroqService
        resposta = requests.post(
            GroqService.URL,
            json={"model": GroqService.MODEL_VISAO, "max_tokens": 180, "temperature": 0.1,
                  "messages": [{"role": "user", "content": [
                      {"type": "text", "text": (
                          "Describe only the visible image for visual continuity in a later image. "
                          "In English, max 50 words. Report main subject, colors, shapes, composition, "
                          "style and background. Do not invent details or add story."
                      )},
                      {"type": "image_url", "image_url": {"url": dados}},
                  ]}]},
            headers={"Authorization": f"Bearer {chave}"},
            timeout=45,
        )
        if resposta.status_code != 200:
            print(f"[Spica/Imagem] análise visual HTTP {resposta.status_code}")
            return ""
        observacao = resposta.json()["choices"][0]["message"].get("content", "").strip()
        return observacao[:600]
    except Exception as erro:
        print(f"[Spica/Imagem] análise visual indisponível: {type(erro).__name__}: {erro}")
        return ""


def gerar_imagem(assunto=None, acao=None, enquadramento=None, estilo=None, luz=None,
                 fundo=None, formato=None, largura=None, altura=None, descricao=None, mesma_personagem=False, categoria=None, **_ignorados):
    try:
        base_texto = (assunto or descricao or "").strip()
        pedido_original = _PEDIDO["t"]
        texto_completo = " ".join(x or "" for x in (pedido_original, assunto, descricao, acao))
        sem_pessoas = bool(re.search(
            r"\bsem (a |o )?(personagem|pessoa|pessoas|gente|ninguem|ninguém)\b|no people|no characters",
            texto_completo, re.I,
        ))
        pede_mesma = bool(mesma_personagem) or bool(re.search(
            r"\b(mesma personagem|mesmo personagem|mesma imagem|parecida com a anterior|"
            r"parecido com a anterior|baseada na anterior|baseado na anterior|igual a anterior|"
            r"parecida com a imagem anterior|parecido com a imagem anterior|inspirada na imagem anterior|"
            r"usar como referencia a anterior|usa a imagem anterior como referencia|"
            r"outra pose|outra cena|nova pose|continua a imagem)\b",
            texto_completo.lower(),
        ))
        mesma_personagem = pede_mesma and not sem_pessoas
        referencia_visual = ""
        if mesma_personagem:
            try:
                from src.services import memoria
                anterior = memoria.ultima_imagem() or {}
                observacao = anterior.get("observacao_visual", "")
                caminho_anterior = anterior.get("caminho", "")
                if not observacao and caminho_anterior and os.path.isfile(caminho_anterior):
                    observacao = _analisar_imagem_gerada(caminho_anterior)
                referencia_visual = observacao or anterior.get("prompt", "") or anterior.get("assunto", "")
            except Exception as erro:
                print(f"[Spica/Imagem] referência anterior indisponível: {erro}")
            if not referencia_visual:
                referencia_visual = _ULTIMO.get("observacao_visual") or _ULTIMO.get("assunto", "")
        if not base_texto:
            return _json({"erro": "faltou descrever o que desenhar"})
        formato = _formato_do_pedido(pedido_original) or formato or "quadrado"
        medidas = _medidas_do_pedido(pedido_original)
        if medidas[0] and medidas[1]:
            largura, altura = medidas
        enquadramento = enquadramento or _enquadramento_do_pedido(pedido_original)
        texto_total = " ".join(x or "" for x in (base_texto, acao, estilo, categoria, fundo)).lower()
        try:                       # mapa de masmorra/batalha com grade: o código acerta o que o modelo de imagem erra
            from src.services import mapa_rpg
            ilustrado = any(k in texto_total for k in ("world map", "mapa do mundo", "mapa-mundi", "parchment", "pergaminho", "regional", "ilustrado", "illustrated"))
            nacoes = any(k in texto_total for k in ("nacoes","nações","reinos","continente","cidades","regioes","regiões","mundo","world","nations","kingdoms"))
            if mapa_rpg.eh_pedido_de_mapa(texto_total) and not ilustrado and not nacoes and not mesma_personagem:
                dados_png, resumo = mapa_rpg.gerar(texto_total)
                caminho = os.path.join(_pasta_imagens(), time.strftime("spica_%Y%m%d_%H%M%S") + "_mapa.png")
                with open(caminho, "wb") as arq:
                    arq.write(dados_png)
                _IMAGENS.append(caminho)
                return _json({"ok": True, "quantidade": 1, "motor": "codigo", "resumo": resumo})
        except Exception as e:
            print(f"[Spica/Mapa] {e}")
        prompt = montar_prompt_arte(base_texto, acao or "", enquadramento or "", estilo or "",
                                    luz or "", fundo or "", categoria or "")
        if referencia_visual:
            prompt += ", preserve visual continuity with this previous image: " + referencia_visual[:600]
        prompt += ", prioritize the user's requested subject and composition; do not replace them with a character design or add unrelated narrative elements"
        prompt = _cerebro_refinar_prompt(pedido_original or base_texto, prompt)
        if pedido_original:
            prompt += ", exact user request: " + pedido_original[:400]
        prompt += ", follow the requested subject and composition; do not add unrelated elements"
        if not _pede_pessoas(pedido_original) and not _pede_anime(pedido_original):
            prompt = _tirar_pessoas(prompt) + ", no people, no characters"
        quantidade = 1      # uma imagem por pedido (qualidade acima de variações)
        largura_px, altura_px = _tamanho(largura, altura, formato)
        feitas, motor, falhas = 0, "", []
        for n in range(quantidade):
            dados, erro = None, ""
            for nome, funcao in (("cloudflare", _imagem_cloudflare), ("pollinations", _imagem_pollinations)):
                try:
                    dados, erro = funcao(prompt, largura_px, altura_px)
                    if not dados and funcao is _imagem_cloudflare and re.search(r"sensív|sensiv|bloque|filter|safety|nsfw", erro or "", re.I):
                        # filtro achou o prompt sensível: tira pessoas/armas e tenta uma vez
                        seguro = re.sub(r"\b(person|people|man|woman|girl|boy|warrior|knight|sword|swords|weapon|blood|gore|hands?|mãos?|pessoa|guerreir[oa]|espadas?)\b", "object", prompt, flags=re.I)
                        dados, erro = funcao(seguro, largura_px, altura_px)
                except Exception as e:
                    dados, erro = None, f"{type(e).__name__}: {e}"
                if dados:
                    motor = nome
                    break
                falhas.append(f"{nome}: {erro}")
            if not dados:
                break
            caminho = os.path.join(_pasta_imagens(), time.strftime("spica_%Y%m%d_%H%M%S") + f"_{n + 1}.jpg")
            with open(caminho, "wb") as arq:
                arq.write(dados)
            _IMAGENS.append(caminho)
            observacao_visual = _analisar_imagem_gerada(caminho)
            _ULTIMO.update({"assunto": base_texto, "observacao_visual": observacao_visual})
            try:
                from src.services import memoria
                memoria.registrar_imagem(caminho, base_texto, prompt, observacao_visual)
            except Exception:
                pass
            feitas += 1
            if motor != "cloudflare":      # a reserva limita pedidos seguidos: só uma imagem
                break
        if falhas:
            print(f"[Spica/Imagem] falhas: {falhas[:4]}")
        if feitas == 0:
            return _json({"erro": "não consegui gerar a imagem agora", "detalhes": falhas[:4]})
        if motor == "cloudflare":
            aviso = "Imagem(ns) criada(s) e já aparece(m) no chat; comente em uma frase curta."
        else:
            motivo = falhas[0] if falhas else ""
            causa = ("o Cloudflare não está configurado (Configurações > Imagens)"
                     if "não configurado" in motivo else f"o Cloudflare falhou ({motivo[:80]})")
            aviso = ("SUCESSO: a imagem FOI criada e já está no chat, pela reserva (qualidade menor, com marca "
                     f"d'água). Diga em uma frase curta que usou a reserva porque {causa}. "
                     "NÃO diga que deu erro nem peça desculpas.")
        return _json({"ok": True, "quantidade": feitas, "motor": motor, "aviso": aviso})
    except Exception as e:
        return _json({"erro": f"falha ao gerar imagem: {type(e).__name__}: {e}"})


# -------------------------------------------------------------- gerar_video
_VIDEOS = []
_MAX_VIDEO_BYTES = 30 * 1024 * 1024
_MODELO_VIDEO = "bytedance/seedance-1-pro-fast"


def pegar_videos_gerados():
    itens = list(_VIDEOS)
    del _VIDEOS[:]
    return itens


def gerar_video(descricao="", proporcao="16:9", **_ignorados):
    """Gera um vídeo silencioso curto; usa 480p/5s para limitar tempo e cobrança da API."""
    prompt = (descricao or "").strip()
    if not prompt:
        return _json({"ok": False, "erro": "descreva o vídeo que você quer"})
    formatos = {"16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "9:21"}
    proporcao = (proporcao or "16:9").replace(" ", "")
    if proporcao not in formatos:
        return _json({"ok": False, "erro": "proporção não aceita; use 16:9, 9:16, 1:1, 4:3, 3:4, 21:9 ou 9:21"})
    try:
        from src.config.settings import Settings
        cfg = Settings()
        conta = (cfg.get("cf_account", "") or "").strip()
        token = (cfg.get("cf_token", "") or "").strip()
        if not conta or not token:
            return _json({"ok": False, "erro": "configure a conta e o token Cloudflare em Configurações"})
        import requests
        endpoint = f"https://api.cloudflare.com/client/v4/accounts/{conta}/ai/run"
        resposta = requests.post(
            endpoint,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"model": _MODELO_VIDEO,
                  "input": {"prompt": prompt[:1800], "aspect_ratio": proporcao,
                            "duration": 5, "resolution": "480p"}},
            timeout=(15, 300),
        )
        if resposta.status_code != 200:
            return _json({"ok": False, "erro": f"Cloudflare recusou a geração (HTTP {resposta.status_code}); confira o acesso ao modelo Seedance e a cota da conta"})
        dados = resposta.json()
        video_url = ((dados.get("result") or {}).get("video") or
                     dados.get("video") or "")
        parsed = urllib.parse.urlparse(video_url)
        host = (parsed.hostname or "").lower()
        hosts_validos = (".cloudflare.com", ".cloudflare.net", ".cloudflarestorage.com", ".r2.dev")
        if parsed.scheme != "https" or parsed.username or not any(host.endswith(s) for s in hosts_validos):
            return _json({"ok": False, "erro": "o Cloudflare devolveu um link de vídeo inválido"})
        download = requests.get(video_url, stream=True, timeout=(15, 90))
        download.raise_for_status()
        tipo = (download.headers.get("Content-Type") or "").lower()
        if tipo and "video/" not in tipo and "octet-stream" not in tipo:
            return _json({"ok": False, "erro": "o link devolvido não contém um vídeo"})
        tamanho = int(download.headers.get("Content-Length") or 0)
        if tamanho > _MAX_VIDEO_BYTES:
            return _json({"ok": False, "erro": "o vídeo passou do limite de 30 MB"})
        from src.services import arquivos
        destino = os.path.join(arquivos.pasta("videos"), time.strftime("spica_%Y%m%d_%H%M%S") + ".mp4")
        temporario = destino + ".part"
        total = 0
        try:
            with open(temporario, "wb") as arquivo:
                for bloco in download.iter_content(chunk_size=64 * 1024):
                    if not bloco:
                        continue
                    total += len(bloco)
                    if total > _MAX_VIDEO_BYTES:
                        raise ValueError("o vídeo passou do limite de 30 MB")
                    arquivo.write(bloco)
            if total < 1024:
                raise ValueError("o arquivo recebido não parece ser um vídeo válido")
            os.replace(temporario, destino)
        except Exception:
            try:
                os.remove(temporario)
            except OSError:
                pass
            raise
        finally:
            download.close()
        _VIDEOS.append(destino)
        return _json({"ok": True, "arquivo": os.path.basename(destino), "duracao_segundos": 5,
                      "resolucao": "480p", "proporcao": proporcao,
                      "aviso": "vídeo criado; aparece no chat. Geração de 5 segundos em 480p pode gerar cobrança na conta Cloudflare."})
    except Exception as e:
        return _json({"ok": False, "erro": f"falha ao gerar vídeo: {type(e).__name__}: {e}"})


# ------------------------------------------------------------- consultar_anime (AniList)
_ANILIST = "https://graphql.anilist.co"
_Q_MIDIA = """query ($busca: String, $tipo: MediaType) {
  Media(search: $busca, type: $tipo, isAdult: false) {
    id title { romaji english native } format status episodes chapters volumes
    season seasonYear startDate { year month day } endDate { year month day }
    averageScore popularity genres studios(isMain: true) { nodes { name } }
    nextAiringEpisode { episode airingAt } description(asHtml: false) siteUrl
    relations { edges { relationType node { id type format } } }
  }
}"""
_Q_SEQUELA = """query ($id: Int) {
  Media(id: $id) {
    id title { romaji english } format status episodes season seasonYear startDate { year month day }
    nextAiringEpisode { episode airingAt }
    relations { edges { relationType node { id type format } } }
  }
}"""
_Q_PERSONAGEM = """query ($busca: String) {
  Character(search: $busca) {
    name { full native } gender age description(asHtml: false) siteUrl image { large }
    media(perPage: 3, sort: POPULARITY_DESC) { nodes { title { romaji english } type } }
  }
}"""
_Q_TEMPORADA = """query ($season: MediaSeason, $ano: Int) {
  Page(perPage: 10) {
    media(season: $season, seasonYear: $ano, type: ANIME, sort: POPULARITY_DESC, isAdult: false) {
      title { romaji english } format episodes status averageScore
      nextAiringEpisode { episode airingAt }
    }
  }
}"""


def _anilist(consulta, variaveis):
    import requests
    r = requests.post(_ANILIST, json={"query": consulta, "variables": variaveis},
                      headers={"Content-Type": "application/json", "Accept": "application/json"}, timeout=15)
    if r.status_code == 404:
        return None                      # AniList usa 404 quando não acha nada
    r.raise_for_status()
    return r.json().get("data")


def _limpar_descricao(txt, limite=420):
    txt = re.sub(r"~!.*?!~", "", txt or "", flags=re.S)       # tira spoilers
    txt = re.sub(r"<br\s*/?>", " ", txt)
    txt = html.unescape(re.sub(r"<[^>]+>", "", txt))
    return re.sub(r"\s+", " ", txt).strip()[:limite]


def _data(d):
    if not d or not d.get("year"):
        return ""
    return "-".join(f"{int(v):02d}" if k != "year" else str(v) for k, v in
                    (("year", d.get("year")), ("month", d.get("month")), ("day", d.get("day"))) if v)


def _proximo(ep):
    if not ep or not ep.get("airingAt"):
        return None
    dias = (ep["airingAt"] - time.time()) / 86400
    return {"episodio": ep.get("episode"),
            "data": time.strftime("%d/%m/%Y %H:%M", time.localtime(ep["airingAt"])),
            "em_dias": round(dias, 1)}


_STATUS_PT = {"RELEASING": "em exibição", "FINISHED": "finalizado", "NOT_YET_RELEASED": "ainda não lançado",
              "CANCELLED": "cancelado", "HIATUS": "em hiato"}


def _resumo_temporada(m):
    prox = _proximo(m.get("nextAiringEpisode"))
    item = {"titulo": _titulo(m.get("title")), "formato": m.get("format"),
            "status": _STATUS_PT.get(m.get("status"), m.get("status")),
            "estreia": _data(m.get("startDate")) or (f"{m.get('season')} {m.get('seasonYear')}" if m.get("seasonYear") else ""),
            "episodios": m.get("episodes"), "proximo_episodio": prox}
    if prox and prox.get("episodio"):
        item["episodios_ja_exibidos"] = prox["episodio"] - 1
    return {k: v for k, v in item.items() if v not in (None, "")}


def _sequelas(m, maximo=5):
    """Segue a cadeia de SEQUEL (TV/ONA) a partir da obra achada: ajuda em 'quando sai a nova temporada'."""
    vistos, saida, atual = {m.get("id")}, [], m
    for _ in range(maximo):
        arestas = ((atual.get("relations") or {}).get("edges")) or []
        prox = next((e["node"] for e in arestas if e.get("relationType") == "SEQUEL"
                     and (e.get("node") or {}).get("type") == "ANIME"
                     and (e["node"].get("format") in ("TV", "TV_SHORT", "ONA", None))
                     and e["node"].get("id") not in vistos), None)
        if not prox:
            break
        vistos.add(prox["id"])
        dados = (_anilist(_Q_SEQUELA, {"id": prox["id"]}) or {}).get("Media")
        if not dados:
            break
        saida.append(_resumo_temporada(dados))
        atual = dados
    return saida


def _titulo(t):
    t = t or {}
    return t.get("english") or t.get("romaji") or t.get("native") or "?"


_TEMPORADAS = (("inverno", "WINTER"), ("winter", "WINTER"), ("primavera", "SPRING"), ("spring", "SPRING"),
               ("verao", "SUMMER"), ("verão", "SUMMER"), ("summer", "SUMMER"), ("outono", "FALL"), ("fall", "FALL"))


def _temporada(busca):
    agora = time.localtime()
    padrao = ("WINTER", "SPRING", "SUMMER", "FALL")[(agora.tm_mon - 1) // 3]
    texto = (busca or "").lower()
    estacao = next((cod for nome, cod in _TEMPORADAS if nome in texto), padrao)
    achou = re.search(r"(20\d\d)", texto)
    return estacao, int(achou.group(1)) if achou else agora.tm_year


_Q_SEQ = """query ($id: Int) { Media(id: $id) {
  id title { romaji english } format status season seasonYear startDate { year }
  nextAiringEpisode { episode airingAt }
  relations { edges { relationType node { id type format } } } } }"""


def _cadeia_sequencias(m, max_saltos=6):
    """Segue as sequências (SEQUEL) do anime e devolve as temporadas seguintes registradas no AniList."""
    cadeia, atual = [], m
    for _ in range(max_saltos):
        prox_id = None
        for e in ((atual.get("relations") or {}).get("edges") or []):
            n = e.get("node") or {}
            if e.get("relationType") == "SEQUEL" and n.get("type") == "ANIME" and n.get("format") in ("TV", "TV_SHORT", "ONA", None):
                prox_id = n.get("id")
                break
        if not prox_id:
            break
        try:
            atual = (_anilist(_Q_SEQ, {"id": prox_id}) or {}).get("Media") or {}
        except Exception:
            break
        if not atual:
            break
        cadeia.append({"titulo": _titulo(atual.get("title")),
                       "status": _STATUS_PT.get(atual.get("status"), atual.get("status")),
                       "ano": atual.get("seasonYear") or (atual.get("startDate") or {}).get("year"),
                       "estacao": atual.get("season"),
                       "proximo_episodio": _proximo(atual.get("nextAiringEpisode"))})
    return cadeia


def _descrever_arte(url):
    """Baixa a arte oficial do personagem (AniList) e pede ao modelo de visão a APARÊNCIA dela.
    O AniList não traz cor de cabelo/olhos/roupa em texto, então olhar a arte evita inventar."""
    try:
        import requests
        from src.config.settings import Settings
        chave = (Settings().get("api_key", "") or "").strip()
        if not chave or not url:
            return ""
        img = requests.get(url, headers={"User-Agent": UA}, timeout=15)
        if img.status_code != 200 or len(img.content) > 2_500_000:
            return ""
        from src.services.groq_service import GroqService
        dados = "data:image/jpeg;base64," + base64.b64encode(img.content).decode()
        corpo = {"model": GroqService.MODEL_VISAO, "max_tokens": 220, "temperature": 0.2,
                 "messages": [{"role": "user", "content": [
                     {"type": "text", "text": ("Describe ONLY this anime character's appearance for an image generator, in English, "
                                               "max 45 words: hair color/length/style, eye color, skin tone, outfit with colors, "
                                               "accessories, apparent age. No story, no names.")},
                     {"type": "image_url", "image_url": {"url": dados}}]}]}
        r = requests.post("https://api.groq.com/openai/v1/chat/completions", json=corpo, timeout=40,
                          headers={"Authorization": f"Bearer {chave}"})
        if r.status_code != 200:
            return ""
        return (r.json()["choices"][0]["message"].get("content") or "").strip()[:420]
    except Exception:
        return ""


def consultar_anime(tipo=None, busca=None, **_ignorados):
    try:
        tipo = (tipo or "anime").strip().lower()
        busca = (busca or "").strip()
        if tipo.startswith(("temp", "season", "lanc", "estr")):
            estacao, ano = _temporada(busca)
            dados = _anilist(_Q_TEMPORADA, {"season": estacao, "ano": ano}) or {}
            itens = (dados.get("Page") or {}).get("media") or []
            if not itens:
                return _json({"erro": f"não achei animes da temporada {estacao} {ano}"})
            lista = [{"titulo": _titulo(m["title"]), "formato": m.get("format"), "episodios": m.get("episodes"),
                      "status": m.get("status"), "nota": m.get("averageScore"),
                      "proximo_episodio": _proximo(m.get("nextAiringEpisode"))} for m in itens]
            return _json({"temporada": f"{estacao} {ano}", "animes_mais_populares": lista})
        if not busca:
            return _json({"erro": "faltou o nome da obra ou personagem"})
        if tipo.startswith(("pers", "char")):
            c = (_anilist(_Q_PERSONAGEM, {"busca": busca}) or {}).get("Character")
            if not c:
                return _json({"erro": f"não achei o personagem '{busca}' no AniList"})
            aparencia = _descrever_arte((c.get("image") or {}).get("large"))
            return _json({"aparencia_vista_na_arte": aparencia,
                          "aviso_aparencia": ("Aparência vista na arte oficial: use-a ao gerar imagem deste personagem. "
                                              "Se vazia, não invente cores."),
                          "nome": c["name"].get("full"), "nome_original": c["name"].get("native"),
                          "genero": c.get("gender"), "idade": c.get("age"),
                          "aparece_em": [f"{_titulo(n['title'])} ({n.get('type')})" for n in (c.get("media") or {}).get("nodes", [])],
                          "descricao": _limpar_descricao(c.get("description")), "fonte": c.get("siteUrl")})
        tipo_api = "MANGA" if tipo.startswith(("man", "livro", "novel")) else "ANIME"
        m = (_anilist(_Q_MIDIA, {"busca": busca, "tipo": tipo_api}) or {}).get("Media")
        if not m:
            return _json({"erro": f"não achei '{busca}' no AniList"})
        saida = {"titulo": _titulo(m["title"]), "titulo_romaji": (m["title"] or {}).get("romaji"),
                 "tipo": tipo_api.lower(), "formato": m.get("format"), "status": m.get("status"),
                 "nota_media": m.get("averageScore"), "generos": m.get("genres"),
                 "estreia": _data(m.get("startDate")), "fim": _data(m.get("endDate")),
                 "descricao": _limpar_descricao(m.get("description")), "fonte": m.get("siteUrl")}
        saida["status"] = _STATUS_PT.get(m.get("status"), m.get("status"))
        saida["hoje"] = time.strftime("%d/%m/%Y")
        if tipo_api == "ANIME":
            saida["sequencias_conhecidas"] = _cadeia_sequencias(m)
            saida["aviso_sequencias"] = ("Temporadas seguintes registradas no AniList. Se uma temporada não aparece "
                                         "aqui, NÃO há registro nem anúncio dela: não a confirme.")
            prox = _proximo(m.get("nextAiringEpisode"))
            saida.update({"episodios": m.get("episodes"), "temporada": f"{m.get('season')} {m.get('seasonYear')}",
                          "estudio": ", ".join(n["name"] for n in (m.get("studios") or {}).get("nodes", [])),
                          "proximo_episodio": prox})
            if prox and prox.get("episodio"):
                saida["episodios_ja_exibidos"] = prox["episodio"] - 1
            try:
                saida["temporadas_seguintes"] = _sequelas(m)
            except Exception as e:
                print(f"[Spica/Anime] sequências: {type(e).__name__}: {e}")
        else:
            saida.update({"capitulos": m.get("chapters"), "volumes": m.get("volumes")})
        return _json({k: v for k, v in saida.items() if v not in (None, "", [], "None None")})
    except Exception as e:
        return _json({"erro": f"falha ao consultar o AniList: {type(e).__name__}: {e}"})


# ------------------------------------------------------- identificar cena (trace.moe)
def identificar_cena_anime(caminho):
    """Descobre de qual anime/episódio é um print. Devolve um texto curto (ou "" se falhar)."""
    try:
        import requests
        ext = os.path.splitext(caminho)[1].lower()
        tipo = {"png": "image/png", "webp": "image/webp", "gif": "image/gif"}.get(ext.lstrip("."), "image/jpeg")
        with open(caminho, "rb") as arq:
            dados = arq.read()
        r = requests.post("https://api.trace.moe/search?anilistInfo&cutBorders", data=dados,
                          headers={"Content-Type": tipo}, timeout=40)
        if r.status_code != 200:
            return ""
        linhas = []
        for item in (r.json().get("result") or [])[:2]:
            info = item.get("anilist") or {}
            nome = _titulo(info.get("title")) if isinstance(info, dict) else str(info)
            seg = int(item.get("from") or 0)
            linhas.append(f"{nome} | episódio {item.get('episode')} | por volta de {seg // 60}:{seg % 60:02d} "
                          f"| similaridade {round((item.get('similarity') or 0) * 100)}%")
        return "\n".join(linhas)
    except Exception as e:
        print(f"[Spica/Cena] trace.moe: {type(e).__name__}: {e}")
        return ""


# ----------------------------------------------- declaração (formato Groq/OpenAI)
FERRAMENTAS = [
    {"type": "function", "function": {
        "name": "buscar_web",
        "description": ("Pesquisa na internet (DuckDuckGo). Use para notícias, preços, cotações, "
                        "placares, lançamentos, versões e qualquer fato que possa ter mudado."),
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Termos curtos e objetivos."}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "ler_pagina",
        "description": ("Abre um link (de um resultado de buscar_web) e devolve o texto da página. "
                        "Use quando os resumos da busca não bastarem."),
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string", "description": "Link http/https completo."}},
            "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "clima",
        "description": "Clima atual e previsão de 3 dias de uma cidade.",
        "parameters": {"type": "object", "properties": {
            "cidade": {"type": "string", "description": "Ex.: 'São Paulo' ou 'Recife, PE'."}},
            "required": ["cidade"]}}},
    {"type": "function", "function": {
        "name": "generate_image",
        "description": ("Cria a imagem que a pessoa pediu. Preserve o assunto, as cores e a composição centrais; "
                        "não invente personagem, cenário ou elementos que não foram pedidos. Anime só quando "
                        "a pessoa pedir anime. Para continuação, use a descrição visual da imagem anterior."),
        "parameters": {"type": "object", "properties": {
            "assunto": {"type": "string", "description": (
                "EM INGLÊS: traduza somente o assunto principal que a pessoa pediu. Não adicione uma pessoa "
                "ou personagem se ela não pediu isso.")},
            "acao": {"type": "string", "description": "EM INGLÊS: somente a ação ou composição solicitada."},
            "categoria": {"type": "string", "description": "tipo de imagem: anime (SÓ se pedirem anime, mangá ou personagem de anime), retrato, paisagem, mapa, logo, icone, objeto, interior, comida, criatura, pixel, fantasia, infantil, abstrato ou outro."},
            "enquadramento": {"type": "string", "description": "corpo inteiro, meio corpo, busto, rosto ou cena."},
            "estilo": {"type": "string", "description": "anime, manga (preto e branco), chibi, retro, fantasia, realista ou pixel."},
            "luz": {"type": "string", "description": "EM INGLÊS: iluminação e clima. Ex.: 'warm sunset light'."},
            "fundo": {"type": "string", "description": "EM INGLÊS: fundo. Prefira simples."},
            "mesma_personagem": {"type": "boolean", "description": "true somente quando a pessoa pedir a mesma personagem ou continuidade visual da imagem anterior."},
            "formato": {"type": "string", "enum": ["quadrado", "retrato", "paisagem", "wallpaper", "celular", "banner", "1:1", "3:4", "4:3", "9:16", "16:9", "21:9"], "description": "Formato pedido. A orientação escrita pela pessoa tem prioridade; se ela não especificar, use quadrado."},
            "largura": {"type": "integer", "description": "Largura em pixels, só se a pessoa pedir medidas exatas."},
            "altura": {"type": "integer", "description": "Altura em pixels, só se a pessoa pedir medidas exatas."}},
            "required": ["assunto"]}}},
    {"type": "function", "function": {
        "name": "generate_video",
        "description": ("Gera um vídeo silencioso de 5 segundos pela API Cloudflare Seedance e salva no aparelho. "
                        "A geração pode ser cobrada na conta Cloudflare. Use somente quando a pessoa pedir vídeo; "
                        "16:9 é o padrão quando não indicar proporção."),
        "parameters": {"type": "object", "properties": {
            "descricao": {"type": "string", "description": "Descrição visual em inglês, incluindo ação e movimento de câmera."},
            "proporcao": {"type": "string", "enum": ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "9:21"],
                          "description": "Use 9:16 para vertical e 16:9 para paisagem."}},
            "required": ["descricao"]}}},
    {"type": "function", "function": {
        "name": "consultar_anime",
        "description": ("Dados oficiais do AniList sobre animes, mangás e personagens: episódios, status, nota, "
                        "estreia, próximo episódio e a temporada atual. Use ANTES da pesquisa na web para perguntas "
                        "sobre obras e personagens de anime/mangá."),
        "parameters": {"type": "object", "properties": {
            "tipo": {"type": "string", "description": "anime, manga, personagem ou temporada."},
            "busca": {"type": "string", "description": (
                "Nome da obra ou do personagem (em romaji ou inglês funciona melhor). Para temporada: "
                "'atual' ou algo como 'outono 2026'.")}},
            "required": ["tipo"]}}},
    {"type": "function", "function": {
        "name": "calcular",
        "description": ("Calculadora exata. Operadores + - * / // % ** ( ) e funções "
                        "sqrt, sin, cos, tan, log, log10, exp, abs, round, min, max, floor, ceil, "
                        "constantes pi e e. Use para QUALQUER conta."),
        "parameters": {"type": "object", "properties": {
            "expressao": {"type": "string", "description": "Ex.: '1250 * 1.15 / 12'."}},
            "required": ["expressao"]}}},
]

_FUNCOES = {"buscar_web": buscar_web, "ler_pagina": ler_pagina,
            "clima": clima, "calcular": calcular, "gerar_imagem": gerar_imagem, "generate_image": gerar_imagem,
            "gerar_video": gerar_video, "generate_video": gerar_video,
            "consultar_anime": consultar_anime}


def executar_ferramenta(nome, argumentos_json):
    """Executa a ferramenta pedida pelo modelo. Sempre devolve string JSON."""
    funcao = _FUNCOES.get(nome)
    if funcao is None:
        return _json({"erro": f"ferramenta desconhecida: {nome}"})
    try:
        args = json.loads(argumentos_json or "{}")
        if not isinstance(args, dict):
            raise ValueError("argumentos não são um objeto JSON")
    except Exception as e:
        return _json({"erro": f"argumentos inválidos: {e}"})
    try:
        return funcao(**args)
    except TypeError as e:
        return _json({"erro": f"parâmetros incorretos: {e}"})
    except Exception as e:
        return _json({"erro": f"falha na ferramenta: {type(e).__name__}: {e}"})


# ---- arquivos: listar e ler as pastas textos/imagens do app ----
def listar_arquivos_tool(pasta="textos"):
    try:
        from src.services import arquivos
        return _json({"pasta": pasta, "arquivos": arquivos.listar(pasta)})
    except Exception as e:
        return _json({"erro": f"não consegui listar: {type(e).__name__}: {e}"})


def ler_arquivo_tool(pasta="textos", arquivo=""):
    try:
        from src.services import arquivos
        texto, erro = arquivos.ler(pasta, arquivo)
        if erro:
            return _json({"erro": erro})
        return _json({"arquivo": arquivo, "conteudo": texto})
    except Exception as e:
        return _json({"erro": f"não consegui ler: {type(e).__name__}: {e}"})


FERRAMENTAS.extend([
    {"type": "function", "function": {
        "name": "listar_arquivos",
        "description": "Lista os arquivos guardados pela Spica nas pastas textos, imagens ou videos. Não percorre o armazenamento inteiro do celular.",
        "parameters": {"type": "object", "properties": {
            "pasta": {"type": "string", "enum": ["textos", "imagens", "videos"]}}, "required": ["pasta"]}}},
    {"type": "function", "function": {
        "name": "ler_arquivo",
        "description": "Lê o conteúdo de um .txt ou .md da pasta textos. Use quando a pessoa citar um arquivo ou o assunto estiver lá. Nunca invente o conteúdo.",
        "parameters": {"type": "object", "properties": {
            "pasta": {"type": "string", "enum": ["textos"]},
            "arquivo": {"type": "string", "description": "nome exato do arquivo, ex.: notas.txt"}},
            "required": ["pasta", "arquivo"]}}},
])
_FUNCOES["listar_arquivos"] = listar_arquivos_tool
_FUNCOES["ler_arquivo"] = ler_arquivo_tool


# ---- ações no celular: lembretes, timers, agenda, anotações e mensagens prontas ----
def _acao_tool(funcao, **kw):
    try:
        from src.services import acoes
        resultado = getattr(acoes, funcao)(**kw)
        print(f"[Spica/Acao] {funcao} {kw} -> {resultado}")
        return _json(resultado)
    except TypeError as e:
        print(f"[Spica/Acao] {funcao} parametros: {e}")
        return _json({"ok": False, "erro": f"parâmetros incorretos: {e}"})
    except Exception as e:
        print(f"[Spica/Acao] {funcao} FALHOU: {type(e).__name__}: {e}")
        return _json({"ok": False, "erro": f"o celular não aceitou o pedido ({type(e).__name__}: {e})"})


def criar_lembrete_tool(hora="", mensagem=""):
    return _acao_tool("criar_lembrete", hora=hora, mensagem=mensagem)


def criar_timer_tool(minutos=0, mensagem=""):
    return _acao_tool("criar_timer", minutos=minutos, mensagem=mensagem)


def criar_evento_tool(titulo="", inicio="", minutos=60, descricao=""):
    return _acao_tool("criar_evento", titulo=titulo, inicio=inicio, minutos=minutos, descricao=descricao)


def criar_texto_tool(nome="anotacao", conteudo=""):
    return _acao_tool("criar_texto", nome=nome, conteudo=conteudo)


def preparar_mensagem_tool(texto=""):
    return _acao_tool("preparar_mensagem", texto=texto)


def preparar_sms_tool(destinatario="", texto=""):
    return _acao_tool("preparar_sms", destinatario=destinatario, texto=texto)


def abrir_configuracao_tool(nome=""):
    return _acao_tool("abrir_configuracao", nome=nome)


def nivel_bateria_tool():
    return _acao_tool("nivel_bateria")


_SCHEMA_ACOES = [
    ("criar_lembrete", "Cria um lembrete no relógio do celular para um horário. Use quando a pessoa pedir 'me lembra às ...'. Não pede confirmação.",
     {"hora": {"type": "string", "description": "horário como 15:30 ou 15h"}, "mensagem": {"type": "string", "description": "o que lembrar"}}, ["hora", "mensagem"]),
    ("criar_timer", "Inicia um timer no relógio do celular. Use para 'timer de X minutos'.",
     {"minutos": {"type": "number", "description": "duração em minutos"}, "mensagem": {"type": "string"}}, ["minutos"]),
    ("criar_evento", "Abre a agenda com um evento pronto para a pessoa salvar. Use para 'marca ...' ou 'agenda ...'.",
     {"titulo": {"type": "string"}, "inicio": {"type": "string", "description": "AAAA-MM-DD HH:MM"},
      "minutos": {"type": "number", "description": "duração em minutos, padrão 60"}, "descricao": {"type": "string"}}, ["titulo", "inicio"]),
    ("criar_texto", "Salva uma anotação .txt na pasta textos do app. Use para 'anota aí', 'faz uma lista .txt', 'salva isso'. Nunca diga que não consegue criar arquivo: use esta ferramenta.",
     {"nome": {"type": "string", "description": "nome curto, sem extensão"}, "conteudo": {"type": "string"}}, ["nome", "conteudo"]),
    ("preparar_mensagem", "Abre as opções de envio do celular com um texto pronto. A pessoa escolhe o app e envia. Você nunca envia sozinha.",
     {"texto": {"type": "string"}}, ["texto"]),
    ("preparar_sms", "Abre o aplicativo de SMS com destinatário e texto prontos. Nunca envia a mensagem: a pessoa confere e toca em Enviar.",
     {"destinatario": {"type": "string", "description": "Número completo, incluindo DDD."},
      "texto": {"type": "string"}}, ["destinatario", "texto"]),
    ("abrir_configuracao", "Abre uma tela de configurações do Android para a pessoa decidir e fazer a alteração.",
     {"nome": {"type": "string", "enum": ["wifi", "wi-fi", "bluetooth", "som", "áudio", "tela", "bateria",
                                          "notificações", "aplicativos", "armazenamento", "internet"]}}, ["nome"]),
    ("nivel_bateria", "Consulta a porcentagem da bateria e se o aparelho está carregando. Não lê outros dados do dispositivo.",
     {}, []),
]
for _nome, _desc, _props, _obrig in _SCHEMA_ACOES:
    FERRAMENTAS.append({"type": "function", "function": {"name": _nome, "description": _desc,
                                                         "parameters": {"type": "object", "properties": _props,
                                                                        "required": _obrig}}})
_FUNCOES["criar_lembrete"] = criar_lembrete_tool
_FUNCOES["criar_timer"] = criar_timer_tool
_FUNCOES["criar_evento"] = criar_evento_tool
_FUNCOES["criar_texto"] = criar_texto_tool
_FUNCOES["preparar_mensagem"] = preparar_mensagem_tool
_FUNCOES["preparar_sms"] = preparar_sms_tool
_FUNCOES["abrir_configuracao"] = abrir_configuracao_tool
_FUNCOES["nivel_bateria"] = nivel_bateria_tool


# ---- criar arquivos de verdade (txt, md, csv, json, html, pdf) e partes de textos grandes ----
def criar_arquivo_tool(nome="", conteudo="", formato="txt", modo="criar"):
    try:
        from src.services import arquivos
        return _json(arquivos.criar_arquivo(nome, conteudo, formato, modo))
    except Exception as e:
        return _json({"ok": False, "erro": f"{type(e).__name__}: {e}"})


def converter_para_pdf_tool(arquivo=""):
    try:
        from src.services import arquivos
        return _json(arquivos.converter_para_pdf(arquivo))
    except Exception as e:
        return _json({"ok": False, "erro": f"{type(e).__name__}: {e}"})


FERRAMENTAS.extend([
    {"type": "function", "function": {
        "name": "criar_arquivo",
        "description": ("Cria um arquivo na pasta textos do app: txt, md, csv, json, html ou pdf. "
                        "Use sempre que a pessoa pedir um arquivo. O conteudo precisa ter quebras de linha reais "
                        "(parágrafos separados). Textos grandes: mande em partes; a primeira com modo criar, "
                        "as seguintes com modo acrescentar, usando o mesmo nome e formato. Nunca diga que não consegue criar arquivo."),
        "parameters": {"type": "object", "properties": {
            "nome": {"type": "string", "description": "nome curto, sem extensão"},
            "conteudo": {"type": "string", "description": "texto completo, com quebras de linha reais"},
            "formato": {"type": "string", "enum": ["txt", "md", "csv", "json", "html", "pdf"]},
            "modo": {"type": "string", "enum": ["criar", "acrescentar"],
                     "description": "criar (padrão) ou acrescentar (parte seguinte de um texto grande)"}},
            "required": ["nome", "conteudo"]}}},
    {"type": "function", "function": {
        "name": "converter_para_pdf",
        "description": "Converte um arquivo .txt ou .md já criado na pasta textos em PDF.",
        "parameters": {"type": "object", "properties": {
            "arquivo": {"type": "string", "description": "nome do arquivo, ex.: estudo ou estudo.txt"}},
            "required": ["arquivo"]}}},
])
_FUNCOES["criar_arquivo"] = criar_arquivo_tool
_FUNCOES["converter_para_pdf"] = converter_para_pdf_tool


# ---- colaboração Groq + Cloudflare (texto completo e revisão de prompt de imagem) ----
def criar_arquivo_colaborativo_tool(nome="", pedido="", formato="txt"):
    try:
        from src.services import arquivos, cerebro
        texto, relatorio = cerebro.colaborar_texto(pedido)
        if not relatorio.startswith(("aprovado", "corrigido e aprovado")):
            return _json({"ok": False, "criado": False, "motivo": relatorio,
                          "orientacao": "Arquivo NÃO criado: a revisão não aprovou. Explique à pessoa, em linguagem simples, os pontos pendentes e ofereça criar uma versão só com os fatos confirmados."})
        info = arquivos.criar_arquivo(nome, texto, formato, "criar")
        info["revisao"] = relatorio
        return _json(info)
    except Exception as e:
        return _json({"ok": False, "erro": f"{type(e).__name__}: {e}"})


def _cerebro_refinar_prompt(pedido, prompt):
    try:
        from src.services import cerebro
        return cerebro.refinar_prompt_imagem(pedido, prompt)
    except Exception as e:
        print(f"[Spica/Cerebro] {e}")
        return prompt


FERRAMENTAS.append({"type": "function", "function": {
    "name": "criar_arquivo_colaborativo",
    "description": ("Para textos detalhados, completos ou com muitas informações (pesquisas, relatórios, "
                    "estudos, PDFs longos), use esta ferramenta no lugar de criar_arquivo: o Groq escreve o "
                    "texto completo e o Cloudflare revisa antes de gravar. 'pedido' é o que a pessoa pediu, "
                    "com todos os detalhes."),
    "parameters": {"type": "object", "properties": {
        "nome": {"type": "string", "description": "nome curto, sem extensão"},
        "pedido": {"type": "string", "description": "o pedido completo, com os detalhes"},
        "formato": {"type": "string", "enum": ["txt", "md", "html", "pdf"]}},
        "required": ["nome", "pedido"]}}})
_FUNCOES["criar_arquivo_colaborativo"] = criar_arquivo_colaborativo_tool
