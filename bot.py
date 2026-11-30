#!/usr/bin/env python3
"""CoinDCX futures pump-research bot. RECOMMENDATION-ONLY (no trading).
Outputs are probabilistic research signals, NOT financial advice."""
import json, logging, math, os, re, sys, time
from datetime import datetime, timezone
import numpy as np, pandas as pd, requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from market_research import capture_market_snapshot

API, PUB = "https://api.coindcx.com", "https://public.coindcx.com"
MARGIN = os.getenv("MARGIN", "INR")                  # which active-instrument list to scan: INR or USDT
H, TARGET, TP1, STAKE, COST = 24, 0.25, 0.15, 0.10, 0.006   # horizon(h), pump target, TP1, stake/trade, round-trip cost
MIN_VOL = float(os.getenv("MIN_VOL", 0))             # scan all active USDT contracts; liquidity is a risk feature
MAX_RECS, MAX_SEC, PUMP_MIN, LATE = 8, 1500, 0.25, 0.20
RETRAIN_HOURS = 24
HISTORY_DAYS, WARMUP_DAYS, FOLD_DAYS = int(os.getenv('HISTORY_DAYS', '90')), 30, 10
CALIBRATION_DAYS = 7
DISCLAIMER = "Probabilistic research signals, not financial advice. Crypto futures, especially low-liquidity contracts, are extremely risky. Recommendation-only: no trades are placed."
FEATS = ["vol_spike", "squeeze", "breakout", "mom6", "mom24", "off_low", "rsi", "liq", "green12"]
PRIOR = dict(vol_spike=.3, squeeze=-.2, breakout=.3, mom6=.2, mom24=.1, off_low=-.1, rsi=.1, liq=-.2, green12=.1)
LBL = {"vol_spike": lambda v: f"volume x{math.exp(v):.1f} vs 7d avg",
       "squeeze": lambda v: "range compressing (coiling)" if v < 0 else "range expanding",
       "breakout": lambda v: f"{v:+.1%} vs 48h high", "mom6": lambda v: f"6h move {v:+.1%}",
       "mom24": lambda v: f"24h move {v:+.1%}", "off_low": lambda v: f"{v:+.0%} above 7d low",
       "rsi": lambda v: f"RSI {v * 100:.0f}", "liq": lambda v: f"~${10 ** v:,.0f} 24h vol",
       "green12": lambda v: f"{v:.0%} green candles (12h)"}
ROOT = os.path.dirname(os.path.abspath(__file__))
P = lambda *a: os.path.join(ROOT, *a)
MODEL, PREDS, OUT = P("state", "model.json"), P("state", "predictions.json"), P("docs", "data")
log = logging.getLogger("bot")
sig = lambda x: float(f"{x:.6g}")

# ---------- storage ----------
def clean(o):
    if isinstance(o, dict): return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, np.integer): return int(o)
    if isinstance(o, (float, np.floating)): return float(o) if math.isfinite(o) else None
    if isinstance(o, np.bool_): return bool(o)
    if isinstance(o, (pd.Timestamp, datetime)): return o.isoformat()
    return o

def jload(p, d):
    try:
        with open(p) as f: return json.load(f)
    except Exception: return d

def jsave(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f: json.dump(clean(o), f, separators=(",", ":"))

# ---------- CoinDCX public API (documented endpoints only) ----------
S = requests.Session()
S.mount("https://", HTTPAdapter(max_retries=Retry(total=4, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504))))
S.headers["User-Agent"] = "Mozilla/5.0 (research-bot)"

def get(url, **params):
    try:
        r = S.get(url, params=params or None, timeout=25); time.sleep(0.12)   # gentle pacing for rate limits
        if r.status_code != 200:
            log.warning("GET %s -> %s", url.rsplit("/", 1)[-1], r.status_code); return None
        return r.json()
    except Exception as e:
        log.warning("GET %s failed: %s", url, e); return None

def instruments():
    u = f"{API}/exchange/v1/derivatives/futures/data/active_instruments"
    d = get(u, **{"margin_currency_short_name[]": MARGIN})
    if not (isinstance(d, list) and d): d = get(u)          # fallback: default list
    return [x for x in d if isinstance(x, str)] if isinstance(d, list) else []

