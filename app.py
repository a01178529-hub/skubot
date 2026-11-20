
import os
import re
import json
import base64
from io import BytesIO

import pandas as pd
import streamlit as st
import anthropic

from matcher import Catalogo
from parser_manual import leer_manual


# =========================================================
# CONFIGURACIÓN
# =========================================================

ARCHIVO_CATALOGO = "catalogo.csv"
MODELO = "claude-sonnet-5-5"

st.set_page_config(
    page_title="SKU Matcher",
    page_icon="🔎",
    layout="wide"
)


# =========================================================
# ESTILO
# =========================================================

st.markdown("""
<style>
    .block-container {
        padding-top: 1.2rem;
        padding-bottom: 1rem;
        max-width: 1500px;
    }

    h1 {
        font-size: 2rem !important;
        font-weight: 750 !important;
        letter-spacing: -0.8px;
    }

    h2, h3 {
        font-weight: 650 !important;
    }

    div[data-testid="stMetric"] {
        background: #F5F7FA;
        border: 1px solid #E5E7EB;
        padding: 12px;
        border-radius: 10px;
    }

    div.stButton > button {
        border-radius: 8px;
        font-weight: 600;
        min-height: 42px;
    }

    div[data-testid="stDataFrame"] {
        border: 1px solid #E5E7EB;
        border-radius: 8px;
    }
</style>
""", unsafe_allow_html=True)


# =========================================================
# FUNCIONES GENERALES
# =========================================================

def secreto(nombre):
    try:
        valor = st.secrets.get(nombre)
        if valor:
            return valor
    except Exception:
        pass

    return os.getenv(nombre)


def leer_archivo_catalogo(nombre, contenido):
    extension = nombre.lower().split(".")[-1]

    if extension == "csv":
        try:
            return pd.read_csv(
                BytesIO(contenido),
                encoding="utf-8-sig"
            )
        except UnicodeDecodeError:
            return pd.read_csv(
                BytesIO(contenido),
                encoding="latin-1"
            )

    if extension in ["xlsx", "xls"]:
        return pd.read_excel(BytesIO(contenido))

    raise ValueError(
        "El catálogo debe ser un archivo CSV o Excel."
    )


@st.cache_resource
def crear_catalogo(nombre, contenido):
    df = leer_archivo_catalogo(nombre, contenido)
    return Catalogo(df)


def obtener(objeto, campo, default=""):
    if isinstance(objeto, dict):
        return objeto.get(campo, default)

    return getattr(objeto, campo, default)


def preparar_resultados(res):
    filas = []

    for r in res:
        estado = str(
            obtener(r, "estado", "")
        ).lower()

        if estado == "ok":
            estado_visible = "Confirmado"
        elif estado in ["corregido", "revisar"]:
            estado_visible = "Revisar"
        elif estado == "no_encontrado":
            estado_visible = "No encontrado"
        else:
            estado_visible = estado or "Sin estado"

        filas.append({
            "SKU": obtener(r, "sku", "") or "—",
            "Producto": (
                obtener(r, "nombre", "")
                or obtener(r, "producto", "")
                or "—"
            ),
            "Cantidad": obtener(r, "cantidad", 1),
            "Estado": estado_visible,
            "Observaciones": (
                obtener(r, "nota", "")
                or obtener(r, "observaciones", "")
                or ""
            ),
            "Pedido original": obtener(r, "pedido", "") or ""
        })

    return pd.DataFrame(filas)


def lista_skus_unicos(valores):
    resultado = []

    for valor in valores:
        if pd.isna(valor):
            continue

        sku = str(valor).strip()

        if sku and sku not in ["—", "None", "nan"]:
            if sku not in resultado:
                resultado.append(sku)

    return resultado


# =========================================================
# PROMPT DE CLAUDE
# =========================================================

PROMPT = """
Eres un asistente especializado en interpretar pedidos de muestras
y encontrar productos dentro de un catálogo de SKUs.

Tu tarea es convertir el pedido del cliente en una lista de elementos
estructurados en formato JSON.

Identifica, cuando sea posible:

- memo
- binder
- dinoc
- sku
- otro
- patterns
- number_pattern
- colors
- codes
- quantity

REGLAS:

1. Identifica cada producto solicitado por el cliente.
2. Conserva los nombres y la escritura original de patrones y colores.
3. Identifica números de patrón, códigos y SKUs cuando estén presentes.
4. Si un patrón tiene varios colores, agrupa los colores bajo ese patrón.
5. No inventes patrones, colores, códigos ni SKUs.
6. Si la cantidad no está especificada, utiliza 1.
7. Si el cliente menciona un producto sin suficiente información,
   conserva la información disponible.
8. Distingue entre memo, binder, dinoc, sku y otros productos.
9. Si hay varios productos, devuelve un objeto por cada producto.

RESPUESTA:

Devuelve exclusivamente JSON válido, sin explicaciones,
sin Markdown y sin bloques de código.

La estructura debe ser:

[
  {
    "type": "memo",
    "patterns": [],
    "number_pattern": [],
    "colors": [],
    "codes": [],
    "sku": "",
    "quantity": 1,
    "original_text": ""
  }
]

Utiliza los tipos "memo", "binder", "dinoc", "sku" u "otro"
según corresponda.
"""


