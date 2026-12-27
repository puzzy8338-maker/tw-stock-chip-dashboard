"""Weekday update and static export. Run from repository root."""
import argparse
import json
import os
import re
import time
from pathlib import Path
import pandas as pd
import numpy as np
import engine as e

ROOT = Path(__file__).resolve().parent
DB = e.DRIVE_DB_DIR
SITE = ROOT / "site"
DATA = SITE / "data"
CONFIG = ROOT / "config.json"

class Pause(BaseException):
    """Controlled run stop: leave successful writes intact."""

def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=None), encoding="utf-8")
    os.replace(tmp, path)

def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

def records(df):
    return json.loads(df.to_json(orient="records", date_format="iso"))

def history(df):
    return records(df.rename_axis("日期").reset_index())

class RequestBudget:
    """Cache successful same-run responses; throttle real TWSE requests only."""
    def __init__(self, maximum, minutes):
        self.max = maximum
        self.deadline = time.monotonic() + minutes * 60
        self.count = 0
        self.cache = {}
        self.last_twse = 0
        self.fin_limited = False
    def check(self):
        if e.LAST_TWSE_RATE_LIMIT_STATUS in (403, 429):
            raise Pause("TWSE 403/429：停止整輪，保留成功資料")
        if time.monotonic() >= self.deadline or self.count >= self.max:
            raise Pause("已達本輪時間／請求上限，下次續補")
    def wrap(self, get):
        def bounded(url, **kw):
            self.check()
            is_twse = "twse.com.tw/" in url or "tpex.org.tw/" in url
            is_fin = "finmindtrade.com/" in url
            if is_fin and self.fin_limited:
                raise RuntimeError("FinMind 本輪限流，跳過後續請求")
            params = dict(kw.get("params") or {})
            if is_fin and os.environ.get("FINMIND_TOKEN"):
                params["token"] = os.environ["FINMIND_TOKEN"]
                kw["params"] = params
            key = (url, tuple(sorted((k,str(v)) for k,v in params.items())))
            if key in self.cache:
                return self.cache[key]
            if is_twse:
                delay = 1.25 - (time.monotonic() - self.last_twse)
                if delay > 0: time.sleep(delay)
                self.last_twse = time.monotonic()
            self.count += 1
            kw["timeout"] = min(float(kw.get("timeout", 30)), 25)
            resp = get(url, **kw)
            if is_twse and resp.status_code in (403, 429):
                e.LAST_TWSE_RATE_LIMIT_STATUS = resp.status_code
            if is_fin:
                try:
                    payload = resp.json()
                    msg = str(payload.get("msg", "")).lower()
                    limited = any(x in msg for x in ("quota","limit","頻率","限制"))
                except Exception: limited = False
                if resp.status_code in (402,403,429) or limited:
                    self.fin_limited = True
                    e.AGG_FINMIND_LIMITED = True
                    e.AGG_FINMIND_ERROR = "FinMind 限流"
            if resp.status_code == 200:
                self.cache[key] = resp
            return resp
        return bounded
    def install(self):
        e.twse_throttle = lambda *args, **kwargs: None
        e.twse_session.get = self.wrap(e.twse_session.get)
        e.finmind_session.get = self.wrap(e.finmind_session.get)
        e.requests.get = self.wrap(e.requests.get)

def normalize_universe(groups, names):
    groups = {str(k): list(dict.fromkeys(str(c) for c in v if re.fullmatch(r"[0-9A-Za-z]{4,10}",str(c)))) for k,v in groups.items()}
    groups = {k:v for k,v in groups.items() if v}
    return {"groups":groups,"names":{str(k):str(v) for k,v in names.items()}}

