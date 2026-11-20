"""Lee pedidos escritos en un formato simple (modo gratis, sin IA).

Formatos aceptados, una línea por pattern:
    Pause 3854: Pool 402, Heat 302, Glow 201
    Tour 3072-103
    Melange 3492-803, 804
    Wannabe Rib: Gull, white, cream, oat
    Rhyme: todos
    binder: Adler, Bark Cloth, FOMO
    10 piezas de Binder Card Abbott (SKU: F6732)
    3M DI-NOC: FW-1021, FW-1022, AE-1632

También entiende un encabezado con la lista abajo:
    Please send the following tip cards:
    Adler
    Bark Cloth
"""
import re


def _colores(texto: str) -> list[dict]:
    out = []
    for tok in re.split(r"[,;]", texto):
        tok = tok.strip().strip(".;:)]…").strip()       # ignora puntuación al final: "Honeydew 651."
        if not tok:
            continue
        m = re.fullmatch(r"(\d{3})\s*[-–:]?\s*(.*)", tok)          # "805 Charcoal" o "805"
        if m:
            out.append({"nombre": m[2].strip(), "codigo": m[1]})
            continue
        m = re.fullmatch(r"(.*?)\s*[-–:]?\s*(\d{3})", tok)         # "Pool 402"
        out.append({"nombre": (m[1] if m else tok).strip(), "codigo": m[2] if m else ""})
    return out


RE_TITULO_COLORES = re.compile(r"(?i)^(colou?rs?|colores?)\s*:?\s*$")
RE_TODOS = re.compile(r"(?i)\s*(todos|todo|all)( los colores)?\s*")
RE_PATTERN_TODOS = re.compile(
    r"(?i)^(.*?)\s*[-–—:,]?\s*\(?\s*(?:all\s+colou?rs?|todos(?:\s+los)?(?:\s+colores)?)\s*\)?\s*$")
RE_SKU_EXPLICITO = re.compile(
    r"(?i)^(?:(\d+)\s*(?:piezas?|pzas?|pzs?|pcs|unidades|uds?|x)?\s*(?:de\s+)?)?(.*?)\s*[\(\[]?\s*sku\s*[:=]?\s*([^)\]]+?)\s*[\)\]]?\s*$")
RE_SKU_SUELTO = re.compile(r"^(M\d{4} \d{3}|F\d{4}|M[A-Z]{2,3}-\d\w*)$")
RE_SALUDO = re.compile(r"(?i)^(please|pls|kindly|could you|can you|we need|i need|hi|hello|hola|thanks|thank you|gracias|best regards|regards|saludos|dear)\b")
RE_BINDER = re.compile(r"(?i)\b(tip ?cards?|binder ?cards?|binders?)\b")
RE_DINOC = re.compile(r"(?i)\b(3m|di-?nocs?)\b")
RE_CODIGO_ESTRICTO = re.compile(r"\b([A-Za-z]{2,3})-?(\d{3,4}[A-Za-z]{0,4})\b")    # FW-1021 o FW1021 (sin espacio)
RE_CODIGO_LAXO = re.compile(r"\b([A-Za-z]{2,3})[- ]?(\d{3,4}[A-Za-z]{0,4})\b")      # FW1021 / FW 1021


def _codigos_dinoc(texto: str, laxo: bool) -> list[str]:
    rx = RE_CODIGO_LAXO if laxo else RE_CODIGO_ESTRICTO
    return [f"{a.upper()}-{b.upper()}" for a, b in rx.findall(texto)]


def _item_binder(nombre: str) -> dict:
    n = re.search(r"\b(\d{4})\b", nombre)
    if n:                                   # "Tour 3072" -> pattern Tour, número 3072
        nombre = (nombre[: n.start()] + nombre[n.end():]).strip(" -–—:")
    return {"tipo": "binder", "pattern": nombre.strip().strip(".;…").strip(), "numero_pattern": n[1] if n else ""}