# =========================================================
# INTERPRETACIÓN CON CLAUDE
# =========================================================

def leer_pedido(texto, imagenes):
    api_key = secreto("ANTHROPIC_API_KEY")

    if not api_key:
        raise ValueError(
            "No se encontró ANTHROPIC_API_KEY."
        )

    cliente = anthropic.Anthropic(
        api_key=api_key
    )

    contenido = []

    for imagen in imagenes:
        mime = imagen.type

        if mime not in [
            "image/jpeg",
            "image/png",
            "image/gif",
            "image/webp"
        ]:
            continue

        imagen_base64 = base64.b64encode(
            imagen.getvalue()
        ).decode("utf-8")

        contenido.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": mime,
                "data": imagen_base64
            }
        })

    contenido.append({
        "type": "text",
        "text": (
            PROMPT
            + "\n\nPEDIDO DEL CLIENTE:\n"
            + texto
        )
    })

    respuesta = cliente.messages.create(
        model=MODELO,
        max_tokens=4000,
        messages=[
            {
                "role": "user",
                "content": contenido
            }
        ]
    )

    respuesta_texto = "".join(
        bloque.text
        for bloque in respuesta.content
        if getattr(bloque, "type", "") == "text"
    ).strip()

    respuesta_texto = re.sub(
        r"^```(?:json)?\s*|\s*```$",
        "",
        respuesta_texto
    ).strip()

    inicio = respuesta_texto.find("[")
    fin = respuesta_texto.rfind("]")

    if inicio == -1 or fin == -1:
        raise ValueError(
            "Claude no devolvió una lista JSON válida."
        )

    items = json.loads(
        respuesta_texto[inicio:fin + 1]
    )

    if not isinstance(items, list):
        raise ValueError(
            "La respuesta de IA no es una lista."
        )

    return items


# =========================================================
# ENCABEZADO
# =========================================================

st.title("SKU MATCHER")

st.caption(
    "Order processing · Product identification · SKU matching"
)

st.divider()


# =========================================================
# CONFIGURACIÓN DEL CATÁLOGO
# =========================================================

with st.sidebar:

    st.header("Configuración")

    archivo_subido = st.file_uploader(
        "Cargar catálogo de productos",
        type=["csv", "xlsx", "xls"]
    )

    st.caption(
        "Puedes cargar un catálogo nuevo o utilizar "
        "catalogo.csv."
    )

    st.divider()

    api_key = secreto("ANTHROPIC_API_KEY")

    if api_key:
        st.success("Modo IA activado")
    else:
        st.warning("Modo manual activado")

    st.divider()

    st.caption(
        "SKU Matcher · Procesamiento de pedidos"
    )


# =========================================================
# CARGAR CATÁLOGO
# =========================================================

try:

    if archivo_subido is not None:

        cat = crear_catalogo(
            archivo_subido.name,
            archivo_subido.getvalue()
        )

    else:

        if not os.path.exists(ARCHIVO_CATALOGO):
            st.error(
                "No se encontró catalogo.csv. "
                "Carga tu catálogo desde el menú lateral."
            )
            st.stop()

        with open(
            ARCHIVO_CATALOGO,
            "rb"
        ) as archivo:
            contenido_catalogo = archivo.read()

        cat = crear_catalogo(
            ARCHIVO_CATALOGO,
            contenido_catalogo
        )

except Exception as e:

    st.error(
        f"No se pudo cargar el catálogo: {e}"
    )
    st.stop()


# =========================================================
# ENTRADA DEL PEDIDO
# =========================================================

col_entrada, col_resumen = st.columns(
    [1.35, 0.85],
    gap="large"
)

with col_entrada:

    st.subheader("1. Customer order")

    texto = st.text_area(
        "Escribe o pega el pedido del cliente",
        placeholder=(
            "Ejemplo: Necesito 2 memos del patrón ABC123 "
            "en color beige..."
        ),
        height=125,
        key="pedido_texto"
    )

    imagenes = []

    if api_key:

        imagenes = st.file_uploader(
            "Adjuntar imágenes del pedido (opcional)",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="pedido_imagenes"
        )

    sin_colores = st.checkbox(
        "Permitir coincidencias aunque el pedido "
        "no especifique colores",
        value=False
    )

    buscar = st.button(
        "PROCESAR PEDIDO",
        type="primary",
        use_container_width=True
    )


