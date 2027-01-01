"""
FANTASMA Alert Endpoint v4
Telegram diario (score + senales + link) y correo SOLO cuando hay algo que
decir: score en amarillo o rojo, o senal critica disparada.

El correo del "todo bien" diario se retiro el 31-dic-2026: ese lugar lo toma
el correo del Mini (mini_alert.py, 16:40). Aqui queda la alarma, no el parte
de rutina.
Cron: 6:45 AM PV (12:45 UTC)
Actualizado: 22 Apr 2026 por CD71
"""
from http.server import BaseHTTPRequestHandler
import json
import os
import urllib.request
import urllib.error
from datetime import datetime

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_URL = "https://api.resend.com/emails"
# El destinatario sale de Vercel, no del codigo: este repo es PUBLICO y la
# direccion personal no tiene por que quedar indexada en GitHub.
ALERT_TO = os.environ.get("ALERT_TO", "")
ALERT_FROM = "FANTASMA Observatorio <info@expatadvisormx.com>"
DASHBOARD = "https://fantasma.duendes.app"

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "6392026932")

CRITICAL_THRESHOLDS = {
    "F1_USDT_P2P": {"field": "spread_buy_pct", "threshold": 2.0, "msg": "Fuga de capital via crypto P2P"},
    "F3_TECH_BLUE": {"field": "spread_pct", "threshold": 15.0, "msg": "Apple precifica devaluacion fuerte"},
    "O1_BRENT": {"field": "value", "threshold": 110.0, "msg": "Petroleo en crisis"},
    "G1_VIX": {"field": "value", "threshold": 35.0, "msg": "Panico en mercados"},
    "C1_FIX": {"field": "daily_change_pct", "threshold": 2.0, "msg": "Peso en caida libre"},
}


def get_score():
    try:
        req = urllib.request.Request(DASHBOARD + "/api/score")
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return None


