"""Headless data engine extracted from the supplied V13 Colab program."""
import os, re, sys, time, random, warnings, logging, ast, json
from pathlib import Path
import requests
import numpy as np
import pandas as pd
warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=RuntimeWarning)


FINMIND_URL = (

    "https://api.finmindtrade.com/"
    "api/v4/data"

)

TWSE_URL = (

    "https://www.twse.com.tw/"
    "rwd/zh/lending/TWT72U"

)

TWSE_STOCK_DAY_URL = (

    "https://www.twse.com.tw/"
    "rwd/zh/afterTrading/STOCK_DAY"

)

TWSE_MARGIN_URL = (

    "https://www.twse.com.tw/"
    "rwd/zh/marginTrading/MI_MARGN"

)

TWSE_TWT93U_URL = (

    "https://www.twse.com.tw/"
    "rwd/zh/marginTrading/TWT93U"

)

AUTO_STOCK_SOURCE_URL = (
    "https://colab.research.google.com/drive/"
    "1zTl-14HwhPkhh_CjoUJWRj9d9EGfwc67"
)

AUTO_STOCK_SOURCE_LOCAL = Path(
    os.path.join(os.environ.get("CHIP_DB_DIR", "data"), "auto_stock_source.ipynb")
)

TWSE_FALLBACK_MAX_DAILY_DATES = 10

TWSE_PUBLICATION_TIMES = {

    "TWT72U": (20, 30),

    "MI_MARGN": (21, 0),

    "TWT93U": (23, 30),

}

def taipei_now():

    return pd.Timestamp.now(
        tz="Asia/Taipei"
    )

def twse_release_gate(

    dataset,

    date,

    now=None,

):

    date = pd.Timestamp(
        date
    ).normalize()


    current = (
        taipei_now()
        if now is None
        else pd.Timestamp(now)
    )


    if current.tzinfo is None:

        current = current.tz_localize(
            "Asia/Taipei"
        )

    else:

        current = current.tz_convert(
            "Asia/Taipei"
        )


    today = (
        current
        .tz_localize(None)
        .normalize()
    )


    if date < today:

        return {
            "eligible": True,
            "reason": "past_date",
            "message": "過去交易日，可查詢",
        }


    if date > today:

        return {
            "eligible": False,
            "reason": "future_date",
            "message": "尚未到該交易日",
        }


    hour, minute = TWSE_PUBLICATION_TIMES[
        dataset
    ]


    release_at = (
        current.normalize()
        + pd.Timedelta(
            hours=hour,
            minutes=minute,
        )
    )


    eligible = bool(
        current >= release_at
    )


    label = f"{hour:02d}:{minute:02d}"


    return {
        "eligible": eligible,
        "reason": (
            "released"
            if eligible
            else "waiting_publication"
        ),
        "release_time": label,
        "release_at": release_at,
        "message": (
            f"已到 {label} 後，可查詢"
            if eligible
            else f"預計 {label} 後公布"
        ),
    }

DRIVE_DB_DIR = Path(

    os.environ.get("CHIP_DB_DIR", "data")

)

DRIVE_DB_DIR.mkdir(

    parents=True,

    exist_ok=True,

)

finmind_session = (
    requests.Session()
)

twse_session = (
    requests.Session()
)

twse_session.headers.update({

    "User-Agent":

        "Mozilla/5.0 "
        "(X11; Linux x86_64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/151 Safari/537.36",

    "Accept":

        "application/json,"
        "text/plain,*/*",

    "Referer":

        "https://www.twse.com.tw/"
        "zh/products/sbl/disclosures/"
        "twt72u.html",

})

LAST_TWSE_REQUEST = 0.0

LAST_TWSE_RATE_LIMIT_STATUS = None

WORKING_SELECT_TYPE = None

def clean_stock_code(code):

    return re.sub(

        r"\.(TW|TWO)$",

        "",

        str(code)
        .strip()
        .upper(),

    )

def normalize_dates(values):

    index = pd.DatetimeIndex(

        pd.to_datetime(

            values,

            errors="coerce",

        )

    )


    index = index[
        ~index.isna()
    ]


    return (
        index.normalize()
    )

def finmind_get(

    dataset,

    stock_id,

    start_date,

    end_date,

):


    params = {

        "dataset":
            dataset,

        "data_id":
            stock_id,

        "start_date":
            str(start_date),

        "end_date":
            str(end_date),

    }


    last_error = None


    for attempt in range(4):


        try:


            response = (

                finmind_session.get(

                    FINMIND_URL,

                    params=params,

                    timeout=40,

                )

            )


            response.raise_for_status()


            payload = (
                response.json()
            )


            if payload.get(
                "status"
            ) not in (

                None,
                200,

            ):


                raise RuntimeError(

                    payload.get(

                        "msg",

                        str(payload),

                    )

                )


            df = pd.DataFrame(

                payload.get(

                    "data",

                    [],

                )

            )


            if df.empty:


                raise ValueError(

                    f"{dataset} "
                    f"沒有 {stock_id} "
                    "在指定期間的資料"

                )


            return df


        except Exception as error:


            last_error = error


            if attempt < 3:


                time.sleep(

                    1.5
                    * (
                        attempt + 1
                    )

                )


    raise RuntimeError(

        f"FinMind "
        f"{dataset} "
        f"取得失敗："
        f"{last_error}"

    )

def set_date_index(df):

    df = df.copy()


    if "date" in df.columns:

        date_column = "date"


    elif "trade_date" in df.columns:

        date_column = "trade_date"


    else:

        raise KeyError(

            "找不到日期欄位："

            f"{list(df.columns)}"

        )


    df[
        date_column
    ] = pd.to_datetime(

        df[
            date_column
        ],

        errors="coerce",

    )


    df = (

        df
        .dropna(

            subset=[
                date_column
            ]

        )
        .set_index(
            date_column
        )
        .sort_index()

    )


    df.index = (

        pd.DatetimeIndex(
            df.index
        )
        .normalize()

    )


    return df

def twse_payload_trade_date(payload):

    if not isinstance(payload, dict):

        return None


    value = payload.get("date")


    if value is not None:

        text = re.sub(
            r"[^0-9]",
            "",
            str(value),
        )


        if len(text) == 8:

            try:

                return pd.Timestamp(
                    f"{text[:4]}-{text[4:6]}-{text[6:8]}"
                ).normalize()

            except Exception:

                pass


    return None

def twse_json_request(

    url,

    params,

    attempts=2,

):


    global LAST_TWSE_RATE_LIMIT_STATUS


    last_error = None


    for attempt in range(
        max(1, int(attempts))
    ):


        try:

            twse_throttle()


            response = twse_session.get(

                url,

                params=params,

                timeout=30,

            )


            if response.status_code in (
                403,
                429,
            ):


                LAST_TWSE_RATE_LIMIT_STATUS = (
                    response.status_code
                )


                return {

                    "status": "rate_limited",

                    "http_status": response.status_code,

                    "message": (
                        "TWSE HTTP "
                        f"{response.status_code}"
                    ),

                }


            if response.status_code >= 500:

                last_error = RuntimeError(
                    f"HTTP {response.status_code}"
                )

                if attempt + 1 < attempts:

                    time.sleep(
                        1.0 + attempt
                    )

                    continue


            response.raise_for_status()


            payload = response.json()


            stat = (
                str(
                    payload.get(
                        "stat",
                        payload.get(
                            "status",
                            "",
                        ),
                    )
                )
                if isinstance(
                    payload,
                    dict,
                )
                else ""
            )


            if (
                "查無" in stat
                or
                "沒有符合" in stat
            ):


                return {
                    "status": "not_found",
                    "payload": payload,
                    "message": stat,
                }


            return {
                "status": "ok",
                "payload": payload,
            }


        except Exception as error:

            last_error = error


            if attempt + 1 < attempts:

                time.sleep(
                    1.0 + attempt
                )


    return {

        "status": "error",

        "message": (
            f"{type(last_error).__name__}: "
            f"{last_error}"
        ),

    }

def parse_twse_date(value):

    text = str(value).strip()


    # 西元 YYYY/MM/DD 或 YYYY-MM-DD
    match = re.search(
        r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})",
        text,
    )


    if match:

        try:

            return pd.Timestamp(
                year=int(match.group(1)),
                month=int(match.group(2)),
                day=int(match.group(3)),
            ).normalize()

        except Exception:

            return pd.NaT


    # 民國 YYY/MM/DD
    match = re.search(
        r"(\d{2,3})[/-](\d{1,2})[/-](\d{1,2})",
        text,
    )


    if match:

        try:

            return pd.Timestamp(
                year=int(match.group(1)) + 1911,
                month=int(match.group(2)),
                day=int(match.group(3)),
            ).normalize()

        except Exception:

            return pd.NaT


    return pd.NaT

def parse_stock_day_payload(payload):

    result = {}

    for fields, rows, title in collect_tables(
        payload
    ):

        date_index = find_field_index(
            fields,
            ["日期"],
        )

        volume_index = find_field_index(
            fields,
            ["成交股數", "成交量"],
        )

        close_index = find_field_index(
            fields,
            ["收盤價", "收盤"],
        )

        if (
            date_index is None
            and rows
            and isinstance(rows[0], (list, tuple))
            and len(rows[0]) >= 7
        ):
            date_index = 0

        if (
            volume_index is None
            and rows
            and isinstance(rows[0], (list, tuple))
            and len(rows[0]) >= 7
        ):
            # TWSE STOCK_DAY 標準欄位：1 = 成交股數
            volume_index = 1

        if (
            close_index is None
            and rows
            and isinstance(rows[0], (list, tuple))
            and len(rows[0]) >= 7
        ):
            close_index = 6

        if date_index is None or close_index is None:
            continue

        for row in rows:
            if (
                not isinstance(row, (list, tuple))
                or len(row) <= max(date_index, close_index)
            ):
                continue

            date = parse_twse_date(row[date_index])
            close = to_number(row[close_index])

            volume_lots = np.nan
            if (
                volume_index is not None
                and len(row) > volume_index
            ):
                volume_shares = to_number(row[volume_index])
                if pd.notna(volume_shares):
                    volume_lots = float(volume_shares) / 1000.0

            if pd.notna(date) and pd.notna(close):
                result[pd.Timestamp(date).normalize()] = {
                    "股價": float(close),
                    "成交張數_張": volume_lots,
                }

    if not result:
        frame = pd.DataFrame(
            columns=["股價", "成交張數_張"],
            dtype=float,
        )
        frame.index = pd.DatetimeIndex([])
        return frame

    frame = pd.DataFrame.from_dict(
        result,
        orient="index",
    )
    frame.index = pd.DatetimeIndex(frame.index).normalize()
    return frame.sort_index()[["股價", "成交張數_張"]]

def fetch_twse_stock_month(

    stock_id,

    month_date,

):

    month_date = pd.Timestamp(
        month_date
    ).normalize()

    params = {
        "response": "json",
        "date": month_date.strftime("%Y%m01"),
        "stockNo": stock_id,
    }

    result = twse_json_request(
        TWSE_STOCK_DAY_URL,
        params,
    )

    if result["status"] != "ok":
        empty = pd.DataFrame(
            columns=["股價", "成交張數_張"],
            dtype=float,
        )
        empty.index = pd.DatetimeIndex([])
        return empty, result

    frame = parse_stock_day_payload(
        result["payload"]
    )

    return frame, result

def fetch_twse_price_range(

    stock_id,

    start_date,

    end_date,

):

    start = pd.Timestamp(start_date).normalize()
    end = pd.Timestamp(end_date).normalize()

    months = pd.date_range(
        start=start.replace(day=1),
        end=end.replace(day=1),
        freq="MS",
    )

    pieces = []
    errors = []

    for month in months:
        frame, info = fetch_twse_stock_month(
            stock_id,
            month,
        )

        if info["status"] == "rate_limited":
            errors.append(
                info.get("message", "TWSE rate limited")
            )
            break

        if info["status"] == "ok":
            pieces.append(frame)
        elif info["status"] not in ("not_found",):
            errors.append(
                info.get("message", "TWSE STOCK_DAY error")
            )

    if not pieces:
        empty = pd.DataFrame(
            columns=["股價", "成交張數_張"],
            dtype=float,
        )
        empty.index = pd.DatetimeIndex([])
        return empty, errors

    frame = pd.concat(pieces)
    frame = (
        frame[
            ~frame.index.duplicated(keep="last")
        ]
        .sort_index()
    )

    frame = frame.loc[
        (frame.index >= start)
        & (frame.index <= end)
    ]

    return frame, errors

def parse_mi_margn_payload(

    payload,

    stock_id,

):

    # 官方個股欄位順序：
    # 0代號 1名稱
    # 2融資買進 3融資賣出 4現金償還 5前日餘額
    # 6融資今日餘額 7融資限額
    # 8融券買進 9融券賣出 10現券償還 11前日餘額
    # 12融券今日餘額 13融券限額 14資券互抵 15註記

    for fields, rows, title in collect_tables(
        payload
    ):


        code_index = find_field_index(
            fields,
            [
                "股票代號",
                "證券代號",
                "代號",
            ],
        )


        if (
            code_index is None
            and
            rows
            and
            isinstance(
                rows[0],
                (list, tuple),
            )
            and
            len(rows[0]) >= 13
        ):

            code_index = 0


        if code_index is None:

            continue


        for row in rows:

            if (
                not isinstance(
                    row,
                    (list, tuple),
                )
                or
                len(row) <= 12
            ):

                continue


            code = re.sub(
                r"\s+",
                "",
                str(row[code_index]),
            )


            if code != stock_id:

                continue


            margin_lots = to_number(
                row[6]
            )

            short_lots = to_number(
                row[12]
            )

            # MI_MARGN 官方欄位：2=當日融資買進(張)，7=融資限額(張)。
            # 融資維持率為推估值，而融資使用率取自交易所公佈的限額。
            margin_buy_lots = to_number(row[2])
            margin_limit_lots = to_number(row[7])

            if (
                pd.isna(margin_lots)
                and
                pd.isna(short_lots)
            ):

                return None


            return {

                "融資餘額_張": (
                    float(margin_lots)
                    if pd.notna(margin_lots)
                    else np.nan
                ),

                "融券餘額_張": (
                    float(short_lots)
                    if pd.notna(short_lots)
                    else np.nan
                ),
                "融資買進_張": (
                    float(margin_buy_lots)
                    if pd.notna(margin_buy_lots) else np.nan
                ),
                "融資限額_張": (
                    float(margin_limit_lots)
                    if pd.notna(margin_limit_lots) else np.nan
                ),

            }


    return None

def fetch_twse_margin_one_day(

    stock_id,

    date,

):

    date = pd.Timestamp(
        date
    ).normalize()


    params = {

        "response": "json",

        "date": date.strftime(
            "%Y%m%d"
        ),

        "selectType": "ALL",

    }


    result = twse_json_request(
        TWSE_MARGIN_URL,
        params,
    )


    if result["status"] != "ok":

        return result


    payload_date = twse_payload_trade_date(
        result["payload"]
    )


    # MI_MARGN 有時在當天尚未結算時，可能回前一個交易日資料。
    # 若 payload 明確帶日期，就一定要核對，避免錯標日期。
    if (
        payload_date is not None
        and
        payload_date != date
    ):


        return {

            "status": "date_mismatch",

            "message": (
                "MI_MARGN 回傳日期 "
                f"{payload_date.date()}，"
                "不是要求日期 "
                f"{date.date()}"
            ),

        }


    values = parse_mi_margn_payload(
        result["payload"],
        stock_id,
    )


    if values is None:

        return {
            "status": "not_found",
            "message": (
                f"MI_MARGN 找不到 {stock_id}"
            ),
        }


    return {
        "status": "ok",
        **values,
    }

