import base64
import json
import os
import re

import pandas as pd
import streamlit as st
from anthropic import Anthropic

from matcher import Catalogo
from parser_manual import leer_manual

# ---------------- CONFIGURACIÓN ----------------
ARCHIVO_CATALOGO = "catalogo.csv"   # o catalogo.xlsx (2 columnas: SKU, Nombre; con o sin encabezados)
MODELO = "claude-sonnet-5-5"
# -----------------------------------------------

st.set_page_config(page_title="Buscador de SKUs", page_icon="🔎", layout="wide")


def secreto(nombre):
    try:
        return st.secrets[nombre]
    except Exception:
        return os.environ.get(nombre)


# Contraseña opcional (pon APP_PASSWORD en los secrets para proteger la app)
if secreto("APP_PASSWORD"):
    if st.sidebar.text_input("Contraseña", type="password") != secreto("APP_PASSWORD"):
        st.info("Escribe la contraseña en la barra lateral.")
        st.stop()


@st.cache_resource
def cargar(origen) -> Catalogo:
    if hasattr(origen, "name"):
        nombre = origen.name
    else:
        nombre = str(origen)
    if nombre.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(origen, header=None, dtype=str)
    else:
        df = pd.read_csv(origen, header=None, dtype=str, encoding="utf-8-sig")
    return Catalogo(df)


PROMPT = """Lees pedidos de clientes (texto o capturas de pantalla) de una distribuidora de muestras de tela
y los conviertes en JSON. Responde SOLO con JSON válido, sin texto extra ni ```.

Formato:
{"items":[{"tipo":"memo|binder|dinoc|sku|otro","pattern":"nombre del pattern","numero_pattern":"4 dígitos si aparece",
"todos_los_colores":false,"colores":[{"nombre":"","codigo":""}],"codigos":[],"sku":"","cantidad":""}]}

Reglas:
- "tip cards", "binder cards" o "cards" => tipo "binder" (un item por pattern, sin colores).
- Si piden colores de un pattern (por nombre y/o código) => tipo "memo" (también si dicen "memos" o "samples").
- "3M", "DI-NOC" o códigos como FW-1021, AE-1632, ST-2171MT => tipo "dinoc", con "codigos": ["FW-1021", ...] (sin colores).
- Si el cliente ya escribió el SKU (ej. "Binder Card Abbott (SKU: F6732)", "M3854 402") => tipo "sku", con "sku", "pattern" (el nombre que escribió) y "cantidad" si la hay.
- Cualquier otra cosa => tipo "otro", con el texto completo en "pattern".
- Formatos de código: "Tour 3072-103" = pattern Tour, numero_pattern 3072, color código 103.
  "Melange 3492-803, 804" = dos colores con códigos 803 y 804. "Pool 402" = nombre Pool, código 402.
- Si dicen "all colors", "todos los colores" o similar junto a un pattern (ej. "Alphabet-All Colors"), usa "todos_los_colores": true y "colores": [].
- Si varios patterns comparten la misma lista de colores, repite la lista completa en cada item.
- Respeta la ortografía del cliente tal cual, incluso si parece un error. No corrijas, no traduzcas, no inventes.
- Un item por pattern. Ignora saludos y texto que no sea pedido."""


def leer_pedido(texto: str, imagenes: list) -> list[dict]:
    contenido = []
    for img in imagenes:
        contenido.append({"type": "image", "source": {
            "type": "base64", "media_type": img.type or "image/png",
            "data": base64.b64encode(img.getvalue()).decode()}})
    contenido.append({"type": "text", "text": PROMPT + "\n\nPedido del cliente:\n" + (texto or "(ver imágenes)")})
    r = Anthropic(api_key=secreto("ANTHROPIC_API_KEY")).messages.create(
        model=MODELO, max_tokens=8000, messages=[{"role": "user", "content": contenido}])
    bruto = r.content[0].text
    return json.loads(bruto[bruto.index("{"): bruto.rindex("}") + 1])["items"]


