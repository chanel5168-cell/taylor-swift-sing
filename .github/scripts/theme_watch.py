# -*- coding: utf-8 -*-
"""題材跌深監控:機器人 / 太空 / 能源(台股+美股)。GitHub Actions 每天跑一次。
名單是自己挑的代表股。資料:Yahoo 日線(還原權值)。
輸出(repo 根目錄):theme-watch.html(頁面)、theme-watch.json(狀態+今天翻多的股票,給 Discord 推送用)
用法: python theme_watch.py   (--selftest 只跑指標自我檢查)
"""
import json, os, sys, time, html
from datetime import datetime, timedelta, timezone
import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEEP = 30      # 一年高點以來最深跌幅 ≥ 這個 % 算「跌深」
REBOUND = 15   # 從低點彈 ≥ 這個 % 且站上 20 日線 算「跌深反彈中」
TW = timezone(timedelta(hours=8))

LIST = {
 "機器人": {
  "台": [("2049","上銀"),("1590","亞德客-KY"),("1597","直得"),("4576","大銀微系統"),("2359","所羅門"),("2464","盟立"),
        ("8374","羅昇"),("1504","東元"),("6215","和椿"),("4585","達明"),("6188","廣明"),("4562","穎漢"),("8234","新漢"),
        ("6414","樺漢"),("2395","研華"),("4571","鈞興-KY"),("3227","原相"),("3023","信邦"),("2233","宇隆"),("2308","台達電")],
  "美": [("TSLA","Tesla"),("NVDA","Nvidia"),("ISRG","Intuitive Surgical"),("ROK","Rockwell Automation"),("TER","Teradyne"),
        ("SYM","Symbotic"),("PATH","UiPath"),("ZBRA","Zebra"),("CGNX","Cognex"),("SERV","Serve Robotics"),("RR","Richtech Robotics"),("FANUY","Fanuc ADR")],
 },
 "太空": {
  "台": [("3491","昇達科"),("6285","啟碁"),("2313","華通"),("2367","燿華"),("6271","同欣電"),("3105","穩懋"),
        ("5222","全訊"),("3178","公準"),("2485","兆赫"),("2312","金寶"),("2419","仲琦"),("3062","建漢"),
        ("4916","事欣科"),("3138","耀登"),("2634","漢翔")],
  "美": [("RKLB","Rocket Lab"),("ASTS","AST SpaceMobile"),("LUNR","Intuitive Machines"),("RDW","Redwire"),("PL","Planet Labs"),
        ("BKSY","BlackSky"),("VSAT","Viasat"),("KTOS","Kratos"),("LMT","Lockheed Martin"),("NOC","Northrop Grumman"),
        ("BA","Boeing"),("FLY","Firefly Aerospace"),("VOYG","Voyager Technologies")],
 },
 "能源": {
  "台": [("1519","華城"),("1503","士電"),("1513","中興電"),("1514","亞力"),("2371","大同"),("2301","光寶科"),("6781","AES-KY"),
        ("3211","順達"),("4931","新盛力"),("5309","系統電"),("3323","加百裕"),("6443","元晶"),("3576","聯合再生"),("6244","茂迪"),
        ("6477","安集"),("6869","雲豹能源"),("9958","世紀鋼"),("3708","上緯投控"),("9933","中鼎"),("8996","高力"),("6282","康舒")],
  "美": [("CEG","Constellation Energy"),("VST","Vistra"),("TLN","Talen"),("OKLO","Oklo"),("SMR","NuScale"),("CCJ","Cameco"),
        ("LEU","Centrus"),("BWXT","BWX Technologies"),("NNE","Nano Nuclear"),("GEV","GE Vernova"),("ETN","Eaton"),("VRT","Vertiv"),
        ("PWR","Quanta Services"),("FSLR","First Solar"),("ENPH","Enphase"),("NXT","Nextpower"),("FLNC","Fluence"),("EOSE","Eos Energy"),
        ("BE","Bloom Energy"),("PLUG","Plug Power")],
 },
}
ORDER = {"跌深反彈中": 0, "跌深・剛站上20日線": 1, "跌深・還在跌": 2, "沒跌深": 3}

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"