def parse_twt93u_payload(

    payload,

    stock_id,

):

    # 官方 TWT93U 15 欄：
    # 0代號 1名稱
    # 2~7 融券
    # 8借券賣出前日餘額
    # 9當日賣出 10當日還券 11當日調整
    # 12借券賣出當日餘額 13次一營業日可限額 14備註

    for fields, rows, title in collect_tables(
        payload
    ):


        code_index = find_field_index(
            fields,
            [
                "股票代號",
                "證券代號",
                "代號",
            ],
        )


        if (
            code_index is None
            and
            rows
            and
            isinstance(
                rows[0],
                (list, tuple),
            )
            and
            len(rows[0]) >= 13
        ):

            code_index = 0


        if code_index is None:

            continue


        for row in rows:

            if (
                not isinstance(
                    row,
                    (list, tuple),
                )
                or
                len(row) <= 12
            ):

                continue


            code = re.sub(
                r"\s+",
                "",
                str(row[code_index]),
            )


            if code != stock_id:

                continue


            current_shares = to_number(
                row[12]
            )


            if pd.isna(current_shares):

                return None


            return float(
                current_shares
            ) / 1000.0


    return None

def fetch_twse_twt93u_one_day(

    stock_id,

    date,

):

    date = pd.Timestamp(
        date
    ).normalize()


    params = {

        "response": "json",

        "date": date.strftime(
            "%Y%m%d"
        ),

    }


    result = twse_json_request(
        TWSE_TWT93U_URL,
        params,
    )


    if result["status"] != "ok":

        return result


    payload_date = twse_payload_trade_date(
        result["payload"]
    )


    if (
        payload_date is not None
        and
        payload_date != date
    ):


        return {

            "status": "date_mismatch",

            "message": (
                "TWT93U 回傳日期 "
                f"{payload_date.date()}，"
                "不是要求日期 "
                f"{date.date()}"
            ),

        }


    value = parse_twt93u_payload(
        result["payload"],
        stock_id,
    )


    if value is None:

        return {
            "status": "not_found",
            "message": (
                f"TWT93U 找不到 {stock_id}"
            ),
        }


    return {
        "status": "ok",
        "券賣餘額_張": value,
    }

def fill_finmind_gaps_from_twse(

    base,

    stock_id,

    verbose=True,

):

    base = base.copy()


    # ========================================================
    # 融資 / 融券：MI_MARGN
    # ========================================================

    margin_missing_dates = base.index[

        base[
            [
                "融資餘額_張",
                "融券餘額_張",
            ]
        ]
        .isna()
        .any(axis=1)

    ]


    if len(margin_missing_dates) > 0:

        if verbose:

            print(
                "   ↳ FinMind 融資/融券缺 "
                f"{len(margin_missing_dates)} 天，"
                "啟用 TWSE MI_MARGN fallback"
            )


        dates_to_try = list(
            margin_missing_dates
        )


        if len(dates_to_try) > (
            TWSE_FALLBACK_MAX_DAILY_DATES
        ):

            if verbose:

                print(
                    "   ⚠️ 缺口超過 "
                    f"{TWSE_FALLBACK_MAX_DAILY_DATES} 天；"
                    "為避免大量逐日 TWSE request，"
                    "本次不做大批 fallback。"
                )

        else:

            for date in dates_to_try:

                gate = twse_release_gate(
                    "MI_MARGN",
                    date,
                )


                if not gate["eligible"]:

                    if verbose:

                        print(
                            f"   ⏳ {date.date()} "
                            "MI_MARGN："
                            f"{gate['message']}，"
                            "本次暫不查詢；保持 NaN"
                        )

                    continue


                result = fetch_twse_margin_one_day(
                    stock_id,
                    date,
                )


                if result["status"] == "rate_limited":

                    if verbose:

                        print(
                            "   ⚠️ "
                            + result.get(
                                "message",
                                "TWSE rate limited",
                            )
                            + "；停止 FinMind fallback"
                        )

                    break


                if result["status"] == "ok":

                    for column in [
                        "融資餘額_張",
                        "融券餘額_張",
                    ]:

                        if (
                            pd.isna(
                                base.at[
                                    date,
                                    column,
                                ]
                            )
                            and
                            pd.notna(
                                result.get(
                                    column,
                                    np.nan,
                                )
                            )
                        ):

                            base.at[
                                date,
                                column,
                            ] = result[column]


                    if verbose:

                        print(
                            f"   ✅ {date.date()} "
                            "MI_MARGN 補值成功"
                        )


                elif verbose:

                    print(
                        f"   ⏭️ {date.date()} "
                        f"MI_MARGN："
                        f"{result.get('message', result['status'])}"
                    )


    # ========================================================
    # 借券賣出餘額：TWT93U
    # ========================================================

    sbl_missing_dates = base.index[
        base["券賣餘額_張"].isna()
    ]


    if len(sbl_missing_dates) > 0:

        if verbose:

            print(
                "   ↳ FinMind 借券賣出餘額缺 "
                f"{len(sbl_missing_dates)} 天，"
                "啟用 TWSE TWT93U fallback"
            )


        dates_to_try = list(
            sbl_missing_dates
        )


        if len(dates_to_try) > (
            TWSE_FALLBACK_MAX_DAILY_DATES
        ):

            if verbose:

                print(
                    "   ⚠️ 缺口超過 "
                    f"{TWSE_FALLBACK_MAX_DAILY_DATES} 天；"
                    "為避免大量逐日 TWSE request，"
                    "本次不做大批 fallback。"
                )

        else:

            for date in dates_to_try:

                gate = twse_release_gate(
                    "TWT93U",
                    date,
                )


                if not gate["eligible"]:

                    if verbose:

                        print(
                            f"   ⏳ {date.date()} "
                            "TWT93U："
                            f"{gate['message']}，"
                            "本次暫不查詢；保持 NaN"
                        )

                    continue


                result = fetch_twse_twt93u_one_day(
                    stock_id,
                    date,
                )


                if result["status"] == "rate_limited":

                    if verbose:

                        print(
                            "   ⚠️ "
                            + result.get(
                                "message",
                                "TWSE rate limited",
                            )
                            + "；停止 FinMind fallback"
                        )

                    break


                if (
                    result["status"] == "ok"
                    and
                    pd.isna(
                        base.at[
                            date,
                            "券賣餘額_張",
                        ]
                    )
                ):

                    base.at[
                        date,
                        "券賣餘額_張",
                    ] = result[
                        "券賣餘額_張"
                    ]


                    if verbose:

                        print(
                            f"   ✅ {date.date()} "
                            "TWT93U 補值成功"
                        )


                elif (
                    result["status"] != "ok"
                    and
                    verbose
                ):

                    print(
                        f"   ⏭️ {date.date()} "
                        f"TWT93U："
                        f"{result.get('message', result['status'])}"
                    )


    return base

BASE_DB_VALUE_COLUMNS = [
    "股價",
    "成交張數_張",
    "券賣餘額_張",
    "融資餘額_張",
    "融券餘額_張",
    "融資買進_張",      # FinMind MarginPurchaseBuy；TWSE MI_MARGN 欄2
    "融資限額_張",      # FinMind MarginPurchaseLimit；TWSE MI_MARGN 欄7
]

BASE_DB_SOURCE_COLUMNS = {
    "股價": "股價_來源",
    "成交張數_張": "成交量_來源",
    "券賣餘額_張": "券賣_來源",
    "融資餘額_張": "融資_來源",
    "融券餘額_張": "融券_來源",
    "融資買進_張": "融資買進_來源",
    "融資限額_張": "融資限額_來源",
}

BASE_TWSE_GAP_MAX_REQUESTS_PER_RUN = 30

BASE_TWSE_GAP_RETRY_ROUNDS = 3

BASE_TWSE_GAP_RETRY_SLEEP = 1.5

def base_db_file(stock_id):
    return DRIVE_DB_DIR / f"MARKET_{stock_id}.csv"

def empty_base_db():
    columns = ["date", *BASE_DB_VALUE_COLUMNS]
    columns += list(BASE_DB_SOURCE_COLUMNS.values())
    columns += ["updated_at"]
    return pd.DataFrame(columns=columns)

def load_base_db(stock_id):
    path = base_db_file(stock_id)

    if not path.exists():
        return empty_base_db()

    try:
        df = pd.read_csv(path)
    except Exception:
        return empty_base_db()

    if "date" not in df.columns:
        return empty_base_db()

    df["date"] = (
        pd.to_datetime(df["date"], errors="coerce")
        .dt.normalize()
    )

    for column in BASE_DB_VALUE_COLUMNS:
        if column not in df.columns:
            df[column] = np.nan
        df[column] = pd.to_numeric(
            df[column],
            errors="coerce",
        )

    for source_column in BASE_DB_SOURCE_COLUMNS.values():
        if source_column not in df.columns:
            df[source_column] = ""

    if "updated_at" not in df.columns:
        df["updated_at"] = ""

    columns = ["date", *BASE_DB_VALUE_COLUMNS]
    columns += list(BASE_DB_SOURCE_COLUMNS.values())
    columns += ["updated_at"]

    return (
        df.dropna(subset=["date"])
        .drop_duplicates(subset=["date"], keep="last")
        .sort_values("date")[columns]
        .reset_index(drop=True)
    )

def save_base_db(stock_id, df):
    output_df = df.copy()

    if output_df.empty:
        return

    output_df["date"] = (
        pd.to_datetime(output_df["date"], errors="coerce")
        .dt.normalize()
    )

    for column in BASE_DB_VALUE_COLUMNS:
        if column not in output_df.columns:
            output_df[column] = np.nan
        output_df[column] = pd.to_numeric(
            output_df[column],
            errors="coerce",
        )

    for source_column in BASE_DB_SOURCE_COLUMNS.values():
        if source_column not in output_df.columns:
            output_df[source_column] = ""

    if "updated_at" not in output_df.columns:
        output_df["updated_at"] = ""

    columns = ["date", *BASE_DB_VALUE_COLUMNS]
    columns += list(BASE_DB_SOURCE_COLUMNS.values())
    columns += ["updated_at"]

    output_df = (
        output_df.dropna(subset=["date"])
        .drop_duplicates(subset=["date"], keep="last")
        .sort_values("date")[columns]
    )

    temp_path = base_db_file(stock_id).with_suffix(".tmp")

    output_df.to_csv(
        temp_path,
        index=False,
        encoding="utf-8-sig",
        date_format="%Y-%m-%d",
    )

    os.replace(
        temp_path,
        base_db_file(stock_id),
    )

def merge_base_frame(
    stock_id,
    frame,
    source_map=None,
):
    """只以非 NaN 新值更新永久 DB；NaN 不覆蓋舊值。"""

    if frame is None or len(frame) == 0:
        return load_base_db(stock_id)

    source_map = source_map or {}

    incoming = frame.copy()

    if not isinstance(incoming.index, pd.DatetimeIndex):
        incoming.index = pd.to_datetime(
            incoming.index,
            errors="coerce",
        )

    incoming.index = pd.DatetimeIndex(
        incoming.index
    ).normalize()

    incoming = incoming[
        ~incoming.index.isna()
    ]

    db = load_base_db(stock_id)

    if db.empty:
        db_indexed = empty_base_db().set_index("date")
    else:
        db_indexed = db.set_index("date")
        db_indexed.index = pd.DatetimeIndex(
            db_indexed.index
        ).normalize()

    all_dates = db_indexed.index.union(
        incoming.index
    ).sort_values()

    db_indexed = db_indexed.reindex(all_dates)

    now_text = taipei_now().isoformat()

    touched_dates = set()

    for column in BASE_DB_VALUE_COLUMNS:
        if column not in incoming.columns:
            continue

        values = pd.to_numeric(
            incoming[column],
            errors="coerce",
        )

        valid = values.notna()

        if not bool(valid.any()):
            continue

        valid_dates = values.index[valid]

        db_indexed.loc[
            valid_dates,
            column,
        ] = values.loc[valid_dates].to_numpy()

        source_column = BASE_DB_SOURCE_COLUMNS[column]
        source_value = str(
            source_map.get(column, "")
        )

        db_indexed.loc[
            valid_dates,
            source_column,
        ] = source_value

        touched_dates.update(valid_dates.tolist())

    if touched_dates:
        touched_dates = list(touched_dates)
        db_indexed.loc[
            touched_dates,
            "updated_at",
        ] = now_text

    result = (
        db_indexed
        .reset_index()
        .rename(columns={"index": "date"})
    )

    save_base_db(
        stock_id,
        result,
    )

    return load_base_db(stock_id)

def base_db_to_frame(
    stock_id,
    start_date=None,
    end_date=None,
):
    db = load_base_db(stock_id)

    if db.empty:
        result = pd.DataFrame(
            columns=BASE_DB_VALUE_COLUMNS,
            dtype=float,
        )
        result.index = pd.DatetimeIndex([])
        return result

    result = (
        db.set_index("date")
        [BASE_DB_VALUE_COLUMNS]
        .copy()
    )

    result.index = pd.DatetimeIndex(
        result.index
    ).normalize()

    if start_date is not None:
        start = pd.Timestamp(start_date).normalize()
        result = result.loc[result.index >= start]

    if end_date is not None:
        end = pd.Timestamp(end_date).normalize()
        result = result.loc[result.index <= end]

    return result.sort_index()

def persist_one_base_value(
    stock_id,
    date,
    column,
    value,
    source,
):
    if pd.isna(value):
        return

    frame = pd.DataFrame(
        {column: [float(value)]},
        index=pd.DatetimeIndex([
            pd.Timestamp(date).normalize()
        ]),
    )

    merge_base_frame(
        stock_id,
        frame,
        source_map={column: source},
    )

