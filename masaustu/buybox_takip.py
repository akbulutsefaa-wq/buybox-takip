#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Buybox Takip - RainPoint musluk tipi sulama zamanlayıcıları (Trendyol + Hepsiburada)
--------------------------------------------------------------------
Çalıştır:  python buybox_takip.py
Panel:     http://localhost:8765

- Her N dakikada bir (varsayılan 5) tüm ürünlerin buybox satıcısını ve fiyatını çeker.
- Geçmişi buybox_gecmis.db (SQLite) dosyasına yazar.
- Buybox satıcısı veya fiyatı değişince panelde işaretler, isterseniz
  Windows/Mac bildirimi ve Telegram mesajı gönderir.
- Ürün ekleme/çıkarma, ayarlar ve CSV dışa aktarma panelden yapılır.
"""

import json
import os
import random
import re
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# .exe olarak çalışırken ayar ve geçmiş dosyaları exe'nin yanında durur
BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "ayarlar.json")
DB_PATH = os.path.join(BASE, "buybox_gecmis_v2.db")
PORT = 8765

DEFAULT_CONFIG = {
    "aralik_dakika": 5,
    "benim_magazam": "",          # örn: "Suakademi Nak Mak Plas" -> buybox kaybında uyarı
    "masaustu_bildirim": True,
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "urunler": [
        "https://www.trendyol.com/rainpoint/bahce-sulama-zamanlayicisi-musluk-tipi-pilli-elektronik-dijital-zamanlayici-yuksek-kalite-p-953775524",
        "https://www.trendyol.com/rainpoint/bahce-sulama-zamanlayicisi-1-cikisli-musluk-tipi-pilli-elektronik-dijital-zamanlayici-p-1163822641",
        "https://www.trendyol.com/rainpoint/bahce-sulama-zamanlayicisi-musluk-tipi-pilli-elektronik-analog-zamanlayici-yuksek-kalite-p-1138196356",
        "https://www.trendyol.com/rainpoint/2-cikisli-akilli-sulama-zamanlayici-bahce-musluk-timer-ip65-su-gecirmez-otomatik-sulama-p-1124078727",
        "https://www.trendyol.com/rainpoint/4-cikisli-akilli-sulama-zamanlayici-itv447-bahce-musluk-timer-ip65-su-gecirmez-otomatik-sulama-p-1124148011",
        "https://www.trendyol.com/rainpoint/itv105-mini-dijital-1-cikisli-hortum-su-zamanlayicisi-p-1098445408",
        "https://www.trendyol.com/rainpoint/itv305-mini-dijital-3-cikisli-hortum-su-zamanlayicisi-p-1100204874",
    ],
}

HB_URLS = [
    "https://www.hepsiburada.com/bahce-sulama-zamanlayicisi-musluk-tipi-pilli-elektronik-dijital-zamanlayici-yuksek-kalite-pm-HBC00009B0W4B",
    "https://www.hepsiburada.com/bahce-sulama-zamanlayicisi-musluk-tipi-pilli-elektronik-analog-zamanlayici-yuksek-kalite-pm-HBC0000F2EAWT",
    "https://www.hepsiburada.com/rainpoint-2-cikisli-akilli-sulama-zamanlayici-bahce-musluk-timer-ip65-su-gecirmez-otomatik-sulama-pm-HBC0000E5WQCT",
    "https://www.hepsiburada.com/itv105-mini-dijital-1-cikisli-hortum-su-zamanlayicisi-pm-HBC0000CZSNXP",
    "https://www.hepsiburada.com/itv205-mini-dijital-2-cikisli-hortum-su-zamanlayicisi-pm-HBC0000CZSL0N",
    "https://www.hepsiburada.com/rainpoint-itv305-mini-dijital-3-cikisli-hortum-su-zamanlayicisi-pm-HBC0000ODWECZ",
    "https://www.hepsiburada.com/itv405-mini-dijital-4-cikisli-hortum-su-zamanlayicisi-pm-HBC0000CZSGW0",
    "https://www.hepsiburada.com/htv213frf-mini-dijital-2-cikisli-wifi-li-kablosuz-hortum-su-zamanlayicisi-ve-mini-bux-hub-pm-HBC0000CZSW2B",
    "https://www.hepsiburada.com/htv107b-mini-dijital-1-cikisli-bluetooth-lu-kablosuz-hortum-su-zamanlayicisi-pm-HBC0000CZS6AK",
]
DEFAULT_CONFIG["urunler"] = DEFAULT_CONFIG["urunler"] + HB_URLS

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
}

lock = threading.Lock()
state = {"son_tarama": None, "sonraki_tarama": None, "taraniyor": False, "hata": None}
wake = threading.Event()


# ---------------------------------------------------------------- ayarlar
def load_config():
    if not os.path.exists(CONFIG_PATH):
        save_config(DEFAULT_CONFIG)
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, v)
    if not cfg.get("hb_eklendi"):   # eski sürümden gelen ayarlara Hepsiburada ürünlerini bir kez ekle
        keys = {url_id(u) for u in cfg["urunler"]}
        cfg["urunler"] += [u for u in HB_URLS if url_id(u) not in keys]
        cfg["hb_eklendi"] = True
        save_config(cfg)
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- veritabanı
def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS olcum(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            zaman TEXT, urun_id TEXT, url TEXT, ad TEXT, kod TEXT,
            satici TEXT, fiyat REAL, liste_fiyat REAL, stok INTEGER,
            diger_saticilar TEXT, hata TEXT)""")
        con.execute("CREATE INDEX IF NOT EXISTS ix_urun ON olcum(urun_id, zaman)")
        con.execute("""CREATE TABLE IF NOT EXISTS olay(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            zaman TEXT, urun_id TEXT, ad TEXT, mesaj TEXT)""")


