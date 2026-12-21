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


def demand(s, dates, method):
    if method == 'Forest and calendar blend':
        from forecast import generate_forecast
        data = s.reset_index().assign(Product='series')
        forest = generate_forecast(data, 'series', len(dates)).iloc[:,1].values
        return (forest + demand(s,dates,'Calendar regression')) / 2
    if method == 'Calendar regression':
        from sklearn.linear_model import Ridge
        def features(d):
            return np.column_stack([np.eye(7)[d.weekday], np.eye(12)[d.month-1]])
        model = Ridge(alpha=8).fit(features(s.index),s.values)
        return model.predict(features(dates)).clip(min=0)
    if method == 'Recent median':
        return np.full(len(dates), s.tail(56).median())
    if method == 'Weekly trend':
        recent = s.tail(7).mean()
        change = recent - s.iloc[-14:-7].mean()
        return np.maximum(0, recent + change * np.minimum(3, (np.arange(len(dates))+4)/7))
    return estimate(s, dates, method)


def predict(g, days):
    """Choose by rolling validation before scoring on untouched recent dates."""
    s = daily(g)
    chosen, score, count = '28-record average', None, 0
    if len(s) >= 28:
        count = min(days, len(s)//4)
        train, test = s.iloc[:-count], s.iloc[-count:]
        if days != 30:
            methods = ["28-record average", "7-record average", "Weekday average"]
            split = min(days, len(train)//3)
            def error(m):
                y = train.iloc[-split:]
                return np.abs(estimate(train.iloc[:-split], y.index, m)-y.values).mean()
            chosen = min(methods, key=error)
        elif len(train) >= 90 and train.index.to_series().diff().dropna().eq(pd.Timedelta(days=1)).all():
            chosen = 'Forest and calendar blend'
        else:
            width = min(days, max(2,(len(train)-14)//3))
            methods = [chosen, 'Recent median', 'Calendar regression', 'Weekday average',
                       '7-record average', 'Weekly trend']
            errors = {}
            for method in methods:
                misses = []
                for i in range(1,4):
                    end = len(train)-width*(i-1)
                    before, after = train.iloc[:end-width], train.iloc[end-width:end]
                    misses.extend(abs(demand(before, after.index, method)-after.values))
                errors[method] = np.mean(misses)
            best = min(errors,key=errors.get)
            # Avoid switching forecasts for negligible differences in validation.
            if errors[best] < .97 * errors[chosen]:
                chosen = best
        score = float(np.abs(demand(train,test.index,chosen)-test.values).mean())
    dates = pd.date_range(s.index[-1], periods=days+1)[1:]
    values = demand(s, dates, chosen)
    return pd.DataFrame({'Day':dates.strftime('%Y-%m-%d'),
                         'Predicted Units Sold':values.round(2)}), chosen, score, count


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