def fill_base_gaps_from_twse_persistent(
    stock_id,
    trading_dates,
    verbose=True,
):
    """
    FinMind 後仍缺的券賣 / 融資 / 融券，以 TWSE 小批補值。
    成功一日就立即寫 Drive。一般錯誤會在本輪 retry；403/429 立即停。
    """

    dates = normalize_dates(trading_dates)
    request_budget = max(
        0,
        int(BASE_TWSE_GAP_MAX_REQUESTS_PER_RUN),
    )

    used_requests = 0
    round_number = 0

    while (
        used_requests < request_budget
        and round_number < max(1, int(BASE_TWSE_GAP_RETRY_ROUNDS))
    ):
        round_number += 1

        current = (
            base_db_to_frame(stock_id)
            .reindex(dates)
        )

        margin_missing = list(
            current.index[
                current[[
                    "融資餘額_張",
                    "融券餘額_張",
                ]]
                .isna().any(axis=1)
                |
                (
                    current["融資餘額_張"].fillna(0).gt(0)
                    & current[["融資買進_張", "融資限額_張"]]
                    .isna().any(axis=1)
                )
            ]
        )

        sbl_missing = list(
            current.index[
                current["券賣餘額_張"].isna()
            ]
        )

        # 最新缺口優先；尚未公布的日期不算 request。
        margin_missing = sorted(
            margin_missing,
            reverse=True,
        )
        sbl_missing = sorted(
            sbl_missing,
            reverse=True,
        )

        progress_made = False
        retryable_error_seen = False

        if verbose and (margin_missing or sbl_missing):
            print(
                f"   ↳ Drive/FinMind 尚缺："
                f"融資/融券 {len(margin_missing)} 天；"
                f"券賣 {len(sbl_missing)} 天；"
                f"TWSE fallback retry round {round_number}/"
                f"{BASE_TWSE_GAP_RETRY_ROUNDS}"
            )

        # ----------------------------------------------------
        # MI_MARGN：一個 request 同時可補融資 + 融券
        # ----------------------------------------------------
        for date in margin_missing:
            if used_requests >= request_budget:
                break

            gate = twse_release_gate(
                "MI_MARGN",
                date,
            )

            if not gate["eligible"]:
                continue

            result = fetch_twse_margin_one_day(
                stock_id,
                date,
            )

            used_requests += 1

            if result["status"] == "rate_limited":
                if verbose:
                    print(
                        "   ⚠️ "
                        + result.get(
                            "message",
                            "TWSE rate limited",
                        )
                        + "；停止 base fallback"
                    )
                return

            if result["status"] == "ok":
                frame = pd.DataFrame(
                    {
                        "融資餘額_張": [
                            result.get("融資餘額_張", np.nan)
                        ],
                        "融券餘額_張": [
                            result.get("融券餘額_張", np.nan)
                        ],
                        "融資買進_張": [
                            result.get("融資買進_張", np.nan)
                        ],
                        "融資限額_張": [
                            result.get("融資限額_張", np.nan)
                        ],
                    },
                    index=pd.DatetimeIndex([date]),
                )

                merge_base_frame(
                    stock_id,
                    frame,
                    source_map={
                        "融資餘額_張": "TWSE_MI_MARGN",
                        "融券餘額_張": "TWSE_MI_MARGN",
                        "融資買進_張": "TWSE_MI_MARGN",
                        "融資限額_張": "TWSE_MI_MARGN",
                    },
                )

                progress_made = True

                if verbose:
                    print(
                        f"   ✅ {date.date()} MI_MARGN -> Drive"
                    )

            elif result["status"] in (
                "error",
                "date_mismatch",
            ):
                retryable_error_seen = True

        # ----------------------------------------------------
        # TWT93U：借券賣出餘額
        # ----------------------------------------------------
        for date in sbl_missing:
            if used_requests >= request_budget:
                break

            # 可能剛才 MI_MARGN 已用完 quota。
            current = (
                base_db_to_frame(stock_id)
                .reindex(dates)
            )

            if pd.notna(
                current.at[date, "券賣餘額_張"]
            ):
                continue

            gate = twse_release_gate(
                "TWT93U",
                date,
            )

            if not gate["eligible"]:
                continue

            result = fetch_twse_twt93u_one_day(
                stock_id,
                date,
            )

            used_requests += 1

            if result["status"] == "rate_limited":
                if verbose:
                    print(
                        "   ⚠️ "
                        + result.get(
                            "message",
                            "TWSE rate limited",
                        )
                        + "；停止 base fallback"
                    )
                return

            if result["status"] == "ok":
                persist_one_base_value(
                    stock_id,
                    date,
                    "券賣餘額_張",
                    result.get("券賣餘額_張", np.nan),
                    "TWSE_TWT93U",
                )

                progress_made = True

                if verbose:
                    print(
                        f"   ✅ {date.date()} TWT93U -> Drive"
                    )

            elif result["status"] in (
                "error",
                "date_mismatch",
            ):
                retryable_error_seen = True

        if not retryable_error_seen:
            # 剩餘若只是 not_found / 尚未公布，重跑同一輪沒有意義。
            break

        if not progress_made and round_number < BASE_TWSE_GAP_RETRY_ROUNDS:
            time.sleep(BASE_TWSE_GAP_RETRY_SLEEP * round_number)

def fetch_finmind_base(
    stock_id,
    start_date,
    end_date,
    verbose=True,
):
    """
    新版 base flow：
      Drive cache -> FinMind retry/merge -> TWSE fallback retry/merge -> Drive reload

    只要股價交易日能建立，就不會因融資/融券/券賣局部缺值而丟掉整檔股票。
    """

    stock_id = clean_stock_code(stock_id)
    start_ts = pd.Timestamp(start_date).normalize()
    end_ts = pd.Timestamp(end_date).normalize()

    if start_ts > end_ts:
        raise ValueError("開始日期不可晚於結束日期")

    # ========================================================
    # ① 股價：FinMind -> Drive
    # ========================================================
    if verbose:
        print("① 股價：Drive + FinMind retry")

    price_finmind_ok = False
    price_error = None

    try:
        price_df = set_date_index(
            finmind_get(
                "TaiwanStockPrice",
                stock_id,
                start_date,
                end_date,
            )
        )

        if "close" not in price_df.columns:
            raise KeyError("TaiwanStockPrice 找不到 close")

        trading_volume = (
            pd.to_numeric(
                price_df["Trading_Volume"],
                errors="coerce",
            )
            / 1000.0
            if "Trading_Volume" in price_df.columns
            else pd.Series(
                np.nan,
                index=price_df.index,
                dtype=float,
            )
        )

        frame = pd.DataFrame(
            {
                "股價": pd.to_numeric(
                    price_df["close"],
                    errors="coerce",
                ),
                # FinMind TaiwanStockPrice Trading_Volume 原始單位 = 股 -> 張
                "成交張數_張": trading_volume,
            },
            index=price_df.index,
        )

        merge_base_frame(
            stock_id,
            frame,
            source_map={
                "股價": "FinMind_TaiwanStockPrice",
                "成交張數_張": "FinMind_TaiwanStockPrice",
            },
        )

        price_finmind_ok = True

    except Exception as error:
        price_error = error
        if verbose:
            print(
                "   ⚠️ FinMind 股價失敗，先使用 Drive；"
                "再嘗試 TWSE STOCK_DAY："
                f"{type(error).__name__}: {error}"
            )

    cached = base_db_to_frame(
        stock_id,
        start_ts,
        end_ts,
    )

    cached_price = (
        cached["股價"].dropna()
        if "股價" in cached.columns
        else pd.Series(dtype=float)
    )

    # FinMind 失敗 / Drive 無股價時，TWSE 月資料可一次補整段；
    # FinMind 有資料但尾端尚未同步時，只補尾端。
    twse_price_start = None

    if cached_price.empty:
        twse_price_start = start_ts
    elif not price_finmind_ok:
        # FinMind 本輪失敗時重新用 TWSE 掃整段，讓舊 DB 中間缺口也有機會補到。
        twse_price_start = start_ts
    else:
        last_price = cached_price.index.max()
        if last_price < end_ts:
            twse_price_start = last_price + pd.Timedelta(days=1)

    if twse_price_start is not None and twse_price_start <= end_ts:
        twse_price, twse_price_errors = fetch_twse_price_range(
            stock_id,
            twse_price_start,
            end_ts,
        )

        if not twse_price.empty:
            merge_base_frame(
                stock_id,
                twse_price,
                source_map={
                    "股價": "TWSE_STOCK_DAY",
                    "成交張數_張": "TWSE_STOCK_DAY",
                },
            )

            if verbose:
                print(
                    "   ✅ TWSE STOCK_DAY 股價/成交張數 -> Drive："
                    f"{len(twse_price)} 個交易日"
                )
        elif cached_price.empty:
            raise RuntimeError(
                "股價無法建立交易日：FinMind 與 Drive 都沒有資料，"
                f"TWSE STOCK_DAY 也無可用資料。\n"
                f"FinMind：{price_error}\n"
                f"TWSE：{twse_price_errors}"
            )

    # ========================================================
    # ② 融資 / 融券：FinMind -> Drive
    # ========================================================
    if verbose:
        print("② 融資 / 融券：Drive + FinMind retry")

    try:
        margin_df = set_date_index(
            finmind_get(
                "TaiwanStockMarginPurchaseShortSale",
                stock_id,
                start_date,
                end_date,
            )
        )

        for column in [
            "MarginPurchaseTodayBalance",
            "ShortSaleTodayBalance",
        ]:
            if column not in margin_df.columns:
                raise KeyError(
                    f"FinMind 找不到 {column}；"
                    f"目前欄位：{list(margin_df.columns)}"
                )

        frame = pd.DataFrame(
            {
                "融資餘額_張": pd.to_numeric(
                    margin_df["MarginPurchaseTodayBalance"],
                    errors="coerce",
                ),
                "融券餘額_張": pd.to_numeric(
                    margin_df["ShortSaleTodayBalance"],
                    errors="coerce",
                ),
                # 額外兩欄皆屬 FinMind 原本的免費個股融資券資料集。
                "融資買進_張": pd.to_numeric(
                    margin_df["MarginPurchaseBuy"],
                    errors="coerce",
                ) if "MarginPurchaseBuy" in margin_df else np.nan,
                "融資限額_張": pd.to_numeric(
                    margin_df["MarginPurchaseLimit"],
                    errors="coerce",
                ) if "MarginPurchaseLimit" in margin_df else np.nan,
            },
            index=margin_df.index,
        )

        merge_base_frame(
            stock_id,
            frame,
            source_map={
                "融資餘額_張": "FinMind_Margin",
                "融券餘額_張": "FinMind_Margin",
                "融資買進_張": "FinMind_Margin",
                "融資限額_張": "FinMind_Margin",
            },
        )

    except Exception as error:
        if verbose:
            print(
                "   ⚠️ FinMind 融資/融券失敗；"
                "保留 Drive 舊值並由 TWSE 缺口補值："
                f"{type(error).__name__}: {error}"
            )

    # ========================================================
    # ③ 借券賣出餘額：FinMind -> Drive
    # ========================================================
    if verbose:
        print("③ 借券賣出餘額：Drive + FinMind retry")

    try:
        short_df = set_date_index(
            finmind_get(
                "TaiwanDailyShortSaleBalances",
                stock_id,
                start_date,
                end_date,
            )
        )

        sbl_column = "SBLShortSalesCurrentDayBalance"

        if sbl_column not in short_df.columns:
            raise KeyError(
                f"FinMind 找不到 {sbl_column}；"
                f"目前欄位：{list(short_df.columns)}"
            )

        frame = pd.DataFrame(
            {
                # FinMind 原始單位 = 股 -> 張
                "券賣餘額_張": (
                    pd.to_numeric(
                        short_df[sbl_column],
                        errors="coerce",
                    )
                    / 1000.0
                )
            },
            index=short_df.index,
        )

        merge_base_frame(
            stock_id,
            frame,
            source_map={
                "券賣餘額_張": "FinMind_DailyShortSaleBalances"
            },
        )

    except Exception as error:
        if verbose:
            print(
                "   ⚠️ FinMind 借券賣出餘額失敗；"
                "保留 Drive 舊值並由 TWSE 缺口補值："
                f"{type(error).__name__}: {error}"
            )

    # ========================================================
    # 以永久 DB 的真實股價日期建立 trading dates
    # ========================================================
    cached = base_db_to_frame(
        stock_id,
        start_ts,
        end_ts,
    )

    if cached.empty or cached["股價"].dropna().empty:
        raise RuntimeError("沒有可用的股價交易日")

    trading_dates = normalize_dates(
        cached["股價"].dropna().index
    )

    # ========================================================
    # FinMind / Drive 真正缺口 -> TWSE 小批 retry -> 成功即 Drive
    # ========================================================
    fill_base_gaps_from_twse_persistent(
        stock_id,
        trading_dates,
        verbose=verbose,
    )

    # 最後重新從 Drive 讀一次，確保這次 fallback 已落盤。
    base = (
        base_db_to_frame(
            stock_id,
            start_ts,
            end_ts,
        )
        .reindex(trading_dates)
        .sort_index()
    )

    for column in BASE_DB_VALUE_COLUMNS:
        if column not in base.columns:
            base[column] = np.nan

    base = base[
        [
            "股價",
            "成交張數_張",
            "券賣餘額_張",
            "融資餘額_張",
            "融券餘額_張",
            "融資買進_張",
            "融資限額_張",
        ]
    ]

    # ========================================================
    # 重要：不再因歷史中間缺值 raise 丟掉整檔股票。
    # 缺值保留 NaN，圖線自然中斷；下次執行再從 Drive 缺口續補。
    # ========================================================
    if verbose:
        missing = base.isna().sum()
        missing = missing[missing > 0]

        if len(missing) > 0:
            print(
                "ℹ️ 目前仍有資料缺口（保留 NaN，不丟棄股票）："
                + "、".join(
                    f"{column} {int(count)} 天"
                    for column, count in missing.items()
                )
            )
            print(
                "   Drive 已保留所有成功資料；"
                "後續再次執行會重新 FinMind retry / TWSE 缺口補值。"
            )

    return (
        base,
        trading_dates,
    )

def to_number(value):


    if value is None:

        return np.nan


    text = str(
        value
    )


    text = (
        text
        .replace(",", "")
        .strip()
    )


    text = re.sub(

        r"[^0-9+\-.]",

        "",

        text,

    )


    if text in (

        "",
        "+",
        "-",
        ".",
        "+.",
        "-.",

    ):

        return np.nan


    try:

        return float(text)


    except Exception:

        return np.nan

def normalize_field(value):


    if isinstance(
        value,
        dict,
    ):


        value = value.get(

            "title",

            value.get(

                "name",

                value.get(

                    "label",

                    str(value),

                )

            )

        )


    text = re.sub(

        r"<[^>]+>",

        "",

        str(value),

    )


    return re.sub(

        r"[\s\(\)（）"
        r":：／/％%._\-]",

        "",

        text,

    )

def collect_tables(obj):


    tables = []


    if isinstance(
        obj,
        dict,
    ):


        if (

            isinstance(
                obj.get("fields"),
                list,
            )

            and

            isinstance(
                obj.get("data"),
                list,
            )

        ):


            tables.append((

                obj.get(
                    "fields",
                    [],
                ),

                obj.get(
                    "data",
                    [],
                ),

                obj.get(
                    "title",
                    "",
                ),

            ))


        if isinstance(

            obj.get("tables"),

            list,

        ):


            for table in (
                obj["tables"]
            ):


                if (

                    isinstance(
                        table,
                        dict,
                    )

                    and

                    isinstance(
                        table.get("data"),
                        list,
                    )

                ):


                    tables.append((

                        table.get(
                            "fields",
                            [],
                        ),

                        table.get(
                            "data",
                            [],
                        ),

                        table.get(
                            "title",
                            "",
                        ),

                    ))


        for key, value in (
            obj.items()
        ):


            if (

                key
                not in (

                    "fields",

                    "data",

                    "tables",

                )

                and

                isinstance(

                    value,

                    (
                        dict,
                        list,
                    ),

                )

            ):


                tables.extend(

                    collect_tables(
                        value
                    )

                )


    elif isinstance(
        obj,
        list,
    ):


        for value in obj:


            tables.extend(

                collect_tables(
                    value
                )

            )


    return tables

def find_field_index(

    fields,

    patterns,

):


    normalized = [

        normalize_field(x)

        for x in fields

    ]


    for index, field in enumerate(

        normalized

    ):


        if any(

            pattern in field

            for pattern
            in patterns

        ):


            return index


    return None

