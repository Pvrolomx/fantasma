"""
FANTASMA MINI - correo diario

Cron de Vercel: "40 22 * * *" (UTC) = 16:40 hora de Mexico, diez minutos
despues de que el recolector del Pi guarda el corte del dia. Por eso este
correo trae el cierre y el FIX de HOY y no los de ayer.

EL ASUNTO LLEVA LAS CIFRAS. La idea es no tener que abrir nada:
    Mini 31-dic | carry 2.00 / 4.75 | FIX 19.8885 (+0.19%)

SI EL RECOLECTOR NO DEJO CORTE HOY, ESTE CORREO LO DICE en vez de callarse o
de mandar los numeros de ayer como si fueran de hoy. Un tablero que se queda
mudo cuando falla no sirve de vigia.
"""
from http.server import BaseHTTPRequestHandler
from datetime import datetime, timedelta, timezone
import json
import os
import urllib.request
import urllib.error

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_URL = "https://api.resend.com/emails"
# Sale de Vercel, no del codigo: este repo es PUBLICO. Cae en ALERT_TO para
# no tener que poner la misma direccion dos veces.
ALERT_TO = os.environ.get("MINI_ALERT_TO") or os.environ.get("ALERT_TO", "")
ALERT_FROM = "FANTASMA Mini <info@expatadvisormx.com>"
PAGINA = "https://fantasma.duendes.app/mini"
ORIGEN = "https://fantasma.duendes.app/api/mini?dias=3"

MESES = ["ene", "feb", "mar", "abr", "may", "jun",
         "jul", "ago", "sep", "oct", "nov", "dic"]


def hoy_mx():
    # Mexico se quedo en UTC-6 todo el ano desde 2022: no hay horario de verano
    # que corregir, asi que basta restar 6 horas.
    return (datetime.now(timezone.utc) - timedelta(hours=6)).strftime("%Y-%m-%d")


def dia_corto(f):
    try:
        a, m, d = f.split("-")
        return "%d-%s" % (int(d), MESES[int(m) - 1])
    except Exception:
        return f