def universe(cfg, refresh=True):
    path = DB / "universe.json"
    saved = read_json(path, {"groups":{}, "names":{}})
    if not refresh: return saved
    try:
        if cfg.get("stock_list"):
            local = read_json(ROOT / cfg["stock_list"], {})
            groups, names = local["groups"], local["names"]
        else:
            groups, names, _, _ = e.load_auto_stock_source()
        result = normalize_universe(groups, names)
        if not result["groups"]: raise ValueError("股票清單無有效成分")
        write_json(path,result)
    except Exception as exc:
        print("股票來源失敗，沿用已存清單：",type(exc).__name__,str(exc)[:200])
        result = saved
    if cfg.get("refresh_top50", True):
        try:
            top = e.agg_fetch_top50_market_cap()
            result["groups"]["大型權值股"] = [x["股票代碼"] for x in top]
            result["names"].update({x["股票代碼"]:x["股票名稱"] for x in top})
            write_json(path,result)
        except Exception as exc:
            print("大型權值股更新失敗，保留來源／既有清單：",str(exc)[:200])
            if "大型權值股" in saved["groups"]:
                result["groups"]["大型權值股"] = saved["groups"]["大型權值股"]
                result["names"].update({c:saved["names"].get(c,"") for c in saved["groups"]["大型權值股"]})
                write_json(path,result)
    return result

def update_stock(code, start, end, dates, cfg):
    old = e.base_db_to_frame(code, start, end)
    expected = dates
    if len(expected):
        # Avoid confusing dates before IPO with a confirmed listing date; full window
        # is periodically rechecked. Latest missing dates always get priority.
        missing = old.reindex(expected)[["股價","成交張數_張","融資餘額_張","融券餘額_張","券賣餘額_張"]].isna().any(axis=1)
        need_history = old.empty or missing.iloc[:-int(cfg["recent_days"])].any()
    else:
        need_history = old.empty
    query_start = start if need_history else max(start,end-pd.Timedelta(days=int(cfg["recent_days"])*2))
    # Original base merge and TWSE fallback, with quota per stock.
    e.BASE_TWSE_GAP_MAX_REQUESTS_PER_RUN = int(cfg["base_fallback_per_stock"])
    try:
        e.fetch_finmind_base(code, query_start.date(), end.date(), verbose=False)
    except Exception as exc:
        print(code,"base:",str(exc)[:200])
    # FinMind same response reused when possible to capture the flows.
    base = e.base_db_to_frame(code,start,end)
    stock_dates = e.normalize_dates(base["股價"].dropna().index)
    if len(stock_dates):
        e.agg_update_one_stock(code, stock_dates, query_start.date(), end.date())
        e.repair_invalid_lending_db(code, stock_dates, verbose=False)
        for _ in range(int(cfg["batches_per_stock"])):
            _,have,total,_ = e.get_lending_coverage(code,stock_dates)
            if have >= total: break
            _,info = e.update_twse_incremental(code,stock_dates,int(cfg["batch_size"]))
            if info.get("rate_limited"): raise Pause("TWSE 限流：已停止")
            if info.get("success_requests",0)<=0 or info.get("stop_reason"): break
            if info.get("coverage_have",0)>=total: break
            time.sleep(int(cfg["batch_delay_seconds"]))

def run_update(cfg, start, end, bulk_only=False):
    state_path = DB / "state.json"
    state = read_json(state_path, {"cursor":0})
    budget = RequestBudget(int(cfg["max_requests"]),int(cfg["max_minutes"]))
    budget.install()
    status = "完成本輪"
    errors = {}
    processed = 0
    try:
        u = universe(cfg,refresh=not bulk_only)
        codes = list(dict.fromkeys(c for x in u["groups"].values() for c in x))
        if not codes: raise Pause("股票來源未取得：請設定 stocks.json 或公開來源")
        taiex = e.agg_get_taiex(start,end)
        dates = pd.DatetimeIndex(taiex.index)
        from bulk_refresh import bulk_recent
        if len(dates):
            state["bulk"] = bulk_recent(codes, dates, cfg, budget)
        if bulk_only:
            raise Pause("完成全市場批次補抓；剩餘欄位由後續排程補齊")
        cursor = int(state.get("cursor",0)) % len(codes)
        for i in range(len(codes)):
            budget.check()
            index = (cursor+i)%len(codes)
            code = codes[index]
            print("更新", code, i+1, "/", len(codes), flush=True)
            # Move cursor even if a time/limit stop occurs on this stock; next run
            # gets another stock, avoiding permanent starvation.
            state["cursor"] = (index+1)%len(codes)
            try: update_stock(code,start,end,dates,cfg)
            except Exception as exc:
                errors[code] = str(exc)[:250]
                print(code,errors[code])
            finally: write_json(state_path,state)
            processed+=1
        if len(dates):
            cache = build_agg_cache(u,dates)
            e.agg_twse_fill_recent_gaps(codes,dates,cache)
    except Pause as exc:
        status = str(exc)
    except Exception as exc:
        status = "更新異常：" + str(exc)[:250]
    state.update({"status":status,"requests":budget.count,"processed":processed,"updated_at":e.taipei_now().isoformat(),"errors":errors})
    write_json(state_path,state)
    print(status, state)

