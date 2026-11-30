import json
import os
import re
from datetime import datetime
from functools import wraps
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

BASE_DIR = Path(__file__).resolve().parent

# Lee el .env que está junto a app.py, sin importar desde dónde se ejecute
# (doble clic, tarea programada, otra carpeta, etc.).
ENV_FILE = BASE_DIR / ".env"
if ENV_FILE.is_file():
    load_dotenv(dotenv_path=ENV_FILE, override=False)
else:
    # Respaldo: busca un .env en el directorio actual
    load_dotenv(override=False)


def leer_var(nombre):
    """Devuelve la variable limpia (sin espacios ni comillas accidentales)."""
    valor = (os.getenv(nombre) or "").strip().strip('"').strip("'")
    return valor or None


SUPABASE_URL = leer_var("SUPABASE_URL_BALLENA")
SUPABASE_KEY = leer_var("SUPABASE_SECRET_KEY_BALLENA")
SUPABASE_PUBLIC_KEY = leer_var("SUPABASE_PUBLISHABLE_KEY_BALLENA")
TABLA = "dolar_observado"
TABLA_CAMPANA = "campaign"

# Columnas que necesita la página para calcular el Price.
CAMPOS_CAMPANA_PUBLICOS = ",".join(
    [
        "date",
        "service",
        "origin",
        "destination",
        "incoterms",
        "cargo_type",
        "transit_time",
        "aol",
        "aod",
        "via",
        "service_1",
        "kgs_total",
        "rate_cost",
        "profit",
        "rate_kgvol",
        "handling",
        "forwarding_fee",
        "sed",
        "remark",
        "desconsolidation",
        "awb",
    ]
)

# Definición de campos editables: (nombre, tipo, obligatorio)
CAMPOS_CAMPANA = [
    ("date", "fecha", True),
    ("service", "texto", True),
    ("origin", "texto", True),
    ("destination", "texto", False),
    ("incoterms", "texto", False),
    ("cargo_type", "texto", False),
    ("transit_time", "entero", False),
    ("aol", "texto", False),
    ("aod", "texto", False),
    ("via", "texto", False),
    ("service_1", "texto", False),
    ("kgs_total", "entero", True),
    ("rate_cost", "decimal", True),
    ("profit", "entero", True),
    ("rate_kgvol", "decimal", False),
    ("handling", "entero", False),
    ("forwarding_fee", "entero", False),
    ("sed", "entero", False),
    ("remark", "texto", False),
    ("desconsolidation", "entero", False),
    ("awb", "entero", False),
]

# Campos que identifican una fila (la tabla no tiene clave primaria propia).
CAMPOS_CLAVE = ("date", "service", "origin")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise SystemExit(
        "Faltan SUPABASE_URL_BALLENA o SUPABASE_SECRET_KEY_BALLENA en el archivo .env "
        f"({ENV_FILE})"
    )

app = Flask(__name__, static_folder="static")


@app.errorhandler(Exception)
def manejar_error(e):
    """Devuelve JSON también en los errores, para que el panel los muestre."""
    if isinstance(e, HTTPException):
        return e
    return jsonify({"error": "Error interno del servidor.", "detalle": str(e)}), 500


# ---------------------------------------------------------------------------
# Utilidades Supabase
# ---------------------------------------------------------------------------
def cabeceras(extra=None):
    cabeceras_ = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}
    if extra:
        cabeceras_.update(extra)
    return cabeceras_


def url_campana():
    return f"{SUPABASE_URL}/rest/v1/{TABLA_CAMPANA}"