# =========================================================
# PROCESAR PEDIDO
# =========================================================

if buscar:

    if not texto.strip() and not imagenes:

        st.warning(
            "Escribe un pedido o adjunta una imagen."
        )

    else:

        try:

            with st.spinner(
                "Analizando pedido y buscando SKUs..."
            ):

                if api_key:
                    items = leer_pedido(
                        texto,
                        imagenes
                    )
                else:
                    items = leer_manual(texto)

                resultados = cat.procesar(
                    items,
                    sin_colores=sin_colores
                )

                # Guardar resultados en la sesión
                st.session_state["sku_resultados"] = resultados
                st.session_state["sku_items"] = items
                st.session_state["sku_pedido"] = texto

                # Reiniciar las aprobaciones al procesar otro pedido
                st.session_state["sku_aprobados_manuales"] = []

            st.success(
                "Pedido procesado correctamente."
            )

        except Exception as e:

            st.error(
                f"Error al procesar el pedido: {e}"
            )


# =========================================================
# RESUMEN
# =========================================================

with col_resumen:

    st.subheader("2. Order summary")

    if "sku_resultados" in st.session_state:

        resultados = st.session_state["sku_resultados"]

        total = len(resultados)

        confirmados = [
            r for r in resultados
            if str(
                obtener(r, "estado", "")
            ).lower() == "ok"
        ]

        revisar = [
            r for r in resultados
            if str(
                obtener(r, "estado", "")
            ).lower() in ["corregido", "revisar"]
        ]

        no_encontrados = [
            r for r in resultados
            if str(
                obtener(r, "estado", "")
            ).lower() == "no_encontrado"
        ]

        m1, m2 = st.columns(2)

        m1.metric("Total", total)
        m2.metric("Confirmados", len(confirmados))

        m3, m4 = st.columns(2)

        m3.metric("Por revisar", len(revisar))
        m4.metric("No encontrados", len(no_encontrados))

    else:

        st.info(
            "Los resultados aparecerán aquí al procesar un pedido."
        )

        m1, m2 = st.columns(2)

        m1.metric("Total", "—")
        m2.metric("Confirmados", "—")

        m3, m4 = st.columns(2)

        m3.metric("Por revisar", "—")
        m4.metric("No encontrados", "—")


st.divider()


# =========================================================
# MOSTRAR RESULTADOS
# =========================================================