def _linea_por_comas(linea: str) -> list[dict]:
    """"Pause 3854, Pool 402, Heat 302" -> pattern Pause (4 dígitos) con colores de 3 dígitos.
    Cada elemento con 4 dígitos abre un pattern nuevo; los demás son colores del último pattern."""
    items = []
    hay_codigos = bool(re.search(r"(?<!\d)\d{3}(?!\d)", linea))
    for tok in re.split(r"[,;]", linea):
        tok = tok.strip().strip(".;:)]…").strip()
        if not tok:
            continue
        m = re.fullmatch(r"(.*?)\s*\b(\d{4})\b\s*(?:-\s*(.+))?", tok)
        if m and (m[1].strip() or hay_codigos):      # "Pause 3854", "3854" o "Linnen 3921-805 Charcoal"
            it = {"tipo": "memo", "pattern": m[1].strip(), "numero_pattern": m[2], "colores": [], "todos_los_colores": False}
            if m[3]:
                it["colores"] += _colores(m[3])
            items.append(it)
        elif items:                                  # "Pool 402" / "402" / "Charcoal"
            items[-1]["colores"] += _colores(tok)
    return items


def _limpiar(linea: str) -> str:
    linea = re.sub(r"^[\s•·▪●○◦■□*\-–—]+", "", linea.replace("\u00a0", " "))   # viñetas: • - * –
    return re.sub(r"^\d{1,2}[.)]\s+(?=\D)", "", linea).strip()               # numeración: "1. " "2) "


# ---------- Formatos "de correo": tabla (Style / Color) y frases ("Pause 3854 in Pool, Heat and Glow") ----------
RE_ENCABEZADO_TABLA = re.compile(
    r"(?i)^(styles?|patterns?|estilos?|designs?|dise[nñ]os?|nombre|name)(?:\t+| {2,})(colou?rs?|colores?)\b.*$")
RE_COLUMNAS = re.compile(r"\t+| {2,}")
RE_EN = re.compile(r"(?i)^(.+)\s+(?:in|en)\s+(.+)$")
RE_Y = re.compile(r"(?i)\s*(?:,\s*)?\b(?:and|y)\b\s+|\s*&\s*")
RE_ESPECIAL = re.compile(r"(?i)\b(sku|memos?|samples?|tip ?cards?|binder ?cards?|binders?|3m|di-?nocs?)\b")


def _unir(izq: str, der: str) -> str:
    """Une pattern y colores en el formato que ya entiende el parser."""
    if re.search(r"\d{4}\s*-\s*\d{3}\s*$", izq):      # "Linnen 3921-805" + "Charcoal"
        return f"{izq} {der}"
    return f"{izq}: {der}"


def _convertir(linea: str, en_tabla: bool) -> str:
    if RE_ESPECIAL.search(linea) or RE_SALUDO.match(linea) or ":" in linea:
        return linea
    # Fila de tabla: columnas separadas por tab o 2+ espacios ("Pause 3854      Pool 402")
    cols = [c.strip() for c in RE_COLUMNAS.split(linea) if c.strip()]
    if len(cols) >= 2:
        izq, der = cols[0], cols[1]
        if en_tabla or (re.search(r"(?<!\d)\d{4}(?!\d)", izq) and re.search(r"[A-Za-z]", der)):
            return _unir(izq, der)
    # Frase: "Pause 3854 in Pool, Heat and Glow"
    m = RE_EN.match(linea)
    if m and len(m[2].split()) <= 12:
        colores = RE_Y.sub(", ", m[2])
        colores = re.sub(r"(,\s*)+", ", ", colores).strip(" ,.;")
        if colores:
            return _unir(m[1].strip(), colores)
    return linea


def _normalizar(lineas: list[str]) -> list[str]:
    """Convierte los formatos de tabla y de frase al formato simple que ya entiende leer_manual."""
    out, en_tabla = [], False
    for linea in lineas:
        if not linea:
            en_tabla = False
            out.append(linea)
        elif RE_ENCABEZADO_TABLA.match(linea):
            en_tabla = True                      # "Style    Color": se descarta el encabezado
        else:
            out.append(_convertir(linea, en_tabla))
    return out


