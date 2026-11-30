"""Lógica de búsqueda de SKUs (sin IA, 100% determinista y testeable)."""
import re
import unicodedata
from dataclasses import dataclass

import pandas as pd
from rapidfuzz import fuzz, process

UMBRAL_APROX = 74   # similitud mínima (0-100) para aceptar un nombre con error de escritura
MARGEN = 5          # el mejor candidato debe superar al segundo por al menos esto


def norm(t) -> str:
    t = unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


@dataclass
class Resultado:
    pedido: str            # lo que pidió el cliente
    estado: str            # ok | corregido | revisar | no_encontrado
    sku: str = ""
    nombre: str = ""
    nota: str = ""
    cantidad: str = ""


def _mejor(texto: str, opciones: dict[str, object]):
    """Busca `texto` en {nombre_normalizado: valor}. Devuelve (valor, estado, sugerencias)."""
    n = norm(texto)
    if n in opciones:
        return opciones[n], "ok", []
    ranking = process.extract(n, list(opciones), scorer=fuzz.ratio, limit=4)
    sugerencias = [r[0] for r in ranking if r[1] >= 50][:3]
    if ranking and ranking[0][1] >= UMBRAL_APROX:
        segundo = ranking[1][1] if len(ranking) > 1 else 0
        if ranking[0][1] - segundo >= MARGEN:
            return opciones[ranking[0][0]], "corregido", sugerencias
    return None, "no_encontrado", sugerencias


