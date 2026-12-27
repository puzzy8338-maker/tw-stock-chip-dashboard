"""Budget-aware recent whole-market backfill; use only dated, validated reports."""
from collections import defaultdict
import json
import re
import pandas as pd
import numpy as np
import engine as e

TW_PRICE = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
OTC_PRICE = "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc"
OTC_MARGIN = "https://www.tpex.org.tw/www/zh-tw/margin/balance"

def report_date(payload):
    if not isinstance(payload, dict): return None
    def parse(x):
        s=str(x).strip()
        for pat in (r"^(\d{4})(\d{2})(\d{2})$", r"^(\d{3})(\d{2})(\d{2})$",
                    r"(\d{2,4})[年/.-](\d{1,2})[月/.-](\d{1,2})日?"):
            m=re.search(pat,s)
            if m:
                y,mn,d=map(int,m.groups())
                try: return pd.Timestamp(year=y+(1911 if y<500 else 0),month=mn,day=d)
                except ValueError: pass
        return None
    for k in ("date","reportDate","dataDate","tradeDate","queryDate","title"):
        d=parse(payload.get(k,""))
        if d is not None: return d
    for tab in payload.get("tables",[]):
        if isinstance(tab,dict):
            for k in ("date","title","subtitle"):
                d=parse(tab.get(k,""))
                if d is not None: return d
    return None

def exact_index(fields, labels):
    canonical=lambda s:re.sub(r"[\s　]", "",str(s))
    f=list(map(canonical,fields))
    for label in labels:
        if canonical(label) in f:return f.index(canonical(label))
    return None

def price_rows(payload,codes):
    out={}
    for fields,rows,_ in e.collect_tables(payload):
        code=exact_index(fields,["證券代號","股票代號","代號"])
        close=exact_index(fields,["收盤價","收盤"])
        vol=exact_index(fields,["成交股數","成交股數(股)","成交量(股)"])
        if None in (code,close,vol):continue
        for row in rows:
            if not isinstance(row,(list,tuple)) or len(row)<=max(code,close,vol):continue
            c=str(row[code]).strip().removeprefix("=" ).strip('"')
            if c not in codes:continue
            p,v=e.to_number(row[close]),e.to_number(row[vol])
            if pd.notna(p) and p>0:
                out[c]={"股價":float(p),"成交張數_張":float(v)/1000 if pd.notna(v) and v>=0 else np.nan}
    return out

def otc_margin_rows(payload,codes):
    out={}
    aliases={
        "融資餘額_張":["資餘額","融資今日餘額","融資本日餘額"],
        "融券餘額_張":["券餘額","融券今日餘額","融券本日餘額"],
        "融資買進_張":["資買","融資買進"],
        "融資限額_張":["資限額","融資限額"],
    }
    for fields,rows,_ in e.collect_tables(payload):
        ci=exact_index(fields,["證券代號","股票代號","代號"])
        idx={k:exact_index(fields,v) for k,v in aliases.items()}
        if ci is None or any(i is None for i in idx.values()):continue
        for row in rows:
            if not isinstance(row,(tuple,list)) or len(row)<=max(ci,*idx.values()):continue
            c=str(row[ci]).strip()
            if c not in codes:continue
            vals={k:e.to_number(row[i]) for k,i in idx.items()}
            if any(pd.notna(v) for v in vals.values()):out[c]=vals
    return out

def dated_report(url,d,params,budget):
    budget.check()
    result=e.twse_json_request(url,params,attempts=1)
    if result["status"]!="ok":
        print("bulk",d.date(),url.rsplit("/",1)[-1],result["status"],str(result.get("message",""))[:160],flush=True)
        return None
    payload=result["payload"]
    rd=report_date(payload)
    if rd != d:
        print("bulk date unverified",url.rsplit("/",1)[-1],"requested",d.date(),"got",rd,flush=True)
        return None
    return payload

def missing(base,day,cols):
    return {c for c,f in base.items() if day not in f.index or any(pd.isna(f.at[day,k]) for k in cols)}

