import os
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, send_from_directory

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

if not SUPABASE_URL or not SUPABASE_KEY:
    raise SystemExit(
        "Faltan SUPABASE_URL_BALLENA o SUPABASE_SECRET_KEY_BALLENA en el archivo .env "
        f"({ENV_FILE})"
    )

app = Flask(__name__, static_folder="static")


@app.route("/")
def inicio():
    """Entrega el cotizador (index.html de la raíz del proyecto)."""
    if (BASE_DIR / "index.html").is_file():
        return send_from_directory(BASE_DIR, "index.html")
    # Respaldo: la vista de calendario que vive en static/
    return send_from_directory(app.static_folder, "index.html")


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
            f"{SUPABASE_URL}/rest/v1/{TABLA_CAMPANA}",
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


if __name__ == "__main__":
    # host=127.0.0.1 evita exponer el servidor a la red local.
    app.run(host="127.0.0.1", debug=True, port=5000)