def traer():
    req = urllib.request.Request(ORIGEN, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.loads(r.read().decode())


def send_email(subject, texto, html):
    # Falta de llave es un FALLO, no un "saltado" silencioso. La version
    # anterior devolvia {"skipped": ...} y quien llamaba solo miraba si venia
    # la palabra "error": daba el envio por bueno y reportaba ok sin haber
    # mandado nada. Asi se dijo "envio: ok" el 31-dic mientras el correo no
    # salia. Ver [[regla-cero-fabricado-por-error-silenciado]].
    if not RESEND_API_KEY:
        return {"error": "RESEND_API_KEY no esta configurada en este proyecto "
                         "de Vercel: no se mando nada"}
    if not ALERT_TO:
        return {"error": "ALERT_TO no esta configurada en Vercel: no hay a quien mandar"}
    payload = json.dumps({
        "from": ALERT_FROM,
        "to": [ALERT_TO],
        "subject": subject,
        "text": texto,
        "html": html,
    }).encode()
    req = urllib.request.Request(
        RESEND_URL, data=payload,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + RESEND_API_KEY,
                 # Sin esto, urllib se anuncia como "Python-urllib/3.12" y el
                 # Cloudflare que protege a Resend corta la peticion con un 403
                 # "error code: 1010" (firma del cliente), antes de que Resend
                 # la vea. La llave y el dominio no tienen nada que ver.
                 "User-Agent": "fantasma-mini/1.0",
                 "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        # Resend explica el motivo en el CUERPO de la respuesta. Sin leerlo, un
        # 403 solo dice "Forbidden" y hay que adivinar entre dominio no
        # verificado, llave restringida a otro dominio o permiso insuficiente.
        try:
            detalle = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            detalle = ""
        return {"error": "HTTP %s: %s" % (e.code, detalle or e.reason)}
    except Exception as e:
        return {"error": str(e)}


def delta(hoy, ayer, dec=2, pct=False):
    """El cambio contra el corte anterior. Sin corte anterior, no se inventa."""
    if hoy is None or ayer is None:
        return ""
    try:
        d = float(hoy) - float(ayer)
    except (TypeError, ValueError):
        return ""
    if abs(d) < 10 ** (-dec) / 2:
        return "="
    if pct and float(ayer):
        return "%+.2f%%" % (d / float(ayer) * 100)
    return "%+.*f" % (dec, d)


# El ultimo campo dice QUE SIGNIFICA que el numero suba, no si subio:
#   +1  subir es buena noticia para el peso
#   -1  subir es mala noticia
#    0  ni una cosa ni otra (decision de politica monetaria)
# Sin esto el color miente: un FIX al alza es el peso debilitandose, y pintarlo
# de verde por el solo hecho de subir dice justo lo contrario de lo que pasa.
FILAS = [
    ("Carry MX-US",  "carry_mx_us",    2, " pts", False, +1),
    ("Carry MX-JPY", "carry_mx_jpy",   2, " pts", False, +1),
    ("FIX",          "fix",            4, "",     True,  -1),
    ("Banxico",      "banxico_target", 2, "%",    False,  0),
    ("Fed techo",    "fed_upper",      2, "%",    False,  0),
    ("BoJ",          "boj_rate",       2, "%",    False, -1),
    ("VIX",          "vix",            2, "",     False, -1),
]


def arma(u, prev):
    f = u.get("fecha")
    series = (u.get("payload") or {}).get("series", {})

    lineas, celdas = [], []
    for etiqueta, campo, dec, suf, pct, sentido in FILAS:
        v = u.get(campo)
        if v is None:
            txt, d = "sin dato", ""
        else:
            txt = ("%.*f" % (dec, float(v))) + suf
            d = delta(v, (prev or {}).get(campo), dec, pct)
        lineas.append("  %-14s %12s  %s" % (etiqueta, txt, d))
        celdas.append((etiqueta, txt, d, sentido))

    # HYG/LQD se calcula, no viene como columna
    r_hoy = r_ayer = None
    if u.get("hyg") and u.get("lqd"):
        r_hoy = u["hyg"] / u["lqd"]
    if prev and prev.get("hyg") and prev.get("lqd"):
        r_ayer = prev["hyg"] / prev["lqd"]
    r_txt = "%.4f" % r_hoy if r_hoy else "sin dato"
    r_d = delta(r_hoy, r_ayer, 4)
    lineas.append("  %-14s %12s  %s" % ("HYG/LQD", r_txt, r_d))
    # Que la razon CAIGA es la mala noticia: es el credito apretandose.
    celdas.append(("HYG/LQD", r_txt, r_d, +1))

    # Que tan fresco viene cada dato: lo que el tablero no debe esconder
    notas = []
    if u.get("repite_cierre_de"):
        notas.append("No hubo mercado: el FIX repite el cierre del %s."
                     % u["repite_cierre_de"])
    viejos = []
    for k in ("vix", "us10y", "brent", "hyg"):
        fd = (series.get(k) or {}).get("fecha_dato")
        if fd and fd < f:
            dias = (datetime.strptime(f, "%Y-%m-%d")
                    - datetime.strptime(fd, "%Y-%m-%d")).days
            if dias >= 2:
                viejos.append("%s es del %s (%dd)" % (k.upper(), fd, dias))
    if viejos:
        notas.append("Con rezago: " + "; ".join(viejos) + ".")

    # --- asunto: que se entienda sin abrir
    cu = u.get("carry_mx_us")
    cj = u.get("carry_mx_jpy")
    fix = u.get("fix")
    partes = ["Mini " + dia_corto(f)]
    if cu is not None and cj is not None:
        partes.append("carry %.2f / %.2f" % (cu, cj))
    if fix is not None:
        dfix = delta(fix, (prev or {}).get("fix"), 4, True)
        partes.append("FIX %.4f%s" % (fix, (" " + dfix) if dfix and dfix != "=" else ""))
    asunto = " | ".join(partes)

    texto = "\n".join(
        ["FANTASMA MINI - corte del " + f, ""]
        + lineas
        + ([""] + ["  " + x for x in notas] if notas else [])
        + ["", "  (la columna de la derecha es el cambio contra el corte anterior)",
           "", PAGINA])

    def tr(e, v, d, sentido):
        # Verde y rojo dicen si la noticia es buena o mala, NO si el numero
        # subio o bajo. Un FIX al alza va en rojo aunque el signo sea +.
        color = "#8b949e"
        if sentido and d and d != "=":
            sube = d.startswith("+")
            bueno = (sube and sentido > 0) or (not sube and sentido < 0)
            color = "#3fb950" if bueno else "#f85149"
        return ('<tr><td style="padding:7px 14px 7px 0;color:#8b949e">%s</td>'
                '<td style="padding:7px 14px 7px 0;text-align:right;'
                'font-weight:600;font-size:16px">%s</td>'
                '<td style="padding:7px 0;text-align:right;color:%s">%s</td></tr>'
                % (e, v, color, d))

    html = (
        '<div style="font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;'
        'max-width:460px">'
        '<div style="font-size:13px;color:#8b949e;margin-bottom:10px">'
        'FANTASMA MINI &middot; corte del ' + f + '</div>'
        '<table style="border-collapse:collapse;font-variant-numeric:tabular-nums">'
        + "".join(tr(*c) for c in celdas) +
        '</table>'
        + ('<div style="margin-top:14px;font-size:12px;color:#d29922">'
           + "<br>".join(notas) + '</div>' if notas else '')
        + '<div style="margin-top:12px;font-size:11px;color:#8b949e">'
          'La columna de la derecha es el cambio contra el corte anterior.</div>'
        '<div style="margin-top:16px">'
        '<a href="' + PAGINA + '" style="color:#4d7fc4;font-size:13px">'
        'Ver el tablero</a></div></div>')

    return asunto, texto, html


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        salida = {"cuando": datetime.now(timezone.utc).isoformat()}
        try:
            j = traer()
            filas = j.get("historial") or []

            if not filas:
                asunto = "Mini: la tabla no trae ningun corte"
                cuerpo = ("El endpoint respondio pero la tabla salio vacia.\n"
                          "Revisar el log del recolector en el Pi:\n"
                          "  data/mini/cron_mini.log\n\n" + PAGINA)
                send_email(asunto, cuerpo, "<pre>" + cuerpo + "</pre>")
                salida["aviso"] = "tabla vacia"
            else:
                u = filas[-1]
                prev = filas[-2] if len(filas) > 1 else None
                asunto, texto, html = arma(u, prev)

                # Si el corte no es de hoy, el recolector no corrio: se dice.
                h = hoy_mx()
                if u.get("fecha") != h:
                    asunto = "[sin corte de hoy] " + asunto
                    aviso = ("OJO: hoy es %s y el ultimo corte es del %s. "
                             "El recolector no corrio o fallo; abajo van los "
                             "numeros de ese corte, no los de hoy.\n"
                             % (h, u.get("fecha")))
                    texto = aviso + "\n" + texto
                    html = ('<div style="color:#d29922;font-size:13px;'
                            'margin-bottom:12px">' + aviso + '</div>') + html
                    salida["aviso"] = "el corte no es de hoy"

                r = send_email(asunto, texto, html)
                salida["asunto"] = asunto
                # Solo se declara enviado si Resend devolvio el id del mensaje.
                # Cualquier otra respuesta es un fallo, se llame como se llame:
                # no se vuelve a decir ok sin prueba de que salio.
                if r.get("id"):
                    salida["envio"] = "ok"
                    salida["id_resend"] = r["id"]
                else:
                    salida["envio"] = "FALLO"
                    salida["detalle"] = r.get("error") or ("respuesta inesperada "
                                                           "de Resend: " + str(r)[:200])

            # Un envio fallido tiene que verse como fallo tambien en el panel de
            # Vercel. Con 200 el cron quedaba registrado como exitoso aunque no
            # hubiera salido ningun correo.
            codigo = 500 if salida.get("envio") == "FALLO" else 200
        except Exception as e:
            salida["error"] = str(e)
            codigo = 500

        b = json.dumps(salida, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
