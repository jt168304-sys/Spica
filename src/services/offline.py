"""Comandos locais determinísticos que continuam disponíveis sem rede ou chave de IA."""
import datetime
import json
import os
import re
import unicodedata


def _normalizar(texto):
    texto = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in texto if unicodedata.category(c) != "Mn").lower().strip()


def _expressao_calculavel(texto):
    expressao = (texto or "").strip().rstrip(" ?!").replace(",", ".")
    percent = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%\s*(?:de|do|da)\s*(\d+(?:\.\d+)?)", expressao)
    if percent:
        return f"({percent.group(1)}/100)*({percent.group(2)})"
    for frase, operador in (
        (r"\s+dividido\s+por\s+", "/"),
        (r"\s+vezes\s+", "*"),
        (r"\s+mais\s+", "+"),
        (r"\s+menos\s+", "-"),
    ):
        expressao = re.sub(frase, operador, expressao)
    return expressao


def _resposta_basica(normalizado):
    caminho = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "..", "assets", "conhecimento", "respostas_offline.json",
    )
    try:
        with open(os.path.normpath(caminho), encoding="utf-8") as arquivo:
            intents = json.load(arquivo)
    except (OSError, ValueError) as erro:
        print(f"[Spica/Offline] base de respostas indisponível: {erro}")
        return None

    for intent in intents:
        if normalizado in intent.get("correspondencias", []):
            return intent.get("resposta")
    return None