def parse_twt72u(

    payload,

    stock_id,

):

    """
    解析 TWT72U。

    修正：
    - 不再在第一個 matched table 就 return，會掃完所有 table。
    - 欄位名稱抓不到時，同時支援原始 TWT72U 與 SLBNLB 合計表。
    - 同 payload 若有多個候選，優先「合計」；否則取今日餘額最大的候選，
      避免誤取子系統餘額。
    """

    valid_table_seen = False
    candidates = []


    for (

        fields,

        rows,

        title,

    ) in collect_tables(
        payload
    ):


        code_index = find_field_index(

            fields,

            [

                "標的證券代號",

                "證券代號",

                "股票代號",

            ],

        )


        previous_index = find_field_index(

            fields,

            [

                "昨日借券餘額",

                "前日借券餘額",

            ],

        )


        current_index = find_field_index(

            fields,

            [

                "今日借券餘額",

                "本日借券餘額",

            ],

        )


        system_index = find_field_index(

            fields,

            [

                "系統別",

                "資料別",

                "類別",

            ],

        )


        # ====================================================
        # 欄位名稱抓不到時才做 layout fallback：
        #
        # 原始 TWT72U：
        #   0 系統 / 1 代碼 / 2 昨日 / 3 新增 / 4 還券 / 5 今日
        #
        # SLBNLB 合計表：
        #   0 代碼 / 1 名稱 / 2 昨日 / 3 新增 / 4 還券 / 5 今日
        # ====================================================

        if (

            rows

            and

            isinstance(
                rows[0],
                (list, tuple),
            )

            and

            len(rows[0]) >= 6

        ):


            if code_index is None:


                code0_seen = any(

                    isinstance(row, (list, tuple))
                    and len(row) > 0
                    and clean_stock_code(row[0]) == stock_id

                    for row in rows

                )


                code1_seen = any(

                    isinstance(row, (list, tuple))
                    and len(row) > 1
                    and clean_stock_code(row[1]) == stock_id

                    for row in rows

                )


                if code0_seen:

                    code_index = 0


                elif code1_seen:

                    code_index = 1

                    if system_index is None:

                        system_index = 0


            if previous_index is None:

                previous_index = 2


            if current_index is None:

                current_index = 5


        if (

            code_index is None

            or

            previous_index is None

            or

            current_index is None

        ):

            continue


        valid_table_seen = True

        matched = []


        for row in rows:


            if (

                not isinstance(
                    row,
                    (list, tuple),
                )

                or

                len(row)
                <= max(
                    code_index,
                    previous_index,
                    current_index,
                )

            ):

                continue


            code = clean_stock_code(
                row[code_index]
            )


            if code != stock_id:

                continue


            previous = to_number(
                row[previous_index]
            )


            current = to_number(
                row[current_index]
            )


            if (

                pd.isna(previous)

                and

                pd.isna(current)

            ):

                continue


            system = (

                str(
                    row[system_index]
                )

                if (
                    system_index is not None
                    and len(row) > system_index
                )

                else ""

            )


            matched.append((
                system,
                previous,
                current,
            ))


        if not matched:

            continue


        total_rows = [

            row

            for row in matched

            if "合計" in row[0]

        ]


        source_rows = (

            total_rows[:1]

            if total_rows

            else matched

        )


        previous_values = [

            row[1]

            for row in source_rows

            if not pd.isna(row[1])

        ]


        current_values = [

            row[2]

            for row in source_rows

            if not pd.isna(row[2])

        ]


        previous = (

            float(sum(previous_values))

            if previous_values

            else np.nan

        )


        current = (

            float(sum(current_values))

            if current_values

            else np.nan

        )


        table_text = (
            f"{title} "
            + " ".join(
                str(row[0])
                for row in source_rows
            )
        )


        candidates.append({

            "previous": previous,

            "current": current,

            "is_total": (
                "合計" in table_text
            ),

            "title": str(title),

        })


    if candidates:


        total_candidates = [

            item

            for item in candidates

            if item["is_total"]

        ]


        pool = (

            total_candidates

            if total_candidates

            else candidates

        )


        chosen = max(

            pool,

            key=lambda item: (
                -np.inf
                if pd.isna(item["current"])
                else float(item["current"])
            ),

        )


        return (

            "found",

            chosen["previous"],

            chosen["current"],

        )


    if valid_table_seen:


        return (

            "not_found",

            None,

            None,

        )


    return (

        "invalid",

        None,

        None,

    )

def twse_throttle(

    min_interval=1.25

):


    global LAST_TWSE_REQUEST


    now = time.monotonic()


    wait_seconds = (

        min_interval

        - (

            now
            - LAST_TWSE_REQUEST

        )

    )


    if wait_seconds > 0:


        time.sleep(

            wait_seconds

            + random.uniform(

                0.05,

                0.18,

            )

        )


    LAST_TWSE_REQUEST = (
        time.monotonic()
    )

def fetch_twt72u_one_day(

    stock_id,

    yyyymmdd,

):


    global WORKING_SELECT_TYPE
    global LAST_TWSE_RATE_LIMIT_STATUS


    # ========================================================
    # TWT72U 只採 SLBNLB：
    # 「證交所借券系統 + 證商/證金營業處所」借券餘額合計。
    #
    # 舊版在 SLBNLB 失敗時會 fallback 到 NLB / ALL / default，
    # 可能把不同口徑或子系統餘額寫進同一條序列。
    # 正確性優先：SLBNLB 失敗就保留缺口，後續 retry。
    # ========================================================

    candidates = [
        "SLBNLB",
    ]


    valid_not_found = 0

    errors = []


    for select_type in candidates:


        params = {

            "date":
                yyyymmdd,

            "response":
                "json",

        }


        if select_type:


            params[
                "selectType"
            ] = select_type


        try:


            twse_throttle()


            response = (

                twse_session.get(

                    TWSE_URL,

                    params=params,

                    timeout=30,

                )

            )


            # =================================================
            # TWSE 限流
            # =================================================

            if response.status_code in (

                403,

                429,

            ):


                LAST_TWSE_RATE_LIMIT_STATUS = (
                    response.status_code
                )


                return {

                    "status":
                        "rate_limited",

                    "http_status":
                        response.status_code,

                    "message":

                        (
                            "TWSE HTTP "
                            f"{response.status_code}"
                        ),

                }


            # =================================================
            # Server Error
            # =================================================

            if (
                response.status_code
                >= 500
            ):


                errors.append(

                    f"{select_type or 'default'}: "

                    f"HTTP "
                    f"{response.status_code}"

                )


                continue


            response.raise_for_status()


            payload = (
                response.json()
            )


            stat = (

                str(

                    payload.get(

                        "stat",

                        payload.get(

                            "status",

                            "",

                        )

                    )

                )

                if isinstance(
                    payload,
                    dict,
                )

                else ""

            )


            if (

                "查無"
                in stat

                or

                "沒有符合"
                in stat

            ):


                valid_not_found += 1

                continue


            (

                status,

                previous_shares,

                current_shares,

            ) = parse_twt72u(

                payload,

                stock_id,

            )


            if status == "found":


                previous_lots = (
                    previous_shares / 1000.0
                    if not pd.isna(previous_shares)
                    else np.nan
                )


                current_lots = (
                    current_shares / 1000.0
                    if not pd.isna(current_shares)
                    else np.nan
                )


                # =============================================
                # Sanity check：
                # 同股票 / 同日期，「借券餘額合計」不應小於
                # 「借券賣出餘額」。
                #
                # MARKET DB 若已有券賣餘額，就用來驗證本日與前一
                # 個已有券賣資料的交易日。驗證失敗不寫 Drive。
                # =============================================

                query_ts = pd.Timestamp(
                    str(yyyymmdd)
                ).normalize()


                market_check = base_db_to_frame(
                    stock_id,
                    None,
                    query_ts,
                )


                sanity_errors = []


                if (
                    not market_check.empty
                    and "券賣餘額_張" in market_check.columns
                ):


                    sell_series = pd.to_numeric(
                        market_check["券賣餘額_張"],
                        errors="coerce",
                    ).dropna()


                    if query_ts in sell_series.index:


                        current_sell = float(
                            sell_series.loc[query_ts]
                        )


                        if (
                            pd.notna(current_lots)
                            and
                            current_lots + 1e-9 < current_sell
                        ):


                            sanity_errors.append(
                                f"{query_ts.date()} "
                                f"借券餘額 {current_lots:,.2f} 張 "
                                f"< 借券賣出餘額 {current_sell:,.2f} 張"
                            )


                    previous_sell = sell_series.loc[
                        sell_series.index < query_ts
                    ]


                    if not previous_sell.empty:


                        previous_date = previous_sell.index[-1]


                        previous_sell_value = float(
                            previous_sell.iloc[-1]
                        )


                        if (
                            pd.notna(previous_lots)
                            and
                            previous_lots + 1e-9 < previous_sell_value
                        ):


                            sanity_errors.append(
                                f"{previous_date.date()} "
                                f"前日借券餘額 {previous_lots:,.2f} 張 "
                                f"< 借券賣出餘額 {previous_sell_value:,.2f} 張"
                            )


                if sanity_errors:


                    errors.append(
                        f"{select_type}: "
                        "TWT72U 口徑驗證失敗："
                        + "；".join(
                            sanity_errors
                        )
                    )


                    continue


                WORKING_SELECT_TYPE = (
                    select_type
                )


                return {

                    "status":
                        "ok",

                    "previous_lots":
                        previous_lots,

                    "current_lots":
                        current_lots,

                    "select_type":
                        select_type
                        or "default",

                }


            if status == "not_found":


                valid_not_found += 1


            else:


                errors.append(

                    f"{select_type or 'default'}: "
                    "無法辨識格式"

                )


        except Exception as error:


            errors.append(

                f"{select_type or 'default'}: "

                f"{type(error).__name__}: "

                f"{error}"

            )


    # ========================================================
    # 所有候選都正常，但都找不到股票
    #
    # 才視為 0
    # ========================================================

    if (

        valid_not_found > 0

        and

        valid_not_found
        == len(candidates)

    ):


        return {

            "status":
                "ok",

            "previous_lots":
                0.0,

            "current_lots":
                0.0,

            "select_type":
                "not_found_as_zero",

        }


    return {

        "status":
            "error",

        "message":

            (

                "；".join(
                    errors[-4:]
                )

                if errors

                else "TWSE 查詢失敗"

            ),

    }

def db_file(stock_id):


    return (

        DRIVE_DB_DIR

        / (

            f"TWT72U_"
            f"{stock_id}.csv"

        )

    )

def empty_db():


    return pd.DataFrame(

        columns=[

            "date",

            "借券餘額_張",

            "source_query_date",

            "fetched_at",

        ]

    )

def load_lending_db(
    stock_id
):


    path = db_file(
        stock_id
    )


    if not path.exists():

        return empty_db()


    try:


        df = pd.read_csv(
            path
        )


        if (

            "date"
            not in df.columns

            or

            "借券餘額_張"
            not in df.columns

        ):


            return empty_db()


        df[
            "date"
        ] = (

            pd.to_datetime(

                df["date"],

                errors="coerce",

            )

            .dt.normalize()

        )


        df[
            "借券餘額_張"
        ] = pd.to_numeric(

            df[
                "借券餘額_張"
            ],

            errors="coerce",

        )


        if (
            "source_query_date"
            not in df.columns
        ):

            df[
                "source_query_date"
            ] = ""


        if (
            "fetched_at"
            not in df.columns
        ):

            df[
                "fetched_at"
            ] = ""


        return (

            df
            .dropna(

                subset=[

                    "date",

                    "借券餘額_張",

                ]

            )
            .drop_duplicates(

                subset=[
                    "date"
                ],

                keep="last",

            )
            .sort_values(
                "date"
            )[

                [

                    "date",

                    "借券餘額_張",

                    "source_query_date",

                    "fetched_at",

                ]

            ]

        )


    except Exception:


        return empty_db()

def save_lending_db(

    stock_id,

    df,

):


    output_df = df.copy()


    output_df[
        "date"
    ] = (

        pd.to_datetime(

            output_df[
                "date"
            ],

            errors="coerce",

        )

        .dt.normalize()

    )


    output_df[
        "借券餘額_張"
    ] = pd.to_numeric(

        output_df[
            "借券餘額_張"
        ],

        errors="coerce",

    )


    output_df = (

        output_df
        .dropna(

            subset=[

                "date",

                "借券餘額_張",

            ]

        )
        .drop_duplicates(

            subset=[
                "date"
            ],

            keep="last",

        )
        .sort_values(
            "date"
        )

    )


    temp_path = (

        db_file(
            stock_id
        )
        .with_suffix(
            ".tmp"
        )

    )


    output_df.to_csv(

        temp_path,

        index=False,

        encoding="utf-8-sig",

        date_format="%Y-%m-%d",

    )


    os.replace(

        temp_path,

        db_file(
            stock_id
        ),

    )

def db_to_series(df):


    if df.empty:


        return pd.Series(

            dtype=float,

            name="借券餘額_張",

        )


    dates = pd.to_datetime(

        df["date"],

        errors="coerce",

    )


    values = pd.to_numeric(

        df[
            "借券餘額_張"
        ],

        errors="coerce",

    )


    valid = (

        dates.notna()

        &

        values.notna()

    )


    result = pd.Series(

        values[
            valid
        ].to_numpy(),

        index=(

            pd.DatetimeIndex(

                dates[
                    valid
                ]

            )

            .normalize()

        ),

        name="借券餘額_張",

    )


    return (

        result[

            ~result.index
            .duplicated(
                keep="last"
            )

        ]

        .sort_index()

    )

def repair_invalid_lending_db(

    stock_id,

    trading_dates=None,

    verbose=True,

):


    db = load_lending_db(
        stock_id
    )


    if db.empty:

        return []


    market = base_db_to_frame(
        stock_id
    )


    if (
        market.empty
        or
        "券賣餘額_張" not in market.columns
    ):

        return []


    lending = db_to_series(
        db
    )


    sell = pd.to_numeric(
        market["券賣餘額_張"],
        errors="coerce",
    )


    sell.index = pd.DatetimeIndex(
        sell.index
    ).normalize()


    if trading_dates is not None:


        target_dates = normalize_dates(
            trading_dates
        )


        lending = lending.reindex(
            target_dates
        )


        sell = sell.reindex(
            target_dates
        )


    compare = pd.concat(
        [
            lending.rename("借券餘額_張"),
            sell.rename("券賣餘額_張"),
        ],
        axis=1,
    ).dropna()


    if compare.empty:

        return []


    bad = compare.loc[
        compare["借券餘額_張"] + 1e-9
        <
        compare["券賣餘額_張"]
    ]


    if bad.empty:

        return []


    bad_dates = list(
        pd.DatetimeIndex(
            bad.index
        ).normalize()
    )


    db_dates = pd.to_datetime(
        db["date"],
        errors="coerce",
    ).dt.normalize()


    cleaned = db.loc[
        ~db_dates.isin(
            bad_dates
        )
    ].copy()


    save_lending_db(
        stock_id,
        cleaned,
    )


    if verbose:


        preview = "、".join(
            str(date.date())
            for date in bad_dates[:10]
        )


        if len(bad_dates) > 10:

            preview += "…"


        print(
            "⚠️ TWT72U DB 口徑檢查："
            f"發現 {len(bad_dates)} 天 "
            "借券餘額 < 借券賣出餘額；"
            "已移除該些 TWT72U 舊值，"
            "將以 SLBNLB 合計重新補抓。"
        )


        print(
            f"   待重抓日期：{preview}"
        )


    return bad_dates