def live_prices():
    d = get(f"{PUB}/market_data/v3/current_prices/futures/rt")
    return d.get("prices", {}) if isinstance(d, dict) and isinstance(d.get("prices"), dict) else {}

def candles(pair, now):
    """Fetch up to 90 days of hourly candles in 30-day API windows."""
    rows, end = [], int(now.timestamp())
    for k in range(math.ceil(HISTORY_DAYS / 30)):
        to = end - k * 30 * 86400
        start = max(end - HISTORY_DAYS * 86400, to - 30 * 86400)
        d = get(f"{PUB}/market_data/candlesticks", pair=pair, resolution="60", pcode="f", **{"from": start, "to": to})
        if isinstance(d, dict) and d.get("s") == "ok" and isinstance(d.get("data"), list): rows += d["data"]
    need = ["open", "high", "low", "close", "volume", "time"]
    if len(rows) < 200: return None
    df = pd.DataFrame(rows)
    if not set(need) <= set(df.columns): return None
    df = df[need].apply(pd.to_numeric, errors="coerce").dropna()
    df.index = pd.to_datetime(df.pop("time"), unit="ms", utc=True)
    df.columns = list("ohlcv")
    df = df[~df.index.duplicated() & (df.c > 0) & (df.h >= df.l)].sort_index()
    if len(df) and df.index[-1] + pd.Timedelta(hours=1) > now: df = df.iloc[:-1]      # drop unfinished bar
    if len(df) < 200: return None
    ix = pd.date_range(df.index[0], df.index[-1], freq="h")
    df = df.reindex(ix)
    missing = df.c.isna()
    if missing.mean() > 0.15: return None                                             # reject sparse hourly histories
    gap_runs = missing.groupby((~missing).cumsum()).sum()
    if len(gap_runs) and int(gap_runs.max()) > 6: return None                          # reject long stale-price stretches
    df["c"] = df.c.ffill(); df["v"] = df.v.fillna(0)
    for k in "ohl": df[k] = df[k].fillna(df.c)
    return df

base = lambda p: re.sub(r"^(1000000|10000|1000|1M)", "", p.split("-", 1)[-1].rsplit("_", 1)[0])

# ---------- features / labels ----------
def feats(df):
    o, h, l, c, v = (df[k] for k in "ohlcv"); q = v * c; rng = (h - l) / c
    d = c.diff(); up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(); dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    return pd.DataFrame({
        "vol_spike": np.log((q.rolling(3).mean() + 1) / (q.rolling(168).mean() + 1)).clip(-3, 4),
        "squeeze": np.log((rng.rolling(12).mean() + 1e-6) / (rng.rolling(168).mean() + 1e-6)).clip(-3, 3),
        "breakout": (c / h.rolling(48).max().shift(1) - 1).clip(-.5, .5),
        "mom6": (c / c.shift(6) - 1).clip(-.5, .5), "mom24": (c / c.shift(24) - 1).clip(-.5, 1),
        "off_low": (c / l.rolling(168).min() - 1).clip(0, 2), "rsi": (100 - 100 / (1 + up / (dn + 1e-12))) / 100,
        "liq": np.log10(q.rolling(24).sum() + 1), "green12": (c > o).astype(float).rolling(12).mean(),
        "atr": rng.rolling(24).mean(), "qv24": q.rolling(24).sum(), "chg24": c / c.shift(24) - 1, "c": c,
        "volx": (q.rolling(24).mean() + 1) / (q.rolling(168).mean().shift(24) + 1)})

def label(df):  # best gain reachable (high) within the next H bars
    return df.h.iloc[::-1].rolling(H, min_periods=H).max().iloc[::-1].shift(-1) / df.c - 1

def trade(a, i, sl):  # conservative hourly sim: SL checked before TP inside the same bar
    n, e = len(a["c"]), a["c"][i]
    if i + H >= n: return None
    mg = a["h"][i + 1:i + H + 1].max() / e - 1
    for k in range(i + 1, i + H + 1):
        if a["l"][k] <= e * (1 - sl): return -sl - COST, "sl", mg
        if a["h"][k] >= e * (1 + TP1): return TP1 - COST, "tp", mg
    return a["c"][i + H] / e - 1 - COST, "exp", mg