def leer_campanas():
    resp = requests.get(
        url_campana(),
        headers=cabeceras(),
        params={"select": "*", "order": "date.desc"},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def filtro_clave(clave):
    return {
        "date": f"eq.{clave['date']}",
        "service": f"eq.{clave['service']}",
        "origin": f"eq.{clave['origin']}",
    }


def buscar_por_clave(clave):
    resp = requests.get(
        url_campana(),
        headers=cabeceras(),
        params={"select": "*", **filtro_clave(clave)},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def mensaje_error(resp):
    """Extrae el mensaje legible de una respuesta de error de Supabase."""
    try:
        datos = resp.json()
    except ValueError:
        return resp.text[:300]
    if isinstance(datos, dict):
        return datos.get("message") or datos.get("error") or str(datos)[:300]
    return resp.text[:300]


# ---------------------------------------------------------------------------
# Validación
# ---------------------------------------------------------------------------
def normalizar_fecha(valor):
    texto = str(valor or "").strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(texto, formato).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return None


def limpiar_texto(valor, maximo=120):
    return " ".join(str(valor or "").split())[:maximo]


def a_numero(valor):
    """Convierte a número respetando el punto decimal y la coma decimal.

    Acepta 2.1 · 2,1 · 1.200,50 · 1,200.50 · "USD 2,10".
    """
    if isinstance(valor, (int, float)):
        return float(valor)

    texto = str(valor or "").strip().replace(" ", "").replace("$", "").replace("USD", "")
    if not texto:
        return None

    tiene_coma = "," in texto
    tiene_punto = "." in texto

    if tiene_coma and tiene_punto:
        # El separador que aparece más a la derecha es el decimal.
        if texto.rfind(",") > texto.rfind("."):
            texto = texto.replace(".", "").replace(",", ".")
        else:
            texto = texto.replace(",", "")
    elif tiene_coma:
        # En formato español la coma es decimal.
        texto = texto.replace(",", ".")

    try:
        return float(texto)
    except ValueError:
        return None


def normalizar_campana(datos):
    """Devuelve (registro, errores) listo para enviar a Supabase."""
    registro = {}
    errores = []

    for nombre, tipo, obligatorio in CAMPOS_CAMPANA:
        crudo = datos.get(nombre)

        if tipo == "fecha":
            fecha = normalizar_fecha(crudo)
            if fecha is None:
                errores.append("La fecha es obligatoria y debe ser dd/mm/aaaa.")
            else:
                registro[nombre] = fecha
            continue

        if tipo == "texto":
            texto = limpiar_texto(crudo)
            if obligatorio and not texto:
                errores.append(f"El campo «{nombre}» es obligatorio.")
            registro[nombre] = texto
            continue

        numero = a_numero(crudo)
        if numero is None:
            if obligatorio:
                errores.append(f"El campo «{nombre}» debe ser un número.")
            numero = 0
        if numero < 0:
            errores.append(f"El campo «{nombre}» no puede ser negativo.")
            numero = 0

        if tipo == "entero":
            numero = int(round(numero))

        registro[nombre] = numero

    if registro.get("kgs_total", 0) <= 0:
        errores.append("Los kg máximos de la campaña deben ser mayores que 0.")
    if registro.get("rate_cost", 0) <= 0:
        errores.append("El costo por kg (rate_cost) debe ser mayor que 0.")

    # Tarifa kg/vol de referencia: se calcula si no viene informada.
    if not registro.get("rate_kgvol"):
        kg = registro.get("kgs_total") or 0
        if kg > 0:
            registro["rate_kgvol"] = round(
                registro.get("rate_cost", 0) + registro.get("profit", 0) / kg, 4
            )

    return registro, errores


def clave_de(registro):
    return {campo: registro.get(campo) for campo in CAMPOS_CLAVE}


# ---------------------------------------------------------------------------
# Copia local que usa el cotizador cuando no hay datos en vivo
# ---------------------------------------------------------------------------
def guardar_copia_local(filas):
    contenido = (
        "// Copia local de la tabla campaign para el cotizador.\n"
        f"// Generada automáticamente por el panel de administración el "
        f"{datetime.now().strftime('%d/%m/%Y %H:%M')}.\n"
        "// No editar a mano: se regenera al guardar una campaña.\n"
        "window.CAMPANAS_LOCALES = "
        + json.dumps(filas, ensure_ascii=False, indent=2)
        + ";\n"
    )
    destino = BASE_DIR / "campaign_local.js"
    temporal = BASE_DIR / "campaign_local.js.tmp"
    temporal.write_text(contenido, encoding="utf-8")
    temporal.replace(destino)


# ---------------------------------------------------------------------------
# Protección: la API de administración solo responde en este equipo
# ---------------------------------------------------------------------------
def solo_local(funcion):
    @wraps(funcion)
    def envoltura(*args, **kwargs):
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return jsonify({"error": "Esta API solo responde en este equipo."}), 403
        host = (request.headers.get("Host") or "").split(":")[0].strip().lower()
        if host not in ("127.0.0.1", "localhost"):
            return jsonify({"error": "Host no permitido."}), 403
        origen = (request.headers.get("Origin") or "").strip()
        if origen and not re.match(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", origen):
            return jsonify({"error": "Origen no permitido."}), 403
        return funcion(*args, **kwargs)

    return envoltura


# ---------------------------------------------------------------------------
# Páginas
# ---------------------------------------------------------------------------
@app.route("/")
def inicio():
    """Entrega el cotizador (index.html de la raíz del proyecto)."""
    if (BASE_DIR / "index.html").is_file():
        return send_from_directory(BASE_DIR, "index.html")
    # Respaldo: la vista de calendario que vive en static/
    return send_from_directory(app.static_folder, "index.html")


@app.route("/admin")
def panel_admin():
    """Panel de administración de campañas (solo uso local)."""
    return send_from_directory(BASE_DIR, "admin.html")


# ---------------------------------------------------------------------------
# API pública (lectura)
# ---------------------------------------------------------------------------
@app.route("/api/dolar")
def api_dolar():
    """Consulta Supabase desde el servidor y devuelve fecha y valor."""
    try:
        resp = requests.get(
            f"{SUPABASE_URL}/rest/v1/{TABLA}",
            headers={"apikey": SUPABASE_KEY},
            params={"select": "fecha,valor", "order": "fecha.asc"},
            timeout=15,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"No se pudo conectar a Supabase: {e}"}), 502

    if resp.status_code != 200:
        return jsonify({"error": resp.text}), resp.status_code

    return jsonify(resp.json())


@app.route("/api/campaign")
def api_campaign():
    """Campañas vigentes (tarifas y cargos) desde la tabla campaign."""
    try:
        resp = requests.get(
            url_campana(),
            headers={"apikey": SUPABASE_KEY},
            params={"select": CAMPOS_CAMPANA_PUBLICOS, "order": "date.desc"},
            timeout=15,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"No se pudo conectar a Supabase: {e}"}), 502

    if resp.status_code != 200:
        return jsonify({"error": resp.text}), resp.status_code

    return jsonify(resp.json())


@app.route("/api/config")
def api_config():
    """Datos de conexión para páginas que se sirven desde el servidor.

    Solo expone la URL y la clave publicable (nunca la secreta).
    """
    return jsonify(
        {
            "url": SUPABASE_URL,
            "publishable_key": SUPABASE_PUBLIC_KEY,
        }
    )


@app.route("/api/salud")
def api_salud():
    """Diagnóstico rápido: indica qué tabla responde y con qué clave."""
    resultado = {"url": SUPABASE_URL, "env_file": str(ENV_FILE), "tablas": {}}

    for tabla, campos in (
        (TABLA, "fecha,valor"),
        (TABLA_CAMPANA, CAMPOS_CAMPANA_PUBLICOS),
    ):
        try:
            resp = requests.get(
                f"{SUPABASE_URL}/rest/v1/{tabla}",
                headers={"apikey": SUPABASE_KEY},
                params={"select": campos, "limit": 1},
                timeout=15,
            )
            resultado["tablas"][tabla] = {
                "status": resp.status_code,
                "ok": resp.status_code == 200,
                "detalle": None if resp.status_code == 200 else resp.text[:300],
            }
        except requests.RequestException as e:
            resultado["tablas"][tabla] = {"ok": False, "detalle": str(e)}

    return jsonify(resultado)


# ---------------------------------------------------------------------------
# API de administración (crear / editar / eliminar)
# ---------------------------------------------------------------------------
@app.route("/api/admin/campaign", methods=["GET"])
@solo_local
def admin_listar():
    try:
        filas = leer_campanas()
    except requests.RequestException as e:
        return jsonify({"error": f"No se pudo conectar a Supabase: {e}"}), 502
    return jsonify({"filas": filas})


@app.route("/api/admin/campaign", methods=["POST"])
@solo_local
def admin_crear():
    if not request.is_json:
        return jsonify({"error": "Se esperaba JSON."}), 415

    datos, errores = normalizar_campana(request.get_json(silent=True) or {})
    if errores:
        return jsonify({"error": "Revisa los datos.", "detalles": errores}), 400

    clave = clave_de(datos)
    try:
        if buscar_por_clave(clave):
            return (
                jsonify(
                    {
                        "error": "Ya existe una campaña con esa fecha, servicio y origen.",
                        "detalles": [f"{clave['date']} · {clave['service']} · {clave['origin']}"],
                    }
                ),
                409,
            )

        resp = requests.post(
            url_campana(),
            headers=cabeceras({"Prefer": "return=representation"}),
            json=datos,
            timeout=20,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"No se pudo conectar a Supabase: {e}"}), 502

    if resp.status_code not in (200, 201):
        return jsonify({"error": mensaje_error(resp)}), resp.status_code

    filas = leer_campanas()
    guardar_copia_local(filas)
    return jsonify({"mensaje": "Campaña creada.", "filas": filas}), 201