class Catalogo:
    def __init__(self, df: pd.DataFrame):
        df = df.iloc[:, :2].copy()
        df.columns = ["sku", "nombre"]
        df = df.dropna().astype(str)
        df["sku"], df["nombre"] = df["sku"].str.strip(), df["nombre"].str.strip()
        df = df[(df.sku != "") & (df.nombre != "")]
        if df.iloc[0, 0].lower() == "sku":          # el archivo trae encabezados
            df = df.iloc[1:]
        # mismo SKU repetido: nos quedamos con la fila cuyo nombre empieza con "Memo"
        df = df.assign(_m=~df.nombre.str.startswith("Memo")).sort_values("_m", kind="stable")
        df = df.drop_duplicates("sku").drop(columns="_m").sort_index()
        self.df = df.reset_index(drop=True)
        self.por_sku = dict(zip(self.df.sku, self.df.nombre))
        self._construir()

    # ---------- índices ----------
    def _construir(self):
        self.patrones: dict[str, dict] = {}      # num -> {"colores": {codigo: nombre}, "alias": set}
        self.alias_a_num: dict[str, set] = {}    # alias normalizado -> {num}
        self.binders: dict[str, tuple] = {}      # nombre sin "Binder Card" normalizado -> (sku, nombre)
        self.sku_sospechosos = []
        self.sku_lower = {re.sub(r"\s+", " ", k).lower(): k for k in self.por_sku}

        memos: dict[str, list] = {}
        for sku, nombre in self.por_sku.items():
            m = re.fullmatch(r"M(\d{4}) (\d{3})", sku)
            if m and nombre.startswith("Memo "):
                memos.setdefault(m[1], []).append((m[2], nombre[5:].split()))
            if nombre.startswith("Binder Card "):
                self.binders[norm(nombre[12:])] = (sku, nombre)
                if not re.fullmatch(r"F\d{4}", sku) and not sku.startswith("FAM"):
                    self.sku_sospechosos.append((sku, nombre))

        binder_alias = {}   # num -> alias del binder card
        for sku, nombre in self.por_sku.items():
            m = re.fullmatch(r"F(\d{4})", sku)
            if m and nombre.startswith("Binder Card "):
                binder_alias[m[1]] = nombre[12:].split()

        for num, filas in memos.items():
            listas = [p for _, p in filas]
            pref = listas[0]
            for l in listas[1:]:
                i = 0
                while i < min(len(pref), len(l)) and pref[i].lower() == l[i].lower():
                    i += 1
                pref = pref[:i]
            pref = pref[: max(0, min(len(l) for l in listas) - 1)]  # siempre deja ≥1 palabra de color
            ba = binder_alias.get(num)
            if ba and all([w.lower() for w in l[: len(ba)]] == [w.lower() for w in ba] for l in listas):
                pref = ba                                               # el nombre del binder card manda
            if not pref and ba:
                pref = ba
            colores = {c: " ".join(p[len(pref):]) for c, p in filas}
            self.patrones[num] = {"nombre": " ".join(pref), "colores": colores}
            for a in {" ".join(pref), " ".join(ba or [])}:
                if a:
                    self.alias_a_num.setdefault(norm(a), set()).add(num)
        for num, ba in binder_alias.items():
            self.alias_a_num.setdefault(norm(" ".join(ba)), set()).add(num)

    # ---------- resolver pattern ----------
    def _pattern(self, texto: str, numero: str):
        numero = re.sub(r"\D", "", numero or "")
        if numero and numero in self.patrones:
            return numero, "ok", ""
        if numero and not texto:
            return None, "no_encontrado", f"el pattern {numero} no existe en el catálogo"
        nums, estado, sug = _mejor(texto, {k: v for k, v in self.alias_a_num.items()})
        if nums is None:
            return None, "no_encontrado", ("¿quisiste decir " + " / ".join(s.title() for s in sug) + "?") if sug else ""
        if len(nums) > 1:
            lista = ", ".join(sorted(nums))
            return sorted(nums)[0], "revisar", f"hay varios patterns con ese nombre ({lista}); revisa cuál es"
        num = next(iter(nums))
        nota = f"leí '{texto}' como '{self.patrones.get(num, {}).get('nombre', texto)}'" if estado == "corregido" else ""
        return num, estado, nota

    def _candidatos(self, texto: str) -> list[str]:
        """Patterns plausibles para un nombre con posible error, del más al menos parecido."""
        ranking = process.extract(norm(texto), list(self.alias_a_num), scorer=fuzz.ratio, limit=6)
        nums = []
        for alias, score, _ in ranking:
            if score >= 60:
                nums += [n for n in sorted(self.alias_a_num[alias]) if n not in nums]
        return nums

    def _hits(self, num: str, colores: list[dict]) -> int:
        pat = self.patrones[num]["colores"]
        nombres = {norm(v) for v in pat.values()}
        h = 0
        for c in colores:
            cod = re.sub(r"\D", "", c.get("codigo") or "")
            if (cod and cod in pat) or (c.get("nombre") and norm(c["nombre"]) in nombres):
                h += 1
        return h

    # ---------- procesar ----------
    def procesar(self, items: list[dict], sin_colores: str = "todos") -> list[Resultado]:
        """sin_colores: qué hacer con un pattern sin colores ("todos" = incluirlos todos como 🟡; "revisar")."""
        self._sin_colores = sin_colores
        out: list[Resultado] = []
        for it in items:
            tipo = (it.get("tipo") or "memo").lower()
            if tipo.startswith("binder"):
                out += self._binder(it)
            elif tipo.startswith("memo"):
                out += self._memo(it)
            elif tipo.startswith("libre"):
                out += self._libre(it)
            elif tipo.startswith("sku"):
                out += self._sku(it)
            elif tipo.startswith("dinoc") or tipo.startswith("3m"):
                out += self._dinoc(it)
            else:
                out += self._otro(it)
        vistos, unicos = set(), []
        for r in out:                      # quita SKUs repetidos (conserva el primero)
            if r.sku and r.sku in vistos:
                continue
            vistos.add(r.sku)
            unicos.append(r)
        return unicos

    def _binder(self, it):
        texto, num = it.get("pattern", ""), re.sub(r"\D", "", it.get("numero_pattern", "") or "")
        pedido = f"Binder Card {texto or num}"
        if num:
            sku = f"F{num}"
            if sku in self.por_sku:
                return [Resultado(pedido, "ok", sku, self.por_sku[sku])]
        b, estado, sug = _mejor(texto, self.binders)
        if b is None:
            return [Resultado(pedido, "no_encontrado", nota=("¿quisiste decir " + " / ".join(s.title() for s in sug) + "?") if sug else "")]
        sku, nombre = b
        if not re.fullmatch(r"F\d{4}", sku):
            return [Resultado(pedido, "revisar", sku, nombre, "el SKU en el catálogo parece inválido, corrígelo en el Excel")]
        nota = f"leí '{texto}' como '{nombre[12:]}'" if estado == "corregido" else ""
        return [Resultado(pedido, estado, sku, nombre, nota)]

    def _memo(self, it):
        texto, numero = it.get("pattern", ""), it.get("numero_pattern", "")
        etiqueta = (texto or numero).strip()
        num, est_p, nota_p = self._pattern(texto, numero)
        colores_pedidos = it.get("colores") or []
        if texto and not re.sub(r"\D", "", numero or "") and colores_pedidos and est_p != "ok":
            cands = self._candidatos(texto)            # pattern con posible error: probar varios
            if cands:
                mejor = max(cands, key=lambda n: (self._hits(n, colores_pedidos), -cands.index(n)))
                if self._hits(mejor, colores_pedidos) > (self._hits(num, colores_pedidos) if num else -1):
                    num, est_p = mejor, "corregido"
                    nota_p = f"leí '{texto}' como '{self.patrones[mejor]['nombre']}'"
        if num is None:
            return [Resultado(f"{etiqueta} (pattern)", "no_encontrado", nota=nota_p)]
        n_dado = re.sub(r"\D", "", numero or "")
        if n_dado == num and texto:                  # número y nombre dados: ¿coinciden?
            aliases = [a for a, ns in self.alias_a_num.items() if num in ns]
            if aliases and max(fuzz.partial_ratio(norm(texto), a) for a in aliases) < 75:
                est_p = "revisar"
                nota_p = f"el número {num} es '{self.patrones[num]['nombre']}', pero el cliente escribió '{texto}'"
        pat = self.patrones[num]
        res: list[Resultado] = []
        if not colores_pedidos:
            if it.get("todos_los_colores"):
                for cod, col in sorted(pat["colores"].items()):
                    sku = f"M{num} {cod}"
                    res.append(Resultado(f"{etiqueta} (todos)", est_p, sku, self.por_sku[sku], nota_p))
                return res
            if getattr(self, "_sin_colores", "revisar") == "todos":
                for cod, col in sorted(pat["colores"].items()):
                    sku = f"M{num} {cod}"
                    res.append(Resultado(f"{etiqueta} (sin colores)", "revisar", sku, self.por_sku[sku],
                                         "el cliente no indicó colores: se incluyeron todos"))
                return res
            return [Resultado(f"{etiqueta}", "revisar", nota="no se indicaron colores; ¿son todos?")]
        nombre_a_cod = {}
        for cod, col in pat["colores"].items():
            nombre_a_cod.setdefault(norm(col), []).append(cod)
        for c in colores_pedidos:
            nombre, cod = (c.get("nombre") or "").strip(), re.sub(r"\D", "", c.get("codigo") or "")
            pedido = f"{etiqueta} {nombre} {cod}".strip()
            nota_extra = nota_p
            estado = est_p
            if cod:
                if cod in pat["colores"]:
                    real = pat["colores"][cod]
                    if nombre and fuzz.ratio(norm(nombre), norm(real)) < UMBRAL_APROX:
                        estado, nota_extra = "revisar", f"el cliente escribió '{nombre}' pero el código {cod} es '{real}'"
                    sku = f"M{num} {cod}"
                    res.append(Resultado(pedido, estado, sku, self.por_sku[sku], nota_extra))
                    continue
                if not nombre:
                    res.append(Resultado(pedido, "no_encontrado", nota=f"el código {cod} no existe en {pat['nombre'] or num}"))
                    continue
                nota_extra = f"el código {cod} no existe; se buscó por nombre"
            cods, est_c, sug = _mejor(nombre, nombre_a_cod)
            if cods is None:
                s = ("¿quisiste decir " + " / ".join(x.title() for x in sug) + "?") if sug else "color no encontrado"
                res.append(Resultado(pedido, "no_encontrado", nota=s))
                continue
            estado = "corregido" if "corregido" in (est_c, est_p) else ("revisar" if "revisar" in (est_c, est_p) or cod else "ok")
            if est_c == "corregido":
                nota_extra = (nota_extra + "; " if nota_extra else "") + f"leí '{nombre}' como '{pat['colores'][cods[0]]}'"
            for cd in cods:
                sku = f"M{num} {cd}"
                res.append(Resultado(pedido, estado, sku, self.por_sku[sku], nota_extra))
        return res

    # ---------- texto libre: "Gamut Cerulean", "Bixby Macro Mint", "Flow Verdigris & Inlet" ----------
    _SEP = re.compile(r"\s*(?:&|,|;|/|\band\b|\by\b)\s*", re.I)

    def _cs(self, num: str, col: str) -> int:
        """Qué tan bien existe `col` como color del pattern `num` (100 = exacto, 0 = no existe)."""
        nombres = [norm(v) for v in self.patrones[num]["colores"].values()]
        n = norm(col)
        if n in nombres:
            return 100
        mejor = max((fuzz.ratio(n, x) for x in nombres), default=0)
        return int(mejor) if mejor >= UMBRAL_APROX else 0

    def _mejor_corte(self, texto: str):
        """Prueba todos los cortes 'pattern | color' y devuelve (num, puntaje_pattern, color, ambiguo, nombre_dado)."""
        tokens = texto.split()
        aliases = list(self.alias_a_num)
        mejor = None
        for k in range(len(tokens), 0, -1):
            pat, col = " ".join(tokens[:k]), " ".join(tokens[k:])
            n = norm(pat)
            if n in self.alias_a_num:
                ps, nums = 100, self.alias_a_num[n]
            else:
                f = process.extractOne(n, aliases, scorer=fuzz.ratio, score_cutoff=85)
                if not f:
                    continue
                ps, nums = int(f[1]), self.alias_a_num[f[0]]
            num = sorted(nums)[0]
            if col:
                puntaje = ps + (self._cs(num, col) if len(nums) == 1 else self._cs(num, col))
            else:
                puntaje = ps + 90                       # el texto es solo un pattern (sin color)
            if mejor is None or puntaje > mejor[0]:
                mejor = (puntaje, num, ps, col, len(nums) > 1, pat)
        return None if mejor is None else mejor[1:]

    def _libre(self, it):
        texto = re.sub(r"(?i)\bcolou?rs?\b\s*:?", " ", it.get("texto", "")).strip(" .:-")
        if not texto:
            return []
        segmentos = [s.strip() for s in self._SEP.split(texto) if s.strip()]
        # 1) ¿la línea completa es 'pattern + color' (el color podría llevar "and" o "&")?
        corte = self._mejor_corte(texto)
        if corte and corte[1] == 100 and corte[2] and self._cs(corte[0], corte[2]) == 100:
            num, ps, col, amb, dado = corte
            colores = [col]
        else:
            corte = self._mejor_corte(segmentos[0]) if segmentos else None
            if not corte:
                tk = texto.split()
                sug = []
                for pref in (" ".join(tk[:2]), tk[0]):
                    sug += [s for s in _mejor(pref, self.alias_a_num)[2] if s not in sug]
                nota = ("¿quisiste decir " + " / ".join(s.title() for s in sug[:3]) + "?") if sug else "no reconocí el pattern"
                return [Resultado(texto, "no_encontrado", nota=nota)]
            num, ps, col, amb, dado = corte
            colores = ([col] if col else []) + segmentos[1:]
        pat = self.patrones[num]["nombre"]
        res = self._memo({"pattern": pat, "numero_pattern": num, "tipo": "memo",
                          "colores": [{"nombre": c, "codigo": ""} for c in colores], "todos_los_colores": False})
        for r in res:
            if ps < 100 and r.estado == "ok":
                r.estado = "corregido"
            if ps < 100:
                r.nota = (f"leí '{dado}' como '{pat}'" + ("; " + r.nota if r.nota else ""))
            if amb:
                r.estado = "revisar"
                r.nota = (r.nota + "; " if r.nota else "") + "hay varios patterns con ese nombre, revisa cuál es"
        return res

    def _sku(self, it):
        """El cliente ya dio el SKU: se verifica que exista y que el nombre coincida."""
        dado = re.sub(r"\s+", " ", (it.get("sku") or "").strip())
        nombre, cant = (it.get("pattern") or "").strip(), str(it.get("cantidad") or "")
        real = self.sku_lower.get(dado.lower())
        if real:
            cat = self.por_sku[real]
            estado, notas = "ok", []
            if real in {s for s, _ in self.sku_sospechosos}:
                estado = "revisar"
                notas.append("el SKU en el catálogo parece inválido, corrígelo en el Excel")
            elif nombre and fuzz.partial_ratio(norm(nombre), norm(cat)) < 70:
                estado = "revisar"
                notas.append(f"el SKU es '{cat}', pero el cliente escribió '{nombre}'")
            return [Resultado(dado, estado, real, cat, "; ".join(notas), cant)]
        if nombre:                                   # el SKU no existe: se intenta por nombre
            r = self._otro({"pattern": nombre})[0]
            if r.sku:
                r.estado, r.nota, r.cantidad = "revisar", f"el SKU {dado} no existe; lo encontré por nombre", cant
                return [r]
        return [Resultado(f"{nombre} {dado}".strip(), "no_encontrado", nota=f"el SKU {dado} no existe en el catálogo", cantidad=cant)]

    def _dinoc(self, it):
        """3M DI-NOC: el cliente da el código (FW-1021) y el SKU del catálogo es M + código (MFW-1021)."""
        codigos = it.get("codigos") or ([it["pattern"]] if it.get("pattern") else [])
        validos = {norm(k[1:]): k for k in self.por_sku if re.fullmatch(r"M[A-Z]{2,3}-\d.*", k)}
        completos = {norm(k): k for k in validos.values()}
        out = []
        for cod in codigos:
            n = norm(cod)
            if n not in validos and n in completos:      # el cliente dio el SKU completo (MFW1021)
                n = norm(completos[n][1:])
            if n in validos:
                sku = validos[n]
                out.append(Resultado(cod.upper(), "ok", sku, self.por_sku[sku]))
                continue
            # no se autocorrige (un dígito distinto es OTRO producto): solo se sugiere
            cerca = [r[0] for r in process.extract(n, list(validos), scorer=fuzz.ratio, limit=3) if r[1] >= 70]
            sug = "¿quisiste decir " + " / ".join(validos[x][1:] for x in cerca) + "?" if cerca else "ese código no existe en el catálogo"
            out.append(Resultado(cod.upper(), "no_encontrado", nota=sug))
        return out

    def _otro(self, it):
        texto = " ".join(filter(None, [it.get("pattern", ""), *[c.get("nombre", "") for c in it.get("colores") or []]]))
        nombres = {norm(v): k for k, v in self.por_sku.items()}
        top = process.extract(norm(texto), list(nombres), scorer=fuzz.token_set_ratio, limit=3)
        if top and top[0][1] >= 95 and (len(top) < 2 or top[0][1] - top[1][1] >= 3):
            sku = nombres[top[0][0]]
            return [Resultado(texto, "ok", sku, self.por_sku[sku])]
        if top and top[0][1] >= 80:
            sku = nombres[top[0][0]]
            return [Resultado(texto, "revisar", sku, self.por_sku[sku], "coincidencia aproximada, confirma")]
        return [Resultado(texto, "no_encontrado", nota="no encontré nada parecido")]