# ---------- model (numpy logistic regression, Newton/IRLS, warm-started + L2 pull to previous weights) ----------
def default_model():
    return dict(feats=FEATS, w=[PRIOR[f] for f in FEATS], b=-4.0, mu=[0.0] * len(FEATS), sd=[1.0] * len(FEATS), thr=1.0, fitted=False)

def predict(m, X):
    z = (X[FEATS].values.astype(float) - np.array(m["mu"])) / np.array(m["sd"])
    return 1 / (1 + np.exp(-np.clip(z @ np.array(m["w"]) + m["b"], -30, 30)))

def irls(X, y, sw, w0, b0, l2=1e-3, it=15):
    A = np.hstack([X, np.ones((len(X), 1))]); th = np.append(w0, b0); th0 = th.copy(); mk = np.ones(len(th)); mk[-1] = 0; T = sw.sum()
    for _ in range(it):
        p = 1 / (1 + np.exp(-np.clip(A @ th, -30, 30)))
        g = A.T @ (sw * (p - y)) / T + l2 * mk * (th - th0)
        Hs = (A * (sw * p * (1 - p))[:, None]).T @ A / T + np.diag(l2 * mk + 1e-6)
        st = np.clip(np.linalg.solve(Hs, g), -2, 2); th = th - st
        if np.abs(st).max() < 1e-5: break
    return th[:-1], th[-1]

def train(D, m):
    """Refit on matured labelled rows only; never upweight prior model-selected rows."""
    if len(D) < 3000 or D.y.sum() < 30: return m, None
    X, y = D[FEATS].values.astype(float), D.y.values; mu, sd = X.mean(0), X.std(0) + 1e-9
    if m.get("fitted"):
        om, os_, ow = np.array(m["mu"]), np.array(m["sd"]), np.array(m["w"])
        w0, b0 = ow * sd / os_, m["b"] + float((ow * (mu - om) / os_).sum())
    else: w0, b0 = np.array(m["w"]), math.log(y.mean() / (1 - y.mean()))
    sw = np.ones(len(D))
    w, b = irls((X - mu) / sd, y, sw, w0, b0)
    return dict(m, w=w.tolist(), b=float(b), mu=mu.tolist(), sd=sd.tolist(), fitted=True, n=len(D), pos=int(y.sum())), dict(zip(FEATS, (w - w0).tolist()))

def pick_thr(p, y, lo=20):  # threshold maximising F0.5 (precision-weighted) over top-quantile cutoffs
    best, bt = -1, None
    for q in (.90, .93, .95, .97, .98, .99, .995):
        t = np.quantile(p, q); s = p >= t
        if s.sum() < lo: continue
        pr, rc = y[s].mean(), y[s].sum() / max(y.sum(), 1); f = 1.25 * pr * rc / (.25 * pr + rc + 1e-12)
        if f > best: best, bt = f, t
    return float(bt if bt is not None else np.quantile(p, .99))

def why(row, m, k=3):
    z = (row[FEATS].values.astype(float) - np.array(m["mu"])) / np.array(m["sd"]); c = z * np.array(m["w"])
    return "; ".join(LBL[FEATS[i]](float(row[FEATS[i]])) for i in np.argsort(-c)[:k] if c[i] > 0) or "weak/mixed signals"

# ---------- walk-forward backtest (last ~60d: 20d warm-up, then 4 x 10d out-of-sample folds) ----------
def dedupe(S):
    keep, last = [], {}
    for r in S.sort_values("ts").itertuples():
        if r.pair not in last or r.ts - last[r.pair] >= pd.Timedelta(hours=H): keep.append(r.Index); last[r.pair] = r.ts
    return S.loc[keep]

