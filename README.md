# Buscador de SKUs

1. Deja en esta carpeta: `app.py`, `matcher.py`, `requirements.txt` y tu catálogo como `catalogo.csv` (o .xlsx).
2. Crea `.streamlit/secrets.toml`:
       ANTHROPIC_API_KEY = "tu-key"
       APP_PASSWORD = "una-contraseña"   # opcional
3. `pip install -r requirements.txt` y `streamlit run app.py`
4. Para compartir: sube la carpeta a un repo PRIVADO de GitHub, conéctalo en share.streamlit.io
   y pega los secrets en Settings > Secrets.