def add_db_value(

    df,

    date,

    value,

    source_query_date,

):


    if pd.isna(
        value
    ):

        return df


    row = pd.DataFrame([{

        "date":

            pd.Timestamp(
                date
            ).normalize(),

        "借券餘額_張":

            float(
                value
            ),

        "source_query_date":

            str(
                source_query_date
            ),

        "fetched_at":

            pd.Timestamp.now(

                tz="Asia/Taipei"

            ).isoformat(),

    }])


    result = pd.concat(

        [

            df,

            row,

        ],

        ignore_index=True,

    )


    result[
        "date"
    ] = (

        pd.to_datetime(

            result[
                "date"
            ],

            errors="coerce",

        )

        .dt.normalize()

    )


    return (

        result
        .drop_duplicates(

            subset=[
                "date"
            ],

            keep="last",

        )
        .sort_values(
            "date"
        )

    )

def get_lending_coverage(

    stock_id,

    trading_dates,

):


    repair_invalid_lending_db(
        stock_id,
        trading_dates,
        verbose=False,
    )


    dates = normalize_dates(

        trading_dates

    )


    result = (

        db_to_series(

            load_lending_db(
                stock_id
            )

        )

        .reindex(
            dates
        )

    )


    have = int(

        result
        .notna()
        .sum()

    )


    total = len(
        dates
    )


    percent = (

        have
        / total
        * 100.0

        if total

        else 0.0

    )


    return (

        result,

        have,

        total,

        percent,

    )

def build_incremental_plan(

    trading_dates,

    cached_dates,

):


    dates = list(

        normalize_dates(
            trading_dates
        )

    )


    covered = set(
        cached_dates
    )


    plan = []


    for index in range(

        len(dates) - 1,

        -1,

        -1,

    ):


        date = (
            dates[index]
        )


        if date in covered:

            continue


        plan.append((

            index,

            date,

        ))


        covered.add(
            date
        )


        if index > 0:


            covered.add(

                dates[
                    index - 1
                ]

            )


    return plan

def update_twse_incremental(

    stock_id,

    trading_dates,

    max_requests,

    progress_callback=None,

):

    # 先清掉舊版可能寫入的錯口徑 TWT72U 值。
    repair_invalid_lending_db(
        stock_id,
        trading_dates,
        verbose=True,
    )


    dates = normalize_dates(
        trading_dates
    )


    db = load_lending_db(
        stock_id
    )


    existing = db_to_series(
        db
    )


    cached_dates = set(
        existing
        .dropna()
        .index
    )


    # ========================================================
    # 今天尚未到 TWT72U 20:30 時：
    #   - 該日不送 request
    #   - 但不能讓 planner 因「查今天可同補昨天」而漏掉昨天
    # 所以只在建 plan 時把 pending 日期視為暫時 covered。
    # ========================================================

    actual_missing_dates = [
        date
        for date in dates
        if date not in cached_dates
    ]


    pending_dates = []


    for date in actual_missing_dates:

        gate = twse_release_gate(
            "TWT72U",
            date,
        )


        if not gate["eligible"]:

            pending_dates.append(
                date
            )


    plan_cached_dates = (
        cached_dates
        | set(pending_dates)
    )


    # ========================================================
    # 每批都重新從真正 DB 缺口計算
    # ========================================================

    plan_all = build_incremental_plan(
        dates,
        plan_cached_dates,
    )


    plan = plan_all[
        : max(
            0,
            int(max_requests)
        )
    ]


    attempted = 0
    successful = 0
    errors = []
    stop_reason = ""
    waiting_reason = ""
    rate_limited_http_status = None


    before_have = int(
        existing
        .reindex(dates)
        .notna()
        .sum()
    )


    if pending_dates:

        waiting_reason = (
            f"尚有 {len(pending_dates)} 個交易日"
            "等待 TWT72U 20:30 公布；"
            "這些日期本批不送 request，保持空值。"
        )


    if progress_callback:

        message = (
            f"Drive 已有 {before_have}/{len(dates)} 天；"
            f"本批 {len(plan)} 次"
        )


        if pending_dates:

            message += (
                f"；另有 {len(pending_dates)} 天"
                "等待 20:30"
            )


        progress_callback(
            0,
            len(plan),
            message,
        )


    for number, (
        index,
        query_date,
    ) in enumerate(
        plan,
        start=1,
    ):

        # 雙重保護：真正送出 request 前再檢查一次。
        gate = twse_release_gate(
            "TWT72U",
            query_date,
        )


        if not gate["eligible"]:

            if query_date not in pending_dates:
                pending_dates.append(query_date)

            waiting_reason = (
                f"{query_date.date()} TWT72U "
                f"{gate['message']}；本次暫不查詢。"
            )

            continue


        attempted += 1


        result = fetch_twt72u_one_day(
            stock_id,
            query_date.strftime(
                "%Y%m%d"
            ),
        )


        if result["status"] == "rate_limited":

            rate_limited_http_status = result.get(
                "http_status"
            )

            stop_reason = (
                f"TWSE HTTP {rate_limited_http_status}，"
                "立即停止本批"
            )

            break


        if result["status"] == "ok":

            db = add_db_value(
                db,
                query_date,
                result["current_lots"],
                query_date.date(),
            )


            if index > 0:

                previous_date = dates[
                    index - 1
                ]


                db = add_db_value(
                    db,
                    previous_date,
                    result["previous_lots"],
                    query_date.date(),
                )


            # 每一個成功 TWT72U request 都立即寫 Drive。
            save_lending_db(
                stock_id,
                db,
            )


            successful += 1


        else:

            errors.append(
                f"{query_date.date()}: "
                f"{result.get('message')}"
            )


            if len(errors) >= 3:

                stop_reason = (
                    "本批已累積 3 筆 "
                    "TWSE 一般錯誤，"
                    "停止避免無效請求"
                )

                break


        if progress_callback:

            progress_callback(
                number,
                len(plan),
                f"成功 {successful} 筆請求",
            )


    (
        final_series,
        have,
        total,
        percent,
    ) = get_lending_coverage(
        stock_id,
        dates,
    )


    # 以最新 DB 狀態重新計算真正 pending。
    final_missing_dates = list(
        final_series[
            final_series.isna()
        ].index
    )


    final_pending_dates = [
        date
        for date in final_missing_dates
        if not twse_release_gate(
            "TWT72U",
            date,
        )["eligible"]
    ]


    eligible_remaining = (
        len(final_missing_dates)
        - len(final_pending_dates)
    )


    return (
        final_series,
        {
            "db_path": str(
                db_file(stock_id)
            ),
            "coverage_have": have,
            "coverage_total": total,
            "coverage_pct": percent,
            "attempted": attempted,
            "success_requests": successful,
            "stop_reason": stop_reason,
            "waiting_reason": waiting_reason,
            "rate_limited": bool(
                rate_limited_http_status in (403, 429)
            ),
            "rate_limited_http_status": (
                rate_limited_http_status
            ),
            "errors": errors,
            "remaining": total - have,
            "eligible_remaining": eligible_remaining,
            "pending_publication_count": len(
                final_pending_dates
            ),
            "pending_publication_dates": [
                str(date.date())
                for date in final_pending_dates
            ],
            "planned_total_requests": len(
                plan_all
            ),
        },
    )

def compose_dataset(

    base,

    trading_dates,

    lending_series,

):


    df = pd.concat(

        [

            base,

            lending_series.rename(
                "借券餘額_張"
            ),

        ],

        axis=1,

    )


    df = (

        df
        .reindex(
            trading_dates
        )
        .sort_index()

    )


    df = df[[

        "股價",

        "成交張數_張",

        "借券餘額_張",

        "券賣餘額_張",

        "融資餘額_張",

        "融券餘額_張",

    ]]


    # ========================================================
    # 單日變化
    #
    # 借券有缺值時：
    # diff 自然為 NaN
    #
    # 不跨缺口計算
    # ========================================================

    for column in [

        "借券餘額_張",

        "券賣餘額_張",

        "融資餘額_張",

        "融券餘額_張",

    ]:


        df[

            column.replace(

                "餘額_張",

                "單日變化_張",

            )

        ] = (

            df[column]
            .diff()

        )


    return df

BALANCE_AMOUNT_COLUMNS = {
    "借券餘額_張": "借券餘額_億元",
    "券賣餘額_張": "券賣餘額_億元",
    "融資餘額_張": "融資餘額_億元",
    "融券餘額_張": "融券餘額_億元",
    "借券單日變化_張": "借券單日變化_億元",
    "券賣單日變化_張": "券賣單日變化_億元",
    "融資單日變化_張": "融資單日變化_億元",
    "融券單日變化_張": "融券單日變化_億元",
}

def balance_amount_enabled():
    return False

def balance_display_unit(use_amount=None):
    if use_amount is None:
        use_amount = balance_amount_enabled()
    return "億元" if use_amount else "張"

def balance_display_column(column, use_amount=None):
    if use_amount is None:
        use_amount = balance_amount_enabled()
    return BALANCE_AMOUNT_COLUMNS.get(column, column) if use_amount else column

def balance_display_frame(df, use_amount=None):
    """回傳獨立顯示資料，不改原始張數；缺少股價時不推算、不補零。"""
    if use_amount is None:
        use_amount = balance_amount_enabled()
    if not use_amount:
        return df

    view = df.copy()
    price = pd.to_numeric(view["股價"], errors="coerce")
    for original in [
        "借券餘額_張", "券賣餘額_張", "融資餘額_張", "融券餘額_張",
    ]:
        amount = balance_display_column(original, True)
        view[amount] = (
            pd.to_numeric(view[original], errors="coerce")
            * price * 1000.0 / 1e8
        )
        delta = original.replace("餘額_張", "單日變化_張")
        view[balance_display_column(delta, True)] = view[amount].diff()

    return view

TAIEX_REFERENCE_COLUMNS = [
    "加權指數_點",
    "股價_相對走勢_基期100",
    "加權指數_相對走勢_基期100",
]

TAIEX_REFERENCE_MEMO = {}

def taiex_reference_enabled():
    return False

def load_taiex_reference(start_date, end_date):
    """同一 Colab 執行日、同一日期區間僅查一次，產業逐股報告可重用。"""
    start = pd.Timestamp(start_date).normalize()
    end = pd.Timestamp(end_date).normalize()
    key = (str(start.date()), str(end.date()), str(taipei_now().date()))
    if key not in TAIEX_REFERENCE_MEMO:
        try:
            if LAST_TWSE_RATE_LIMIT_STATUS in (403, 429):
                # 原有全域限流保護已觸發，只讀永久快取，不再送 request。
                raw = agg_read_taiex()
                result = raw.loc[(raw.index >= start) & (raw.index <= end)]
            else:
                result = agg_get_taiex(start, end)
        except Exception as exc:
            print(f"⚠️ 加權指數讀取失敗；保留原股價圖：{exc}")
            result = agg_read_taiex()
            result = result.loc[(result.index >= start) & (result.index <= end)]
        TAIEX_REFERENCE_MEMO[key] = result
    return TAIEX_REFERENCE_MEMO[key]

def build_taiex_comparison(df, enabled=None):
    """對齊個股交易日、依共同首日正規化，不改動 DataFrame 原始欄位。"""
    if enabled is None:
        enabled = taiex_reference_enabled()
    price = pd.to_numeric(df["股價"], errors="coerce")
    empty = pd.Series(np.nan, index=df.index, dtype=float)
    result = {
        "enabled": False,
        "price": price,
        "index": empty,
        "raw_index": empty,
        "start_date": None,
    }
    if not enabled or len(df) == 0:
        return result

    ref = load_taiex_reference(df.index.min(), df.index.max())
    raw = pd.to_numeric(ref.reindex(df.index), errors="coerce")
    result["raw_index"] = raw
    valid = price.notna() & raw.notna() & (price > 0) & (raw > 0)
    if not bool(valid.any()):
        return result

    first = df.index[valid][0]
    result.update({
        "enabled": True,
        "price": price / float(price.loc[first]) * 100.0,
        "index": raw / float(raw.loc[first]) * 100.0,
        "start_date": first,
    })
    return result

BALANCE_POSITION_ITEMS = [
    ("借券餘額", "借券餘額_張"),
    ("借券賣出餘額", "券賣餘額_張"),
    ("融資餘額", "融資餘額_張"),
    ("融券餘額", "融券餘額_張"),
]

def calculate_recent_average_volume(df, days=5):
    """最近 N 個有成交量的交易日平均成交張數。"""

    if "成交張數_張" not in df.columns:
        return np.nan, 0

    series = pd.to_numeric(
        df["成交張數_張"],
        errors="coerce",
    ).dropna()

    recent = series.tail(max(1, int(days)))

    if recent.empty:
        return np.nan, 0

    return float(recent.mean()), int(recent.size)

def calculate_balance_positions(df):

    use_amount = balance_amount_enabled()
    view = balance_display_frame(df, use_amount)
    unit = balance_display_unit(use_amount)

    recent_avg_volume, recent_volume_days = (
        calculate_recent_average_volume(df, 5)
    )

    rows = []

    for label, original_column in BALANCE_POSITION_ITEMS:

        column = balance_display_column(original_column, use_amount)

        if column not in view.columns:
            series = pd.Series(dtype=float)
        else:
            series = pd.to_numeric(
                view[column],
                errors="coerce",
            ).dropna()

        if series.empty:
            low_value = np.nan
            high_value = np.nan
            current_value = np.nan
            current_date = pd.NaT
            position_pct = np.nan
            valid_days = 0

        else:
            low_value = float(series.min())
            high_value = float(series.max())
            current_value = float(series.iloc[-1])
            current_date = pd.Timestamp(
                series.index[-1]
            ).normalize()
            valid_days = int(series.size)

            value_range = high_value - low_value

            if np.isclose(value_range, 0.0):
                position_pct = np.nan
            else:
                position_pct = float(
                    np.clip(
                        (current_value - low_value)
                        / value_range
                        * 100.0,
                        0.0,
                        100.0,
                    )
                )

        # 5 日成交量是「張」，量比必須永遠使用原始張數，不能拿億元相除。
        ratio_lots = (
            pd.to_numeric(df.loc[current_date, original_column], errors="coerce")
            if pd.notna(current_date) else np.nan
        )

        balance_to_volume_ratio = (
            float(ratio_lots) / float(recent_avg_volume)
            if (
                pd.notna(ratio_lots)
                and pd.notna(recent_avg_volume)
                and float(recent_avg_volume) > 0
            )
            else np.nan
        )

        rows.append({
            "指標": label,
            f"期間最低_{unit}": low_value,
            f"期間最高_{unit}": high_value,
            f"目前值_{unit}": current_value,
            "目前資料日": current_date,
            "目前位階_pct": position_pct,
            "近5日平均成交張數": recent_avg_volume,
            "餘額/5日均量_倍": balance_to_volume_ratio,
            "5日均量有效天數": recent_volume_days,
            "有效資料天數": valid_days,
        })

    return pd.DataFrame(rows)

def apply_cjk(ax):


    for label in (

        ax.get_xticklabels()

        +

        ax.get_yticklabels()

    ):


        label.set_fontproperties(
            CJK_FONT
        )

def extract_drive_file_id(url):

    text = str(url).strip()

    patterns = [
        r"/drive/([A-Za-z0-9_-]+)",
        r"/d/([A-Za-z0-9_-]+)",
        r"[?&]id=([A-Za-z0-9_-]+)",
    ]

    for pattern in patterns:

        match = re.search(
            pattern,
            text,
        )

        if match:

            return match.group(1)


    if re.fullmatch(
        r"[A-Za-z0-9_-]{20,}",
        text,
    ):

        return text


    raise ValueError(
        "無法從 Colab / Google Drive URL 解析檔案 ID"
    )