def build_agg_cache(u,dates):
    return {c:{"base":e.base_db_to_frame(c).reindex(dates),"flow":e.agg_read_flow(c).reindex(dates),"name":u["names"].get(c,""),"errors":[]} for c in dict.fromkeys(c for x in u["groups"].values() for c in x)}

def export(start,end):
    u = universe({},False)
    state = read_json(DB/"state.json",{})
    codes = list(dict.fromkeys(c for x in u["groups"].values() for c in x))
    taiex = e.agg_read_taiex().loc[start:end]
    dates = pd.DatetimeIndex(taiex.index)
    meta = {"start":str(start.date()),"end":str(end.date()),"state":state,"stocks":[],"groups":u["groups"],"aggregate":[]}
    for c in codes:
        b=e.base_db_to_frame(c,start,end)
        sd=e.normalize_dates(b["股價"].dropna().index)
        item={"code":c,"name":u["names"].get(c,""),"days":len(sd),"coverage":{},"latest":None}
        if len(sd):
            lending,info=e.make_info(c,sd)
            # Export-only never mutates existing DB; conceal invalid lending values.
            lending=lending.mask(lending < b["券賣餘額_張"].reindex(sd))
            info["coverage_pct"]=100*float(lending.notna().mean())
            df=e.append_margin_ratio_indicators(e.compose_dataset(b,sd,lending),c)
            df["加權指數"]=taiex.reindex(df.index)
            item.update(latest=str(sd.max().date()),coverage={col:round(100*float(df[col].notna().mean()),2) for col in df if col in ["股價","借券餘額_張","券賣餘額_張","融資餘額_張","融券餘額_張","融資維持率_估算_%","融資使用率_%"]})
            item["market_days_with_price"] = int(len(sd.intersection(dates))) if len(dates) else None
            item["market_days"] = len(dates)
            write_json(DATA/"stocks"/f"{c}.json",{"rows":history(df),"positions":records(e.calculate_balance_positions(df))})
        meta["stocks"].append(item)
    if codes and len(dates):
        cache=build_agg_cache(u,dates)
        ref=e.agg_build_reference_volumes(codes,dates,cache)
        summary,latest=e.agg_compute_summary(codes,dates,cache,taiex)
        summary=e.agg_append_equal_lot_metrics(summary,codes,dates,cache,ref)
        latest=e.agg_append_equal_stock_details(latest,ref)
        groups=e.agg_build_industry_groups(u["groups"],dates,cache,taiex,ref)
        for i,(name,group) in enumerate([("全清單｜加權指數",{"daily":summary,"latest":latest})]+list(groups.items())):
            key=f"group-{i}"
            write_json(DATA/"groups"/f"{key}.json",{"rows":history(group["daily"]),"latest":records(group["latest"])})
            meta["aggregate"].append({"name":name,"id":key,"industry":i>0})
    write_json(DATA/"manifest.json",meta)
    from plotly.offline import get_plotlyjs
    (SITE/"plotly.min.js").write_text(get_plotlyjs(),encoding="utf-8")
    print("輸出",len(codes),"檔，",len(meta["aggregate"]),"組")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--export-only",action="store_true")
    ap.add_argument("--bulk-only",action="store_true")
    args=ap.parse_args()
    cfg=read_json(CONFIG,{})
    end=pd.Timestamp(e.taipei_now().date())
    start=end-pd.DateOffset(years=int(cfg["history_years"]))
    if not args.export_only: run_update(cfg,start,end,args.bulk_only)
    export(start,end)

if __name__=="__main__": main()