def fetch(sym):
    """回 (日期list, 還原收盤list) 或 None。"""
    r = S.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}", params={"range": "1y", "interval": "1d"}, timeout=20)
    if r.status_code != 200:
        return None
    res = (r.json().get("chart") or {}).get("result")
    if not res:
        return None
    res = res[0]; meta = res.get("meta", {}); off = meta.get("gmtoffset", 0)
    day = lambda t: time.strftime("%Y-%m-%d", time.gmtime(t + off))
    ind = res.get("indicators", {})
    adj = (ind.get("adjclose") or [{}])[0].get("adjclose") or (ind.get("quote") or [{}])[0].get("close") or []
    rows = [(day(t), c) for t, c in zip(res.get("timestamp") or [], adj) if c]
    # Yahoo 當日那格常是 None(慢一格)→ 用 regularMarketPrice 補
    px, pt = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if rows and px and pt and day(pt) > rows[-1][0]:
        rows.append((day(pt), px))
    if len(rows) < 60 or (datetime.now(TW) - datetime.strptime(rows[-1][0], "%Y-%m-%d").replace(tzinfo=TW)).days > 10:
        return None                                        # 太少或停止交易(資料停在 10 天前)
    return [d for d, _ in rows], [c for _, c in rows]


def rsi(c, n=14):
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]; g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n; l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def metrics(dates, c):
    last = c[-1]; hi = max(c); ih = c.index(hi)
    lo = min(c[ih:]); il = ih + c[ih:].index(lo)           # 高點之後的最低點
    ma20 = sum(c[-20:]) / 20; ma60 = sum(c[-60:]) / 60
    m = {"date": dates[-1], "last": last, "hi_date": dates[ih], "lo_date": dates[il],
         "dd": (last / hi - 1) * 100, "max_dd": (lo / hi - 1) * 100, "up": (last / lo - 1) * 100,
         "d5": (last / c[-6] - 1) * 100, "d20": (last / c[-21] - 1) * 100,
         "vs20": (last / ma20 - 1) * 100, "vs60": (last / ma60 - 1) * 100, "rsi": rsi(c)}
    if m["max_dd"] > -DEEP:
        m["tag"] = "沒跌深"
    elif m["up"] >= REBOUND and last > ma20:
        m["tag"] = "跌深反彈中"
    elif last > ma20:
        m["tag"] = "跌深・剛站上20日線"
    else:
        m["tag"] = "跌深・還在跌"
    return m


def flips(prev_tags, rows):
    """昨天「還在跌」、今天站上 20 日線的。"""
    return [r for r in rows if prev_tags.get(r["code"]) == "跌深・還在跌" and ORDER[r["tag"]] <= 1]


def selftest():
    assert rsi([100 + i for i in range(80)]) == 100.0
    c = [100] * 30 + [200] + [100] * 30 + [130] * 10      # 高點 200 → 跌到 100 → 彈到 130(站上 20 日線)
    m = metrics([str(i) for i in range(len(c))], c)
    assert round(m["max_dd"]) == -50 and round(m["up"]) == 30 and round(m["dd"]) == -35, m
    assert m["tag"] == "跌深反彈中", m
    c2 = [100] * 60 + [200] + [150] * 20 + [120] * 10
    assert metrics([str(i) for i in range(len(c2))], c2)["tag"] == "跌深・還在跌"
    rows = [{"code": "A", "tag": "跌深反彈中"}, {"code": "B", "tag": "跌深・還在跌"}, {"code": "C", "tag": "跌深・剛站上20日線"}]
    assert [r["code"] for r in flips({"A": "跌深・還在跌", "B": "跌深・還在跌", "C": "沒跌深"}, rows)] == ["A"]
    print("selftest OK")


PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>題材跌深監控</title><style>
body{font:17px "Microsoft JhengHei","PingFang TC",sans-serif;margin:0;padding:12px;background:#f6f6f8;color:#222}
h1{font-size:23px;margin:4px 0}.sub{font-size:15px;color:#555;line-height:1.6}
.tabs{display:flex;gap:8px;margin:12px 0}.tabs button{flex:1;font-size:19px;padding:12px 0;border:2px solid #446;border-radius:10px;background:#fff}
.tabs button.on{background:#446;color:#fff}
label{font-size:17px;display:block;margin:8px 0}input{width:20px;height:20px;vertical-align:middle}
h2{font-size:20px;margin:16px 0 6px}.card{background:#fff;border-radius:10px;padding:10px 12px;margin:8px 0;border-left:7px solid #bbb}
.t0{border-left-color:#e65100}.t1{border-left-color:#f9a825}.t2{border-left-color:#78909c}.t3{border-left-color:#ddd;color:#888}
.nm{font-size:19px;font-weight:bold}.px{float:right;font-size:19px}.tag{font-size:15px;margin:2px 0 6px}
.g{display:grid;grid-template-columns:repeat(3,1fr);gap:4px 10px;font-size:15px}.g b{font-size:17px}
.up{color:#c62828}.dn{color:#2e7d32}.flip{background:#fff3e0;border:2px solid #e65100;border-radius:10px;padding:10px;margin:10px 0;font-size:17px}
</style><h1>題材跌深監控</h1>
<div class="sub">更新:__GEN__(台灣時間)・每個交易日早上自動更新<br>
跌深 = 一年高點以來最深跌超過 __DEEP__%。反彈中 = 從低點彈 __REB__% 以上且站上 20 日線。<br>
名單是自己挑的代表股,只看價格、沒看營收和籌碼,不是買賣建議。漲紅跌綠。__BAD__</div>
__FLIP__
<div class="tabs" id="tabs"></div>
<label><input type="checkbox" id="all"> 也顯示「還在跌」和「沒跌深」的</label>
<div id="out"></div>
<script>
const R=__ROWS__,T=["機器人","太空","能源"];let cur=T[0];
const pc=v=>`<b class="${v>0?"up":"dn"}">${v>0?"+":""}${v.toFixed(1)}%</b>`;
function draw(){
  document.getElementById("tabs").innerHTML=T.map(t=>`<button class="${t==cur?"on":""}" onclick="cur='${t}';draw()">${t}</button>`).join("");
  const all=document.getElementById("all").checked;let h="";
  for(const m of ["台","美"]){
    const rs=R.filter(r=>r.theme==cur&&r.mkt==m),show=rs.filter(r=>all||r.o<=1);
    h+=`<h2>${m=="台"?"台股":"美股"}(${show.length} / ${rs.length} 檔)</h2>`;
    if(!show.length)h+=`<div class="card t3">目前沒有站上 20 日線的跌深股</div>`;
    for(const r of show)h+=`<div class="card t${r.o}"><span class="px">${r.last.toLocaleString(undefined,{maximumFractionDigits:2})}</span>
      <div class="nm">${r.name} ${r.code}</div><div class="tag">${r.tag}・資料日 ${r.date.slice(5)}</div>
      <div class="g"><div>離一年高點<br>${pc(r.dd)}</div><div>最深跌到<br>${pc(r.max_dd)}</div><div>從低點彈<br>${pc(r.up)}</div>
      <div>近 5 日<br>${pc(r.d5)}</div><div>近 20 日<br>${pc(r.d20)}</div><div>離 20 日線<br>${pc(r.vs20)}</div>
      <div>離 60 日線<br>${pc(r.vs60)}</div><div>RSI<br><b>${r.rsi.toFixed(0)}</b></div><div>低點日<br><b>${r.lo_date.slice(5)}</b></div></div></div>`;
  }
  document.getElementById("out").innerHTML=h;
}
document.getElementById("all").onchange=draw;draw();
</script></html>"""


def main():
    rows, bad = [], []
    for theme, mk in LIST.items():
        for market, items in mk.items():
            for code, name in items:
                got = None
                for s in ([code + ".TW", code + ".TWO"] if market == "台" else [code]):
                    for _ in range(2):                     # 被限流就等一下再試一次
                        try:
                            got = fetch(s)
                        except Exception:
                            got = None
                        if got:
                            break
                        time.sleep(1.5)
                    if got:
                        break
                if not got:
                    bad.append(f"{name} {code}"); continue
                m = metrics(*got)
                rows.append({"theme": theme, "mkt": market, "code": code, "name": name, "o": ORDER[m["tag"]],
                             **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in m.items()}})
                time.sleep(0.3)
    if len(rows) < 50:                                     # 抓不到一半 = 資料源出事,不要蓋掉昨天的頁面
        print("too few rows:", len(rows), "bad:", bad); sys.exit(1)
    rows.sort(key=lambda r: (r["o"], r["dd"]))
    jp = os.path.join(ROOT, "theme-watch.json")
    try:
        prev = json.load(open(jp, encoding="utf-8"))
    except Exception:
        prev = {}
    fl = flips(prev.get("tags", {}), rows)
    gen = datetime.now(TW).strftime("%Y-%m-%d %H:%M")
    json.dump({"generated": gen, "flips": [{k: r[k] for k in ("theme", "mkt", "name", "code", "tag", "last", "dd", "up")} for r in fl],
               "tags": {r["code"]: r["tag"] for r in rows}, "bad": bad},
              open(jp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    flip_html = ('<div class="flip">🔔 今天剛站上 20 日線:' + "、".join(f'{html.escape(r["name"])} {r["code"]}' for r in fl) + "</div>") if fl else ""
    page = (PAGE.replace("__GEN__", gen).replace("__DEEP__", str(DEEP)).replace("__REB__", str(REBOUND))
            .replace("__BAD__", ("<br>今天抓不到:" + "、".join(bad)) if bad else "").replace("__FLIP__", flip_html)
            .replace("__ROWS__", json.dumps(rows, ensure_ascii=False)))
    open(os.path.join(ROOT, "theme-watch.html"), "w", encoding="utf-8").write(page)
    print(f"rows={len(rows)} bad={bad} flips={[r['code'] for r in fl]}")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