def parse_notebook_bytes(content):

    if not content:

        raise ValueError(
            "下載內容為空"
        )


    text = content.decode(
        "utf-8-sig"
    )


    notebook = json.loads(
        text
    )


    if (
        not isinstance(
            notebook,
            dict,
        )
        or
        not isinstance(
            notebook.get("cells"),
            list,
        )
    ):

        raise ValueError(
            "下載內容不是有效的 Jupyter / Colab Notebook"
        )


    return notebook, text

def download_colab_source(

    source_url=AUTO_STOCK_SOURCE_URL,

):

    file_id = extract_drive_file_id(
        source_url
    )


    errors = []


    # ========================================================
    # 先嘗試不需額外授權的公開下載。
    # 若來源檔不是公開分享，再使用 Colab Google 驗證。
    # ========================================================

    public_urls = [

        (
            "https://drive.usercontent.google.com/download"
            f"?id={file_id}&export=download&confirm=t"
        ),

        (
            "https://drive.google.com/uc"
            f"?export=download&id={file_id}"
        ),

    ]


    for url in public_urls:

        try:

            response = requests.get(
                url,
                timeout=60,
            )

            response.raise_for_status()

            notebook, text = parse_notebook_bytes(
                response.content
            )

            AUTO_STOCK_SOURCE_LOCAL.write_text(
                text,
                encoding="utf-8",
            )

            return notebook, {
                "file_id": file_id,
                "method": "public_download",
                "local_path": str(
                    AUTO_STOCK_SOURCE_LOCAL
                ),
            }

        except Exception as error:

            errors.append(
                "公開下載："
                f"{type(error).__name__}: {error}"
            )


    raise RuntimeError(
        "無法下載來源 Colab Notebook。\n"
        + "\n".join(errors)
    )

def extract_literal_assignment_from_notebook(

    notebook,

    variable_name,

):

    found = None


    for cell in notebook.get(
        "cells",
        [],
    ):

        if cell.get(
            "cell_type"
        ) != "code":

            continue


        source = cell.get(
            "source",
            "",
        )


        if isinstance(
            source,
            list,
        ):

            source = "".join(source)


        if variable_name not in source:

            continue


        try:

            tree = ast.parse(
                source
            )

        except SyntaxError:

            continue


        for node in tree.body:

            value_node = None

            target_names = []


            if isinstance(
                node,
                ast.Assign,
            ):

                value_node = node.value

                target_names = [
                    target.id
                    for target in node.targets
                    if isinstance(
                        target,
                        ast.Name,
                    )
                ]


            elif isinstance(
                node,
                ast.AnnAssign,
            ):

                value_node = node.value

                if isinstance(
                    node.target,
                    ast.Name,
                ):

                    target_names = [
                        node.target.id
                    ]


            if (
                variable_name
                not in target_names
                or
                value_node is None
            ):

                continue


            try:

                found = ast.literal_eval(
                    value_node
                )

            except Exception:

                # 僅接受 literal assignment，避免執行來源 Notebook
                # 的其他程式與 UI。
                continue


    if found is None:

        raise KeyError(
            f"來源 Notebook 找不到可安全解析的 {variable_name}"
        )


    return found

def load_auto_stock_source():

    notebook, download_info = (
        download_colab_source(
            AUTO_STOCK_SOURCE_URL
        )
    )


    table_data = (
        extract_literal_assignment_from_notebook(
            notebook,
            "TABLE_DATA",
        )
    )


    stock_name_map = (
        extract_literal_assignment_from_notebook(
            notebook,
            "STOCK_NAME_MAP",
        )
    )


    if not isinstance(
        table_data,
        (list, tuple),
    ):

        raise TypeError(
            "TABLE_DATA 必須是 list / tuple"
        )


    if not isinstance(
        stock_name_map,
        dict,
    ):

        raise TypeError(
            "STOCK_NAME_MAP 必須是 dict"
        )


    industry_map = {}


    for row in table_data:

        if (
            not isinstance(
                row,
                (list, tuple),
            )
            or
            len(row) < 2
        ):

            continue


        industry = str(
            row[0]
        ).strip()


        stock_id = clean_stock_code(
            row[1]
        )


        if (
            not industry
            or
            not stock_id
        ):

            continue


        industry_map.setdefault(
            industry,
            [],
        )


        # 同一族群內重複股票只畫一次；
        # 同股票若屬不同族群，仍會出現在不同分頁。
        if stock_id not in industry_map[
            industry
        ]:

            industry_map[
                industry
            ].append(
                stock_id
            )


    normalized_name_map = {
        clean_stock_code(code): str(name).strip()
        for code, name
        in stock_name_map.items()
    }


    if not industry_map:

        raise ValueError(
            "TABLE_DATA 沒有可用的產業 / 股票資料"
        )


    return (
        industry_map,
        normalized_name_map,
        download_info,
        table_data,
    )

def compute_margin_ratio_series(market_db):
    df = market_db.sort_index().copy()
    result = pd.DataFrame(index=df.index)
    result["融資維持率_估算_%"] = np.nan
    result["融資使用率_%"] = np.nan
    result["融資成本_估算_元"] = np.nan

    expected = ["股價", "融資餘額_張", "融資買進_張", "融資限額_張"]
    for col in expected:
        if col not in df:
            df[col] = np.nan
    df[expected] = df[expected].apply(pd.to_numeric, errors="coerce")

    bal = df["融資餘額_張"]
    limit = df["融資限額_張"]
    usable = bal.ge(0) & limit.gt(0)
    result.loc[usable, "融資使用率_%"] = (
        bal.loc[usable] / limit.loc[usable] * 100.0
    )

    previous_cost = np.nan
    previous_price = np.nan
    previous_balance = np.nan
    for date, row in df.iterrows():
        price = row["股價"]
        balance = row["融資餘額_張"]
        buy = row["融資買進_張"]
        if (
            pd.isna(price) or pd.isna(balance) or pd.isna(buy)
            or price <= 0 or balance < 0 or buy < 0
        ):
            # 不使用缺值推估當日維持率；跨缺口成本也不予沿用。
            previous_cost = np.nan
            previous_price = np.nan
            previous_balance = np.nan
            continue
        if balance == 0:
            previous_cost = np.nan
            previous_price = float(price)
            previous_balance = 0.0
            continue

        if pd.isna(previous_cost) or previous_cost <= 0:
            cost = float(price)  # 暖機起點，非實際融資成交成本
        else:
            adjusted_cost = float(previous_cost)
            # 有明顯整數倍反向變動才辨識拆分股，避免將一般跌價當成拆分。
            if (
                pd.notna(previous_price) and previous_price > 0
                and pd.notna(previous_balance) and previous_balance > 0
            ):
                pr = float(price) / float(previous_price)
                br = float(balance) / float(previous_balance)
                for factor in (2, 3, 4, 5, 10):
                    if abs(pr * factor - 1.0) <= 0.08 and abs(br / factor - 1.0) <= 0.15:
                        adjusted_cost /= factor
                        break
                    if abs(pr / factor - 1.0) <= 0.08 and abs(br * factor - 1.0) <= 0.15:
                        adjusted_cost *= factor
                        break
            old_position = max(float(balance) - float(buy), 0.0)
            denominator = old_position + float(buy)
            cost = (
                (adjusted_cost * old_position + float(price) * float(buy))
                / denominator if denominator > 0 else np.nan
            )

        if pd.notna(cost) and cost > 0:
            result.at[date, "融資成本_估算_元"] = float(cost)
            result.at[date, "融資維持率_估算_%"] = (
                float(price) / (float(cost) * 0.6) * 100.0
            )
        previous_cost = cost
        previous_price = float(price)
        previous_balance = float(balance)

    return result

def append_margin_ratio_indicators(df, stock_id):
    """報表時從完整 Drive 歷史暖機，只把報表指定交易日的估算值加回。"""
    whole = base_db_to_frame(stock_id)
    indicators = compute_margin_ratio_series(whole)
    return df.join(indicators.reindex(df.index), how="left")

def build_report_stock_dataset(

    stock_id,

    start_date,

    end_date,

    batch_size,

    batch_delay,

    max_batches,

    progress_callback=None,

    verbose=True,

):

    # ========================================================
    # 批次報表模式：
    # 1. FinMind / 小缺口 TWSE fallback 沿用原邏輯。
    # 2. 每一檔股票都對 TWT72U 執行「自動分批補滿」。
    # 3. 每批重新讀 Google Drive 真實缺口。
    # 4. 批次間依 batch_delay 休息。
    # 5. 403 / 429 會回傳 rate_limited=True，讓上層立即停止
    #    整個股票清單，避免繼續撞 TWSE 限流。
    # 6. 尚未到公布時間、本批無新增、一般錯誤保護、
    #    或達 max_batches 時，只停止目前股票，再由上層決定下一檔。
    # ========================================================

    (
        base,
        trading_dates,
    ) = fetch_finmind_base(
        stock_id,
        start_date,
        end_date,
        verbose=False,
    )


    (
        current_series,
        previous_have,
        total_days,
        previous_percent,
    ) = get_lending_coverage(
        stock_id,
        trading_dates,
    )


    fill_meta = {
        "initial_have": previous_have,
        "initial_total": total_days,
        "initial_pct": previous_percent,
        "completed_batches": 0,
        "rate_limited": False,
        "rate_limited_http_status": None,
        "stop_reason": "",
        "waiting_reason": "",
    }


    last_info = None


    if verbose:

        print(
            f"[{stock_id}] Drive 初始涵蓋："
            f"{previous_have}/{total_days} "
            f"({previous_percent:.1f}%)"
        )


    if previous_have < total_days:

        for batch_number in range(
            1,
            max(1, int(max_batches)) + 1,
        ):

            fill_meta[
                "completed_batches"
            ] = batch_number


            (
                lending,
                info,
            ) = update_twse_incremental(
                stock_id,
                trading_dates,
                max(1, int(batch_size)),
                progress_callback,
            )


            last_info = info


            current_have = int(
                info[
                    "coverage_have"
                ]
            )


            added_days = (
                current_have
                - previous_have
            )


            if verbose:

                print(
                    f"[{stock_id}] 第 {batch_number}/"
                    f"{max_batches} 批："
                    f"TWSE 嘗試 {info['attempted']}、"
                    f"成功 {info['success_requests']}；"
                    f"涵蓋 {current_have}/"
                    f"{info['coverage_total']} "
                    f"({info['coverage_pct']:.1f}%)；"
                    f"新增 {added_days} 天"
                )


            # ==============================================
            # 403 / 429：交給上層停止整個股票清單
            # ==============================================

            if info.get(
                "rate_limited"
            ):

                fill_meta[
                    "rate_limited"
                ] = True

                fill_meta[
                    "rate_limited_http_status"
                ] = info.get(
                    "rate_limited_http_status"
                )

                fill_meta[
                    "stop_reason"
                ] = info.get(
                    "stop_reason",
                    "",
                )

                break


            # ==============================================
            # 100%
            # ==============================================

            if current_have >= int(
                info[
                    "coverage_total"
                ]
            ):

                break


            # ==============================================
            # 一般錯誤保護
            # ==============================================

            if info.get(
                "stop_reason"
            ):

                fill_meta[
                    "stop_reason"
                ] = info[
                    "stop_reason"
                ]

                break


            # ==============================================
            # 尚未到 TWT72U 20:30，沒有已可查詢缺口
            # ==============================================

            if (
                info.get(
                    "waiting_reason"
                )
                and
                info.get(
                    "eligible_remaining",
                    0,
                ) <= 0
            ):

                fill_meta[
                    "waiting_reason"
                ] = info[
                    "waiting_reason"
                ]

                break


            # ==============================================
            # 沒有任何新增：停止此股票避免無限迴圈
            # ==============================================

            if (
                info.get(
                    "success_requests",
                    0,
                ) <= 0
                or
                added_days <= 0
            ):

                fill_meta[
                    "stop_reason"
                ] = (
                    "本批沒有增加任何有效交易日，"
                    "停止此股票避免無限迴圈"
                )

                break


            previous_have = current_have


            # ==============================================
            # 下一批前休息
            # ==============================================

            if batch_number < int(
                max_batches
            ):

                if verbose:

                    print(
                        f"[{stock_id}] 尚缺 "
                        f"{info['remaining']} 天；"
                        f"休息 {batch_delay} 秒後進下一批..."
                    )


                time.sleep(
                    max(
                        0,
                        int(batch_delay),
                    )
                )


    # ========================================================
    # 不再發 TWSE request；從 Drive 最終狀態重組 Dataset
    # ========================================================

    (
        lending,
        final_info,
    ) = make_info(
        stock_id,
        trading_dates,
    )


    if last_info is not None:

        final_info[
            "attempted"
        ] = last_info.get(
            "attempted",
            0,
        )

        final_info[
            "success_requests"
        ] = last_info.get(
            "success_requests",
            0,
        )

        final_info[
            "stop_reason"
        ] = fill_meta.get(
            "stop_reason",
            "",
        ) or last_info.get(
            "stop_reason",
            "",
        )

        final_info[
            "waiting_reason"
        ] = fill_meta.get(
            "waiting_reason",
            "",
        ) or last_info.get(
            "waiting_reason",
            "",
        )


    final_info[
        "rate_limited"
    ] = fill_meta[
        "rate_limited"
    ]

    final_info[
        "rate_limited_http_status"
    ] = fill_meta[
        "rate_limited_http_status"
    ]

    final_info[
        "auto_fill_batches"
    ] = fill_meta[
        "completed_batches"
    ]


    df = compose_dataset(
        base,
        trading_dates,
        lending,
    )

    # 額外線圖只由免費資料計算，並使用 Drive 更長歷史暖機。
    df = append_margin_ratio_indicators(df, stock_id)

    if verbose:

        print(
            f"[{stock_id}] 最終涵蓋："
            f"{final_info['coverage_have']}/"
            f"{final_info['coverage_total']} "
            f"({final_info['coverage_pct']:.1f}%)"
        )


    return (
        df,
        final_info,
    )

def make_info(

    stock_id,

    trading_dates,

    attempted=0,

    successful=0,

    stop_reason="",

    errors=None,

):

    (
        lending,
        have,
        total,
        percent,
    ) = get_lending_coverage(
        stock_id,
        trading_dates,
    )


    missing_dates = list(
        lending[
            lending.isna()
        ].index
    )


    pending_dates = [
        date
        for date in missing_dates
        if not twse_release_gate(
            "TWT72U",
            date,
        )["eligible"]
    ]


    eligible_remaining = (
        len(missing_dates)
        - len(pending_dates)
    )


    return (
        lending,
        {
            "db_path": str(
                db_file(stock_id)
            ),
            "coverage_have": have,
            "coverage_total": total,
            "coverage_pct": percent,
            "attempted": attempted,
            "success_requests": successful,
            "stop_reason": stop_reason,
            "waiting_reason": "",
            "errors": errors or [],
            "remaining": total - have,
            "eligible_remaining": eligible_remaining,
            "pending_publication_count": len(
                pending_dates
            ),
            "pending_publication_dates": [
                str(date.date())
                for date in pending_dates
            ],
        },
    )

AGG_TAIEX_URL = (
    "https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK"
)

AGG_FLOW_COLUMNS = ["當日借券賣出_張", "當日還券_張", "當日調整_張"]

AGG_TWSE_FALLBACK_MAX_DATES = 8

AGG_FINMIND_LIMITED = False