# ----------------------------- INTERFAZ -----------------------------
st.title("🔎 Buscador de SKUs")

with st.sidebar:
    st.header("Catálogo")
    st.caption("Versión 12 · texto libre (Pattern Color)")
    subido = st.file_uploader("Actualizar catálogo (opcional)", type=["csv", "xlsx"])
    cat = cargar(subido if subido else ARCHIVO_CATALOGO)
    sin_col = st.radio("Si el cliente pide un pattern sin colores:",
                       ["Incluir todos sus colores (🟡 por confirmar)", "No incluir (marcar para revisar)"])
    st.caption(f"{len(cat.df):,} productos · {len(cat.patrones)} patterns con memos")
    if cat.sku_sospechosos:
        with st.expander(f"⚠️ {len(cat.sku_sospechosos)} SKUs sospechosos en el catálogo"):
            for sku, n in cat.sku_sospechosos:
                st.write(f"`{sku}` — {n}")

MODO_IA = bool(secreto("ANTHROPIC_API_KEY"))   # sin API key => modo manual (gratis)

col1, col2 = st.columns([1, 1])
with col1:
    imagenes = []
    if MODO_IA:
        st.caption("Modo automático: pega el correo tal cual o sube capturas.")
        texto = st.text_area("Pega el correo / lista del cliente", height=250)
        imagenes = st.file_uploader("…o sube capturas de pantalla", type=["png", "jpg", "jpeg", "webp"],
                                    accept_multiple_files=True)
    else:
        st.caption("Modo manual: escribe el pedido con este formato, una línea por pattern.")
        st.code("Pause 3854: Pool 402, Heat 302\nTour 3072-103\nMelange 3492-803, 804\n"
                "Wannabe Rib: Gull, white, cream\nRhyme: todos\nbinder: Adler, Bark Cloth, FOMO\n3M DI-NOC: FW-1021, FW-1022", language=None)
        texto = st.text_area("Pedido", height=250)
    buscar = st.button("Buscar SKUs", type="primary")

if buscar and (texto.strip() or imagenes):
    with col2, st.spinner("Buscando…"):
        try:
            items = leer_pedido(texto, imagenes) if MODO_IA else leer_manual(texto)
        except Exception as e:
            st.error(f"No pude leer el pedido: {e}")
            st.stop()
    res = cat.procesar(items, sin_colores="todos" if sin_col.startswith("Incluir") else "revisar")
    seguros = [r for r in res if r.estado == "ok"]
    dudosos = [r for r in res if r.estado in ("corregido", "revisar")]
    no_enc = [r for r in res if r.estado == "no_encontrado"]

    with col2:
        st.subheader(f"✅ {len(seguros)} SKUs seguros")
        st.code("\n".join(r.sku for r in seguros) or "—", language=None)

        if dudosos:
            st.subheader(f"🟡 {len(dudosos)} por confirmar")
            st.caption("Los encontré, pero con error de escritura o algo raro. Revisa antes de copiar.")
            st.code("\n".join(r.sku for r in dudosos), language=None)
            st.dataframe(pd.DataFrame([{"SKU": r.sku, "Producto": r.nombre, "Nota": r.nota} for r in dudosos]),
                         hide_index=True, use_container_width=True)

        st.subheader(f"❌ {len(no_enc)} no encontrados")
        if no_enc:
            st.dataframe(pd.DataFrame([{"Pedido": r.pedido, "Nota": r.nota} for r in no_enc]),
                         hide_index=True, use_container_width=True)
        else:
            st.success("Todo se encontró.")

        if any(r.cantidad for r in res):
            with st.expander("Detalle con cantidades"):
                st.dataframe(pd.DataFrame([{"SKU": r.sku, "Producto": r.nombre, "Cantidad": r.cantidad}
                                           for r in res if r.sku]), hide_index=True, use_container_width=True)

        with st.expander("Ver cómo entendí el pedido"):
            st.json(items)
