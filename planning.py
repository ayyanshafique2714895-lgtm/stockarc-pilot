"""Validation, out-of-sample demand estimates and stock planning."""
import csv
import io
import math
import numpy as np
import pandas as pd
from data_loader import rename_columns, REQUIRED_COLUMNS


def read_sales(file):
    if file is None:
        with open("sales_data.csv", "rb") as sample:
            return read_sales(sample)
    text = file.read().decode("utf-8-sig")
    rows = csv.reader(io.StringIO(text), strict=True)
    header = next(rows, [])
    if len(header)>40: raise ValueError("Use at most 40 columns.")
    if not header or not all(c.strip() for c in header):
        raise ValueError("Provide a nonempty CSV with a complete header row.")
    cols = rename_columns(pd.DataFrame(columns=[c.strip() for c in header])).columns
    if cols.has_duplicates:
        raise ValueError("Duplicate columns after matching aliases. Keep one column per field.")
    missing = [c for c in REQUIRED_COLUMNS if c not in cols]
    if missing:
        raise ValueError("Missing columns: " + ", ".join(missing))
    for i, row in enumerate(rows, 2):
        if i>50001: raise ValueError("Use at most 50,000 records.")
        if row and len(row) != len(header):
            raise ValueError(f"CSV record {i} has the wrong number of fields.")
    df = pd.read_csv(io.StringIO(text), names=list(cols), header=0,
                     dtype=str, keep_default_na=False)
    if df.empty:
        raise ValueError("Include at least one sales record.")
    def reject(mask, field):
        if mask.any():
            raise ValueError(f"Check {field} in sales record {np.flatnonzero(mask)[0]+1}.")
    for c in ["Product", "Category"]:
        df[c] = df[c].str.strip()
        reject(df[c].eq(""), c)
    df["Date"] = pd.to_datetime(df.Date, format="mixed", errors="coerce", utc=True).dt.tz_localize(None).dt.normalize()
    reject(df.Date.isna(), "Date (use YYYY-MM-DD)")
    for c in ["Units_Sold", "Price", "Stock_Level"]:
        v = pd.to_numeric(df[c], errors="coerce").astype(float)
        reject(~np.isfinite(v) | (v < 0) | (v > 1e12), c + " (0 to 1 trillion)")
        df[c] = v
    df["Revenue"] = df.Units_Sold * df.Price
    return df.sort_values("Date", kind="stable")


def daily(g):
    return g.groupby("Date").Units_Sold.sum().sort_index()


def estimate(s, dates, method):
    avg = s.tail(28).mean()
    if method == "Weekday average":
        profile = s.tail(84).groupby(lambda d: d.weekday()).mean()
        return profile.reindex(dates.weekday).fillna(avg).to_numpy()
    return np.full(len(dates), s.tail(7).mean() if method == "7-record average" else avg)


def predict(g, days):
    s = daily(g)
    methods = ["28-record average", "7-record average", "Weekday average"]
    chosen, score, count = methods[0], None, 0
    if len(s) >= 28:
        count = min(days, len(s)//4)
        train, test = s.iloc[:-count], s.iloc[-count:]
        split = min(days, len(train)//3)
        def error(m):
            y = train.iloc[-split:]
            return np.abs(estimate(train.iloc[:-split], y.index, m)-y.values).mean()
        chosen = min(methods, key=error)
        score = np.abs(estimate(train, test.index, chosen)-test.values).mean()
    dates = pd.date_range(s.index[-1], periods=days+1)[1:]
    if days == 30 and len(s) >= 60:
        from forecast import generate_forecast
        def forest(history, horizon):
            data = history.reset_index().assign(Product="series")
            return generate_forecast(data, "series", horizon).iloc[:, 1].values
        chosen = "Random forest"
        score = np.abs(forest(train, count)-test.values).mean() if test.index.equals(
            pd.date_range(train.index[-1], periods=count+1)[1:]) else None
        values = forest(s, days)
    else:
        values = estimate(s, dates, chosen)
    result = pd.DataFrame({"Day": dates.strftime("%Y-%m-%d"),
                           "Predicted Units Sold": values.round(2)})
    return result, chosen, score, count


def plan(g, lead, safety, cycle):
    s = daily(g)
    stock = g.sort_values("Date", kind="stable").Stock_Level.iloc[-1]
    rate = s.tail(28).mean()
    trigger = math.ceil(rate*(lead+safety))
    target = math.ceil(rate*(lead+safety+cycle))
    qty = max(0, math.ceil(target-stock)) if rate and stock <= trigger else 0
    status = ("Review demand" if not rate else "Urgent" if stock <= rate*lead
              else "Reorder" if qty else "Monitor")
    return {"As of": str(s.index[-1].date()), "On hand": stock, "Daily sales": round(rate,2),
            "Days left": round(stock/rate,1) if rate else None, "Reorder point": trigger,
            "Order units": qty, "Action": status}

def validated_csv(content):
    if len(content)>5*1024*1024 or b'\x00' in content:
        raise ValueError('Use a UTF-8 CSV of at most 5 MB.')
    df=read_sales(io.BytesIO(content))
    if len(df)>50000 or df.Product.nunique()>500:
        raise ValueError('Pilot limit is 50,000 rows and 500 products.')
    for key in ('Product','Category'):
        if df[key].str.len().max()>100 or df[key].str.contains(r'[\x00-\x1f]').any():
            raise ValueError('Use short single-line product and category names.')
    return df[REQUIRED_COLUMNS].to_csv(index=False,date_format='%Y-%m-%d').encode()