AGG_FINMIND_ERROR = ""

AGG_TOP50_PRICE_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"

AGG_TOP50_SHARES_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"

def agg_fetch_top50_market_cap():
    """以證交所最新上市股價及發行普通股數選出市值前 50 檔，不使用固定股票清單。"""

    def fetch_rows(url, label):
        error = None
        for attempt in range(2):
            try:
                response = requests.get(
                    url,
                    headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                    timeout=40,
                )
                response.raise_for_status()
                rows = response.json()
                if not isinstance(rows, list) or not rows:
                    raise ValueError(f"{label} 未回傳有效資料清單")
                return rows
            except Exception as exc:
                error = exc
                if attempt == 0:
                    time.sleep(2)
        raise RuntimeError(f"無法取得 TWSE {label}，不沿用舊的大型權值股名單：{error}")

    prices = fetch_rows(AGG_TOP50_PRICE_URL, "全上市股票最新日收盤價")
    companies = fetch_rows(AGG_TOP50_SHARES_URL, "上市公司已發行普通股數")

    close_map = {}
    price_date = ""
    for row in prices:
        code = clean_stock_code(row.get("Code", ""))
        # 排除 ETF、權證及非一般四碼上市股票。
        if not re.fullmatch(r"[0-9]{4}", code) or code.startswith("00"):
            continue
        close = to_number(row.get("ClosingPrice"))
        if not np.isfinite(close) or close <= 0:
            continue
        close_map[code] = (float(close), str(row.get("Name", "")).strip())
        price_date = str(row.get("Date", price_date)).strip() or price_date

    ranked = []
    for row in companies:
        code = clean_stock_code(row.get("公司代號", ""))
        if code not in close_map:
            continue
        shares = to_number(row.get("已發行普通股數或TDR原股發行股數"))
        if not np.isfinite(shares) or shares <= 0:
            continue
        close, price_name = close_map[code]
        ranked.append({
            "股票代碼": code,
            "股票名稱": str(row.get("公司簡稱", "")).strip() or price_name,
            "收盤價": close,
            "已發行普通股數": float(shares),
            "市值_元": close * float(shares),
        })

    ranked.sort(key=lambda item: (-item["市值_元"], item["股票代碼"]))
    if len(ranked) < 50:
        raise RuntimeError(
            f"TWSE 股價/股數有效交集只有 {len(ranked)} 檔，"
            "不足 50 檔；不沿用舊的大型權值股名單。"
        )

    result = ranked[:50]
    print(f"✅ 大型權值股：TWSE 最新市值前 50 名（股價資料日：{price_date}，民國年月日）")
    print("   排序依據：上市公司普通股市值＝最新收盤價×已發行普通股數。")
    print("   前 10 名：" + "、".join(
        f"{item['股票代碼']} {item['股票名稱']}"
        for item in result[:10]
    ))
    return result

def agg_flow_db_file(stock_id):
    return DRIVE_DB_DIR / f"AGG_FLOW_{clean_stock_code(stock_id)}.csv"

def agg_read_flow(stock_id):
    path = agg_flow_db_file(stock_id)
    if not path.exists():
        return pd.DataFrame(columns=AGG_FLOW_COLUMNS, index=pd.DatetimeIndex([]))
    try:
        df = pd.read_csv(path, dtype={"stock_id": str})
        if "date" not in df:
            raise ValueError("missing date")
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = (df.dropna(subset=["date"])
                .drop_duplicates("date", keep="last")
                .set_index("date").sort_index())
        df.index = pd.DatetimeIndex(df.index).normalize()
        for col in AGG_FLOW_COLUMNS:
            if col not in df:
                df[col] = np.nan
            df[col] = pd.to_numeric(df[col], errors="coerce")
        return df[AGG_FLOW_COLUMNS]
    except Exception as error:
        print(f"⚠️ AGG flow DB 無法讀取 {stock_id}: {error}")
        return pd.DataFrame(columns=AGG_FLOW_COLUMNS, index=pd.DatetimeIndex([]))

def agg_merge_flow(stock_id, frame):
    """僅以非缺值更新 DB；保留先前已成功取得的原始單日資料。"""
    if frame is None or frame.empty:
        return
    old = agg_read_flow(stock_id)
    incoming = frame.copy()
    incoming.index = pd.DatetimeIndex(incoming.index).normalize()
    incoming = incoming[~incoming.index.isna()]
    all_idx = old.index.union(incoming.index).sort_values()
    result = old.reindex(all_idx)
    for col in AGG_FLOW_COLUMNS:
        if col in incoming:
            vals = pd.to_numeric(incoming[col], errors="coerce")
            valid = vals.dropna()
            if not valid.empty:
                result.loc[valid.index, col] = valid.values
    path = agg_flow_db_file(stock_id)
    tmp = path.with_suffix(".tmp")
    result.reset_index().rename(columns={"index": "date"}).to_csv(
        tmp, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d"
    )
    os.replace(tmp, path)

def agg_finmind_get(dataset, stock_id, start, end):
    """單股票、少量重試；發現 FinMind 限流即全局停止新的 FinMind 請求。"""
    global AGG_FINMIND_LIMITED, AGG_FINMIND_ERROR
    if AGG_FINMIND_LIMITED:
        raise RuntimeError("FinMind 限流保護已啟動：" + AGG_FINMIND_ERROR)
    params = {
        "dataset": dataset,
        "data_id": stock_id,
        "start_date": pd.Timestamp(start).strftime("%Y-%m-%d"),
        "end_date": pd.Timestamp(end).strftime("%Y-%m-%d"),
    }
    error = None
    for attempt in range(2):
        try:
            resp = finmind_session.get(FINMIND_URL, params=params, timeout=35)
            if resp.status_code in (402, 403, 429):
                AGG_FINMIND_LIMITED = True
                AGG_FINMIND_ERROR = f"HTTP {resp.status_code}"
                raise RuntimeError(AGG_FINMIND_ERROR)
            resp.raise_for_status()
            payload = resp.json()
            if str(payload.get("status", 200)) not in ("200", "None"):
                msg = str(payload.get("msg", payload))
                if any(s in msg.lower() for s in ("limit", "quota", "頻率", "限制")):
                    AGG_FINMIND_LIMITED = True
                    AGG_FINMIND_ERROR = msg[:180]
                raise RuntimeError(msg)
            result = pd.DataFrame(payload.get("data", []))
            if result.empty:
                return result
            return set_date_index(result)
        except Exception as exc:
            error = exc
            if AGG_FINMIND_LIMITED:
                break
            if attempt == 0:
                time.sleep(1.5)
    raise RuntimeError(f"{dataset} / {stock_id}: {error}")

def agg_taiex_db_file():
    return DRIVE_DB_DIR / "AGG_TAIEX_CLOSE.csv"

def agg_read_taiex():
    path = agg_taiex_db_file()
    if not path.exists():
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]), name="加權指數")
    try:
        frame = pd.read_csv(path)
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
        frame = (frame.dropna(subset=["date"])
                 .drop_duplicates("date", keep="last")
                 .set_index("date").sort_index())
        s = pd.to_numeric(frame["加權指數"], errors="coerce")
        s.index = pd.DatetimeIndex(s.index).normalize()
        return s.dropna()
    except Exception as exc:
        print("⚠️ 既有加權指數 DB 讀取失敗：", exc)
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]), name="加權指數")

def agg_get_taiex(start, end):
    """每月只抓一次官方 TWSE FMTQIK；當月重新查詢以涵蓋新交易日。"""
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    cache = agg_read_taiex()
    months = pd.date_range(start.replace(day=1), end.replace(day=1), freq="MS")
    current_month = taipei_now().tz_localize(None).normalize().replace(day=1)
    for month in months:
        has_month = bool((cache.index.to_period("M") == month.to_period("M")).any())
        if has_month and month < current_month - pd.DateOffset(months=1):
            continue
        result = twse_json_request(
            AGG_TAIEX_URL,
            {"response": "json", "date": month.strftime("%Y%m%d")},
        )
        if result["status"] == "rate_limited":
            print("🛑 TWSE FMTQIK 遇到限流；保留已快取的加權指數。")
            break
        if result["status"] != "ok":
            print(f"⚠️ FMTQIK {month:%Y-%m}: {result.get('message', result['status'])}")
            continue
        rows = {}
        for fields, data, _ in collect_tables(result["payload"]):
            i_date = find_field_index(fields, ["日期"])
            i_idx = find_field_index(fields, ["發行量加權股價指數"])
            if i_date is None or i_idx is None:
                continue
            for row in data:
                if not isinstance(row, (tuple, list)) or len(row) <= max(i_date, i_idx):
                    continue
                d = parse_twse_date(row[i_date])
                val = to_number(row[i_idx])
                if (pd.notna(d) and pd.notna(val) and val > 0
                        and pd.Timestamp(d).to_period("M") == month.to_period("M")):
                    rows[pd.Timestamp(d).normalize()] = float(val)
        if rows:
            incoming = pd.Series(rows, name="加權指數", dtype=float)
            cache = pd.concat([cache, incoming])
            cache = cache[~cache.index.duplicated(keep="last")].sort_index()
            path = agg_taiex_db_file()
            temp = path.with_suffix(".tmp")
            cache.rename("加權指數").rename_axis("date").to_csv(
                temp, encoding="utf-8-sig", date_format="%Y-%m-%d"
            )
            os.replace(temp, path)
    return cache.loc[(cache.index >= start) & (cache.index <= end)].sort_index()

def agg_update_one_stock(stock_id, trading_dates, start, end):
    """先讀原本 Drive DB；只有真正缺口才透過 FinMind 更新。"""
    errors = []
    dates = pd.DatetimeIndex(trading_dates).normalize()
    base = base_db_to_frame(stock_id, start, end).reindex(dates)
    flow = agg_read_flow(stock_id).reindex(dates)

    if (base[["股價", "成交張數_張"]].isna().any().any()) and not AGG_FINMIND_LIMITED:
        try:
            result = agg_finmind_get("TaiwanStockPrice", stock_id, start, end)
            if not result.empty and "close" in result:
                frame = pd.DataFrame({
                    "股價": pd.to_numeric(result["close"], errors="coerce")
                }, index=result.index)
                source_map = {"股價": "FinMind_TaiwanStockPrice"}
                if "Trading_Volume" in result.columns:
                    frame["成交張數_張"] = (
                        pd.to_numeric(result["Trading_Volume"], errors="coerce") / 1000.0
                    )
                    source_map["成交張數_張"] = "FinMind_TaiwanStockPrice"
                merge_base_frame(stock_id, frame, source_map)
        except Exception as exc:
            errors.append("股價：" + str(exc))

    need_balance = base["券賣餘額_張"].isna().any()
    need_flow = flow[["當日借券賣出_張", "當日還券_張"]].isna().any().any()
    if (need_balance or need_flow) and not AGG_FINMIND_LIMITED:
        try:
            result = agg_finmind_get("TaiwanDailyShortSaleBalances", stock_id, start, end)
            if not result.empty:
                col = "SBLShortSalesCurrentDayBalance"
                if col in result:
                    balance = pd.DataFrame({
                        "券賣餘額_張": pd.to_numeric(result[col], errors="coerce") / 1000.0
                    }, index=result.index)
                    merge_base_frame(stock_id, balance, {
                        "券賣餘額_張": "FinMind_DailyShortSaleBalances"
                    })
                mapping = {
                    "SBLShortSalesShortSales": "當日借券賣出_張",
                    "SBLShortSalesReturns": "當日還券_張",
                    "SBLShortSalesAdjustments": "當日調整_張",
                }
                frame = pd.DataFrame(index=result.index)
                for fin_col, db_col in mapping.items():
                    if fin_col in result:
                        frame[db_col] = pd.to_numeric(
                            result[fin_col], errors="coerce"
                        ) / 1000.0
                agg_merge_flow(stock_id, frame)
        except Exception as exc:
            errors.append("借券賣出：" + str(exc))

    # 只讀回已入 DB 的真實資料；不以 0 / 前一天數據代替缺口。
    base = base_db_to_frame(stock_id, start, end).reindex(dates)
    flow = agg_read_flow(stock_id).reindex(dates)
    return base, flow, errors

def agg_parse_twt93u_all(payload, stock_ids):
    """全市場 TWT93U 當日資料一次解析，避免每檔股票各打一次。"""
    valid_codes = set(stock_ids)
    found = {}
    for fields, rows, _ in collect_tables(payload):
        i_code = find_field_index(fields, ["股票代號", "證券代號", "代號"])
        if i_code is None and rows and len(rows[0]) >= 13:
            i_code = 0
        if i_code is None:
            continue
        for row in rows:
            if not isinstance(row, (tuple, list)) or len(row) < 13:
                continue
            code = clean_stock_code(row[i_code])
            if code not in valid_codes:
                continue
            parsed = {
                "券賣餘額_張": to_number(row[12]),
                "當日借券賣出_張": to_number(row[9]),
                "當日還券_張": to_number(row[10]),
                "當日調整_張": to_number(row[11]),
            }
            parsed = {
                key: (float(value) / 1000.0 if pd.notna(value) else np.nan)
                for key, value in parsed.items()
            }
            if pd.notna(parsed["券賣餘額_張"]):
                found[code] = parsed
    return found

def agg_twse_fill_recent_gaps(stock_ids, dates, cache):
    """一次請求一個交易日的全市場資料；本次最多補 8 天，遇限流立即停。"""
    if LAST_TWSE_RATE_LIMIT_STATUS in (403, 429):
        return 0
    candidates = []
    for date in reversed(pd.DatetimeIndex(dates)):
        gate = twse_release_gate("TWT93U", date)
        if not gate["eligible"]:
            continue
        for stock_id in stock_ids:
            item = cache.get(stock_id)
            if not item:
                continue
            base, flow = item["base"], item["flow"]
            if (pd.isna(base.at[date, "券賣餘額_張"])
                    or pd.isna(flow.at[date, "當日借券賣出_張"])
                    or pd.isna(flow.at[date, "當日還券_張"])):
                candidates.append(date)
                break
        if len(candidates) >= AGG_TWSE_FALLBACK_MAX_DATES:
            break
    if not candidates:
        return 0
    actual_updates = 0
    flow_updates = {}
    balance_updates = {}
    for date in candidates:
        outcome = twse_json_request(
            TWSE_TWT93U_URL,
            {"response": "json", "date": date.strftime("%Y%m%d")},
        )
        if outcome["status"] == "rate_limited":
            print("🛑 TWSE TWT93U 403/429；停止本輪備援補抓。")
            break
        if outcome["status"] != "ok":
            continue
        payload_date = twse_payload_trade_date(outcome["payload"])
        if payload_date is not None and payload_date != date:
            print(f"⚠️ TWT93U 日期不符：要求 {date.date()}，收到 {payload_date.date()}")
            continue
        lookup = agg_parse_twt93u_all(outcome["payload"], stock_ids)
        for stock_id, values in lookup.items():
            base, flow = cache[stock_id]["base"], cache[stock_id]["flow"]
            if pd.isna(base.at[date, "券賣餘額_張"]):
                balance_updates.setdefault(stock_id, {})[date] = values["券賣餘額_張"]
            if pd.isna(flow.at[date, "當日借券賣出_張"]) or pd.isna(flow.at[date, "當日還券_張"]):
                flow_updates.setdefault(stock_id, {})[date] = {
                    k: values[k] for k in AGG_FLOW_COLUMNS
                }
                actual_updates += 1
    for stock_id, rows in balance_updates.items():
        frame = pd.DataFrame({"券賣餘額_張": pd.Series(rows)})
        merge_base_frame(stock_id, frame, {"券賣餘額_張": "TWSE_TWT93U_BULK"})
    for stock_id, rows in flow_updates.items():
        agg_merge_flow(stock_id, pd.DataFrame.from_dict(rows, orient="index"))
    for stock_id in set(balance_updates) | set(flow_updates):
        cache[stock_id]["base"] = base_db_to_frame(
            stock_id, dates.min(), dates.max()
        ).reindex(dates)
        cache[stock_id]["flow"] = agg_read_flow(stock_id).reindex(dates)
    return actual_updates

