# acoes.py — ações no celular da Spica. Só devolve ok:true quando o Android recebeu o pedido COMPLETO.
# Números e textos vão num Bundle (putInt/putString/putLong): o putExtra do pyjnius escolhe o tipo errado
# (long em vez de int) e o relógio ignorava a hora e a duração.
import datetime
import os
import re
import time
import urllib.parse


def _jnius():
    try:
        import jnius
        return jnius
    except Exception:
        raise RuntimeError("isso só funciona no celular")


def _ctx():
    return _jnius().autoclass("org.kivy.android.PythonActivity").mActivity


def _montar(acao, ints=None, strings=None, bools=None, longs=None):
    j = _jnius()
    intent = j.autoclass("android.content.Intent")(acao)
    pacote = j.autoclass("android.os.Bundle")()
    for chave, valor in (ints or {}).items():
        pacote.putInt(chave, int(valor))
    for chave, valor in (strings or {}).items():
        pacote.putString(chave, str(valor))
    for chave, valor in (bools or {}).items():
        pacote.putBoolean(chave, bool(valor))
    for chave, valor in (longs or {}).items():
        pacote.putLong(chave, int(valor))
    intent.putExtras(pacote)
    return intent


def _iniciar(intent):
    intent.addFlags(0x10000000)  # FLAG_ACTIVITY_NEW_TASK
    _ctx().startActivity(intent)


def _mostrar_lista(acao):
    """Abre a lista de alarmes/timers para a pessoa conferir. Falhar aqui não é erro da ação."""
    try:
        time.sleep(0.7)
        _iniciar(_montar(acao))
    except Exception as e:
        print(f"[Spica/Acao] lista {acao}: {e}")


def _interpretar_inicio(texto):
    """Aceita '2026-11-14 09:00', '14/11/2026 09:00', 'amanhã às 9h', 'hoje 19:30', '9h da manhã'."""
    bruto = str(texto or "").strip()
    for formato in ("%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"):
        try:
            return datetime.datetime.strptime(bruto, formato)
        except ValueError:
            pass
    t = bruto.lower()
    for a, b in (("ã", "a"), ("á", "a"), ("é", "e"), ("ê", "e"), ("í", "i"), ("ó", "o")):
        t = t.replace(a, b)
    m = re.search(r"(\d{1,2})\s*(?:[:h]\s*(\d{2})?)", t)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if ("tarde" in t or "noite" in t) and h < 12:
        h += 12
    if h > 23 or mi > 59:
        return None
    agora = datetime.datetime.now()
    dia = agora.date() + datetime.timedelta(days=1) if "amanha" in t else agora.date()
    dt = datetime.datetime.combine(dia, datetime.time(h, mi))
    if "amanha" not in t and "hoje" not in t and dt < agora:
        dt += datetime.timedelta(days=1)
    return dt


def criar_lembrete(hora, mensagem=""):
    m = re.match(r"^\s*(\d{1,2})\s*[:h]\s*(\d{2})?\s*$", str(hora or ""))
    if not m:
        return {"ok": False, "erro": "a hora precisa ser como 15:30 ou 15h"}
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return {"ok": False, "erro": "hora inválida"}
    intent = _montar("android.intent.action.SET_ALARM",
                     ints={"android.intent.extra.alarm.HOUR": h, "android.intent.extra.alarm.MINUTES": mi},
                     strings={"android.intent.extra.alarm.MESSAGE": (mensagem or "Lembrete da Spica")[:120]},
                     bools={"android.intent.extra.alarm.SKIP_UI": True})
    _iniciar(intent)
    _mostrar_lista("android.intent.action.SHOW_ALARMS")
    return {"ok": True, "resultado": f"alarme enviado ao relógio para {h:02d}:{mi:02d}; a lista de alarmes foi aberta para você conferir"}


def criar_timer(minutos, mensagem=""):
    try:
        minutos_f = float(minutos)
    except (TypeError, ValueError):
        return {"ok": False, "erro": "informe a duração em minutos"}
    seg = int(minutos_f * 60)
    if not 1 <= seg <= 24 * 3600:
        return {"ok": False, "erro": "o timer precisa ficar entre 1 minuto e 24 horas"}
    intent = _montar("android.intent.action.SET_TIMER",
                     ints={"android.intent.extra.alarm.LENGTH": seg},
                     strings={"android.intent.extra.alarm.MESSAGE": (mensagem or "Timer da Spica")[:120]},
                     bools={"android.intent.extra.alarm.SKIP_UI": True})
    _iniciar(intent)
    _mostrar_lista("android.intent.action.SHOW_TIMERS")
    return {"ok": True, "resultado": f"timer de {seg // 60} min {seg % 60} s enviado ao relógio; a tela de timers foi aberta para você conferir"}