def bulk_recent(codes,dates,cfg,budget):
    """For each date, make a single request per market/report, then merge only true missing fields."""
    days=pd.DatetimeIndex(dates).sort_values()[-int(cfg.get("bulk_days",35)):]
    if not len(days):return {"dates":0,"price":0,"margin":0,"flow":0,"lending":0}
    code_set=set(codes)
    market_path=e.DRIVE_DB_DIR/"bulk_market_map.json"
    market=json.loads(market_path.read_text()) if market_path.exists() else {}
    cutoff=max(4,int(len(codes)*0.04))
    base={c:e.base_db_to_frame(c).reindex(days) for c in codes}
    flows={c:e.agg_read_flow(c).reindex(days) for c in codes}
    lending={c:e.db_to_series(e.load_lending_db(c)).reindex(days) for c in codes}
    # Batch output by source and stock to minimise CSV rewrites; commit partial successes in finally.
    base_new=defaultdict(dict);flow_new=defaultdict(dict);lend_new=defaultdict(dict)
    counts={"dates":0,"price":0,"margin":0,"flow":0,"lending":0}
    def put_base(source,c,d,vals):
        clean={k:float(v) for k,v in vals.items() if pd.notna(v) and np.isfinite(float(v)) and pd.isna(base[c].at[d,k])}
        if not clean:return False
        base_new[(source,c)].setdefault(d,{}).update(clean)
        for k,v in clean.items():base[c].at[d,k]=v
        return True
    def put_flow(c,d,vals):
        clean={k:float(v) for k,v in vals.items() if pd.notna(v) and np.isfinite(float(v)) and pd.isna(flows[c].at[d,k])}
        if clean:
            flow_new[c].setdefault(d,{}).update(clean)
            for k,v in clean.items():flows[c].at[d,k]=v
        return bool(clean)
    try:
        for d in reversed(days):
            if budget.count >= int(budget.max * 0.78):
                print("bulk batch budget reached, remaining for individual fallback",flush=True);break
            budget.check()
            counts["dates"]+=1
            tw={"response":"json","date":d.strftime("%Y%m%d")}
            otc={"response":"json","date":d.strftime("%Y/%m/%d")}
            price_needed=missing(base,d,["股價","成交張數_張"])
            if len(price_needed)>=cutoff:
                p=dated_report(TW_PRICE,d,{**tw,"type":"ALLBUT0999"},budget)
                if p is not None:
                    for c,v in price_rows(p,code_set).items():
                        market[c]="TWSE"
                        counts["price"]+=put_base("TWSE_MI_INDEX_BULK",c,d,v)
                remaining=missing(base,d,["股價","成交張數_張"])
                if len(remaining)>=cutoff:
                    p=dated_report(OTC_PRICE,d,{**otc,"type":"EW"},budget)
                    if p is not None:
                        for c,v in price_rows(p,code_set).items():
                            market[c]="TPEX"
                            counts["price"]+=put_base("TPEX_OTC_BULK",c,d,v)
            margin_needed=missing(base,d,["融資餘額_張","融券餘額_張","融資買進_張","融資限額_張"])
            if len(margin_needed)>=cutoff and e.twse_release_gate("MI_MARGN",d)["eligible"]:
                tw_needed={c for c in margin_needed if market.get(c)!="TPEX"}
                p=dated_report(e.TWSE_MARGIN_URL,d,{**tw,"selectType":"ALL"},budget) if len(tw_needed)>=cutoff else None
                if p is not None:
                    # Reuse the original validated TWSE column mapping.
                    for c in tw_needed:
                        v=e.parse_mi_margn_payload(p,c)
                        if v:counts["margin"]+=put_base("TWSE_MI_MARGN_BULK",c,d,v)
                remaining=missing(base,d,["融資餘額_張","融券餘額_張","融資買進_張","融資限額_張"])
                remaining={c for c in remaining if market.get(c)!="TWSE"}
                if len(remaining)>=cutoff:
                    p=dated_report(OTC_MARGIN,d,otc,budget)
                    if p is not None:
                        for c,v in otc_margin_rows(p,remaining).items():counts["margin"]+=put_base("TPEX_MARGIN_BULK",c,d,v)
            flow_needed=missing(base,d,["券賣餘額_張"]) | missing(flows,d,["當日借券賣出_張","當日還券_張"])
            flow_needed={c for c in flow_needed if market.get(c)!="TPEX"}
            if len(flow_needed)>=cutoff and e.twse_release_gate("TWT93U",d)["eligible"]:
                p=dated_report(e.TWSE_TWT93U_URL,d,tw,budget)
                if p is not None:
                    for c,v in e.agg_parse_twt93u_all(p,flow_needed).items():
                        put_base("TWSE_TWT93U_BULK",c,d,{"券賣餘額_張":v["券賣餘額_張"]})
                        counts["flow"]+=put_flow(c,d,{k:v[k] for k in e.AGG_FLOW_COLUMNS})
            lend_needed={c for c in codes if pd.isna(lending[c].at[d])}
            if len(lend_needed)>=cutoff and e.twse_release_gate("TWT72U",d)["eligible"]:
                p=dated_report(e.TWSE_URL,d,{**tw,"selectType":"SLBNLB"},budget)
                if p is not None:
                    for c in lend_needed:
                        stat,prev,current=e.parse_twt72u(p,c)
                        if stat!="found" or pd.isna(current):continue
                        lots=float(current)/1000
                        sell=base[c].at[d,"券賣餘額_張"]
                        if lots<0 or (pd.notna(sell) and lots<sell):continue
                        lend_new[c][d]=lots;lending[c].at[d]=lots;counts["lending"]+=1
            print("bulk",d.date(),counts,flush=True)
    finally:
        for (source,c),rows in base_new.items():
            f=pd.DataFrame.from_dict(rows,orient="index")
            e.merge_base_frame(c,f,{k:source for k in f.columns})
        for c,rows in flow_new.items():e.agg_merge_flow(c,pd.DataFrame.from_dict(rows,orient="index"))
        for c,rows in lend_new.items():
            db=e.load_lending_db(c)
            for d,v in rows.items():db=e.add_db_value(db,d,v,d.strftime("%Y%m%d"))
            e.save_lending_db(c,db)
        tmp=market_path.with_suffix(".tmp");tmp.write_text(json.dumps(market,ensure_ascii=False));tmp.replace(market_path)
        print("bulk saved",counts,flush=True)
    return counts