def agg_compute_summary(stock_ids, dates, cache, taiex):
    """按交易日對股票清單去重加總；缺值不是 0，另列每日涵蓋檔數。"""
    balance_parts, net_parts = {}, {}
    latest_rows = []
    latest_date = dates[-1]
    for stock_id in stock_ids:
        item = cache[stock_id]
        base, flow = item["base"], item["flow"]
        close = pd.to_numeric(base["股價"], errors="coerce")
        balance = pd.to_numeric(base["券賣餘額_張"], errors="coerce")
        sell = pd.to_numeric(flow["當日借券賣出_張"], errors="coerce")
        returned = pd.to_numeric(flow["當日還券_張"], errors="coerce")
        value = balance * close / 100000.0  # 億元：張*價*1000 / 1e8
        net_value = (sell - returned) * close / 100000.0
        balance_parts[stock_id] = value
        net_parts[stock_id] = net_value
        latest_rows.append({
            "股票代碼": stock_id,
            "股票名稱": item.get("name", ""),
            "收盤價": close.at[latest_date],
            "借券賣出餘額_張": balance.at[latest_date],
            "借券賣出餘額_億元": value.at[latest_date],
            "當日賣出_張": sell.at[latest_date],
            "當日還券_張": returned.at[latest_date],
            "當日淨賣超_億元": net_value.at[latest_date],
            "資料錯誤": "; ".join(item.get("errors", []))[:200],
            "融資餘額_張": pd.to_numeric(base["融資餘額_張"], errors="coerce").at[latest_date],
        })
    bal_df = pd.DataFrame(balance_parts, index=dates)
    net_df = pd.DataFrame(net_parts, index=dates)
    summary = pd.DataFrame(index=dates)
    summary.index.name = "日期"
    summary["加權指數"] = taiex.reindex(dates)
    summary["借券賣出餘額金額_億元"] = bal_df.sum(axis=1, min_count=1)
    summary["當日借券淨賣超金額_億元"] = net_df.sum(axis=1, min_count=1)
    summary["股票清單總數"] = len(stock_ids)
    summary["餘額有效股票數"] = bal_df.notna().sum(axis=1)
    summary["淨賣超有效股票數"] = net_df.notna().sum(axis=1)
    summary["餘額涵蓋率_%"] = 100 * summary["餘額有效股票數"] / len(stock_ids)
    summary["淨賣超涵蓋率_%"] = 100 * summary["淨賣超有效股票數"] / len(stock_ids)
    summary["餘額是否完整"] = summary["餘額有效股票數"] == len(stock_ids)
    summary["淨賣超是否完整"] = summary["淨賣超有效股票數"] == len(stock_ids)
    latest = pd.DataFrame(latest_rows).sort_values(
        "借券賣出餘額_億元", ascending=False, na_position="last"
    )
    return summary, latest

def agg_equal_weight_price_index(stock_ids, dates, cache):
    """
    產業「每日再平衡」等權股價指數：
      r(i,t) = close(i,t) / close(i,t-1) - 1
      r(group,t) = 有效個股報酬率算術平均（每一有效股票同權）
      I(t) = I(t-1) * (1 + r(group,t))，最早有股價的日期 I=100。

    不直接平均股價；不使用市值加權；股價不做 forward-fill。
    當某股沒有連續兩交易日有效價格時不參與該日平均，並揭露涵蓋率。
    若中途某日完全沒有任何個股有效報酬，就中斷指數，不跨缺失日續接。
    原始收盤價為未還原權息價格，故屬不含息「股價」指數。
    """
    dates = pd.DatetimeIndex(dates).normalize()
    codes = list(dict.fromkeys(clean_stock_code(code) for code in stock_ids))
    if not codes:
        raise ValueError("產業股票清單為空，無法計算等權指數")

    prices = {}
    for code in codes:
        frame = cache[code]["base"]
        prices[code] = pd.to_numeric(
            frame["股價"], errors="coerce"
        ).reindex(dates)
    price_df = pd.DataFrame(prices, index=dates).where(lambda x: x > 0)

    # 嚴格使用前一個交易日的收盤價；缺少前日價格就不列入有效股票。
    daily_returns = price_df.div(price_df.shift(1)).sub(1.0)
    daily_returns = daily_returns.replace([np.inf, -np.inf], np.nan)
    effective_counts = daily_returns.notna().sum(axis=1).astype(int)
    mean_returns = daily_returns.mean(axis=1, skipna=True)
    result = pd.DataFrame(index=dates)
    result["產業等權指數_點"] = np.nan
    result["產業等權日報酬_%"] = mean_returns * 100.0
    result["等權有效股票數"] = effective_counts
    result["等權涵蓋率_%"] = 100.0 * effective_counts / len(codes)

    level = None
    index_interrupted = False
    for date in dates:
        if index_interrupted:
            continue
        if level is None:
            # 基期價格無須前一日；基期涵蓋率取當日有價格檔數。
            n_base = int(price_df.loc[date].notna().sum())
            result.at[date, "等權有效股票數"] = n_base
            result.at[date, "等權涵蓋率_%"] = 100.0 * n_base / len(codes)
            result.at[date, "產業等權日報酬_%"] = np.nan
            if n_base:
                level = 100.0
                result.at[date, "產業等權指數_點"] = level
            continue
        count = int(effective_counts.at[date])
        if count == 0:
            # 完全沒有任何有效日報酬時無法正確跨日累乘：永久斷開。
            index_interrupted = True
            continue
        daily_return = float(mean_returns.at[date])
        level *= 1.0 + daily_return
        result.at[date, "產業等權指數_點"] = level

    result["等權是否完整"] = result["等權有效股票數"] == len(codes)
    return result

AGG_EQ_REF_DAYS = 20

AGG_EQ_STANDARD_LOTS = 1000.0

def agg_build_reference_volumes(stock_ids, dates, cache):
    """固定每股基準量：以報表首日之前（含首日）最近 20 個有效成交量為主。

    若歷史快取不足，補採本次期間最早的有效成交量，最多仍只取 20 筆；
    只有 1~19 筆也允許，但附上實際樣本數供報表揭露；完全沒有量則排除。
    不用逐日更新的均量分母，避免量變化讓相同張數的等權指標假變動。
    """
    dates = pd.DatetimeIndex(dates).normalize()
    start = dates.min()
    references = {}
    for stock_id in dict.fromkeys(stock_ids):
        hist = base_db_to_frame(stock_id, None, start)
        if "成交張數_張" in hist.columns:
            before = pd.to_numeric(hist["成交張數_張"], errors="coerce")
            before = before[(before.index <= start) & (before > 0)].dropna()
            values = list(before.tail(AGG_EQ_REF_DAYS).astype(float))
        else:
            values = []
        if len(values) < AGG_EQ_REF_DAYS:
            active = pd.to_numeric(cache[stock_id]["base"]["成交張數_張"], errors="coerce")
            active = active[(active.index > start) & (active > 0)].dropna()
            values.extend(list(active.head(AGG_EQ_REF_DAYS - len(values)).astype(float)))
        # 無任何正成交量，不用推測或用 1 取代。
        mean_vol = float(np.mean(values)) if values else np.nan
        references[stock_id] = {"volume_lots": mean_vol, "sample_days": len(values)}
    return references

def agg_append_equal_lot_metrics(summary, stock_ids, dates, cache, reference_volumes):
    """先各股正規化再等權平均。只有同日有效的股票參與，揭露完整涵蓋率。"""
    dates = pd.DatetimeIndex(dates).normalize()
    codes = list(dict.fromkeys(stock_ids))
    bal_parts, margin_parts, net_parts = {}, {}, {}
    for code in codes:
        scale = reference_volumes[code]["volume_lots"]
        if not np.isfinite(scale) or scale <= 0:
            continue
        b = cache[code]["base"]
        f = cache[code]["flow"]
        bal = pd.to_numeric(b["券賣餘額_張"], errors="coerce")
        margin = pd.to_numeric(b["融資餘額_張"], errors="coerce")
        sell = pd.to_numeric(f["當日借券賣出_張"], errors="coerce")
        back = pd.to_numeric(f["當日還券_張"], errors="coerce")
        bal_parts[code] = bal / scale * AGG_EQ_STANDARD_LOTS
        margin_parts[code] = margin / scale * AGG_EQ_STANDARD_LOTS
        net_parts[code] = (sell - back) / scale * AGG_EQ_STANDARD_LOTS
    bal_df = pd.DataFrame(bal_parts, index=dates)
    margin_df = pd.DataFrame(margin_parts, index=dates)
    net_df = pd.DataFrame(net_parts, index=dates)
    summary["等權券賣餘額_標準張"] = bal_df.mean(axis=1)
    summary["等權融資餘額_標準張"] = margin_df.mean(axis=1)
    summary["等權當日淨賣超_標準張"] = net_df.mean(axis=1)
    summary["等權券賣餘額_均量倍"] = summary["等權券賣餘額_標準張"] / AGG_EQ_STANDARD_LOTS
    summary["等權融資餘額_均量倍"] = summary["等權融資餘額_標準張"] / AGG_EQ_STANDARD_LOTS
    summary["等權當日淨賣超_均量倍"] = summary["等權當日淨賣超_標準張"] / AGG_EQ_STANDARD_LOTS
    summary["等權餘額有效股票數"] = bal_df.notna().sum(axis=1)
    summary["等權融資有效股票數"] = margin_df.notna().sum(axis=1)
    summary["等權淨賣超有效股票數"] = net_df.notna().sum(axis=1)
    summary["等權餘額涵蓋率_%"] = summary["等權餘額有效股票數"] / len(codes) * 100
    summary["等權融資涵蓋率_%"] = summary["等權融資有效股票數"] / len(codes) * 100
    summary["等權淨賣超涵蓋率_%"] = summary["等權淨賣超有效股票數"] / len(codes) * 100
    summary["等權基準有效股票數"] = len(bal_parts)
    return summary

def agg_append_equal_stock_details(latest, reference_volumes):
    result = latest.copy()
    result["基準均量_張"] = result["股票代碼"].map(
        lambda code: reference_volumes[code]["volume_lots"]
    )
    result["基準樣本交易日數"] = result["股票代碼"].map(
        lambda code: reference_volumes[code]["sample_days"]
    )
    result["券賣餘額_標準張"] = (
        result["借券賣出餘額_張"] / result["基準均量_張"] * AGG_EQ_STANDARD_LOTS
    )
    result["淨賣超_標準張"] = (
        (result["當日賣出_張"] - result["當日還券_張"])
        / result["基準均量_張"] * AGG_EQ_STANDARD_LOTS
    )
    result["融資餘額_標準張"] = (
        result["融資餘額_張"] / result["基準均量_張"] * AGG_EQ_STANDARD_LOTS
    )
    return result

def agg_build_industry_groups(industry_map, dates, cache, taiex, reference_volumes):
    """依 TABLE_DATA 分類；全清單 TAiex 不變，族群改用「每日等權股價指數」。"""
    result = {}
    for industry, codes in industry_map.items():
        members = list(dict.fromkeys(
            clean_stock_code(code) for code in codes
            if clean_stock_code(code) in cache
        ))
        if not members:
            continue
        group_daily, group_latest = agg_compute_summary(members, dates, cache, taiex)
        group_daily = agg_append_equal_lot_metrics(
            group_daily, members, dates, cache, reference_volumes
        )
        group_latest = agg_append_equal_stock_details(group_latest, reference_volumes)
        equal_weight = agg_equal_weight_price_index(members, dates, cache)
        # 不再把加權指數當成族群內股價表現；全清單仍保持既有欄位。
        group_daily = group_daily.drop(columns=["加權指數"])
        for i, col in enumerate(equal_weight.columns):
            group_daily.insert(i, col, equal_weight[col])
        result[str(industry)] = {
            "members": members,
            "daily": group_daily,
            "latest": group_latest,
        }
    return result

def agg_industry_tables(groups):
    """產業排名、逐日長表、產業成分與最新個股貢獻；跨族群不相加。"""
    ranks, daily_parts, members = [], [], []
    for industry, group in groups.items():
        frame = group["daily"]
        last = frame.iloc[-1]
        first_index = frame["產業等權指數_點"].dropna()
        first_value = float(first_index.iloc[0]) if not first_index.empty else np.nan
        last_value = last["產業等權指數_點"]
        cumulative_pct = (
            (float(last_value) / first_value - 1.0) * 100.0
            if pd.notna(last_value) and pd.notna(first_value) and first_value > 0
            else np.nan
        )
        ranks.append({
            "產業族群": industry,
            "資料日期": pd.Timestamp(frame.index[-1]).strftime("%Y-%m-%d"),
            "族群股票數": len(group["members"]),
            "產業等權指數_點": last_value,
            "產業等權日報酬_%": last["產業等權日報酬_%"],
            "等權期間漲跌_%": cumulative_pct,
            "等權有效股票數": int(last["等權有效股票數"]),
            "等權涵蓋率_%": last["等權涵蓋率_%"],
            "等權券賣餘額_標準張": last["等權券賣餘額_標準張"],
            "等權融資餘額_標準張": last["等權融資餘額_標準張"],
            "等權當日淨賣超_標準張": last["等權當日淨賣超_標準張"],
            "等權餘額涵蓋率_%": last["等權餘額涵蓋率_%"],
            "等權融資涵蓋率_%": last["等權融資涵蓋率_%"],
            "等權淨賣超涵蓋率_%": last["等權淨賣超涵蓋率_%"],
            "等權基準有效股票數": int(last["等權基準有效股票數"]),
            "借券賣出餘額金額_億元": last["借券賣出餘額金額_億元"],
            "當日借券淨賣超金額_億元": last["當日借券淨賣超金額_億元"],
            "餘額有效股票數": int(last["餘額有效股票數"]),
            "淨賣超有效股票數": int(last["淨賣超有效股票數"]),
            "餘額涵蓋率_%": last["餘額涵蓋率_%"],
            "淨賣超涵蓋率_%": last["淨賣超涵蓋率_%"],
            "餘額是否完整": bool(last["餘額是否完整"]),
            "淨賣超是否完整": bool(last["淨賣超是否完整"]),
        })
        part = frame.reset_index()
        part.insert(0, "產業族群", industry)
        daily_parts.append(part)
        detail = group["latest"].copy()
        detail.insert(0, "產業族群", industry)
        members.append(detail)
    ranks_df = pd.DataFrame(ranks)
    if not ranks_df.empty:
        ranks_df = ranks_df.sort_values(
            "借券賣出餘額金額_億元", ascending=False, na_position="last"
        ).reset_index(drop=True)
    daily_df = pd.concat(daily_parts, ignore_index=True) if daily_parts else pd.DataFrame()
    members_df = pd.concat(members, ignore_index=True) if members else pd.DataFrame()
    return ranks_df, daily_df, members_df