def executar_comando(texto):
    original = (texto or "").strip()
    normalizado = _normalizar(original)
    if not normalizado:
        return None

    if re.search(r"\b(que horas sao|horas sao|hora agora)\b", normalizado):
        return "Agora são " + datetime.datetime.now().strftime("%H:%M") + "."
    if re.search(r"\b(que dia e hoje|data de hoje|qual a data de hoje)\b", normalizado):
        return "Hoje é " + datetime.datetime.now().strftime("%d/%m/%Y") + "."

    if re.search(r"\b(bateria|carga do celular)\b", normalizado):
        try:
            from src.services.acoes import nivel_bateria
            resultado = nivel_bateria()
            if not resultado.get("ok"):
                return "Não consegui ler a bateria: " + resultado.get("erro", "erro do Android") + "."
            estado = " e está carregando" if resultado.get("carregando") else ""
            return f"A bateria está em {resultado['porcentagem']} por cento{estado}."
        except Exception as e:
            return f"Não consegui consultar a bateria: {type(e).__name__}."

    if re.search(r"\b(lista|listar|mostra|quais)\b", normalizado) and re.search(r"\b(arquivos|anotacoes|anotacoes salvas)\b", normalizado):
        try:
            from src.services.arquivos import listar
            nomes = listar("textos")
            return "Suas anotações são: " + ", ".join(nomes) + "." if nomes else "Ainda não há anotações na pasta da Spica."
        except Exception as e:
            return f"Não consegui listar as anotações: {type(e).__name__}."

    m = re.match(r"^(?:leia|ler|abre|mostra)\s+(?:o\s+)?(?:arquivo|anota(?:ção|cao))\s+(.+)$", original, re.I)
    if m:
        try:
            from src.services.arquivos import ler
            nome = m.group(1).strip()
            texto_arquivo, erro = ler("textos", nome)
            if erro:
                return "Não consegui ler essa anotação: " + erro + "."
            return f"Conteúdo de {nome}:\n{texto_arquivo}"
        except Exception as e:
            return f"Não consegui ler a anotação: {type(e).__name__}."

    m = re.match(r"^(?:quanto e|calcule|calcular|faz a conta|resolve)\s+(.+)$", normalizado)
    if m:
        try:
            from src.services.ferramentas import calcular
            resultado = json.loads(calcular(_expressao_calculavel(_normalizar(m.group(1)))))
            if "erro" in resultado:
                return "Não consegui calcular: " + resultado["erro"] + "."
            return f"O resultado é {resultado['resultado']}."
        except Exception as e:
            return f"Não consegui calcular: {type(e).__name__}."

    m = re.search(
        r"\b(?:timer|temporizador)\s+(?:de\s+)?(\d+(?:[.,]\d+)?)\s*"
        r"(segundos?|secs?|minutos?|mins?|horas?|hrs?)\b",
        normalizado,
    )
    if m:
        quantidade = float(m.group(1).replace(",", "."))
        unidade = m.group(2)
        if unidade.startswith(("seg", "sec")):
            quantidade /= 60
        elif unidade.startswith(("hora", "hr")):
            quantidade *= 60
        try:
            from src.services.acoes import criar_timer
            resultado = criar_timer(quantidade, "Timer da Spica")
            return resultado.get("resultado") if resultado.get("ok") else "Não consegui iniciar o timer: " + resultado.get("erro", "erro do Android") + "."
        except Exception as e:
            return f"Não consegui iniciar o timer: {type(e).__name__}."

    m = re.search(r"\b(?:alarme|despertador|me lembra|lembrete)\b.*?\b(?:as|para|pras?)\s*(\d{1,2})(?:[:h](\d{2})?)?\b", normalizado)
    if m:
        hora = f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"
        trecho = normalizado[m.end():]
        mensagem = re.sub(r"^\s*(?:de|para)\s+", "", trecho).strip() or "Lembrete da Spica"
        try:
            from src.services.acoes import criar_lembrete
            resultado = criar_lembrete(hora, mensagem[:120])
            return resultado.get("resultado") if resultado.get("ok") else "Não consegui criar o alarme: " + resultado.get("erro", "erro do Android") + "."
        except Exception as e:
            return f"Não consegui criar o alarme: {type(e).__name__}."

    m = re.match(
        r"^(?:anota(?:r)?(?: a[ií])?|salva(?:r)? uma anota(?:ção|cao)|cria(?:r)? uma nota)"
        r"\s*[:,-]?\s*(.*)$",
        original, re.I,
    )
    if m:
        conteudo = m.group(1).strip()
        if not conteudo:
            return "Me diga o que devo anotar."
        try:
            from src.services.acoes import criar_texto
            resultado = criar_texto("Anotacao " + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"), conteudo)
            return resultado.get("resultado") if resultado.get("ok") else "Não consegui salvar a anotação."
        except Exception as e:
            return f"Não consegui salvar a anotação: {type(e).__name__}."

    m = re.search(
        r"\b(?:sms|mensagem de texto)\b.*?\b(?:para|pro|pra)\s*"
        r"(\+?[\d][\d\s().-]{5,22})\s*(?:dizendo|com o texto|com|:)\s*(.+)$",
        original,
        re.I,
    )
    if m:
        try:
            from src.services.acoes import preparar_sms
            resultado = preparar_sms(m.group(1).strip(), m.group(2).strip())
            return resultado.get("resultado") if resultado.get("ok") else "Não consegui preparar o SMS: " + resultado.get("erro", "erro do Android") + "."
        except Exception as e:
            return f"Não consegui abrir o app de SMS: {type(e).__name__}."

    for chave, termos in {
        "wi-fi": ("wifi", "wi-fi"),
        "bluetooth": ("bluetooth",),
        "som": ("som", "audio"),
        "tela": ("tela", "brilho"),
        "bateria": ("configuracoes de bateria", "economia de bateria"),
        "notificações": ("notificacoes",),
        "aplicativos": ("aplicativos", "apps instalados"),
        "armazenamento": ("armazenamento",),
    }.items():
        if any(t in normalizado for t in termos) and re.search(r"\b(abre|abrir|configuracoes|configuracao|ajustar)\b", normalizado):
            try:
                from src.services.acoes import abrir_configuracao
                resultado = abrir_configuracao(chave)
                return resultado.get("resultado") if resultado.get("ok") else "Não consegui abrir essa configuração: " + resultado.get("erro", "erro do Android") + "."
            except Exception as e:
                return f"Não consegui abrir as configurações: {type(e).__name__}."

    basico = re.sub(r"[^\w\s]", " ", normalizado)
    basico = re.sub(r"\s+", " ", basico).strip()
    return _resposta_basica(basico)