def metrics(S, O):
    E = O[O.y == 1].sort_values(["pair", "ts"]).copy(); g = E.groupby("pair").ts.diff()
    E["ep"] = (g.isna() | (g > pd.Timedelta(hours=H))).cumsum(); n = len(S); tp = int(S.y.sum()) if n else 0
    r = S.sort_values("ts").ret.values if n else np.array([]); eq = np.cumprod(1 + STAKE * r) if n else np.array([1.0])
    ne = int(E.ep.nunique()); caught = int(E.loc[E.index.isin(S.index), "ep"].nunique()) if n else 0
    gross = r + COST
    def cost_case(cost):
        net = gross - cost
        wins, losses = net[net > 0], net[net < 0]
        return dict(avg_net_return_pct=round(100 * float(net.mean()), 2) if len(net) else None,
                    profit_factor=round(float(wins.sum() / abs(losses.sum())), 3) if len(losses) and len(wins) else (None if not len(wins) else "inf"),
                    profitable_trade_pct=round(100 * float((net > 0).mean()), 1) if len(net) else None)
    stress = {f"{cost:.3f}": cost_case(cost) for cost in (0.006, 0.010, 0.015)}
    return dict(method="chronological walk-forward; 6 x 10-day out-of-sample folds; 30-day initial warm-up; 7-day threshold calibration",
                signals=n, pump_hits=tp, false_positives=n - tp,
                pump_precision_pct=round(100 * tp / n, 1) if n else None,
                pump_recall_pct=round(100 * caught / ne, 1) if ne else None,
                pump_episodes=ne, pump_base_rate_pct=round(100 * float(O.y.mean()), 2),
                tp1_win_rate_pct=round(100 * float((S.status == "tp").mean()), 1) if n else None,
                avg_net_trade_return_pct=round(100 * float(r.mean()), 2) if n else None,
                avg_max_favourable_move_pct=round(100 * float(S.mg.mean()), 1) if n else None,
                sequential_trade_drawdown_pct=round(100 * float((eq / np.maximum.accumulate(eq) - 1).min()), 1),
                profit_factor=stress["0.006"]["profit_factor"], cost_stress=stress,
                assumptions=f"TP1 +{TP1:.0%}, SL 2xATR(4-12%), {STAKE:.0%} notional per trade, {COST:.1%} assumed round-trip cost; costs stress-tested at 0.6%, 1.0%, 1.5%; sequential trade-equity drawdown is not a concurrent portfolio drawdown; pump label = high reaches +{TARGET:.0%} within {H}h")