def send_email(subject, message):
    if not RESEND_API_KEY:
        # Falta de llave es un FALLO, no un "saltado" silencioso: con
        # {"skipped"} quien llamaba daba el envio por bueno.
        return {"error": "RESEND_API_KEY no esta configurada: no se mando nada"}
    if not ALERT_TO:
        return {"error": "ALERT_TO no esta configurada en Vercel: no hay a quien mandar"}
    payload = json.dumps({
        "from": ALERT_FROM,
        "to": [ALERT_TO],
        "subject": subject,
        "text": message,
    }).encode()
    req = urllib.request.Request(
        RESEND_URL,
        data=payload,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + RESEND_API_KEY,
                 # Sin User-Agent, urllib se anuncia como "Python-urllib/3.12" y
                 # el Cloudflare de Resend corta con 403 "error code: 1010"
                 # antes de que Resend vea la peticion. Medido el 1-ene-2027.
                 "User-Agent": "fantasma-observatorio/1.0",
                 "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        # El motivo va en el cuerpo, no en el codigo: un 403 a secas no
        # distingue entre llave mala y bloqueo de Cloudflare.
        try:
            detalle = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            detalle = ""
        return {"error": "HTTP %s: %s" % (e.code, detalle or e.reason)}
    except Exception as e:
        return {"error": str(e)}


def send_telegram(text):
    if not BOT_TOKEN:
        return {"skipped": "TELEGRAM_BOT_TOKEN no configurado"}
    try:
        payload = json.dumps({
            "chat_id": CHAT_ID,
            "text": text,
            "parse_mode": "Markdown",
            "disable_web_page_preview": True
        }).encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return {"error": str(e)}


def check_critical_signals(data):
    alerts = []
    all_signals = []
    for mod in data.get("modules", {}).values():
        all_signals.extend(mod.get("signals", []))
    for sig_name, config in CRITICAL_THRESHOLDS.items():
        for s in all_signals:
            if s.get("signal") == sig_name:
                val = s.get(config["field"])
                if val is not None and val > config["threshold"]:
                    alerts.append({"signal": sig_name, "value": val,
                                   "threshold": config["threshold"], "msg": config["msg"]})
    return alerts


def level_emoji(score):
    if score >= 60: return "🔴"
    if score >= 40: return "🟡"
    return "🟢"


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()

        data = get_score()
        results = {"timestamp": datetime.utcnow().isoformat()}

        if not data:
            results["error"] = "Could not fetch score"
            self.wfile.write(json.dumps(results).encode())
            return

        score = data.get("total_score", 0)
        level = data.get("alert_level", "?")
        action = data.get("recommended_action", "")
        em = level_emoji(score)
        today = datetime.utcnow().strftime("%d/%m/%Y")

        # Active signals
        active = data.get("active_details", [])
        active_names = [s.get("signal", "?") for s in active]

        # Dias en rojo
        dr = data.get("dias_rojo", {}).get("summary", {})
        red_count = dr.get("currently_red", 0)
        red_total = dr.get("total_monitored", 0)

        # Se calcula antes que el correo: de esto depende si el correo sale.
        critical = check_critical_signals(data)

        # --- EMAIL: SOLO CUANDO HAY ALGO QUE DECIR ---------------------------
        # El resumen diario del Observatorio dejo de mandarse por correo el
        # 31-dic-2026, por decision de Rolo: ese lugar lo toma ahora el correo
        # del Mini (mini_alert.py, 16:40). Lo que NO se apago es la alarma:
        # si el score sube a amarillo o rojo, o si se dispara una senal
        # critica (VIX>35, peso cayendo >2% en el dia, Brent>110), el correo
        # sale igual que siempre. La red de seguridad se queda; el ruido
        # diario del "todo bien" es el que se va.
        # El Telegram NO se toco: sigue llegando diario.
        if score >= 40 or critical:
            if score >= 60:
                email_subj = f"🚨 FANTASMA {score}/100 — {level} — ACCION REQUERIDA"
            elif score >= 40:
                email_subj = f"⚠️ FANTASMA {score}/100 — {level}"
            else:
                # Score bajo pero con senal critica: el score no lo refleja y
                # por eso se avisa, diciendo cual se disparo.
                email_subj = f"🚨 FANTASMA — senal critica (score {score}/100)"

            cuerpo = [f"{em} Score: {score}/100 — {level}"]
            for c in critical:
                cuerpo.append(f"⚠️ {c['signal']}: {c['value']} — {c['msg']}")
            cuerpo.append(DASHBOARD)
            # Solo se declara enviado si Resend devolvio el id del mensaje.
            # Antes se escribia "enviado" sin mirar la respuesta, que es como
            # este archivo paso meses sin entregar una alarma sin avisar.
            r_mail = send_email(email_subj, "\n".join(cuerpo))
            if r_mail.get("id"):
                results["email"] = "enviado"
                results["email_id"] = r_mail["id"]
            else:
                results["email"] = "FALLO"
                results["email_detalle"] = r_mail.get("error") or str(r_mail)[:200]
        else:
            results["email"] = "omitido: score bajo y sin senales criticas"

        # --- TELEGRAM: score + senales activas + link ---
        tg_lines = [f"{em} *FANTASMA* — {today}",
                    f"Score: *{score}/100* — {level}",
                    f"Accion: {action}"]

        if active_names:
            tg_lines.append(f"Senales: {', '.join(active_names)}")

        tg_lines.append(f"Dias rojo: {red_count}/{red_total}")
        tg_lines.append(f"[Ver dashboard]({DASHBOARD})")

        # Si hay criticas, agregar alerta (ya se calcularon arriba)
        if critical:
            tg_lines.insert(1, "🚨 *ALERTA CRITICA*")
            for c in critical:
                tg_lines.append(f"⚠️ {c['signal']}: {c['value']} — {c['msg']}")

        send_telegram("\n".join(tg_lines))

        results["done"] = True
        results["score"] = score
        self.wfile.write(json.dumps(results, ensure_ascii=False).encode())