# ---------------------------------------------------------------- çekme
def http_get(url):
    try:  # curl_cffi varsa gerçek Chrome gibi bağlanır (Cloudflare engeline karşı)
        from curl_cffi import requests as creq
        r = creq.get(url, headers=HEADERS, impersonate="chrome", timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        return r.text
    except ImportError:
        pass
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


PROPS_KEY = 'window["__envoy__SHARED_PROPS"]='


def _price(p):
    if not p:
        return None
    for k in ("discountedPrice", "sellingPrice"):
        v = (p.get(k) or {}).get("value")
        if v is not None:
            return float(v)
    return None


def parse_product(html):
    i = html.find(PROPS_KEY)
    if i < 0:
        raise RuntimeError("Ürün verisi sayfada bulunamadı (Trendyol yapıyı değiştirmiş ya da engellemiş olabilir)")
    obj, _ = json.JSONDecoder().raw_decode(html[i + len(PROPS_KEY):].lstrip())
    p = obj["product"]
    ml = p.get("merchantListing") or {}
    wv = ml.get("winnerVariant") or {}
    price = wv.get("price") or {}
    others = []
    for m in ml.get("otherMerchants") or []:
        mp = m.get("price") or ((m.get("variants") or [{}])[0].get("price"))
        others.append({"satici": m.get("name"), "fiyat": _price(mp),
                       "puan": (m.get("sellerScore") or {}).get("value")})
    others.sort(key=lambda x: (x["fiyat"] is None, x["fiyat"] or 0))
    return {
        "urun_id": p.get("id"),
        "ad": p.get("name"),
        "kod": p.get("productCode"),
        "satici": (ml.get("merchant") or {}).get("name"),
        "fiyat": _price(price),
        "liste_fiyat": (price.get("originalPrice") or {}).get("value"),
        "stok": 1 if (wv.get("inStock", p.get("inStock"))) else 0,
        "diger": others,
    }


def url_id(url):
    """Ürün anahtarı: 'ty:953775524' ya da 'hb:HBC00009B0W4B'."""
    u = url.split("?")[0]
    m = re.search(r"trendyol\.com/.*-p-(\d+)", u)
    if m:
        return "ty:" + m.group(1)
    m = re.search(r"hepsiburada\.com/.*-pm?-([A-Za-z0-9]+)$", u)
    if m:
        return "hb:" + m.group(1).upper()
    return None


def site_of(key):
    return "Hepsiburada" if key and key.startswith("hb:") else "Trendyol"


def parse_hb(html):
    m = re.search(r'<script[^>]*id="reduxStore"[^>]*>([\s\S]*?)</script>', html)
    if not m:
        raise RuntimeError("Hepsiburada ürün verisi sayfada bulunamadı (site engellemiş ya da yapıyı değiştirmiş olabilir)")
    p = json.loads(m.group(1))["productState"]["product"]
    pr = p.get("prices") or []
    others = []
    for l in p.get("listings") or []:
        lp = l.get("prices") or []
        others.append({"satici": l.get("merchantName"), "fiyat": float(lp[0]["value"]) if lp else None})
    others.sort(key=lambda x: (x["fiyat"] is None, x["fiyat"] or 0))
    return {
        "ad": p.get("name"), "kod": p.get("sku"), "satici": p.get("merchantName"),
        "fiyat": float(pr[0]["value"]) if pr else None, "liste_fiyat": None,
        "stok": 1 if p.get("isInStock", True) else 0, "diger": others,
    }


# ---------------------------------------------------------------- bildirim
def notify(title, msg, cfg):
    if cfg.get("masaustu_bildirim"):
        try:
            if sys.platform.startswith("win"):
                ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null;"
                      "$t=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                      "$x=$t.GetElementsByTagName('text');"
                      f"$x.Item(0).AppendChild($t.CreateTextNode('{title.replace(chr(39), '')}'))>$null;"
                      f"$x.Item(1).AppendChild($t.CreateTextNode('{msg.replace(chr(39), '')}'))>$null;"
                      "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Buybox Takip').Show([Windows.UI.Notifications.ToastNotification]::new($t))")
                import subprocess
                subprocess.Popen(["powershell", "-NoProfile", "-Command", ps],
                                 creationflags=0x08000000)
            elif sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["osascript", "-e",
                                  f'display notification {json.dumps(msg)} with title {json.dumps(title)}'])
        except Exception:
            pass
    tok, chat = cfg.get("telegram_bot_token"), cfg.get("telegram_chat_id")
    if tok and chat:
        try:
            data = urllib.parse.urlencode({"chat_id": chat, "text": f"{title}\n{msg}"}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data, timeout=15)
        except Exception:
            pass