def leer_manual(texto: str) -> list[dict]:
    items = []
    modo = None      # None | "binder" | "dinoc"
    lista_abierta = False   # True si el encabezado anuncia una lista de colores ("Colors:" o "Rhyme:")
    actual = None    # memo cuyo encabezado ya vimos ("Pause 3854") y cuyos colores vienen en las líneas siguientes
    lineas = _normalizar([_limpiar(l) for l in texto.splitlines()])
    for idx, linea in enumerate(lineas):
        sig = next((x for x in lineas[idx + 1:] if x), "")
        sig_son_colores = bool(RE_TITULO_COLORES.match(sig) or ":" in sig or re.search(r"\d{3}$", sig))
        if not linea:
            if actual is not None and (actual["colores"] or actual["todos_los_colores"]):
                actual = None  # una línea en blanco cierra el bloque (si ya tenía colores)
            continue
        if RE_TITULO_COLORES.match(linea):     # "Colors:" -> anuncia la lista de colores
            if actual is not None:
                lista_abierta = True
            continue
        # --- El cliente ya dio el SKU: "10 piezas de Binder Card Abbott (SKU: F6732)" o "M3854 402"
        m = RE_SKU_EXPLICITO.match(linea)
        if m:
            modo, actual = None, None
            items.append({"tipo": "sku", "sku": m[3].strip(), "pattern": m[2].strip(" -–—:,"), "cantidad": m[1] or ""})
            continue
        if RE_SKU_SUELTO.match(linea):
            modo, actual = None, None
            items.append({"tipo": "sku", "sku": linea, "pattern": "", "cantidad": ""})
            continue
        resto = linea.split(":", 1)[1] if ":" in linea else ""
        if RE_BINDER.search(linea) or RE_DINOC.search(linea):
            actual = None

        # --- Binder cards: "tip cards:", "binder: Adler, Bark Cloth"
        if RE_BINDER.search(linea):
            modo = "binder"
            items += [_item_binder(n.strip()) for n in re.split(r"[,;]", resto) if n.strip()]
            continue
        # --- 3M DI-NOC: "dinoc: FW-1021, FW-1022"  /  "3M DI-NOC" + lista abajo
        if RE_DINOC.search(linea) and not re.match(r"(?i)^memo\b", linea):
            modo = "dinoc"
            cods = _codigos_dinoc(resto or linea, laxo=True)
            if cods:
                items.append({"tipo": "dinoc", "codigos": cods})
            continue
        # --- Memos: "Please send these memos:"
        if re.search(r"(?i)\b(memos?|samples?)\b", linea) and linea.endswith(":") and not re.search(r"\d", linea):
            modo = None
            continue
        # --- Una línea con código DI-NOC suelto (FW-1021)
        cods = _codigos_dinoc(linea, laxo=(modo == "dinoc"))
        if cods and (modo == "dinoc" or ":" not in linea):
            modo = "dinoc"
            items.append({"tipo": "dinoc", "codigos": cods})
            continue
        # --- Frases de cortesía: "Please send:", "Hola", "Thanks" -> se ignoran
        if RE_SALUDO.match(linea) and not re.search(r"\d", linea):
            actual = None
            continue
        # --- "Alphabet-All Colors" / "Beguiled By The Wild - todos los colores" (todos los colores del pattern)
        m = RE_PATTERN_TODOS.match(linea)
        if m and m[1].strip(" -–—:,"):
            modo, actual = None, None
            cabeza = m[1].strip(" -–—:,")
            n = re.search(r"\b(\d{4})\b", cabeza)
            if n:
                cabeza = (cabeza[: n.start()] + cabeza[n.end():]).strip()
            items.append({"tipo": "memo", "pattern": cabeza, "numero_pattern": n[1] if n else "",
                          "colores": [], "todos_los_colores": True})
            continue
        # --- Línea con etiqueta dentro de un bloque abierto: "AWP1: Dune 252" -> color "Dune 252"
        if actual is not None and modo is None and ":" in linea:
            izq, der = linea.split(":", 1)
            if der.strip() and re.fullmatch(r"(?i)#?\s*[A-Za-z]{0,6}\s?-?\d{1,3}", izq.strip()):
                actual["colores"] += _colores(der)
                continue
        # --- Varios elementos en una línea separados por comas: "Pause 3854, Pool 402, Heat 302"
        if (":" not in linea and re.search(r"[,;]", linea) and re.search(r"\b\d{4}\b", linea)
                and (modo != "binder" or re.search(r"(?<!\d)\d{3}(?!\d)", linea))):
            nuevos = _linea_por_comas(linea)
            if nuevos:
                modo, lista_abierta = None, False
                items += nuevos
                actual = nuevos[-1]
                continue
        # --- Solo un número de 4 dígitos ("3854"): es un pattern; los números de 3 dígitos de abajo son sus colores
        if modo != "binder" and re.fullmatch(r"\d{4}\s*[.,;:]?", linea):
            actual = {"tipo": "memo", "pattern": "", "numero_pattern": linea[:4], "colores": [], "todos_los_colores": False}
            items.append(actual)
            lista_abierta = True
            continue
        # --- Encabezado de pattern sin colores: "Pause 3854" o "Rhyme:"  (los colores vienen abajo)
        m = re.fullmatch(r"([^:\d]*?[^:\d\s])\s*(\d{4})\s*:?", linea) or re.fullmatch(r"([^:\d]+?)\s*:", linea)
        if m and (modo != "binder" or (m.lastindex > 1 and sig_son_colores)):
            modo = None
            lista_abierta = linea.rstrip().endswith(":")
            actual = {"tipo": "memo", "pattern": m[1].strip(), "numero_pattern": m[2] if m.lastindex > 1 else "",
                      "colores": [], "todos_los_colores": False}
            items.append(actual)
            continue
        # --- Colores en líneas sueltas bajo ese encabezado: "Pool 402" / "Heat" / "todos"
        if (actual is not None and modo is None and ":" not in linea and not re.search(r"\d{4}", linea)
                and (lista_abierta or re.search(r"\d{3}", linea) or RE_TODOS.fullmatch(linea))):
            if RE_TODOS.fullmatch(linea):
                actual["todos_los_colores"] = True
            else:
                actual["colores"] += _colores(linea)
            continue
        # --- Lista bajo un encabezado de binder cards
        if modo == "binder" and ":" not in linea and not re.search(r"\d{4}\s*-\s*\d{3}", linea):
            items += [_item_binder(n.strip()) for n in re.split(r"[,;]", linea) if n.strip()]
            continue

        # --- Memo: "Pause 3854: Pool 402" / "Tour 3072-103" / "Wannabe Rib: Gull, white"
        modo, actual = None, None
        m = re.match(r"^(.*?)\s*(\d{4})\s*-\s*(\d{3}.*)$", linea)
        if m and ":" not in linea:
            cabeza, num, resto = m[1], m[2], m[3]
        else:
            partes = re.split(r"\s*[:–—]\s*|\s+-\s+", linea, maxsplit=1)
            cabeza, resto = partes[0], (partes[1] if len(partes) > 1 else "")
            n = re.search(r"\b(\d{4})\b", cabeza)
            num = n[1] if n else ""
            if n:
                cabeza = (cabeza[: n.start()] + cabeza[n.end():]).strip()
        item = {"tipo": "memo", "pattern": cabeza.strip(), "numero_pattern": num, "colores": [], "todos_los_colores": False}
        if RE_TODOS.fullmatch(resto):
            item["todos_los_colores"] = True
        else:
            item["colores"] = _colores(resto)
        items.append(item)
    return items
