# Robo gratuito: baixa dados oficiais (CVM e B3) e gera data/mercado.json
import io, re, csv, json, time, zipfile, datetime as dt, requests

HOJE = dt.date.today()
ISIN2T = {}
NOMES = {}

def norm(x):
    import unicodedata
    x = unicodedata.normalize("NFD", x.upper())
    return re.sub(r"[^A-Z0-9]", "", "".join(c for c in x if not unicodedata.combining(c)))
TICKER_CNPJ = {"RURA11": "42.479.593/0001-60"}
MEUS = ["AAZQ11","AGRX11","CPTR11","FGAA11","GARE11","GGRC11","LIFE11","MANA11","MCRE11","RURA11","RZAG11","SNEL11","VGIA11","VISC11","WHGR11","XPCA11"]
ST = {}
FX_DADOS = {}

def baixar(url):
    r = requests.get(url, timeout=300, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.content

def num(x):
    try:
        return float(str(x).replace(",", "."))
    except Exception:
        return None

def col(row, *nomes):
    for k in row:
        kl = k.lower()
        if all(n in kl for n in nomes):
            return row[k]
    return None

def cvm(ano):
    z = zipfile.ZipFile(io.BytesIO(baixar(
        "https://dados.cvm.gov.br/dados/FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_%d.zip" % ano)))
    out = {}
    for n in z.namelist():
        k = "geral" if "_geral_" in n else "compl" if "_complemento_" in n else "ap" if "_ativo_passivo_" in n else None
        if k:
            out[k] = list(csv.DictReader(io.TextIOWrapper(z.open(n), encoding="latin-1"), delimiter=";"))
        elif n.lower().endswith(".csv"):
            try:
                cab = io.TextIOWrapper(z.open(n), encoding="latin-1").readline().strip().split(";")
                ST.setdefault("fii_outros_arquivos", {})[re.sub(r"\d{4}", "AAAA", n)] = cab[:45]
            except Exception:
                pass
    return out

GEST_FIX = [("BTG", "BTG Pactual"), ("CAPITANIA", "Capit\u00e2nia"), ("VALORA", "Valora"),
            ("SPARTA", "Sparta"), ("CERES", "Ceres")]

def gestora_limpa(g):
    """Em alguns Fiagros a CVM grava o NOME DO FUNDO no campo da gestora. Troca pelo nome da gestora."""
    g = (g or "").strip()
    if not g:
        return None
    up = g.upper()
    parece_fundo = re.search(r"\bFUNDO\b|\bFIAGRO\b|\bFIDC\b|\bCLASSE\b", up) and "GESTORA" not in up and "ASSET" not in up
    if not parece_fundo:
        return g[:60]
    for ini, nome in GEST_FIX:
        if up.startswith(ini):
            return nome
    return up.split()[0].capitalize()

def fiagro_campos(r):
    """Campos uteis do informe mensal de Fiagro: gestora, composicao da carteira (% do total investido) e cotistas."""
    def s(k):
        return (r.get(k) or "").strip() or None
    ti = num(r.get("Total_Investido")) or num(r.get("Valor_Ativo")) or 0
    def p(*ks):
        tot, ok = 0.0, False
        for k in ks:
            v = num(r.get(k))
            if v is not None:
                tot += v
                ok = True
        return round(tot / ti * 100, 1) if ok and ti > 0 else None
    # cra, cri e cpr sao titulos de credito; cf = cotas de outros fundos (Fiagro, FIDC, FII); imv = imoveis rurais; par = participacoes
    cmp_ = {"cra": p("CRA"), "cri": p("CRI"), "cpr": p("CPR"), "cf": p("Cotas_Fundos_Investimento"),
            "imv": p("Imoveis_Rurais"), "par": p("Participacoes_Societarias")}
    cmp_ = {k: v for k, v in cmp_.items() if v is not None and v > 0}
    if sum(cmp_.values()) > 105:  # soma absurda: dado inconsistente, melhor sem dado
        cmp_ = {}
    return {"gest": gestora_limpa(s("Nome_Gestor")), "cmp": cmp_ or None,
            "cot": int(num(r.get("Numero_Cotistas")) or 0) or None}

def fiagro():
    """Informes mensais de Fiagro (conjunto separado da CVM, ultimos 12 meses)."""
    a, m = HOJE.year, HOJE.month
    tk, hs, arqs, nlin = {}, {}, {}, 0
    for _ in range(13):
        m -= 1
        if m == 0:
            a, m = a - 1, 12
        ym = "%d%02d" % (a, m)
        try:
            z = zipfile.ZipFile(io.BytesIO(baixar(
                "https://dados.cvm.gov.br/dados/FIAGRO/DOC/INF_MENSAL/DADOS/inf_mensal_fiagro_%s.zip" % ym)))
        except Exception:
            continue
        for n in z.namelist():
            if not n.lower().endswith(".csv"):
                continue
            rows = list(csv.DictReader(io.TextIOWrapper(z.open(n), encoding="latin-1"), delimiter=";"))
            if rows:
                arqs.setdefault(n.replace(ym, "AAAAMM"), list(rows[0].keys())[:60])
            for r in rows:
                nlin += 1
                cnpj = col(r, "cnpj")
                ref = col(r, "data_ref") or col(r, "competencia") or col(r, "dt_comptc")
                if not cnpj or not ref:
                    continue
                if "Nome_Gestor" in r:  # arquivo principal (nao o de subclasses)
                    kk = re.sub(r"\D", "", cnpj)
                    ver = num(r.get("Versao")) or 0
                    old = FX_DADOS.get(kk)
                    if old is None or (ref, ver) >= (old["ref"], old["ver"]):
                        FX_DADOS[kk] = {"ref": ref, "ver": ver, "row": dict(r)}
                isin = (col(r, "isin") or "").strip()
                if isin.startswith("BR") and "CTF" in isin:
                    tk[cnpj] = isin[2:6] + "11"
                if isin in ISIN2T:
                    tk[cnpj] = ISIN2T[isin]
                for k, v in r.items():
                    if v and re.fullmatch(r"[A-Z]{4}11", v.strip()) and any(x in k.lower() for x in ("negoc", "ticker", "codigo")):
                        tk[cnpj] = v.strip()
                vp, dy = num(col(r, "valor_patrimonial")), num(col(r, "dividend_yield"))
                am = num(col(r, "amortizacao"))
                p = hs.setdefault(cnpj, {}).get(ref, (0, None, None, None))
                hs[cnpj][ref] = (0, vp or p[1], dy or p[2], am or p[3])
    vs = sorted(v[2] for mm in hs.values() for v in mm.values() if v[2])
    med = vs[len(vs) // 2] if vs else None
    ST["fiagro_dy_mediana_original"] = med
    ST["fiagro"] = {"arquivos": arqs, "linhas": nlin, "cnpjs": len(hs), "com_ticker": len([c for c in hs if c in tk])}
    return tk, hs

BASE = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_%s.ZIP"

def ler_cotahist(conteudo, D):
    z = zipfile.ZipFile(io.BytesIO(conteudo))
    for l in io.TextIOWrapper(z.open(z.namelist()[0]), encoding="latin-1"):
        if l[:2] != "01" or l[24:27] != "010":
            continue
        t = l[12:24].strip()
        if len(t) == 6 and t.endswith("11"):
            ISIN2T[l[230:242].strip()] = t
            NOMES[norm(l[27:39] + l[39:49])] = t
            NOMES.setdefault(norm(l[27:39]), t)
            D.setdefault(t, {})[l[2:10]] = (int(l[108:121]) / 100, int(l[170:188]) / 100)

def cotacoes():
    """Tenta o arquivo anual; se nao existir, usa mensais (meses fechados) + diarios do mes corrente."""
    D, erros, usados = {}, [], []
    def tentar(nome):
        try:
            ler_cotahist(baixar(BASE % nome), D)
            usados.append(nome)
            return True
        except Exception as e:
            erros.append("%s: %s" % (nome, str(e)[:70]))
            return False
    if not tentar("A%d" % HOJE.year):
        ref = HOJE.replace(day=1)
        for _ in range(2):  # dois meses fechados
            ref = ref - dt.timedelta(days=1)
            tentar("M%02d%d" % (ref.month, ref.year))
            ref = ref.replace(day=1)
        dia = HOJE.replace(day=1)
        while dia <= HOJE:  # dias uteis do mes corrente
            if dia.weekday() < 5:
                tentar("D%02d%02d%d" % (dia.day, dia.month, dia.year))
            dia += dt.timedelta(days=1)
        if not D:  # ultima tentativa: ultimos 45 dias
            for k in range(1, 46):
                dia = HOJE - dt.timedelta(days=k)
                if dia.weekday() < 5:
                    tentar("D%02d%02d%d" % (dia.day, dia.month, dia.year))
    ST["b3_arquivos"] = "%d ok" % len(usados) + (" (ex.: %s)" % usados[-1] if usados else "")
    if erros:
        ST["b3_erros"] = erros[:4]
    return {t: sorted((d, p, v) for d, (p, v) in dd.items()) for t, dd in D.items()}

def preco_12m():
    """Fechamento de cada fundo ~12 meses atras (arquivo mensal ou, se faltar, o anual daquele ano)."""
    alvo = HOJE - dt.timedelta(days=365)
    ini, fim = (alvo - dt.timedelta(days=10)).strftime("%Y%m%d"), alvo.strftime("%Y%m%d")
    for nome in ("M%02d%d" % (alvo.month, alvo.year), "A%d" % alvo.year):
        P = {}
        try:
            z = zipfile.ZipFile(io.BytesIO(baixar(BASE % nome)))
            for l in io.TextIOWrapper(z.open(z.namelist()[0]), encoding="latin-1"):
                if l[:2] != "01" or l[24:27] != "010" or not (ini <= l[2:10] <= fim):
                    continue
                t = l[12:24].strip()
                if len(t) == 6 and t.endswith("11") and (t not in P or l[2:10] >= P[t][0]):
                    P[t] = (l[2:10], int(l[108:121]) / 100)
        except Exception as e:
            ST.setdefault("p12_erros", []).append("%s: %s" % (nome, str(e)[:60]))
            continue
        if P:
            ST["p12"] = "%s ok: %d fundos" % (nome, len(P))
            return {t: v[1] for t, v in P.items()}
    return {}

def kn(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())

def vcol(r, *nomes):
    """Soma dos valores das colunas cujo nome normalizado esta em nomes."""
    t = 0.0
    for k, v in r.items():
        if kn(k) in nomes and v not in (None, ""):
            x = num(v)
            if x:
                t += x
    return t

FAM = ["cri", "cra", "lci", "lig", "letrashipotecarias", "letrasimobiliariasgarantidas", "certificadosrecebiveisimobiliarios"]

def rec_val(r):
    """Soma de recebiveis: todas as colunas cujo nome comeca com CRI, CRA, LCI, LIG ou letras
    (na CVM atual: CRI, CRI_CRA, Letras_Hipotecarias, LCI, LCI_LCA, LIG). Sao colunas distintas, entao soma todas.
    Devolve (achou_alguma_coluna, valor)."""
    cols = [k for k in r if any(kn(k).startswith(f) for f in FAM)]
    return bool(cols), sum((num(r[k]) or 0) for k in cols)

def seg_row(r):
    """Classifica o fundo pela composicao da carteira (informe mensal da CVM, arquivo ativo_passivo).
    Devolve (segmento, % imoveis, % recebiveis, % cotas de FII) ou None se nao der para calcular.
    segmento: tij (imoveis), papel (CRI/LCI/LH/LIG), fof (cotas de FII), hib (misto)."""
    imov = vcol(r, "direitosbensimoveis")
    if not imov:
        imov = vcol(r, "terrenos", "imoveisrendaacabados", "imoveisrendaconstrucao",
                    "imoveisvendaacabados", "imoveisvendaconstrucao", "outrosdireitosreais")
    achou, rec = rec_val(r)
    if not achou:
        return None  # sem coluna de recebiveis: nao classifica (o app oculta o fundo)
    fii = vcol(r, "fii", "cotasfii", "cotasdefii")
    tot = vcol(r, "totalinvestido")
    if tot <= 0:
        tot = imov + rec + fii
    if tot <= 0:
        return None
    pi, pr, pf = imov / tot * 100, rec / tot * 100, fii / tot * 100
    if pr >= 60:
        sg = "papel"
    elif pi >= 60 and pr <= 25:
        sg = "tij"
    elif pf >= 60:
        sg = "fof"
    else:
        sg = "hib"
    return sg, round(pi, 1), round(pr, 1), round(pf, 1)

TRIM_U = {}
TRIM_COLS = {}

def trimestral():
    """Informe trimestral de FII (CVM). Le os arquivos por nome:
    imovel (vacancia e inadimplencia, ponderadas pelo valor investido), complemento (indexadores da receita e
    vencimento dos contratos), renda_acabado_inquilino (concentracao de inquilinos e de setores) e ativo
    (concentracao dos ativos de fundos de papel). Devolve {cnpj_digitos: {campo: valor}}."""
    dados = {"imovel": {}, "compl": {}, "inq": {}, "ativo": {}}
    def guarda(tipo, cn, rf, vr, linha):
        d = dados[tipo].setdefault(cn, {})
        d.setdefault((rf, vr), []).append(linha)
    for ano in (HOJE.year - 1, HOJE.year):
        try:
            z = zipfile.ZipFile(io.BytesIO(baixar(
                "https://dados.cvm.gov.br/dados/FII/DOC/INF_TRIMESTRAL/DADOS/inf_trimestral_fii_%d.zip" % ano)))
        except Exception as e:
            ST.setdefault("trim_erros", []).append("%d: %s" % (ano, str(e)[:60]))
            continue
        for n in z.namelist():
            nl = n.lower()
            if not nl.endswith(".csv"):
                continue
            if re.search(r"fii_imovel_\d{4}\.csv$", nl):
                tipo = "imovel"
            elif re.search(r"fii_complemento_\d{4}\.csv$", nl):
                tipo = "compl"
            elif "renda_acabado_inquilino" in nl:
                tipo = "inq"
            elif re.search(r"fii_ativo_\d{4}\.csv$", nl):
                tipo = "ativo"
            else:
                continue
            try:
                rows = list(csv.DictReader(io.TextIOWrapper(z.open(n), encoding="latin-1"), delimiter=";"))
            except Exception:
                continue
            for r in rows:
                cn = col(r, "cnpj")
                rf = col(r, "data_ref") or ""
                if not cn or not rf:
                    continue
                try:
                    vr = int(col(r, "versao") or 0)
                except Exception:
                    vr = 0
                guarda(tipo, re.sub(r"\D", "", cn), rf, vr, r)
    def ultimas(tipo):
        out = {}
        for cn, d in dados[tipo].items():
            k = max(d)
            out[cn] = (k[0], d[k])
        TRIM_U[tipo] = out
        for _, (_, ls_) in list(out.items())[:1]:
            TRIM_COLS[tipo] = list(ls_[0].keys())
        return out
    def esc_de(vals):
        vals = [v for v in vals if v is not None]
        return 100 if vals and max(vals) <= 1.0 else 1
    res = {}
    # imoveis: vacancia e inadimplencia
    U = ultimas("imovel")
    esc = esc_de([num(r.get("Percentual_Vacancia")) for _, ls in U.values() for r in ls])
    ST["trim_vac_escala"] = esc
    CLASSES = {}
    DESCARTA = []
    for cn, (rf, ls) in U.items():
        if any("Classe" in r for r in ls):
            sel = [r for r in ls if "renda" in (r.get("Classe") or "").lower() and "acab" in (r.get("Classe") or "").lower()]
        else:
            sel = ls
        for r in ls:
            CLASSES[(r.get("Classe") or "").strip()] = CLASSES.get((r.get("Classe") or "").strip(), 0) + 1
        def pond(campo):
            pares = []
            for r in sel:
                x = num(r.get(campo))
                if x is not None:
                    pares.append((x, r))
            if not pares:
                return None
            # escolhe UMA coluna de peso para o fundo inteiro (nunca mistura % com area).
            # Prefere o % do valor investido, depois o % da receita; area so em ultimo caso.
            def cobre(wc):
                return len([1 for _, r in pares if (num(r.get(wc)) or 0) > 0])
            pesos = ("Percentual_Imovel_Total_Investido", "Percentual_Receitas_FII")
            melhor = next((wc for wc in pesos if cobre(wc) == len(pares)), None)
            if melhor is None:
                cand = max(pesos, key=cobre)
                if cobre(cand) * 2 >= len(pares):
                    melhor = cand
            if melhor is None and cobre("Area") == len(pares):
                melhor = "Area"
            if melhor:
                ws = [(x, num(r.get(melhor))) for x, r in pares]
                ws = [(x, w) for x, w in ws if w and w > 0]
                return sum(x * w for x, w in ws) / sum(w for _, w in ws)
            return sum(x for x, _ in pares) / len(pares)
        vv, ii = pond("Percentual_Vacancia"), pond("Percentual_Inadimplencia")
        d = res.setdefault(cn, {})
        d["vac"] = round(vv * esc, 1) if vv is not None and 0 <= vv * esc < 90 else None
        if vv is not None and vv * esc >= 90:
            DESCARTA.append(cn)  # ex.: shoppings que gravam "1" querendo dizer 1%
        d["inad"] = round(ii * esc, 1) if ii is not None and 0 <= ii * esc <= 100 else None
    ST["trim_vac_descartada"] = len(DESCARTA)
    ST["trim_classes"] = dict(sorted(CLASSES.items(), key=lambda kv: -kv[1])[:12])
    # complemento: indexadores da receita e vencimento dos contratos em 12 meses
    U = ultimas("compl")
    cps = {"ix_igpm": "Percentual_Indexador_Receita_FII_IGPM", "ix_ipca": "Percentual_Indexador_Receita_FII_IPCA",
           "ix_inpc": "Percentual_Indexador_Receita_FII_INPC", "ix_incc": "Percentual_Indexador_Receita_FII_INCC"}
    faixas = ["Ate_3Meses", "3a6Meses", "6a9Meses", "9a12Meses"]
    todos = [num(r.get(c)) for _, ls in U.values() for r in ls for c in cps.values()]
    esc2 = esc_de(todos)
    ST["trim_compl_escala"] = esc2
    for cn, (rf, ls) in U.items():
        r = ls[-1]
        d = res.setdefault(cn, {})
        for k, c in cps.items():
            x = num(r.get(c))
            d[k] = round(x * esc2, 1) if x is not None else None
        fx = [num(r.get("Percentual_Vencimento_Receita_FII_Faixa_" + f)) for f in faixas]
        d["venc12"] = round(sum(x for x in fx if x is not None) * esc2, 1) if any(x is not None for x in fx) else None
        if sum((d[k] or 0) for k in cps) == 0:  # indexadores todos zerados = fundo nao informou
            for k in cps:
                d[k] = None
            if not d["venc12"]:
                d["venc12"] = None
    # inquilinos: maior inquilino e maior setor (participacao na receita do fundo)
    U = ultimas("inq")
    esc3 = esc_de([num(r.get("Percentual_Receitas_FII")) for _, ls in U.values() for r in ls])
    for cn, (rf, ls) in U.items():
        pr = [(num(r.get("Percentual_Receitas_FII")) or 0, (r.get("Setor_Atuacao") or "").strip()) for r in ls]
        if not pr:
            continue
        st_ = {}
        for x, sx in pr:
            st_[sx] = st_.get(sx, 0) + x
        top = max(st_.items(), key=lambda kv: kv[1])
        d = res.setdefault(cn, {})
        mx = max(x for x, _ in pr) * esc3
        d["inq1"] = round(mx, 1) if mx > 0 else None
        anon = (not top[0]) or re.match(r"^setor\w{0,2}$", top[0].strip().lower()) is not None
        ruim = anon or top[1] <= 0 or top[1] * esc3 > 100.5  # soma acima de 100% = dado inconsistente
        d["setor1"] = None if ruim else top[0]
        d["setor1p"] = None if ruim else round(top[1] * esc3, 1)
        if d["inq1"] is not None and d["inq1"] > 100.5:
            d["inq1"] = None
    # ativos de fundos de papel: maior ativo e maior emissor (% do valor total listado)
    U = ultimas("ativo")
    for cn, (rf, ls) in U.items():
        tot, por_ativo, por_emis = 0.0, {}, {}
        for r in ls:
            v = num(r.get("Valor"))
            if not v or v <= 0:
                continue
            tot += v
            emi = (r.get("Emissor") or "").strip()
            # um ativo = emissor + emissao + serie + codigo (CRIs diferentes da mesma securitizadora sao ativos diferentes)
            a = "|".join((r.get(c_) or "").strip() for c_ in ("Tipo", "Emissor", "Emissao", "Serie", "Codigo_Acao", "Nome_Ativo"))
            por_ativo[a] = por_ativo.get(a, 0) + v
            ek = re.sub(r"\D", "", r.get("CNPJ_Emissor") or "") or re.sub(r"\s+-\s+(CRI|CRA).*$", "", emi)
            if ek:
                por_emis[ek] = por_emis.get(ek, 0) + v
        if tot > 0:
            d = res.setdefault(cn, {})
            d["ativo1"] = round(max(por_ativo.values()) / tot * 100, 1)
            d["emis1"] = round(max(por_emis.values()) / tot * 100, 1) if por_emis else None
    ST["trim_cnpjs"] = len(res)
    return res

def pct_mes(x, vp):
    """O campo de yield mensal da CVM vem em fracao (0,0089), em percentual (0,89) ou em R$ por cota (0,09),
    conforme o administrador. Devolve % ao mes sobre o valor patrimonial (faixa plausivel: 0,25 a 3,5)."""
    for c in (x * 100, x, (x / vp * 100) if vp else None):
        if c is not None and 0.25 <= c <= 3.5:
            return c
    return None

# ---- Referencias de renda fixa (Banco Central, SGS): CDI dos ultimos 12 meses e CDI atual ----
def bcb(serie, ultimos):
    """Ultimos N valores de uma serie do SGS (API publica do Banco Central, sem chave)."""
    url = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.%d/dados/ultimos/%d?formato=json" % (serie, ultimos)
    erro = ""
    for k in range(3):
        try:
            r = requests.get(url, timeout=40, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            r.raise_for_status()
            d = r.json()
            if isinstance(d, list) and d:
                return d
            erro = "resposta vazia"
        except Exception as e:
            erro = str(e)[:70]
        time.sleep(2)
    raise RuntimeError("SGS %d: %s" % (serie, erro))

def _data_br(s):
    d, m, a = s.split("/")
    return dt.date(int(a), int(m), int(d))

def cdi_12m(linhas, hoje=None):
    """Compoe os 12 ultimos meses FECHADOS do CDI acumulado no mes (serie 4391, em % a.m.).
    Ignora o mes corrente (parcial) e exige 12 meses seguidos."""
    hoje = hoje or HOJE
    mes = {}
    for l in linhas:
        d = _data_br(l["data"])
        v = float(str(l["valor"]).replace(",", "."))
        if (d.year, d.month) < (hoje.year, hoje.month):
            mes[(d.year, d.month)] = v
    ch = sorted(mes)[-12:]
    if len(ch) < 12:
        raise ValueError("so %d meses fechados do CDI" % len(ch))
    for a, b in zip(ch, ch[1:]):
        if (b[0] * 12 + b[1]) - (a[0] * 12 + a[1]) != 1:
            raise ValueError("faltam meses no CDI")
    acc = 1.0
    for c in ch:
        acc *= 1 + mes[c] / 100
    r = (acc - 1) * 100
    if not (0 < r < 60):
        raise ValueError("CDI 12m fora do esperado: %.2f" % r)
    return {"cdi12": round(r, 2), "ini": "%d-%02d" % ch[0], "fim": "%d-%02d" % ch[-1]}

def cdi_atual(linhas):
    l = sorted(linhas, key=lambda z: _data_br(z["data"]))[-1]
    v = float(str(l["valor"]).replace(",", "."))
    if not (0 < v < 60):
        raise ValueError("CDI a.a. fora do esperado: %s" % v)
    return {"cdi_aa": round(v, 2), "cdi_aa_data": _data_br(l["data"]).isoformat()}

def bench_obter(arquivo="data/mercado.json"):
    """Devolve o bloco 'bench'. Se o Banco Central falhar, reaproveita o do arquivo anterior (marcado como defasado)."""
    try:
        b = cdi_12m(bcb(4391, 16))
        b.update(cdi_atual(bcb(4389, 5)))
        b["atualizado"] = HOJE.isoformat()
        b["fonte"] = "Banco Central do Brasil, SGS 4391 e 4389"
        ST["bench"] = "ok: CDI 12m %.2f%% (%s a %s), CDI atual %.2f%% a.a." % (b["cdi12"], b["ini"], b["fim"], b["cdi_aa"])
        return b
    except Exception as e:
        ST["bench_erro"] = str(e)[:90]
        try:
            ant = json.load(open(arquivo, encoding="utf-8")).get("bench")
            if isinstance(ant, dict) and ant.get("cdi12") is not None:
                ant["defasado"] = True
                ST["bench"] = "defasado: usando o de %s" % ant.get("atualizado", "?")
                return ant
        except Exception:
            pass
        ST["bench"] = "indisponivel"
        return None

# ---- Proventos pagos (Fundos.NET, Aviso aos Cotistas estruturado) ----
def _dparse(s):
    s = (s or "").strip()[:10]
    for f in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, f).date()
        except Exception:
            pass
    return None

def _fparse(s):
    s = (s or "").strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except Exception:
        return None

def prov_eventos(raw):
    """Le o XML de um aviso e devolve [(pagamento, data_base, valor_por_cota)] so de rendimentos."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(raw)
    for el in root.iter():
        el.tag = el.tag.split("}")[-1]
    ev, tags = [], set()
    for el in root.iter():
        tg = el.tag.lower()
        tags.add(el.tag)
        if tg not in ("rendimento", "provento"):
            continue
        kids = {(k.tag or "").lower(): (k.text or "") for k in el}
        pg = next((v for k, v in kids.items() if "datapag" in k), None)
        db = next((v for k, v in kids.items() if "database" in k or "datacom" in k), None)
        vl = next((v for k, v in kids.items() if "valorprovento" in k and "cota" in k), None) or \
             next((v for k, v in kids.items() if "valorprovento" in k), None)
        p, v = _dparse(pg), _fparse(vl)
        if p and v and v > 0:
            ev.append((p, _dparse(db), v))
    return ev, tags

def prov_limpar(lst):
    """Um valor por data-base: avisos corrigidos e componentes repetem o mesmo pagamento."""
    g = {}
    for p, b, v in lst:
        g.setdefault(b or p[:7], []).append((p, b, v))
    unicos = sorted(c[0][2] for c in g.values() if len(set(x[2] for x in c)) == 1)
    todos = sorted(x[2] for c in g.values() for x in c)
    ref = (unicos or todos)
    md = ref[len(ref) // 2] if ref else 0
    out = []
    for k, c in g.items():
        if len(c) == 1 or not md:
            out.append(list(c[-1]))
            continue
        out.append(list(min(c, key=lambda x: (abs(__import__("math").log(x[2] / md)), x[0]))))
    return sorted(out)

PROV_EXTRAS_MAX = 100
PROV_DIAS = 7

def prov_alvos(F):
    """Fundos do mercado que o app pode sugerir (mesma faixa dos filtros do app, com folga)."""
    ex = []
    for t, f in (F or {}).items():
        if t in MEUS or not f.get("cnpj"):
            continue
        pvp, dy, liq = f.get("pvp"), f.get("dy"), f.get("liq") or 0
        if pvp is None or liq < 400:
            continue
        if 0.75 <= pvp <= 1.1 and (dy is None or 9 <= dy <= 21):
            ex.append((liq, t))
    ex.sort(reverse=True)
    return [t for _, t in ex[:PROV_EXTRAS_MAX]]

PROV_MAX_RUN = 30
PROV_WORKERS = 4

def prov_fnet(tick, F=None):
    """Busca avisos de proventos em rodizio: a cada execucao atualiza so os fundos mais antigos (no maximo
    PROV_MAX_RUN), cada um no maximo a cada PROV_DIAS dias. Nunca derruba o robo."""
    import base64
    from concurrent.futures import ThreadPoolExecutor
    H = {"User-Agent": "Mozilla/5.0", "Accept": "application/json, text/plain, */*",
         "Referer": "https://fnet.bmfbovespa.com.br/fnet/publico/abrirGerenciadorDocumentosCVM"}
    ini = (HOJE - dt.timedelta(days=430))
    inv = {}
    for c, t in tick.items():
        inv.setdefault(t, re.sub(r"\D", "", c))
    for t, c in TICKER_CNPJ.items():
        inv[t] = re.sub(r"\D", "", c)
    extras = prov_alvos(F)
    for t in extras:
        inv.setdefault(t, re.sub(r"\D", "", F[t]["cnpj"]))
    try:
        _m = json.load(open("data/mercado.json", encoding="utf-8"))
        prev = _m.get("prov", {})
        tent = dict(((_m.get("status") or {}).get("prov") or {}).get("tentados") or {})
    except Exception:
        prev, tent = {}, {}
    alvos = [t for t in list(MEUS) + extras if inv.get(t)]
    sem_cnpj = [t for t in list(MEUS) + extras if not inv.get(t)]
    due = []
    for i, t in enumerate(alvos):
        u = _dparse(tent.get(t))
        if u is None or (HOJE - u).days >= PROV_DIAS:
            due.append((u or dt.date(2000, 1, 1), i, t))
    due.sort()
    lote = [t for _, _, t in due[:PROV_MAX_RUN]]
    out = dict(prev)
    dg = {"fundos_ok": 0, "eventos": 0, "sem_cnpj": sem_cnpj, "erros": {}, "exemplo": None, "extras": len(extras),
          "em": HOJE.isoformat(), "buscados": len(lote), "pendentes": max(0, len(due) - len(lote)),
          "tentados": tent}
    if not lote:
        dg["cache"] = "todos atualizados nos ultimos %d dias" % PROV_DIAS
        dg["fundos_ok"] = len(out)
        return out, dg
    S_ = requests.Session()
    S_.headers.update(H)

    def baixa(d):
        rr = S_.get("https://fnet.bmfbovespa.com.br/fnet/publico/downloadDocumento",
                    params={"id": d.get("id")}, timeout=60)
        raw = rr.content.strip().strip(b'"')
        if not raw.startswith(b"<"):
            raw = base64.b64decode(raw)
        return prov_eventos(raw)[0]

    for t in lote:
        cnpj = inv[t]
        try:
            docs = []
            for tipo in (41, None):
                prm = {"d": 0, "s": 0, "l": 100, "o[0][dataEntrega]": "desc", "cnpjFundo": cnpj,
                       "idCategoriaDocumento": 14, "dataInicial": ini.strftime("%d/%m/%Y"),
                       "dataFinal": HOJE.strftime("%d/%m/%Y")}
                if tipo:
                    prm["idTipoDocumento"] = tipo
                r = S_.get("https://fnet.bmfbovespa.com.br/fnet/publico/pesquisarGerenciadorDocumentosDados",
                           params=prm, timeout=60)
                r.raise_for_status()
                docs = r.json().get("data", []) or []
                if docs:
                    break
            if dg["exemplo"] is None and docs:
                dg["exemplo"] = {k: str(v)[:40] for k, v in list(docs[0].items())[:12]}
            evs, falhas = {}, 0

            def um(d):
                try:
                    return baixa(d)
                except Exception as ex:
                    return ex

            sel = docs[:(40 if t in MEUS else 24)]
            with ThreadPoolExecutor(max_workers=PROV_WORKERS) as ex:
                for res in ex.map(um, sel):
                    if isinstance(res, Exception):
                        falhas += 1
                        dg["erros"].setdefault(t, str(res)[:60])
                        continue
                    for p, b, v in res:
                        evs[(p, round(v, 6))] = b
            lst = prov_limpar(sorted([[p.isoformat(), b.isoformat() if b else None, v] for (p, v), b in evs.items()]))
            antigo = prev.get(t) or []
            if lst and (not antigo or len(lst) >= 0.7 * len(antigo)):
                out[t] = lst
                dg["fundos_ok"] += 1
                dg["eventos"] += len(lst)
            elif lst:
                dg["erros"].setdefault(t, "busca parcial (%d de %d); mantido o anterior" % (len(lst), len(antigo)))
            elif t not in dg["erros"]:
                dg["erros"][t] = "%d documento(s), nenhum evento lido" % len(docs)
            if falhas == 0 or lst:
                tent[t] = HOJE.isoformat()
        except Exception as ex:
            dg["erros"][t] = str(ex)[:80]
        time.sleep(0.2)
    dg["tentados"] = tent
    return out, dg

DOCS_DIAS = 75

def doc_item(d):
    """Devolve [id, tipo, nome, referencia, entrega ISO, hora] se for fato relevante ou relatorio; senao None."""
    cat = str(d.get("categoriaDocumento") or "").strip()
    tp = str(d.get("tipoDocumento") or "").strip()
    c = norm(cat).upper()
    if "FATORELEVANTE" in c:
        k, nome = "FR", cat
    elif c.startswith("RELATORIO"):
        k, nome = "RG", tp or cat
    else:
        return None
    if str(d.get("status") or "AC").upper().startswith(("IN", "CA")):
        return None
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})(?:\s+(\d{2}:\d{2}))?", str(d.get("dataEntrega") or ""))
    if not m or not d.get("id"):
        return None
    ent = dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    if (HOJE - ent).days > DOCS_DIAS:
        return None
    return [d.get("id"), k, nome, str(d.get("dataReferencia") or "")[:10], ent.isoformat(), m.group(4) or ""]

def docs_fnet(tick, F=None):
    """Fatos relevantes e relatorios recentes dos seus fundos. Mantem o anterior se a consulta falhar."""
    inv = {t: re.sub(r"\D", "", c) for c, t in tick.items()}
    for t, c in TICKER_CNPJ.items():
        inv[t] = re.sub(r"\D", "", c)
    extras = prov_alvos(F)
    for t in extras:
        inv.setdefault(t, re.sub(r"\D", "", F[t]["cnpj"]))
    alvos = list(MEUS) + extras
    try:
        ant = json.load(open("data/mercado.json", encoding="utf-8")).get("docs", {})
    except Exception:
        ant = {}
    out = {t: v for t, v in ant.items() if t in alvos}
    dg = {"meus": list(MEUS), "candidatos": len(extras), "fundos_ok": 0, "itens": 0, "sem_cnpj": [], "erros": {}, "exemplo": None,
          "em": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ")}
    S_ = requests.Session()
    S_.headers.update({"User-Agent": "Mozilla/5.0", "Accept": "application/json, text/plain, */*",
                       "Referer": "https://fnet.bmfbovespa.com.br/fnet/publico/abrirGerenciadorDocumentosCVM"})
    for t in alvos:
        if not inv.get(t):
            dg["sem_cnpj"].append(t)
            continue
        try:
            r = S_.get("https://fnet.bmfbovespa.com.br/fnet/publico/pesquisarGerenciadorDocumentosDados",
                       params={"d": 0, "s": 0, "l": 100, "o[0][dataEntrega]": "desc", "cnpjFundo": inv[t]},
                       timeout=60)
            r.raise_for_status()
            docs = r.json().get("data", []) or []
            if dg["exemplo"] is None and docs:
                dg["exemplo"] = {k: str(v)[:40] for k, v in list(docs[0].items())[:14]}
            if not docs:
                dg["erros"][t] = "consulta sem documentos"
                continue
            out[t] = [x for x in (doc_item(d) for d in docs) if x]
            dg["fundos_ok"] += 1
            dg["itens"] += len(out[t])
        except Exception as ex:
            dg["erros"][t] = str(ex)[:80]
        time.sleep(0.2)
    return out, dg

def main():
    # 1) Cotacoes e liquidez (B3)
    try:
        C = cotacoes()
        ST["b3"] = ("ok: %d codigos" % len(C)) if C else "erro: nenhum arquivo de cotacoes baixado"
    except Exception as e:
        C = {}
        ST["b3"] = "erro: %s" % e
    # 2) Informe mensal (CVM): este ano e o anterior
    tick, hist = {}, {}
    AP, GER = {}, {}
    for ano in (HOJE.year - 1, HOJE.year):
        try:
            d = cvm(ano)
            for r in d.get("geral", []):
                cnpj, isin = col(r, "cnpj"), (col(r, "isin") or "")
                if cnpj and isin.startswith("BR") and "CTF" in isin:
                    tick[cnpj] = isin[2:6] + "11"
                if isin in ISIN2T:
                    tick[cnpj] = ISIN2T[isin]
            for r in d.get("compl", []):
                cnpj, ref = col(r, "cnpj"), col(r, "data_ref")
                ver = int(col(r, "versao") or 0)
                a = hist.setdefault(cnpj, {})
                if ref not in a or ver >= a[ref][0]:
                    a[ref] = (ver, num(col(r, "valor_patrimonial")), num(col(r, "dividend_yield")), num(col(r, "amortizacao")))
            for r in d.get("ap", []):
                cn, rf = col(r, "cnpj"), col(r, "data_ref")
                if not cn or not rf:
                    continue
                vr = int(col(r, "versao") or 0)
                kd = re.sub(r"\D", "", cn)
                if kd not in AP or (rf, vr) >= AP[kd][0]:
                    AP[kd] = ((rf, vr), r)
            for r in d.get("geral", []):
                try:
                    cn = col(r, "cnpj")
                    rf = col(r, "data_ref") or ""
                    vr = int(col(r, "versao") or 0)
                    if cn:
                        kd = re.sub(r"\D", "", cn)
                        if kd not in GER or (rf, vr) >= GER[kd][0]:
                            GER[kd] = ((rf, vr), {"sub": (col(r, "segmento") or "").strip(),
                                                   "mand": (col(r, "mandato") or "").strip(),
                                                   "adm": (col(r, "nome", "administrador") or "").strip()})
                except Exception:
                    pass
            if d.get("geral"):
                ST["colunas_geral"] = list(d["geral"][0].keys())[:60]
            if d.get("ap"):
                ST["colunas_ativo_passivo"] = list(d["ap"][0].keys())[:120]
                ST["colunas_recebiveis"] = [k for k in d["ap"][0].keys() if any(kn(k).startswith(f) for f in FAM)]
            if d.get("compl"):
                ST["colunas"] = list(d["compl"][0].keys())
            ST["cvm%d" % ano] = "ok"
        except Exception as e:
            ST["cvm%d" % ano] = "erro: %s" % e
    agro = set()
    hs2 = {}
    # 2b) Fiagros (conjunto proprio da CVM)
    try:
        tk2, hs2 = fiagro()
        tick.update(tk2)
        agro = set(tk2)
        for c, mm in hs2.items():
            hist.setdefault(c, {}).update(mm)
    except Exception as e:
        ST["fiagro_erro"] = str(e)
    dig = {re.sub(r"\D", "", c): c for c in hist}
    for t, c in TICKER_CNPJ.items():
        k = dig.get(re.sub(r"\D", "", c))
        if k:
            tick[k] = t
            if k in hs2:
                agro.add(k)
        else:
            ST.setdefault("cnpj_manual_sem_dados", []).append(t)
    SEGD, SEGX = {}, {}
    try:
        for kd, (kv, rw) in AP.items():
            sr = seg_row(rw)
            if sr:
                SEGD[kd] = sr[0]
                SEGX[kd] = sr
    except Exception as e:
        ST["seg_erro"] = str(e)[:80]
    try:
        VAC = trimestral()
    except Exception as e:
        VAC = {}
        ST["trim_erro"] = str(e)[:80]
    try:
        P12 = preco_12m()
    except Exception as e:
        P12 = {}
        ST["p12_erros"] = [str(e)[:80]]
    # 3) Indicadores por fundo (usa o CNPJ com informe mais recente de cada codigo)
    vals = sorted(v[2] for m in hist.values() for v in m.values() if v[2])
    esc = 100 if vals and vals[len(vals) // 2] < 0.05 else 1
    ST["dy_escala"] = esc
    ST["dy_mes_mediana"] = vals[len(vals) // 2] if vals else None
    por_t = {}
    for cnpj, meses in hist.items():
        t = tick.get(cnpj)
        if t:
            por_t.setdefault(t, []).append((max(meses), cnpj))
    F, defas, diag = {}, [], {}
    for t, lst in por_t.items():
        ref, cnpj = max(lst)
        meses = hist[cnpj]
        if t not in C:
            continue
        refs = sorted(meses)[-12:]
        vp = meses[refs[-1]][1]
        dys = [meses[r][2] for r in refs if meses[r][2]]
        pcts = [p for p in (pct_mes(d, vp) for d in dys) if p is not None]
        # sinais indiretos de vacancia/inadimplencia
        vps = [meses[r][1] for r in refs if meses[r][1]]
        ams = [meses[r][3] for r in refs[-7:] if len(meses[r]) > 3 and meses[r][3]]
        vp6 = round((vps[-1] / vps[-7] - 1) * 100, 1) if len(vps) >= 7 and not any(a > 0 for a in ams) else None
        rtd = round((sum(pcts[-3:]) / 3 / (sum(pcts[-6:-3]) / 3) - 1) * 100, 1) if len(pcts) >= 6 else None
        sess = sorted(C[t])[-20:]
        preco = sess[-1][1]
        try:
            idade = (HOJE - dt.date.fromisoformat(ref[:10])).days
        except Exception:
            idade = 999
        motivo = None
        if idade > 120:
            defas.append(t)
            motivo = "dados da CVM defasados (ultimo informe %s)" % ref[:10]
        elif not vp or preco <= 0 or len(sess) < 10:
            motivo = "sem VP ou poucas negociacoes"
        if motivo is None:
            dy = None
            if len(pcts) >= 6:
                dy = sum(pcts) / len(pcts) * 12 / 100 * vp / preco * 100
                dy = round(dy, 1) if 0 < dy < 40 else None
            pvp = preco / vp
            if 0.2 < pvp < 3:
                F[t] = {"tp": "Agro" if cnpj in agro else "FII", "preco": round(preco, 2), "pvp": round(pvp, 2), "dy": dy,
                        "liq": round(sum(s[2] for s in sess) / len(sess) / 1000), "ref": refs[-1],
                        "var12": round((preco / P12[t] - 1) * 100, 1) if P12.get(t) else None,
                        "vp6": vp6, "rtd": rtd, "cnpj": re.sub(r"\D", "", cnpj),
                        "seg": (None if cnpj in agro else SEGD.get(re.sub(r"\D", "", cnpj))),
                        "sub": GER.get(re.sub(r"\D", "", cnpj), (0, {}))[1].get("sub") or None,
                        "mand": GER.get(re.sub(r"\D", "", cnpj), (0, {}))[1].get("mand") or None,
                        "adm": GER.get(re.sub(r"\D", "", cnpj), (0, {}))[1].get("adm") or None,
                        "vac": VAC.get(re.sub(r"\D", "", cnpj), {}).get("vac"),
                        "inad": VAC.get(re.sub(r"\D", "", cnpj), {}).get("inad")}
                for k_, v_ in VAC.get(re.sub(r"\D", "", cnpj), {}).items():
                    if k_ in ("ativo1", "emis1") and F[t].get("seg") not in ("papel", "hib"):
                        continue
                    if k_ not in ("vac", "inad") and v_ is not None:
                        F[t][k_] = v_
                if cnpj in agro:
                    fx_ = FX_DADOS.get(re.sub(r"\D", "", cnpj))
                    if fx_:
                        F[t].update(fiagro_campos(fx_["row"]))
        if t in MEUS:
            diag[t] = ("ok " if t in F else (motivo or "fora da faixa de P/VP")) + " | ref=" + ref[:10] + " vp=" + str(vp) + " dy_mensal_%=" + str([round(p, 2) for p in pcts]) + " bruto_cvm=" + str(dys[-3:]) + (" | " + json.dumps(F[t]) if t in F else "")
    for t in MEUS:
        if t not in diag:
            diag[t] = "sem cotacao na B3" if t not in C else "sem historico na CVM"
    ST["diag"] = diag
    try:
        cont = {}
        for f in F.values():
            cont[str(f.get("seg"))] = cont.get(str(f.get("seg")), 0) + 1
        ex = {}
        for t in MEUS:
            c = [k for k, v in tick.items() if v == t]
            for cn in c:
                kd = re.sub(r"\D", "", cn)
                if kd in SEGX:
                    ex[t] = SEGX[kd]
        bruto = {}
        for t in ["MANA11", "MCRE11", "GARE11", "GGRC11", "WHGR11", "LIFE11", "SNEL11", "MXRF11", "KNCR11"]:
            for cn, tt in tick.items():
                if tt != t:
                    continue
                kd = re.sub(r"\D", "", cn)
                if kd in AP:
                    rw = AP[kd][1]
                    bruto["%s|%s" % (t, kd)] = {k: v for k, v in rw.items() if v not in (None, "", "0", "0.0", "0,0", "0.00")}
        sub_n, meus = {}, {}
        for tk_, f_ in F.items():
            sub_n[str(f_.get("sub"))] = sub_n.get(str(f_.get("sub")), 0) + 1
            if tk_ in MEUS or tk_ in ("ALZR11", "CPUR11", "MXRF11", "KNCR11", "HGLG11", "XPML11", "VISC11"):
                meus[tk_] = {"sub": f_.get("sub"), "mand": f_.get("mand"), "adm": f_.get("adm"),
                              "vac": f_.get("vac"), "inad": f_.get("inad"),
                              "ix": [f_.get("ix_ipca"), f_.get("ix_igpm"), f_.get("ix_inpc"), f_.get("ix_incc")],
                              "venc12": f_.get("venc12"), "inq1": f_.get("inq1"), "setor1": f_.get("setor1"),
                              "setor1p": f_.get("setor1p"), "ativo1": f_.get("ativo1"), "emis1": f_.get("emis1")}
        ST["novos_diag"] = {"por_subtipo": sub_n, "com_vac": len([1 for f_ in F.values() if f_.get("vac") is not None]),
                            "com_inad": len([1 for f_ in F.values() if f_.get("inad") is not None]), "amostra": meus}
        raw = {"colunas": TRIM_COLS}
        for tk_ in ("XPML11", "VILG11", "KNCR11", "CPUR11"):
            for cn, tt in tick.items():
                if tt != tk_:
                    continue
                kd = re.sub(r"\D", "", cn)
                for tp_, U_ in TRIM_U.items():
                    if kd in U_:
                        raw.setdefault(tk_, {})[tp_] = [{k: v for k, v in r.items() if v not in (None, "")} for r in U_[kd][1][:6]]
        ST["trim_raw"] = raw
        try:
            vazio = (None, "", "0", "0.0", "0,0", "0.00", "0,00")
            cov_ = {}
            for v_ in FX_DADOS.values():
                for k_, x_ in v_["row"].items():
                    if x_ not in vazio:
                        cov_[k_] = cov_.get(k_, 0) + 1
            ST["robo_versao"] = "v15"
            ST["fiagro_cov"] = {"fundos": len(FX_DADOS), "campos_preenchidos": cov_,
                                "com_gestor": len([1 for f_ in F.values() if f_.get("gest")]),
                                "agro_em_F": len([1 for f_ in F.values() if f_.get("tp") == "Agro"])}
            fr_ = {}
            for t_, f_ in F.items():
                if f_.get("tp") == "Agro" and t_ in MEUS:
                    d_ = FX_DADOS.get(f_["cnpj"])
                    if d_:
                        fr_[t_] = {k: v for k, v in d_["row"].items() if v not in vazio}
            ST["fiagro_raw"] = fr_
        except Exception as e:
            ST["fiagro_raw_erro"] = str(e)[:80]
        ST["seg_diag"] = {"cnpjs_ativo_passivo": len(AP), "classificados": len(SEGD), "por_segmento": cont,
                          "meus_fiis_imov_rec_fii_pct": ex, "bruto": bruto}
    except Exception as e:
        ST["seg_diag_erro"] = str(e)[:80]
    ST["n_defasados"] = len(defas)
    ST["defasados"] = sorted(defas)[:40]
    ST["fundos"] = len(F)
    ST["com_dy"] = len([1 for f in F.values() if f["dy"] is not None])
    PROV = {}
    try:
        PROV, dgp = prov_fnet(tick, F)
        ST["prov"] = dgp
    except Exception as e:
        ST["prov"] = {"erro": str(e)[:100]}
    DOCS = {}
    try:
        DOCS, dgd = docs_fnet(tick, F)
        ST["docs"] = dgd
    except Exception as e:
        ST["docs"] = {"erro": str(e)[:100]}
    BENCH = bench_obter()
    if F:  # so sobrescreve se deu certo
        json.dump({"atualizado": HOJE.isoformat(), "status": ST, "fundos": F, "nomes": NOMES, "bench": BENCH, "prov": PROV, "docs": DOCS},
                  open("data/mercado.json", "w"), ensure_ascii=False, indent=1)
    print(ST)

main()