# ---------------------------------------------------------------- tarama
def last_ok(con, uid):
    return con.execute("SELECT * FROM olcum WHERE urun_id=? AND hata IS NULL ORDER BY id DESC LIMIT 1",
                       (uid,)).fetchone()


def fmt(v):
    return "-" if v is None else f"{v:,.2f} TL".replace(",", "X").replace(".", ",").replace("X", ".")


def scan_once():
    cfg = load_config()
    state["taraniyor"] = True
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        for n, url in enumerate(cfg["urunler"]):
            if n:
                time.sleep(random.uniform(2, 5))  # siteyi yormamak için
            uid = url_id(url)
            if not uid:
                continue
            try:
                html = http_get(url)
                d = parse_hb(html) if uid and uid.startswith("hb:") else parse_product(html)
                d["urun_id"] = uid
                err = None
            except Exception as e:
                d, err = None, str(e)[:300]
            with lock, db() as con:
                if d is None:
                    con.execute("INSERT INTO olcum(zaman,urun_id,url,hata) VALUES(?,?,?,?)", (now, uid, url, err))
                    continue
                prev = last_ok(con, d["urun_id"])
                con.execute("""INSERT INTO olcum(zaman,urun_id,url,ad,kod,satici,fiyat,liste_fiyat,stok,diger_saticilar)
                               VALUES(?,?,?,?,?,?,?,?,?,?)""",
                            (now, d["urun_id"], url, d["ad"], d["kod"], d["satici"], d["fiyat"],
                             d["liste_fiyat"], d["stok"], json.dumps(d["diger"], ensure_ascii=False)))
                msgs = []
                if prev:
                    if prev["satici"] != d["satici"]:
                        msgs.append(f"Buybox el değiştirdi: {prev['satici']} → {d['satici']} ({fmt(d['fiyat'])})")
                    elif prev["fiyat"] != d["fiyat"]:
                        msgs.append(f"Buybox fiyatı {fmt(prev['fiyat'])} → {fmt(d['fiyat'])} ({d['satici']})")
                    mine = cfg.get("benim_magazam", "").strip().lower()
                    if mine and prev["satici"] and prev["satici"].lower() == mine and (d["satici"] or "").lower() != mine:
                        msgs.append("⚠ Buybox'ı kaybettiniz!")
                for m in msgs:
                    con.execute("INSERT INTO olay(zaman,urun_id,ad,mesaj) VALUES(?,?,?,?)", (now, d["urun_id"], d["ad"], m))
            if d and msgs:
                notify(f"{site_of(uid)}: {(d['ad'] or '')[:40]}", " | ".join(msgs), cfg)
        state["hata"] = None
    except Exception:
        state["hata"] = traceback.format_exc()[-500:]
    finally:
        state["taraniyor"] = False
        state["son_tarama"] = now