@app.route("/api/admin/campaign", methods=["PATCH"])
@solo_local
def admin_editar():
    if not request.is_json:
        return jsonify({"error": "Se esperaba JSON."}), 415

    cuerpo = request.get_json(silent=True) or {}
    clave_original = cuerpo.get("clave") or {}
    clave_original = {campo: limpiar_texto(clave_original.get(campo)) for campo in CAMPOS_CLAVE}
    if not all(clave_original.values()):
        return jsonify({"error": "Falta la clave de la campaña a editar."}), 400

    datos, errores = normalizar_campana(cuerpo.get("datos") or {})
    if errores:
        return jsonify({"error": "Revisa los datos.", "detalles": errores}), 400

    try:
        actuales = buscar_por_clave(clave_original)
        if len(actuales) != 1:
            return (
                jsonify(
                    {
                        "error": "No se pudo identificar la campaña original (¿hay filas duplicadas?).",
                        "detalles": [f"Coincidencias: {len(actuales)}"],
                    }
                ),
                409,
            )

        clave_nueva = clave_de(datos)
        if clave_nueva != clave_original:
            if buscar_por_clave(clave_nueva):
                return (
                    jsonify(
                        {
                            "error": "Ya existe otra campaña con la nueva fecha, servicio y origen.",
                        }
                    ),
                    409,
                )

        resp = requests.patch(
            url_campana(),
            headers=cabeceras({"Prefer": "return=representation"}),
            params=filtro_clave(clave_original),
            json=datos,
            timeout=20,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"No se pudo conectar a Supabase: {e}"}), 502

    if resp.status_code not in (200, 204):
        return jsonify({"error": mensaje_error(resp)}), resp.status_code

    filas = leer_campanas()
    guardar_copia_local(filas)
    return jsonify({"mensaje": "Campaña actualizada.", "filas": filas})


