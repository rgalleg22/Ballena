import os

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, send_from_directory

# Lee las variables del archivo .env (en la misma carpeta que app.py)
load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL_BALLENA")
SUPABASE_KEY = os.getenv("SUPABASE_SECRET_KEY_BALLENA")
TABLA = "dolar_observado"

if not SUPABASE_URL or not SUPABASE_KEY:
    raise SystemExit(
        "Faltan SUPABASE_URL_BALLENA o SUPABASE_SECRET_KEY_BALLENA en el archivo .env"
    )

app = Flask(__name__, static_folder="static")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


@app.route("/")
def inicio():
    """Entrega el cotizador (index.html de la raíz del proyecto)."""
    if os.path.exists(os.path.join(BASE_DIR, "index.html")):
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


if __name__ == "__main__":
    app.run(debug=True, port=5000)
