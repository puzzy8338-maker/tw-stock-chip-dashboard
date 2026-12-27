# 台股籌碼觀察 Dashboard — GitHub Pages V1

從使用者提供的 Colab V13 轉為無須 Google Colab / Google Drive 掛載的靜態網站。所有 API 請求在 GitHub Actions 執行，瀏覽器僅讀取網站 JSON。

## 部署
1. 建立 GitHub repo `tw-stock-chip-dashboard`，預設分支 `main`，將本專案（包含隱藏資料夾 `.github`）上傳。
2. Repo → Settings → Pages → Build and deployment → Source 選 **GitHub Actions**。
3. 推送資料更新程式時先執行近期逐日全市場批次回補並建站。如需立即補抓缺漏，請至 Actions → Update Taiwan stock chip dashboard → Run workflow；手動與排程執行會更新資料庫並重新部署。
4. 後續每天週一至週五台灣時間 22:00（UTC 14:00）觸發；GitHub 排程可能延遲。也能手動執行。
5. 免費 FinMind 不需 Token；如有 Token，可在 Settings → Secrets and variables → Actions 新增 `FINMIND_TOKEN`，不要寫入程式／CSV。

## 資料與回補
- `data/MARKET_*.csv`、`data/TWT72U_*.csv`、`data/AGG_FLOW_*.csv`、`data/AGG_TAIEX_CLOSE.csv` 延用 Colab DB 欄位、來源標記、歷史日期；成功資料增量保存至 main，不覆蓋缺值。
- 個股基於實際股價交易日；缺值不 forward-fill、不當作零。借券餘額只採 **TWT72U SLBNLB**，不混用 NLB/ALL。保留借券餘額不得小於券賣餘額的檢核（異常資料會移除並等待重新補抓）。
- 保留 FinMind → TWSE STOCK_DAY / MI_MARGN / TWT93U 備援；同一輪相同 TWSE URL/日期/參數重用 HTTP 回應（即使多檔股票使用）。
- 初次或歷史缺漏時查詢一年期間；平時近十個交易日左右重驗。每股借券最多 2 批、每批 12 筆計畫請求、批次間 15 秒；每輪實際 HTTP 上限 180，更新階段最多約 32 分鐘，游標記於 data/state.json，後續排程從下一檔續補。達額度或遇 TWSE 403/429 立即停止新請求；成功資料仍寫入 Git。
- 原始程式預設 TWT93U 23:30 才公布；22:00 時當天券賣或還券資料可能缺值，下次平日工作流補抓；不額外增加排程。
- 來源 Colab 公開下載失敗時沿用已擷取的產業／股票名稱清單，不覆蓋既有快取。大型權值股嘗試以證交所最新市值前50檔更新，若無法取得則維持舊清單。
- `config.json` 可調整歷史年數、每輪請求／時間上限、批次設定。不是保證一夜填滿所有歷史；每晚有預算限制且遇 API 限流會停止。
- 選用 `stock_list: "stocks.json"` 可固定使用本地產業清單；空字串表示優先使用原始 Colab。
- Public repo 的程式和歷史 CSV 可被公開閱讀；不要放入個人帳密或 API Token。Pages 只發佈 site/，不直接對外部署 data/ 資料庫。

## 網頁
個股頁顯示股價、四項餘額與每日變化、融資維持率（估算）、融資使用率；可切換張數／億元、股價與加權指數基期100。全清單用加權指數，產業則使用每日報酬等權價格指數；保留等權標準張及涵蓋率。明細可搜尋、排序、分頁及下載 CSV。

## 本機使用
```sh
pip install -r requirements.txt
python update.py             # 更新 + 網站輸出
python update.py --export-only  # 只從已存 CSV 快取輸出，不呼叫 API
python -m http.server 8000 -d site
```
開啟 http://127.0.0.1:8000/ 。第一次輸出會自動生成 Plotly.js 與網站 JSON，無須外部 CDN。

## 歷史資料移轉
原始 Google Drive CSV 放在 data/，不須轉檔。請勿在既有 DB 上直接覆蓋較新的資料；初次移轉先保留原備份，Git 歷史記錄後續變更。若下載的是 Drive 資料夾 ZIP，可執行 `python import_drive.py /path/TWSE_Lending_DB.zip`，以不覆蓋同名內容為原則。

## 此次備份驗證（2026-12-27）
- Google Drive 根資料夾：630 個 CSV；`_bulk_daily_cache`：121 個 CSV；合計 751 個 CSV / 21,902,476 bytes（逐檔比對 Drive 回報檔案大小）。
- `backup-manifest.json` 記載初次下載檔案的 SHA-256、位元組與相對路徑；請保留此原始快照清單供後續 Git 歷史比對。
- MARKET 211 檔、TWT72U 212 檔、AGG_FLOW 206 檔、AGG_TAIEX_CLOSE 1 檔；未刪除歷史資料。
- 離線驗證：197 個股、33 個產業＋全清單。原始快取股價最晚 2026-12-04；加權指數與聚合流量最晚 2026-11-06。排程完成新的 API 補抓以前仍可能落後，非即時行情。

- 近期回補優先按交易日取得 TWSE MI_INDEX、TPEx OTC、融資與 TWT93U/SLBNLB 報表，核對日期、僅補缺值；每日仍由逐股 FinMind 補足其餘欄位。
