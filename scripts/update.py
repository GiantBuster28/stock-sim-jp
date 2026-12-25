import json, urllib.request, datetime, statistics, os
UNIVERSE=[("7203","トヨタ自動車"),("6758","ソニーグループ"),("9984","ソフトバンクグループ"),("6861","キーエンス"),("8306","三菱UFJ"),("9432","NTT"),("7974","任天堂"),("8035","東京エレクトロン"),("4063","信越化学"),("6501","日立製作所"),("6367","ダイキン工業"),("7741","HOYA"),("6954","ファナック"),("4502","武田薬品"),("3382","セブン&アイ"),("8058","三菱商事"),("8001","伊藤忠商事"),("2914","JT"),("6098","リクルート"),("9020","JR東日本"),("9022","JR東海"),("8766","東京海上"),("4519","中外製薬"),("6857","アドバンテスト"),("6146","ディスコ"),("6920","レーザーテック"),("9983","ファーストリテイリング"),("4661","オリエンタルランド"),("6702","富士通"),("7267","ホンダ")]
def fetch(code):
    url=f"https://query1.finance.yahoo.com/v8/finance/chart/{code}.T?range=2y&interval=1d"
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0"})
    d=json.load(urllib.request.urlopen(req,timeout=30))
    r=d["chart"]["result"][0]; ts=r["timestamp"]; q=r["indicators"]["quote"][0]
    rows=[]
    for i,t in enumerate(ts):
        if q["close"][i] is None: continue
        rows.append({"date":datetime.datetime.fromtimestamp(t,datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y-%m-%d"),"open":q["open"][i],"high":q["high"][i],"low":q["low"][i],"close":q["close"][i],"vol":q["volume"][i] or 0})
    return rows
def sma(v,n,i): return sum(v[i-n+1:i+1])/n if i>=n-1 else None
def rsi(c,i,n=14):
    if i<n: return None
    gains=[];losses=[]
    for j in range(i-n+1,i+1):
        diff=c[j]-c[j-1]; gains.append(max(diff,0)); losses.append(max(-diff,0))
    ag=sum(gains)/n; al=sum(losses)/n
    return 100 if al==0 else 100-100/(1+ag/al)
def ema_series(v,n):
    k=2/(n+1); out=[v[0]]
    for x in v[1:]: out.append(x*k+out[-1]*(1-k))
    return out
data={}
for code,name in UNIVERSE:
    try:
        rows=fetch(code); data[code]={"name":name,"rows":rows}; print(code,name,len(rows),rows[-1]["date"],rows[-1]["close"])
    except Exception as e: print("ERR",code,e)
# signals
signals=[]  # (date, code, score, reasons, entry_idx)
for code,info in data.items():
    rows=info["rows"]; c=[r["close"] for r in rows]; v=[r["vol"] for r in rows]
    e12=ema_series(c,12); e26=ema_series(c,26); macd=[a-b for a,b in zip(e12,e26)]; sig=ema_series(macd,9)
    for i in range(80,len(rows)-1):
        ma5,ma25,ma75=sma(c,5,i),sma(c,25,i),sma(c,75,i); r=rsi(c,i); vavg=sum(v[i-20:i])/20
        score=0; reasons=[]
        if c[i]>ma25: score+=1; reasons.append("終値が25日線の上")
        if ma5>ma25: score+=1; reasons.append("5日線が25日線の上")
        if ma25>ma75: score+=1; reasons.append("25日線が75日線の上（上昇トレンド）")
        if r and 50<=r<=70: score+=1; reasons.append(f"RSI {r:.0f}（強いが過熱ではない）")
        if macd[i]>sig[i]: score+=1; reasons.append("MACDがシグナルの上")
        if vavg and v[i]>vavg*1.2: score+=1; reasons.append("出来高が20日平均の1.2倍超")
        if score>=5:
            signals.append({"date":rows[i]["date"],"code":code,"name":info["name"],"score":score,"reasons":reasons,"entry_idx":i+1,"close":c[i],"rsi":round(r,1) if r else None})
signals.sort(key=lambda x:(x["date"],-x["score"]))
# portfolio backtest: 100k, max3, 30k each fractional, TP+10 SL-5 max10d, fee 0.1% round trip
cash=100000.0; positions=[]; trades=[]; equity=[]
all_dates=sorted({r["date"] for info in data.values() for r in info["rows"]})
date_idx={code:{r["date"]:i for i,r in enumerate(info["rows"])} for code,info in data.items()}
sig_by_date={}
for s in signals: sig_by_date.setdefault(s["date"],[]).append(s)
pending=[]
for d in all_dates:
    # exits / mark
    for p in list(positions):
        info=data[p["code"]]; idx=date_idx[p["code"]].get(d)
        if idx is None: continue
        row=info["rows"][idx]; held=idx-p["entry_idx"]
        exit_price=None; reason=None
        if row["low"]<=p["entry_price"]*0.95: exit_price=p["entry_price"]*0.95; reason="損切り-5%"
        elif row["high"]>=p["entry_price"]*1.10: exit_price=p["entry_price"]*1.10; reason="利確+10%"
        elif held>=10: exit_price=row["close"]; reason="10営業日経過"
        if exit_price:
            proceeds=p["shares"]*exit_price*0.9995; pnl=proceeds-p["cost"]
            cash+=proceeds; trades.append({**p,"exit_date":d,"exit_price":round(exit_price,1),"reason":reason,"pnl":round(pnl),"pnl_pct":round(pnl/p["cost"]*100,2)})
            positions.remove(p)
    # entries from pending (signal previous day)
    for s in pending:
        if len(positions)>=3: break
        if any(p["code"]==s["code"] for p in positions): continue
        idx=date_idx[s["code"]].get(d)
        if idx is None: continue
        price=data[s["code"]]["rows"][idx]["open"]
        if not price: continue
        budget=min(30000,cash)
        if budget<5000: break
        shares=budget*0.9995/price; cost=budget; cash-=cost
        positions.append({"code":s["code"],"name":s["name"],"entry_date":d,"entry_price":round(price,1),"shares":shares,"cost":cost,"entry_idx":idx,"score":s["score"],"signal_date":s["date"]})
    pending=sig_by_date.get(d,[])
    mv=cash
    for p in positions:
        idx=date_idx[p["code"]].get(d)
        if idx is not None: mv+=p["shares"]*data[p["code"]]["rows"][idx]["close"]
    equity.append({"date":d,"equity":round(mv)})
# close remaining at last close
for p in list(positions):
    rows=data[p["code"]]["rows"]; price=rows[-1]["close"]; proceeds=p["shares"]*price*0.9995; pnl=proceeds-p["cost"]; cash+=proceeds
    trades.append({**p,"exit_date":rows[-1]["date"],"exit_price":round(price,1),"reason":"期間終了で決済","pnl":round(pnl),"pnl_pct":round(pnl/p["cost"]*100,2)})
wins=[t for t in trades if t["pnl"]>0]
peak=100000; maxdd=0
for e in equity:
    peak=max(peak,e["equity"]); maxdd=min(maxdd,(e["equity"]-peak)/peak*100)
latest_signals=[s for s in signals if s["date"]==all_dates[-1]] or signals[-5:]
result={"generated":datetime.datetime.now().isoformat(),"period":[all_dates[0],all_dates[-1]],"initial":100000,"final":round(cash),"return_pct":round((cash-100000)/1000,2),"trades":len(trades),"wins":len(wins),"win_rate":round(len(wins)/len(trades)*100,1) if trades else 0,"max_drawdown_pct":round(maxdd,2),"trade_list":[{k:v for k,v in t.items() if k not in ("shares","entry_idx")} for t in trades],"equity":equity[::5],"latest_signals":latest_signals,"universe":[f"{c} {data[c]['name']}" for c in data]}
open(os.path.join(os.path.dirname(__file__),"..","data.json"),"w").write(json.dumps(result,ensure_ascii=False,indent=1))
print(json.dumps({k:result[k] for k in ["period","final","return_pct","trades","wins","win_rate","max_drawdown_pct"]},ensure_ascii=False))
print("latest signals",[(s["date"],s["code"],s["name"],s["score"]) for s in latest_signals])