def backtest(D, A):
    """Chronological walk-forward test: 30d warm-up, then six 10d OOS folds.
    Each fold fits only on older rows and chooses its threshold on a separate
    7d calibration window before scoring the untouched test fold."""
    D = D.dropna(subset=FEATS + ["atr", "gain"]).reset_index(drop=True)
    D["y"] = (D.gain >= TARGET).astype(float)
    coverage = D.groupby("pair").ts.agg(["min", "max"])
    pair_days = (coverage["max"] - coverage["min"]).dt.total_seconds() / 86400
    coverage_meta = dict(pairs_in_backtest=int(len(coverage)),
                         median_pair_history_days=round(float(pair_days.median()), 1) if len(pair_days) else 0,
                         pairs_with_60d_history=int((pair_days >= 60).sum()),
                         pairs_with_80d_history=int((pair_days >= 80).sum()),
                         survivorship_bias_warning="Universe is current active contracts only; delisted historical contracts are not included.",
                         execution_warning="Hourly OHLC candles cannot reveal intrabar path; simulator assumes stop-loss first if stop and target are both touched in one candle.")
    t1 = D.ts.max()
    oos_days = HISTORY_DAYS - WARMUP_DAYS
    folds = max(1, oos_days // FOLD_DAYS)
    oos_days = folds * FOLD_DAYS
    test_start = t1 - pd.Timedelta(days=oos_days)
    edges = [test_start + pd.Timedelta(days=FOLD_DAYS * k) for k in range(folds + 1)]
    m, parts, oos = default_model(), [], []
    for k in range(folds):
        fold_start, fold_end = edges[k], edges[k + 1]
        cal_end = fold_start - pd.Timedelta(hours=H)
        cal_start = cal_end - pd.Timedelta(days=CALIBRATION_DAYS)
        fit = D[D.ts < cal_start - pd.Timedelta(hours=H)]
        cal = D[(D.ts >= cal_start) & (D.ts < cal_end)]
        te = D[(D.ts >= fold_start) & (D.ts < fold_end)].copy()
        oos.append(te)
        m, _ = train(fit, m)
        if m["fitted"] and len(cal) >= 20 and len(te):
            threshold = pick_thr(predict(m, cal), cal.y.values)
            te["prob"] = predict(m, te)
            parts.append(te[te.prob >= threshold])
    O = pd.concat(oos, ignore_index=False) if oos else D.iloc[0:0]
    S = dedupe(pd.concat(parts)) if parts else pd.DataFrame()
    if S.empty:
        result = metrics(O.iloc[0:0].assign(ret=[], status=[], mg=[]), O)
        result["note"] = "No qualifying signals in the out-of-sample folds."
        result.update(history_days=HISTORY_DAYS, warmup_days=WARMUP_DAYS, oos_days=oos_days,
                      folds=folds, calibration_days=CALIBRATION_DAYS,
                      data_start=str(D.ts.min()), data_end=str(D.ts.max()), **coverage_meta)
        return result
    res = []
    for r in S.itertuples():
        a = A[r.pair]; i = int(a["ix"].get_indexer([r.ts])[0])
        res.append(trade(a, i, min(max(2 * r.atr, .04), .12)) or (0.0, "exp", 0.0))
    S = S.assign(ret=[x[0] for x in res], status=[x[1] for x in res], mg=[x[2] for x in res])
    S[["pair", "ts", "prob", "y", "status", "ret"]].round({"prob": 4, "ret": 4}).to_csv(P("docs", "data", "backtest_signals.csv"), index=False)
    result = metrics(S, O)
    result.update(history_days=HISTORY_DAYS, warmup_days=WARMUP_DAYS, oos_days=oos_days,
                  folds=folds, calibration_days=CALIBRATION_DAYS,
                  data_start=str(D.ts.min()), data_end=str(D.ts.max()), **coverage_meta)
    return result

# ---------- live prediction ledger ----------
def stats(ps):
    d = [p for p in ps if p["status"] in ("tp", "sl", "exp")]; n = len(d)
    return dict(n=n, pending=sum(p["status"] == "pending" for p in ps),
                pump_hit_rate=round(100 * float(np.mean([p["hit"] for p in d])), 1) if n else None,
                win_rate=round(100 * float(np.mean([p["status"] == "tp" for p in d])), 1) if n else None,
                avg_ret=round(100 * float(np.mean([p["ret"] for p in d])), 2) if n else None)

def evaluate(preds, A, now):
    for p in preds:
        if p["status"] != "pending": continue
        ts, a = pd.Timestamp(p["bar"]), A.get(p["pair"]); i = int(a["ix"].get_indexer([ts])[0]) if a else -1
        if i < 0:
            if now - ts > pd.Timedelta(days=7): p["status"] = "nodata"
            continue
        r = trade(a, i, p["sl_pct"] / 100)
        if r: p.update(ret=r[0], status=r[1], max_gain=r[2], hit=bool(r[2] >= TARGET), closed=now.isoformat(timespec="seconds"))

# ---------- main run ----------
def mk(r, m, tier, live):
    c, a = float(r["c"]), float(r["atr"]); sl = min(max(2 * a, .04), .12)
    s = (sl >= .08) + (r["qv24"] < 250000) + (r["chg24"] > .10)
    return dict(pair=r["pair"], symbol=base(r["pair"]), tier=tier, conf=round(100 * float(r["prob"]), 1), price=sig(live), bar=r["ts"].isoformat(),
                entry_lo=sig(c * (1 - min(.5 * a, .03))), entry_hi=sig(c), sl=sig(c * (1 - sl)), sl_pct=round(100 * sl, 1), tp1=sig(c * (1 + TP1)),
                tp2=sig(c * (1 + TARGET)), risk="Very High" if s >= 2 else "High" if s == 1 else "Medium", chg24=round(100 * float(r["chg24"]), 1),
                vol24=round(float(r["qv24"])), volx=round(float(r["volx"]), 2), reason=why(r, m))

def retraining_due(model, now):
    """Retrain only for a new model or when the daily refresh interval has elapsed."""
    if not model or not model.get("fitted"):
        return True
    last_fit = pd.to_datetime(model.get("updated"), utc=True, errors="coerce")
    if pd.isna(last_fit):
        return True
    return pd.Timestamp(now) - last_fit >= pd.Timedelta(hours=RETRAIN_HOURS)


def run(now=None):
    now = now or datetime.now(timezone.utc); nw = pd.Timestamp(now); iso = now.isoformat(timespec="seconds")
    prev = jload(f"{OUT}/latest.json", {})
    def fail(msg):
        log.error(msg); prev.update(status="error", message=msg, checked_ts=iso); jsave(f"{OUT}/latest.json", prev); return 0
    ins = instruments()
    if not ins: return fail("CoinDCX active instruments unavailable (API error or blocked) - will retry next run")
    px, data, t0 = live_prices(), {}, time.time()
    for p in ins:
        if time.time() - t0 > MAX_SEC: log.warning("time budget reached"); break
        df = candles(p, nw)
        if df is not None: data[p] = df
    q24 = {p: float((d.v * d.c).iloc[-24:].sum()) for p, d in data.items()}
    # Archive point-in-time funding, mark premium and order-book observations.
    # Sample only the 20 highest-turnover contracts to keep public API usage bounded.
    if time.time() - t0 < MAX_SEC - 120:
        market_archive = capture_market_snapshot(px, q24, P("state", "market_archive"), now=nw, max_pairs=20)
    else:
        market_archive = dict(captured_at=iso, pairs_attempted=0, pairs_saved=0, orderbooks_available=0,
                              request_errors=0, retention_days=30, archive_file=None,
                              note="Skipped to preserve scanner time budget.")
    data = {p: d for p, d in data.items() if q24[p] >= MIN_VOL}
    if len(data) < 10: return fail(f"Only {len(data)} usable USDT futures candle series")
    F = {p: feats(d) for p, d in data.items()}
    A = {p: dict(ix=d.index, h=d.h.values, l=d.l.values, c=d.c.values) for p, d in data.items()}
    D = pd.concat([f.assign(pair=p, ts=f.index, gain=label(data[p])) for p, f in F.items()], ignore_index=True)
    preds = jload(PREDS, []); evaluate(preds, A, nw)
    model = jload(MODEL, None)
    if not model or model.get("feats") != FEATS: model = default_model()
    lab = D.dropna(subset=FEATS + ["atr", "gain"]).copy(); lab["y"] = (lab.gain >= TARGET).astype(float)
    # Fit on older fully matured examples. Keep the newest seven days separate
    # for threshold calibration; those rows are not used to fit this run's model.
    cal_end = lab.ts.max() - pd.Timedelta(hours=H)
    cal_start = cal_end - pd.Timedelta(days=CALIBRATION_DAYS)
    fit_lab = lab[lab.ts < cal_start - pd.Timedelta(hours=H)]
    cal_lab = lab[(lab.ts >= cal_start) & (lab.ts < cal_end)]
    retrain_due = retraining_due(model, nw)
    if retrain_due:
        new, delta = train(fit_lab, model)
    else:
        new, delta = model, None
    learn = jload(f"{OUT}/learning.json", [])
    if delta is not None:
        if len(cal_lab) >= 20:
            cal_prob = predict(new, cal_lab)
            tn = pick_thr(cal_prob, cal_lab.y.values)
            chosen = cal_prob >= tn
            val_precision = float(cal_lab.y.values[chosen].mean()) if chosen.any() else None
            val_base = float(cal_lab.y.mean())
            new["validation"] = dict(samples=len(cal_lab), signals=int(chosen.sum()),
                                     precision_pct=round(100 * val_precision, 2) if val_precision is not None else None,
                                     base_rate_pct=round(100 * val_base, 2),
                                     above_base_rate=bool(val_precision is not None and val_precision > val_base))
            new["thr"] = tn
        else:
            new["validation"] = dict(samples=len(cal_lab), signals=0, precision_pct=None,
                                     base_rate_pct=None, above_base_rate=False)
        ch = sorted(delta.items(), key=lambda kv: -abs(kv[1]))[:3]
        learn.append(dict(ts=iso, thr_old=model["thr"] if model["fitted"] else None, thr_new=new["thr"],
                          n_train=len(fit_lab), positives=int(fit_lab.y.sum()), calibration_samples=len(cal_lab),
                          validation=new.get("validation"),
                          changes=[dict(feature=k, delta=round(v, 3), weight=round(new["w"][FEATS.index(k)], 3)) for k, v in ch]))
    if delta is not None:
        new["updated"] = iso
        jsave(MODEL, new)
    jsave(f"{OUT}/learning.json", learn[-100:])
    bt = backtest(D, A)
    jsave(f"{OUT}/backtest.json", dict(bt, ts=iso))
    # --- score latest completed bar of every pair ---
    L = D.dropna(subset=FEATS + ["atr"]).groupby("pair").tail(1); L = L[L.ts >= nw - pd.Timedelta(hours=3)].copy()
    recs, pumped, msg = [], [], ""
    if new["fitted"] and len(L):
        L["prob"] = predict(new, L); recent = {p["pair"] for p in preds if p["tier"] == "signal" and pd.Timestamp(p["made"]) > nw - pd.Timedelta(hours=H)}
        def lp(p, c):
            try:
                v = float(px.get(p, {}).get("ls")); return v if v > 0 else c
            except Exception: return c
        ok = [(r, lp(r["pair"], r["c"])) for _, r in L.sort_values("prob", ascending=False).iterrows() if r["chg24"] < LATE]
        ok = [(r, v) for r, v in ok if v <= r["c"] * 1.05]                 # skip if already ran away from signal close
        sg = [(r, v) for r, v in ok if r["prob"] >= new["thr"]][:MAX_RECS]; wt = [(r, v) for r, v in ok if r["prob"] < new["thr"]][:5]
        recs = [mk(r, new, "signal", v) for r, v in sg] + [mk(r, new, "watch", v) for r, v in wt]
        for x in recs:
            if x["pair"] not in recent or x["tier"] == "watch":
                preds.append(dict(id=f"{x['pair']}|{x['bar']}", pair=x["pair"], symbol=x["symbol"], tier=x["tier"], bar=x["bar"], made=iso, prob=x["conf"], entry=x["entry_hi"],
                                  sl=x["sl"], sl_pct=x["sl_pct"], tp1=x["tp1"], tp2=x["tp2"], status="pending", ret=None, max_gain=None, hit=None))
        seen = set(); preds = [p for p in preds if not (p["id"] in seen or seen.add(p["id"]))]
        for _, r in L[L.chg24 >= PUMP_MIN].sort_values("chg24", ascending=False).iterrows():
            pre = F[r["pair"]].iloc[-1 - H]
            if pre[FEATS].isna().any(): continue
            pb = float(predict(new, pre.to_frame().T)[0])
            pumped.append(dict(pair=r["pair"], symbol=base(r["pair"]), chg24=round(100 * float(r["chg24"]), 1), vol24=round(float(r["qv24"])), volx=round(float(r["volx"]), 2),
                               pre_signals=why(pre, new), prob_before=round(100 * pb, 1), flagged_before=bool(pb >= new["thr"])))
    else: msg = "Model not trained yet (not enough pump samples in the last 60 days) - no signals."
    preds = preds[-2000:]; jsave(PREDS, preds)
    sg_p, wt_p = [p for p in preds if p["tier"] == "signal"], [p for p in preds if p["tier"] == "watch"]
    hist = jload(f"{OUT}/history.json", {}); st = stats(sg_p)
    ser = hist.get("series", []) + [dict(ts=iso, n=st["n"], hit=st["pump_hit_rate"], win=st["win_rate"], avg_ret=st["avg_ret"])]
    jsave(f"{OUT}/history.json", dict(stats=dict(signal=st, watch=stats(wt_p)), series=ser[-500:], predictions=preds[::-1][:150]))
    top_sig = sorted(zip(FEATS, new["w"]), key=lambda kv: -abs(kv[1]))
    jsave(f"{OUT}/latest.json", dict(status="ok", message=msg, run_ts=iso, completed_ts=datetime.now(timezone.utc).isoformat(timespec="seconds"), disclaimer=DISCLAIMER,
                                     active_instruments=len(ins), universe=len(data), data_coverage_pct=round(100 * len(data) / max(len(ins), 1), 1),
                                     model_updated=new.get("updated"), retrain_interval_hours=RETRAIN_HOURS, liquidity_floor_usdt=MIN_VOL,
                                     market_data_archive=market_archive,
                                     threshold_pct=round(100 * new["thr"], 1),
                                     model=dict(fitted=new["fitted"], n=new.get("n"), pos=new.get("pos"), validation=new.get("validation"), signals=[dict(feature=k, weight=round(w, 3)) for k, w in top_sig]),
                                     recs=recs, pumped_24h=pumped))
    log.info("done: universe=%d recs=%d signal=%d pumped=%d", len(data), len(recs), sum(r["tier"] == "signal" for r in recs), len(pumped))
    return 0

if __name__ == "__main__":
    [os.makedirs(P(d), exist_ok=True) for d in ("logs", "state", "docs/data")]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[logging.FileHandler(P("logs", "run.log"), mode="w"), logging.StreamHandler()])
    sys.exit(run())
