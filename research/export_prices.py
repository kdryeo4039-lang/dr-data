"""연구용 가격 내보내기 (수동 실행). 노라무 작도 역추적에 쓰는 시세를 CSV로 묶어 Actions 아티팩트로 올림.
시간은 전부 한국 시간(Asia/Seoul)."""
import os, yfinance as yf, pandas as pd
OUT = "out"; os.makedirs(OUT, exist_ok=True)
JOBS = [("NQ=F", "60m", "730d"), ("NQ=F", "1d", "6y"), ("NQ=F", "1wk", "10y"), ("BTC-USD", "1d", "8y"), ("BTC-USD", "1wk", "10y"),
        ("KRW=X", "1d", "6y"), ("KRW=X", "1wk", "10y"), ("GC=F", "1d", "6y"), ("GC=F", "1wk", "10y"), ("000660.KS", "1d", "6y"),
        ("000660.KS", "1wk", "10y"), ("^KS11", "1d", "max"), ("^KS11", "1wk", "10y"), ("BTC-USD", "60m", "730d"),
        ("^NDX", "1d", "max"), ("^NDX", "1wk", "max"),
        ("NQU26.CME", "60m", "730d"), ("NQZ26.CME", "60m", "730d"), ("NQH27.CME", "60m", "730d"), ("NQM26.CME", "60m", "730d"),
        ("NQU26.CME", "1d", "2y"), ("NQZ26.CME", "1d", "2y"), ("NQH27.CME", "1d", "2y"),
        ("NVDA", "1d", "max"), ("AAPL", "1d", "max"), ("MSFT", "1d", "max"), ("AMZN", "1d", "max"), ("GOOGL", "1d", "max"), ("META", "1d", "max"), ("TSLA", "1d", "max"), ("AMD", "1d", "max"), ("AVGO", "1d", "max"), ("NFLX", "1d", "max"), ("CSCO", "1d", "max"), ("INTC", "1d", "max"), ("ORCL", "1d", "max"), ("QCOM", "1d", "max"), ("MU", "1d", "max"), ("SMCI", "1d", "max"), ("PLTR", "1d", "max"), ("^GSPC", "1d", "max"), ("^SOX", "1d", "max"), ("QQQ", "1d", "max"), ("000660.KS", "1d", "max"), ("005930.KS", "1d", "max"), ("035420.KS", "1d", "max"), ("005380.KS", "1d", "max"), ("035720.KS", "1d", "max"), ("247540.KQ", "1d", "max"), ("086520.KQ", "1d", "max"), ("012450.KS", "1d", "max"), ("042700.KS", "1d", "max"), ("^KQ11", "1d", "max"),
        ("BZ=F", "1d", "max"), ("CL=F", "1d", "max"), ("^VIX", "1d", "max"), ("DX-Y.NYB", "1d", "max"), ("KRW=X", "1d", "max"), ("^TNX", "1d", "max"), ("^N225", "1d", "max"), ("GC=F", "1d", "max"), ("SNDK", "1d", "max"), ("AAOI", "1d", "max"), ("RKLB", "1d", "max"), ("018260.KS", "1d", "max"), ("096770.KS", "1d", "max"), ("042660.KS", "1d", "max"), ("011200.KS", "1d", "max"), ("006260.KS", "1d", "max"), ("010950.KS", "1d", "max"), ("006400.KS", "1d", "max"), ("079550.KS", "1d", "max"), ("064350.KS", "1d", "max"), ("028670.KS", "1d", "max"), ("^KS200", "1d", "max"), ("^KS200", "60m", "730d"), ("^KS11", "60m", "730d"), ("SNDK", "60m", "730d"), ("^SOX", "60m", "730d"), ("0009K0.KQ", "1d", "3y"), ("003490.KS", "1d", "3y"), ("010120.KS", "1d", "3y"), ("011210.KS", "1d", "3y"), ("017670.KS", "1d", "3y"), ("025540.KS", "1d", "3y"), ("028050.KS", "1d", "3y"), ("028300.KQ", "1d", "3y"), ("035510.KS", "1d", "3y"), ("047050.KS", "1d", "3y"), ("093370.KS", "1d", "3y"), ("095700.KQ", "1d", "3y"), ("114190.KQ", "1d", "3y"), ("114800.KS", "1d", "3y"), ("131290.KQ", "1d", "3y"), ("204270.KQ", "1d", "3y"), ("264850.KQ", "1d", "3y"), ("307180.KQ", "1d", "3y"), ("307950.KS", "1d", "3y"), ("402490.KQ", "1d", "3y"), ("418550.KQ", "1d", "3y"), ("432720.KQ", "1d", "3y"), ("439260.KS", "1d", "3y"), ("214450.KQ", "1d", "3y"), ("003280.KS", "1d", "3y"), ("078930.KS", "1d", "3y"), ("005880.KS", "1d", "3y"), ("088350.KS", "1d", "3y"), ("012330.KS", "1d", "3y"), ("443060.KS", "1d", "3y"), ("122630.KS", "1d", "max"), ("114800.KS", "1d", "max"), ("252670.KS", "1d", "max"), ("233740.KQ", "1d", "max"), ("251340.KQ", "1d", "max"), ("091160.KS", "1d", "max"), ("091170.KS", "1d", "max"), ("091180.KS", "1d", "max"), ("102970.KS", "1d", "max"), ("117680.KS", "1d", "max"), ("117700.KS", "1d", "max"), ("117460.KS", "1d", "max"), ("266420.KS", "1d", "max"), ("139260.KS", "1d", "max"), ("069500.KS", "1d", "max")]
for sym, iv, per in JOBS:
    try:
        d = yf.download(sym, period=per, interval=iv, auto_adjust=False, progress=False)
        if isinstance(d.columns, pd.MultiIndex):
            d.columns = d.columns.get_level_values(0)
        idx = d.index.tz_localize("UTC") if d.index.tz is None else d.index
        d.index = idx.tz_convert("Asia/Seoul") if iv.endswith("m") else d.index
        fn = f"{OUT}/{sym.replace('^','').replace('=','_').replace('.','_')}_{iv}.csv"
        d[["Open", "High", "Low", "Close", "Volume"]].to_csv(fn)
        print(fn, len(d), d.index[0], d.index[-1])
    except Exception as e:  # noqa: BLE001
        print("fail", sym, iv, e)