def criar_evento(titulo, inicio, minutos=60, descricao=""):
    dt = _interpretar_inicio(inicio)
    if dt is None:
        return {"ok": False, "erro": "não entendi o horário; diga o dia e a hora, por exemplo 'amanhã às 9h'"}
    j = _jnius()
    ini = int(dt.timestamp() * 1000)
    fim = ini + int(float(minutos or 60)) * 60000
    intent = _montar("android.intent.action.INSERT",
                     strings={"title": (titulo or "Evento")[:150], "description": (descricao or "")[:800]},
                     longs={"beginTime": ini, "endTime": fim})
    intent.setData(j.autoclass("android.provider.CalendarContract$Events").CONTENT_URI)
    _iniciar(intent)
    return {"ok": True, "resultado": f"o calendário foi aberto com '{titulo}' em {dt:%d/%m às %H:%M}; falta você tocar em salvar"}


def criar_texto(nome, conteudo):
    from src.services import arquivos
    caminho = arquivos.escrever(nome, conteudo)
    return {"ok": True, "resultado": f"anotação salva como {os.path.basename(caminho)} na pasta textos"}


def preparar_mensagem(texto):
    if not (texto or "").strip():
        return {"ok": False, "erro": "o texto está vazio"}
    j = _jnius()
    Intent = j.autoclass("android.content.Intent")
    intent = _montar("android.intent.action.SEND", strings={"android.intent.extra.TEXT": texto[:2000]})
    intent.setType("text/plain")
    titulo = j.cast("java.lang.CharSequence", j.autoclass("java.lang.String")("Enviar com"))
    _iniciar(Intent.createChooser(intent, titulo))
    return {"ok": True, "resultado": "as opções de envio foram abertas com o texto; você escolhe o app e envia"}


def preparar_sms(destinatario, texto):
    """Abre o app de SMS com destinatário e texto; nunca envia sem a pessoa tocar em Enviar."""
    numero = re.sub(r"[\s().-]", "", str(destinatario or ""))
    if not re.fullmatch(r"\+?[0-9]{6,20}", numero):
        return {"ok": False, "erro": "não reconheci o número de telefone"}
    corpo = (texto or "").strip()
    if not corpo:
        return {"ok": False, "erro": "o texto da mensagem está vazio"}
    j = _jnius()
    Intent = j.autoclass("android.content.Intent")
    Uri = j.autoclass("android.net.Uri")
    intent = Intent(Intent.ACTION_SENDTO)
    intent.setData(Uri.parse("smsto:" + urllib.parse.quote(numero, safe="+")))
    intent.putExtra("sms_body", corpo[:2000])
    _iniciar(intent)
    return {"ok": True, "resultado": "o app de SMS foi aberto com o texto pronto; confira e toque em Enviar"}


_CONFIGURACOES = {
    "wifi": "android.settings.WIFI_SETTINGS",
    "wi-fi": "android.settings.WIFI_SETTINGS",
    "bluetooth": "android.settings.BLUETOOTH_SETTINGS",
    "som": "android.settings.SOUND_SETTINGS",
    "áudio": "android.settings.SOUND_SETTINGS",
    "tela": "android.settings.DISPLAY_SETTINGS",
    "bateria": "android.settings.BATTERY_SAVER_SETTINGS",
    "notificações": "android.settings.APP_NOTIFICATION_SETTINGS",
    "aplicativos": "android.settings.APPLICATION_SETTINGS",
    "armazenamento": "android.settings.INTERNAL_STORAGE_SETTINGS",
    "internet": "android.settings.WIRELESS_SETTINGS",
}


def abrir_configuracao(nome):
    chave = str(nome or "").strip().lower()
    acao = _CONFIGURACOES.get(chave)
    if not acao:
        return {"ok": False, "erro": "configuração não reconhecida"}
    _iniciar(_montar(acao))
    return {"ok": True, "resultado": f"abri as configurações de {chave}; faça a alteração na tela do Android"}


def nivel_bateria():
    """Lê a porcentagem informada pelo sistema Android sem acessar dados pessoais."""
    j = _jnius()
    Intent = j.autoclass("android.content.Intent")
    Filter = j.autoclass("android.content.IntentFilter")
    intent = _ctx().registerReceiver(None, Filter(Intent.ACTION_BATTERY_CHANGED))
    if intent is None:
        return {"ok": False, "erro": "o Android não informou o nível da bateria"}
    nivel = intent.getIntExtra("level", -1)
    escala = intent.getIntExtra("scale", -1)
    if nivel < 0 or escala <= 0:
        return {"ok": False, "erro": "o Android retornou um nível de bateria inválido"}
    porcentagem = round(nivel * 100 / escala)
    carregando = intent.getIntExtra("status", 0) in (2, 5)
    return {"ok": True, "porcentagem": porcentagem, "carregando": carregando}
