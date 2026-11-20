"""Lee pedidos escritos en un formato simple (modo gratis, sin IA).

Formatos aceptados, una línea por pattern:
    Pause 3854: Pool 402, Heat 302, Glow 201
    Tour 3072-103
    Melange 3492-803, 804
    Wannabe Rib: Gull, white, cream, oat
    Rhyme: todos
    binder: Adler, Bark Cloth, FOMO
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
        tok = tok.strip()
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
RE_BINDER = re.compile(r"(?i)\b(tip ?cards?|binder ?cards?|binders?)\b")
RE_DINOC = re.compile(r"(?i)\b(3m|di-?nocs?)\b")
RE_CODIGO_ESTRICTO = re.compile(r"\b([A-Za-z]{2,3})-(\d{3,4}[A-Za-z]{0,4})\b")     # FW-1021
RE_CODIGO_LAXO = re.compile(r"\b([A-Za-z]{2,3})[- ]?(\d{3,4}[A-Za-z]{0,4})\b")      # FW1021 / FW 1021


def _codigos_dinoc(texto: str, laxo: bool) -> list[str]:
    rx = RE_CODIGO_LAXO if laxo else RE_CODIGO_ESTRICTO
    return [f"{a.upper()}-{b.upper()}" for a, b in rx.findall(texto)]


def leer_manual(texto: str) -> list[dict]:
    items = []
    modo = None      # None | "binder" | "dinoc"
    actual = None    # memo cuyo encabezado ya vimos ("Pause 3854") y cuyos colores vienen en las líneas siguientes
    for linea in texto.splitlines():
        linea = re.sub(r"^[\s•·▪●○◦■□*\-–—]+", "", linea.replace("\u00a0", " "))   # viñetas: • - * –
        linea = re.sub(r"^\d{1,2}[.)]\s+(?=\D)", "", linea).strip()                 # numeración: "1. " "2) "
        if not linea:
            if actual is not None and (actual["colores"] or actual["todos_los_colores"]):
                actual = None  # una línea en blanco cierra el bloque (si ya tenía colores)
            continue
        if RE_TITULO_COLORES.match(linea):     # "Colors:" -> se ignora
            continue
        resto = linea.split(":", 1)[1] if ":" in linea else ""
        if RE_BINDER.search(linea) or RE_DINOC.search(linea):
            actual = None

        # --- Binder cards: "tip cards:", "binder: Adler, Bark Cloth"
        if RE_BINDER.search(linea):
            modo = "binder"
            items += [{"tipo": "binder", "pattern": n.strip()} for n in re.split(r"[,;]", resto) if n.strip()]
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
        # --- Encabezado de pattern sin colores: "Pause 3854" o "Rhyme:"  (los colores vienen abajo)
        m = re.fullmatch(r"([^:\d]*?[^:\d\s])\s*(\d{4})\s*:?", linea) or re.fullmatch(r"([^:\d]+?)\s*:", linea)
        if m and modo != "binder":
            modo = None
            actual = {"tipo": "memo", "pattern": m[1].strip(), "numero_pattern": m[2] if m.lastindex > 1 else "",
                      "colores": [], "todos_los_colores": False}
            items.append(actual)
            continue
        # --- Colores en líneas sueltas bajo ese encabezado: "Pool 402" / "Heat" / "todos"
        if actual is not None and modo is None and ":" not in linea and not re.search(r"\d{4}", linea):
            if RE_TODOS.fullmatch(linea):
                actual["todos_los_colores"] = True
            else:
                actual["colores"] += _colores(linea)
            continue
        # --- Lista bajo un encabezado de binder cards
        if modo == "binder" and ":" not in linea and not re.search(r"\d{4}\s*-\s*\d{3}", linea):
            items += [{"tipo": "binder", "pattern": n.strip()} for n in re.split(r"[,;]", linea) if n.strip()]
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