if "sku_resultados" in st.session_state:

    resultados = st.session_state["sku_resultados"]

    confirmados = [
        r for r in resultados
        if str(
            obtener(r, "estado", "")
        ).lower() == "ok"
    ]

    revisar = [
        r for r in resultados
        if str(
            obtener(r, "estado", "")
        ).lower() in ["corregido", "revisar"]
    ]

    no_encontrados = [
        r for r in resultados
        if str(
            obtener(r, "estado", "")
        ).lower() == "no_encontrado"
    ]

    # =====================================================
    # 3. CONFIRMED SKUs
    # =====================================================

    st.subheader("3. Confirmed SKUs")

    df_confirmados = preparar_resultados(confirmados)

    if not df_confirmados.empty:

        skus_confirmados = lista_skus_unicos(
            df_confirmados["SKU"].tolist()
        )

        if skus_confirmados:

            texto_confirmados = "\n".join(
                skus_confirmados
            )

            st.caption(
                f"{len(skus_confirmados)} SKUs confirmados "
                "automáticamente · Listos para copiar"
            )

            st.code(
                texto_confirmados,
                language=None
            )

            st.download_button(
                "DESCARGAR CONFIRMED SKUs (.TXT)",
                data=texto_confirmados,
                file_name="confirmed_skus.txt",
                mime="text/plain",
                use_container_width=True
            )

        else:

            st.info(
                "No hay SKUs confirmados disponibles."
            )

    else:

        st.info(
            "No hay coincidencias confirmadas."
        )

    st.divider()

    # =====================================================
    # 4. TODOS LOS RESULTADOS
    # =====================================================

    st.subheader("4. Matching results")

    df_resultados = preparar_resultados(resultados)

    st.dataframe(
        df_resultados,
        use_container_width=True,
        hide_index=True,
        height=280
    )

    # =====================================================
    # 5. REVIEW SKUs
    # =====================================================

    st.divider()

    st.subheader("5. Review SKUs")

    if revisar:

        st.caption(
            "Verifica cada producto y marca la casilla "
            "cuando confirmes que el SKU es correcto."
        )

        df_revisar = preparar_resultados(revisar).copy()

        # Identificador estable por fila para conservar
        # las aprobaciones incluso si hay SKUs repetidos.
        df_revisar.insert(
            0,
            "ID",
            range(len(df_revisar))
        )

        aprobados_guardados = set(
            st.session_state.get(
                "sku_aprobados_manuales",
                []
            )
        )

        df_revisar.insert(
            1,
            "Aprobar",
            df_revisar["ID"].isin(aprobados_guardados)
        )

        df_editado = st.data_editor(
            df_revisar,
            use_container_width=True,
            hide_index=True,
            key="revision_editor",
            disabled=[
                columna
                for columna in df_revisar.columns
                if columna not in ["Aprobar"]
            ],
            column_config={
                "ID": None,
                "Aprobar": st.column_config.CheckboxColumn(
                    "SKU correcto",
                    help=(
                        "Marca la casilla si ya verificaste "
                        "que el SKU es correcto."
                    ),
                    default=False
                )
            }
        )

        # Guardar las aprobaciones en el estado de sesión
        st.session_state["sku_aprobados_manuales"] = (
            df_editado.loc[
                df_editado["Aprobar"] == True,
                "ID"
            ].astype(int).tolist()
        )

        # =================================================
        # 6. REVIEWED & APPROVED SKUs
        # =================================================

        st.divider()

        st.subheader(
            "6. Reviewed & Approved SKUs"
        )

        ids_aprobados = set(
            st.session_state.get(
                "sku_aprobados_manuales",
                []
            )
        )

        df_aprobados = df_editado[
            df_editado["ID"].isin(ids_aprobados)
        ]

        skus_aprobados = lista_skus_unicos(
            df_aprobados["SKU"].tolist()
        )

        if skus_aprobados:

            texto_aprobados = "\n".join(
                skus_aprobados
            )

            st.success(
                f"{len(skus_aprobados)} SKUs "
                "revisados y aprobados manualmente."
            )

            st.caption(
                "Estos SKUs fueron verificados por ti "
                "y están listos para copiar y pegar."
            )

            st.code(
                texto_aprobados,
                language=None
            )

            st.download_button(
                "DESCARGAR REVIEWED SKUs (.TXT)",
                data=texto_aprobados,
                file_name="reviewed_approved_skus.txt",
                mime="text/plain",
                use_container_width=True
            )

        else:

            st.info(
                "Todavía no has aprobado ningún SKU. "
                "Marca las casillas de los productos que "
                "hayas verificado."
            )

    else:

        st.info(
            "No hay productos pendientes de revisión."
        )

    # =====================================================
    # 7. PRODUCTOS NO ENCONTRADOS
    # =====================================================

    st.divider()

    st.subheader("7. Not found")

    if no_encontrados:

        df_no_encontrados = preparar_resultados(
            no_encontrados
        )

        st.dataframe(
            df_no_encontrados,
            use_container_width=True,
            hide_index=True,
            height=180
        )

    else:

        st.success(
            "No hay productos sin encontrar."
        )

    # =====================================================
    # 8. DESCARGAR RESULTADOS COMPLETOS
    # =====================================================

    st.divider()

    st.subheader("8. Export results")

    buffer = BytesIO()

    with pd.ExcelWriter(
        buffer,
        engine="openpyxl"
    ) as writer:

        df_resultados.to_excel(
            writer,
            index=False,
            sheet_name="SKU Results"
        )

        if revisar:

            df_revision_export = preparar_resultados(
                revisar
            )

            df_revision_export.to_excel(
                writer,
                index=False,
                sheet_name="Review"
            )

        if revisar:

            ids_aprobados = set(
                st.session_state.get(
                    "sku_aprobados_manuales",
                    []
                )
            )

            df_aprobados_export = df_revisar[
                df_revisar["ID"].isin(ids_aprobados)
            ].drop(columns=["ID", "Aprobar"])

            df_aprobados_export.to_excel(
                writer,
                index=False,
                sheet_name="Approved"
            )

    st.download_button(
        "DESCARGAR RESULTADOS COMPLETOS (.XLSX)",
        data=buffer.getvalue(),
        file_name="sku_matching_results.xlsx",
        mime=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
        use_container_width=True
    )

    # =====================================================
    # 9. INTERPRETACIÓN DEL PEDIDO
    # =====================================================

    with st.expander(
        "Ver interpretación original del pedido"
    ):

        st.json(
            st.session_state.get(
                "sku_items",
                []
            )
        )

    # =====================================================
    # NUEVO PEDIDO
    # =====================================================

    st.divider()

    if st.button(
        "LIMPIAR Y PROCESAR NUEVO PEDIDO",
        use_container_width=True
    ):

        for key in [
            "sku_resultados",
            "sku_items",
            "sku_pedido",
            "sku_aprobados_manuales",
            "revision_editor"
        ]:

            st.session_state.pop(
                key,
                None
            )

        st.rerun()


else:

    st.caption(
        "Los resultados y las listas de SKUs aparecerán "
        "aquí después de procesar el pedido."
    )