@app.route("/api/admin/campaign", methods=["DELETE"])
@solo_local
def admin_eliminar():
    if not request.is_json:
        return jsonify({"error": "Se esperaba JSON."}), 415

    cuerpo = request.get_json(silent=True) or {}
    clave = cuerpo.get("clave") or {}
    clave = {campo: limpiar_texto(clave.get(campo)) for campo in CAMPOS_CLAVE}
    if not all(clave.values()):
        return jsonify({"error": "Falta la clave de la campaña a eliminar."}), 400

    try:
        actuales = buscar_por_clave(clave)
        if len(actuales) != 1:
            return (
                jsonify(
                    {
                        "error": "No se pudo identificar la campaña a eliminar (¿hay filas duplicadas?).",
                        "detalles": [f"Coincidencias: {len(actuales)}"],
                    }
                ),
                409,
            )

        resp = requests.delete(
            url_campana(),
            headers=cabeceras({"Prefer": "return=representation"}),
            params=filtro_clave(clave),
            timeout=20,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"No se pudo conectar a Supabase: {e}"}), 502

    if resp.status_code not in (200, 204):
        return jsonify({"error": mensaje_error(resp)}), resp.status_code

    filas = leer_campanas()
    guardar_copia_local(filas)
    return jsonify({"mensaje": "Campaña eliminada.", "filas": filas})


if __name__ == "__main__":
    # host=127.0.0.1: el servidor solo escucha en este equipo.
    # debug=False: se desactiva el depurador interactivo (seguridad).
    app.run(host="127.0.0.1", debug=False, port=5000)
