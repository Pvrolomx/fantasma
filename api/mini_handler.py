"""
FANTASMA MINI - endpoint de lectura para /api/mini

Sirve el historial de la tabla mini_daily.

POR QUE EXISTE ESTE ARCHIVO Y NO SE LEE SUPABASE DESDE EL NAVEGADOR:
    La pagina del Mini es estatica y publica. Si leyera Supabase directo,
    tendria que cargar una llave en el JavaScript, a la vista de cualquiera.
    La unica llave que hay en el Pi es la SECRETA (sb_secret_..., salta RLS):
    esa no puede salir del servidor jamas. Asi que la consulta se hace aqui,
    del lado del servidor, con SUPABASE_KEY de variable de entorno -el mismo
    patron que ya usa history.py para el Observatorio- y la pagina solo ve
    el JSON del resultado.

SOLO LEE. No escribe, no borra, no acepta parametros que toquen la tabla.
"""
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import json
import os
import urllib.request
import urllib.error

SUPABASE_URL = os.getenv("SUPABASE_URL", "https://pwsrjmhmxqfxmcadhjtz.supabase.co").strip()
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()

# Columnas que la pagina usa. Se piden por nombre a proposito: asi, si manana
# se le agrega una columna a la tabla, no se filtra sola hacia afuera.
COLUMNAS = (
    "fecha,fix,fix_fecha_dato,banxico_target,fed_upper,boj_rate,"
    "carry_mx_us,carry_mx_jpy,vix,us10y,sofr,brent,cobre,usdchf,hyg,lqd,"
    "cftc_mxn_neto,es_dia_habil_mx,repite_cierre_de,payload"
)

TOPE_DIAS = 400


def _traer(dias):
    if not SUPABASE_KEY:
        raise RuntimeError(
            "falta SUPABASE_KEY en el entorno: sin ella no se puede leer la tabla"
        )

    url = (
        f"{SUPABASE_URL}/rest/v1/mini_daily"
        f"?select={COLUMNAS}&order=fecha.desc&limit={dias}"
    )
    req = urllib.request.Request(
        url,
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        filas = json.load(r)

    # Supabase devuelve lo mas nuevo primero; la pagina las quiere en orden.
    filas.reverse()
    return filas


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            qs = parse_qs(urlparse(self.path).query)
            try:
                dias = int(qs.get("dias", qs.get("days", [90]))[0])
            except (ValueError, TypeError):
                dias = 90
            dias = max(1, min(dias, TOPE_DIAS))

            filas = _traer(dias)
            cuerpo = {
                "renglones": len(filas),
                "pedidos": dias,
                "historial": filas,
            }
            codigo = 200

        except urllib.error.HTTPError as e:
            # El cuerpo del error de Supabase puede traer detalle util, pero
            # NUNCA la llave. Se pasa el texto tal cual, que no la incluye.
            detalle = ""
            try:
                detalle = e.read().decode("utf-8", "replace")[:500]
            except Exception:
                pass
            cuerpo = {"error": f"Supabase respondio {e.code}", "detalle": detalle}
            codigo = 502

        except Exception as e:
            cuerpo = {"error": str(e)}
            codigo = 500

        texto = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "public, max-age=300")
        self.send_header("Content-Length", str(len(texto)))
        self.end_headers()
        self.wfile.write(texto)