def scheduler():
    while True:
        scan_once()
        mins = max(1, float(load_config().get("aralik_dakika", 5)))
        wait = mins * 60 + random.uniform(-15, 15)
        state["sonraki_tarama"] = datetime.fromtimestamp(time.time() + wait).strftime("%H:%M:%S")
        wake.wait(wait)
        wake.clear()


# ---------------------------------------------------------------- panel verisi
def dashboard_data():
    cfg = load_config()
    rows = []
    with db() as con:
        for url in cfg["urunler"]:
            uid = url_id(url)
            last = con.execute("SELECT * FROM olcum WHERE urun_id=? ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
            ok = last_ok(con, uid)
            hist = con.execute("""SELECT zaman, fiyat, satici FROM olcum WHERE urun_id=? AND hata IS NULL
                                  ORDER BY id DESC LIMIT 300""", (uid,)).fetchall()[::-1]
            change = con.execute("SELECT zaman, mesaj FROM olay WHERE urun_id=? ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
            prices = [h["fiyat"] for h in hist if h["fiyat"] is not None]
            rows.append({
                "url": url, "urun_id": uid, "site": site_of(uid),
                "ad": ok["ad"] if ok else None, "kod": ok["kod"] if ok else None,
                "satici": ok["satici"] if ok else None, "fiyat": ok["fiyat"] if ok else None,
                "liste_fiyat": ok["liste_fiyat"] if ok else None,
                "stok": ok["stok"] if ok else None,
                "diger": json.loads(ok["diger_saticilar"]) if ok and ok["diger_saticilar"] else [],
                "zaman": ok["zaman"] if ok else None,
                "hata": last["hata"] if last else None,
                "min": min(prices) if prices else None, "max": max(prices) if prices else None,
                "gecmis": [[h["zaman"], h["fiyat"], h["satici"]] for h in hist],
                "son_degisim": dict(change) if change else None,
            })
        events = [dict(r) for r in con.execute("SELECT zaman, ad, mesaj FROM olay ORDER BY id DESC LIMIT 50")]
    safe_cfg = {k: v for k, v in cfg.items() if k != "urunler"}
    return {"urunler": rows, "olaylar": events, "durum": state, "ayarlar": safe_cfg}


def export_csv():
    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["zaman", "site", "urun_id", "kod", "ad", "buybox_satici", "buybox_fiyat", "liste_fiyat", "stok", "diger_saticilar", "hata"])
    with db() as con:
        for r in con.execute("SELECT * FROM olcum ORDER BY id"):
            diger = ""
            if r["diger_saticilar"]:
                diger = " | ".join(f"{o['satici']}: {o['fiyat']}" for o in json.loads(r["diger_saticilar"]))
            w.writerow([r["zaman"], site_of(r["urun_id"]), r["urun_id"], r["kod"], r["ad"], r["satici"],
                        str(r["fiyat"]).replace(".", ",") if r["fiyat"] is not None else "",
                        r["liste_fiyat"], r["stok"], diger, r["hata"] or ""])
    return "﻿" + buf.getvalue()


# ---------------------------------------------------------------- web sunucu
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype="application/json; charset=utf-8", code=200, extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            self.send(PAGE, "text/html; charset=utf-8")
        elif path == "/api/veri":
            self.send(json.dumps(dashboard_data(), ensure_ascii=False))
        elif path == "/api/csv":
            self.send(export_csv(), "text/csv; charset=utf-8",
                      extra={"Content-Disposition": "attachment; filename=buybox_gecmis.csv"})
        else:
            self.send("{}", code=404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        path = urllib.parse.urlparse(self.path).path
        cfg = load_config()
        if path == "/api/ekle":
            url = body.get("url", "").strip().split("?")[0]
            if not url_id(url):
                return self.send(json.dumps({"hata": "Geçerli bir Trendyol (…-p-123456) ya da Hepsiburada (…-pm-HBC…) ürün linki girin"}), code=400)
            if url_id(url) not in [url_id(u) for u in cfg["urunler"]]:
                cfg["urunler"].append(url)
                save_config(cfg)
            wake.set()
        elif path == "/api/sil":
            uid = body.get("urun_id")
            cfg["urunler"] = [u for u in cfg["urunler"] if url_id(u) != uid]
            save_config(cfg)
        elif path == "/api/ayar":
            for k in ("aralik_dakika", "benim_magazam", "masaustu_bildirim", "telegram_bot_token", "telegram_chat_id"):
                if k in body:
                    cfg[k] = body[k]
            cfg["aralik_dakika"] = max(1, float(cfg.get("aralik_dakika") or 5))
            save_config(cfg)
            wake.set()
        elif path == "/api/tara":
            if not state["taraniyor"]:
                wake.set()
        elif path == "/api/test_bildirim":
            notify("Buybox Takip", "Test bildirimi çalışıyor ✓", cfg)
        self.send(json.dumps({"ok": True}))


PAGE = r"""<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>RainPoint Buybox Takip</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2230;--mut:#6b7385;--line:#e5e8ee;--acc:#f27a1a;--up:#c0392b;--down:#1e8e4e}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
header{background:#fff;border-bottom:1px solid var(--line);padding:14px 22px;display:flex;gap:16px;align-items:center;flex-wrap:wrap;position:sticky;top:0;z-index:2}
h1{font-size:17px;margin:0}h1 span{color:var(--acc)}
.st{color:var(--mut);font-size:13px}.sp{flex:1}
button,.btn{background:var(--ink);color:#fff;border:0;border-radius:7px;padding:7px 13px;font:inherit;cursor:pointer;text-decoration:none}
button.sec,.btn.sec{background:#fff;color:var(--ink);border:1px solid var(--line)}
main{padding:20px 22px;max-width:1400px;margin:auto}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{padding:10px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{font-size:12px;color:var(--mut);font-weight:600;background:#fafbfc}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.price{font-size:16px;font-weight:700}.mine{background:#fff4ea}
.tag{display:inline-block;padding:1px 7px;border-radius:9px;font-size:11.5px;background:#eef0f4;margin:1px 2px 1px 0;white-space:nowrap}
.tag.me{background:var(--acc);color:#fff}.err{color:var(--up);font-size:12px}
.new{animation:fl 2.5s}@keyframes fl{0%{background:#fff1c2}100%{background:transparent}}
a{color:inherit}.nm a{text-decoration:none;font-weight:600}.nm a:hover{text-decoration:underline}
.small{font-size:12px;color:var(--mut)}.x{background:none;color:var(--mut);padding:2px 6px}.x:hover{color:var(--up)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card h3{margin:0 0 10px;font-size:14px}
.ev{padding:6px 0;border-bottom:1px dashed var(--line);font-size:13px}.ev:last-child{border:0}
label{display:block;margin:8px 0 3px;font-size:12px;color:var(--mut)}
input[type=text],input[type=number]{width:100%;padding:7px 9px;border:1px solid var(--line);border-radius:7px;font:inherit}
.row{display:flex;gap:8px}.row input{flex:1}
svg.sl{display:block}
.site{display:inline-block;font-size:11px;font-weight:700;padding:1px 7px;border-radius:5px;margin-right:6px;color:#fff;vertical-align:1px}
.site.ty{background:#f27a1a}.site.hb{background:#ff6000}
.flt{display:flex;gap:6px;margin-bottom:12px}.flt button{background:#fff;color:var(--mut);border:1px solid var(--line)}.flt button.on{background:var(--ink);color:#fff}
@media(max-width:900px){.grid{grid-template-columns:1fr}.hide-m{display:none}}
</style></head><body>
<header><h1><span>●</span> RainPoint Buybox Takip <small style="font-weight:400;color:#6b7385">Trendyol + Hepsiburada</small></h1><div class="st" id="st">yükleniyor…</div><div class="sp"></div>
<button onclick="post('/api/tara')">Şimdi tara</button><a class="btn sec" href="/api/csv">CSV indir</a></header>
<main>
<div class="flt"><button class="on" data-f="">Tümü</button><button data-f="Trendyol">Trendyol</button><button data-f="Hepsiburada">Hepsiburada</button></div>
<table><thead><tr><th>Ürün</th><th>Buybox satıcısı</th><th class="num">Buybox fiyatı</th><th class="num hide-m">En yakın rakip</th>
<th class="hide-m">Diğer satıcılar</th><th class="hide-m">Fiyat geçmişi</th><th class="num hide-m">Min / Maks</th><th></th></tr></thead>
<tbody id="tb"></tbody></table>
<div class="grid">
<div class="card"><h3>Son değişiklikler</h3><div id="ev" class="small">Henüz değişiklik yok.</div></div>
<div class="card"><h3>Ürün ekle</h3>
<div class="row"><input type="text" id="url" placeholder="Trendyol ya da Hepsiburada ürün linki"><button onclick="ekle()">Ekle</button></div>
<div class="small" id="em"></div>
<h3 style="margin-top:18px">Ayarlar</h3>
<label>Tarama aralığı (dakika)</label><input type="number" id="ar" min="1" step="1">
<label>Benim mağazam (buybox kaybında uyarı + vurgulama)</label><input type="text" id="mm" placeholder="örn. Mağaza adınız">
<label><input type="checkbox" id="mb"> Masaüstü bildirimi</label>
<label>Telegram bot token (isteğe bağlı)</label><input type="text" id="tt">
<label>Telegram chat id</label><input type="text" id="tc">
<div class="row" style="margin-top:10px"><button onclick="kaydet()">Kaydet</button><button class="sec" onclick="post('/api/test_bildirim')">Test bildirimi</button></div>
</div></div>
</main>
<script>
const tl=v=>v==null?'-':v.toLocaleString('tr-TR',{minimumFractionDigits:2,maximumFractionDigits:2})+' TL';
let prev={},filled=false,flt='';
document.querySelectorAll('.flt button').forEach(b=>b.onclick=()=>{flt=b.dataset.f;document.querySelectorAll('.flt button').forEach(x=>x.classList.toggle('on',x===b));load()});
async function post(u,b){const r=await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})});setTimeout(load,800);return r}
function spark(h){const p=h.map(x=>x[1]).filter(x=>x!=null);if(p.length<2)return'<span class="small">veri toplanıyor</span>';
const w=150,hh=34,mn=Math.min(...p),mx=Math.max(...p),r=mx-mn||1;
const pts=p.map((v,i)=>[(i/(p.length-1))*w,hh-3-((v-mn)/r)*(hh-6)]);
return `<svg class="sl" width="${w}" height="${hh}"><polyline fill="none" stroke="#f27a1a" stroke-width="1.6" points="${pts.map(q=>q.join(',')).join(' ')}"/><circle cx="${pts.at(-1)[0]}" cy="${pts.at(-1)[1]}" r="2.5" fill="#f27a1a"/></svg>`}
function esc(s){return(s??'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
async function load(){
 const d=await (await fetch('/api/veri')).json();const me=(d.ayarlar.benim_magazam||'').trim().toLowerCase();
 const s=d.durum;document.getElementById('st').textContent=(s.taraniyor?'Taranıyor… · ':'')+'Son tarama: '+(s.son_tarama||'-')+(s.sonraki_tarama?' · Sonraki: '+s.sonraki_tarama:'');
 document.getElementById('tb').innerHTML=d.urunler.filter(u=>!flt||u.site===flt).map(u=>{
  const key=u.urun_id,sig=u.satici+'|'+u.fiyat,ch=prev[key]&&prev[key]!==sig;prev[key]=sig;
  const rival=u.diger[0];const diff=rival&&rival.fiyat!=null&&u.fiyat!=null?rival.fiyat-u.fiyat:null;
  const isMe=me&&(u.satici||'').toLowerCase()===me;
  return `<tr class="${ch?'new':''} ${isMe?'mine':''}">
  <td class="nm"><span class="site ${u.site==='Hepsiburada'?'hb':'ty'}">${u.site==='Hepsiburada'?'HB':'TY'}</span><a href="${esc(u.url)}" target="_blank">${esc(u.ad||('Ürün '+u.urun_id))}</a><div class="small">${esc(u.kod||'')} ${u.stok===0?'· <b style="color:#c0392b">stok yok</b>':''}</div>
   ${u.son_degisim?`<div class="small">Son değişim: ${esc(u.son_degisim.zaman.slice(5,16))}</div>`:''}${u.hata?`<div class="err">Son deneme hatası: ${esc(u.hata)}</div>`:''}</td>
  <td><span class="tag ${isMe?'me':''}">${esc(u.satici||'-')}</span></td>
  <td class="num"><div class="price">${tl(u.fiyat)}</div>${u.liste_fiyat&&u.liste_fiyat>u.fiyat?`<div class="small"><s>${tl(u.liste_fiyat)}</s></div>`:''}</td>
  <td class="num hide-m">${rival?`${tl(rival.fiyat)}<div class="small">${esc(rival.satici)} · +${tl(diff)}</div>`:'<span class="small">rakip yok</span>'}</td>
  <td class="hide-m">${u.diger.map(o=>`<span class="tag ${me&&(o.satici||'').toLowerCase()===me?'me':''}">${esc(o.satici)}: ${tl(o.fiyat)}</span>`).join('')||'<span class="small">—</span>'}</td>
  <td class="hide-m">${spark(u.gecmis)}</td>
  <td class="num hide-m small">${tl(u.min)}<br>${tl(u.max)}</td>
  <td><button class="x" title="Listeden çıkar" onclick="if(confirm('Bu ürün takipten çıkarılsın mı?'))post('/api/sil',{urun_id:'${key}'})">✕</button></td></tr>`}).join('');
 document.getElementById('ev').innerHTML=d.olaylar.length?d.olaylar.map(e=>`<div class="ev"><span class="small">${esc(e.zaman.slice(5,16))}</span> · <b>${esc((e.ad||'').slice(0,45))}</b><br>${esc(e.mesaj)}</div>`).join(''):'Henüz değişiklik yok.';
 if(!filled){const a=d.ayarlar;ar.value=a.aralik_dakika;mm.value=a.benim_magazam||'';mb.checked=!!a.masaustu_bildirim;tt.value=a.telegram_bot_token||'';tc.value=a.telegram_chat_id||'';filled=true}
}
async function ekle(){const r=await post('/api/ekle',{url:url.value});const j=await r.json();em.textContent=j.hata||'Eklendi, birkaç saniye içinde taranacak.';if(!j.hata)url.value=''}
function kaydet(){post('/api/ayar',{aralik_dakika:+ar.value,benim_magazam:mm.value,masaustu_bildirim:mb.checked,telegram_bot_token:tt.value,telegram_chat_id:tc.value});em.textContent='Ayarlar kaydedildi.'}
load();setInterval(load,15000);
</script></body></html>"""


def main():
    load_config()
    init_db()
    threading.Thread(target=scheduler, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = f"http://localhost:{PORT}"
    print(f"Buybox takip çalışıyor → {url}   (kapatmak için Ctrl+C)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Kapatıldı.")


if __name__ == "__main__":
    main()
