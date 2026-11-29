# Robo gratuito: baixa dados oficiais (CVM e B3) e gera data/mercado.json
import io, re, csv, json, zipfile, datetime as dt, requests

HOJE = dt.date.today()
ISIN2T = {}
NOMES = {}

def norm(x):
    import unicodedata
    x = unicodedata.normalize("NFD", x.upper())
    return re.sub(r"[^A-Z0-9]", "", "".join(c for c in x if not unicodedata.combining(c)))
TICKER_CNPJ = {"RURA11": "42.479.593/0001-60"}
MEUS = ["AAZQ11","AGRX11","CPTR11","FGAA11","GARE11","GGRC11","LIFE11","MANA11","MCRE11","RURA11","RZAG11","SNEL11","VGIA11","WHGR11","XPCA11"]
ST = {}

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

def trimestral():
    """Informe trimestral de FII (CVM): vacancia e inadimplencia por imovel. As colunas sao achadas pelo nome
    (vacancia, inadimpl, area, receita). Devolve {cnpj_digitos: (vacancia %, inadimplencia %, data, n_imoveis)}."""
    linhas = {}
    for ano in (HOJE.year - 1, HOJE.year):
        try:
            z = zipfile.ZipFile(io.BytesIO(baixar(
                "https://dados.cvm.gov.br/dados/FII/DOC/INF_TRIMESTRAL/DADOS/inf_trimestral_fii_%d.zip" % ano)))
        except Exception as e:
            ST.setdefault("trim_erros", []).append("%d: %s" % (ano, str(e)[:60]))
            continue
        for n in z.namelist():
            if not n.lower().endswith(".csv"):
                continue
            try:
                rows = list(csv.DictReader(io.TextIOWrapper(z.open(n), encoding="latin-1"), delimiter=";"))
            except Exception:
                continue
            if rows:
                ST.setdefault("trim_arquivos", {})[re.sub(r"\d{4}", "AAAA", n)] = list(rows[0].keys())[:50]
            if "_imovel" not in n.lower() or not rows:
                continue
            for r in rows:
                cn = col(r, "cnpj")
                rf = col(r, "data_ref") or ""
                if not cn or not rf:
                    continue
                vac, ina = None, None
                for k, v in r.items():
                    kl = k.lower()
                    if "vacancia" in kl and vac is None:
                        vac = num(v)
                    if "inadimpl" in kl and ina is None:
                        ina = num(v)
                ar = None
                for k, v in r.items():
                    kl = k.lower()
                    if "area" in kl and "vag" not in kl and ar is None:
                        ar = num(v)
                rc = None
                for k, v in r.items():
                    if "receita" in k.lower() and rc is None:
                        rc = num(v)
                linhas.setdefault(re.sub(r"\D", "", cn), []).append((rf, vac, ina, ar, rc))
    todos = [x[1] for ls in linhas.values() for x in ls if x[1] is not None]
    esc = 100 if todos and max(todos) <= 1.0 else 1
    ST["trim_vac_escala"] = esc
    res = {}
    for cn, ls in linhas.items():
        ult = max(x[0] for x in ls)
        at = [x for x in ls if x[0] == ult]
        def pond(i, j):
            v = [(x[i], x[j]) for x in at if x[i] is not None]
            if not v:
                return None
            pw = [(a, b) for a, b in v if b]
            if pw and sum(b for a, b in pw) > 0:
                return sum(a * b for a, b in pw) / sum(b for a, b in pw)
            return sum(a for a, b in v) / len(v)
        vv, ii = pond(1, 3), pond(2, 4)
        res[cn] = (round(vv * esc, 1) if vv is not None else None, round(ii * esc, 1) if ii is not None else None, ult, len(at))
    ST["trim_cnpjs"] = len(res)
    return res

def pct_mes(x, vp):
    """O campo de yield mensal da CVM vem em fracao (0,0089), em percentual (0,89) ou em R$ por cota (0,09),
    conforme o administrador. Devolve % ao mes sobre o valor patrimonial (faixa plausivel: 0,25 a 3,5)."""
    for c in (x * 100, x, (x / vp * 100) if vp else None):
        if c is not None and 0.25 <= c <= 3.5:
            return c
    return None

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
                        "vac": VAC.get(re.sub(r"\D", "", cnpj), (None, None, None, 0))[0],
                        "inad": VAC.get(re.sub(r"\D", "", cnpj), (None, None, None, 0))[1]}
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
                              "vac": f_.get("vac"), "inad": f_.get("inad")}
        ST["novos_diag"] = {"por_subtipo": sub_n, "com_vac": len([1 for f_ in F.values() if f_.get("vac") is not None]),
                            "com_inad": len([1 for f_ in F.values() if f_.get("inad") is not None]), "amostra": meus}
        ST["seg_diag"] = {"cnpjs_ativo_passivo": len(AP), "classificados": len(SEGD), "por_segmento": cont,
                          "meus_fiis_imov_rec_fii_pct": ex, "bruto": bruto}
    except Exception as e:
        ST["seg_diag_erro"] = str(e)[:80]
    ST["n_defasados"] = len(defas)
    ST["defasados"] = sorted(defas)[:40]
    ST["fundos"] = len(F)
    ST["com_dy"] = len([1 for f in F.values() if f["dy"] is not None])
    if F:  # so sobrescreve se deu certo
        json.dump({"atualizado": HOJE.isoformat(), "status": ST, "fundos": F, "nomes": NOMES},
                  open("data/mercado.json", "w"), ensure_ascii=False, indent=1)
    print(ST)

main()
