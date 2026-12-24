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
SURUM = "2.4"
UYARI = ""   # panelde gösterilecek uyarı (ör. eski sürüm hâlâ açık)

DEFAULT_CONFIG = {
    "aralik_dakika": 5,
    "benim_magazam": "",          # örn: "Suakademi Nak Mak Plas" -> buybox kaybında uyarı
    "masaustu_bildirim": True,
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "yorum_katsayi": 20,          # kaç satışa bir yorum geldiği (satış hızı tahmini için)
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
oncelik = []   # yeni eklenen linkler: sıradaki ürün beklenmeden taranır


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
        cols = [c[1] for c in con.execute("PRAGMA table_info(olcum)")]
        if "gorsel" not in cols:
            con.execute("ALTER TABLE olcum ADD COLUMN gorsel TEXT")
        con.execute("""CREATE TABLE IF NOT EXISTS olay(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            zaman TEXT, urun_id TEXT, ad TEXT, mesaj TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS hiz(
            urun_id TEXT, gun TEXT, zaman TEXT, satis3g INTEGER, satis_metin TEXT,
            degerlendirme INTEGER, yorum INTEGER, y30 INTEGER, y90 INTEGER, saticilar TEXT,
            PRIMARY KEY(urun_id, gun))""")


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


# ---------------------------------------------------------------- satış hızı
def sayi(v):
    """Trendyol'un kısalttığı adet: '1,5B+' -> 1500, '250+' -> 250, '2Mn' -> 2000000."""
    m = re.match(r"\s*([\d.,]+)\s*(Mn|M|B)?", str(v or ""), re.I)
    if not m:
        return None
    kat = {"b": 1000, "m": 1000000, "mn": 1000000}.get((m.group(2) or "").lower(), 1)
    try:
        return int(round(float(m.group(1).replace(".", "").replace(",", ".")) * kat))
    except ValueError:
        return None


def ty_hiz(p):
    d = {}
    for liste in (((p.get("socialProofV2") or {}).get("data") or {}).get("socialProofs") or {}).values():
        for x in liste or []:
            if x.get("key") == "orderCountL3D":
                d["satis_metin"], d["satis3g"] = x.get("value"), sayi(x.get("value"))
    rs = p.get("ratingScore") or {}
    d["degerlendirme"], d["yorum"] = rs.get("totalCount"), rs.get("commentCount")
    return d


YORUM_API = ("https://apigw.trendyol.com/discovery-storefront-trproductgw-service/api/review-read/product-reviews/detailed"
             "?contentId={}&page={}&pageSize=20&order=DESC&orderBy=LastModifiedDate&channelId=1"
             "&culture=tr-TR&storefrontId=1&countryCode=TR&language=tr")
GUN_MS = 86400000


def yorum_ozeti(sayfa_getir, simdi_ms, max_sayfa=15):
    """Yeniden eskiye sıralı yorumlardan son 30/90 günün adedini ve satıcı dağılımını çıkarır."""
    y30 = y90 = okunan = 0
    saticilar, en_eski, bitti = {}, simdi_ms, False
    for n in range(max_sayfa):
        liste = sayfa_getir(n)
        if not liste:
            bitti = True
            break
        for r in liste:
            en_eski = min(en_eski, r["lastModifiedAt"])
            if simdi_ms - r["lastModifiedAt"] > 90 * GUN_MS:
                bitti = True
                break
            okunan += 1
            yas = simdi_ms - r["createdAt"]
            if yas <= 90 * GUN_MS:
                y90 += 1
                ad = (r.get("seller") or {}).get("name")
                if ad:
                    saticilar[ad] = saticilar.get(ad, 0) + 1
            if yas <= 30 * GUN_MS:
                y30 += 1
        if bitti:
            break
    if not bitti:      # çok yorumlu ürün: okunan kısım 90 günü kapsamıyor
        gun = max((simdi_ms - en_eski) / GUN_MS, 0.5)
        y90 = None
        if gun < 30:
            y30 = round(okunan / gun * 30)
    ilk = sorted(saticilar.items(), key=lambda x: -x[1])[:5]
    return {"y30": y30, "y90": y90, "saticilar": [{"ad": a, "adet": c} for a, c in ilk]}


def yorumlari_cek(uid):
    def sayfa(n):
        if n:
            time.sleep(0.4)
        j = json.loads(http_get(YORUM_API.format(uid[3:], n)))
        return (j.get("result") or {}).get("reviews") or []
    return yorum_ozeti(sayfa, int(time.time() * 1000))


def hiz_kaydet(con, uid, now, h):
    """Günde ürün başına tek satır; gün içindeki yeni okuma eskisini günceller, boş değer eskisini silmez."""
    con.execute("INSERT OR IGNORE INTO hiz(urun_id, gun) VALUES(?,?)", (uid, now[:10]))
    con.execute("""UPDATE hiz SET zaman=?, satis3g=?, satis_metin=?, degerlendirme=COALESCE(?,degerlendirme),
                   yorum=COALESCE(?,yorum) WHERE urun_id=? AND gun=?""",
                (now, h.get("satis3g"), h.get("satis_metin"), h.get("degerlendirme"), h.get("yorum"), uid, now[:10]))
    if h.get("y30") is not None:
        con.execute("UPDATE hiz SET y30=?, y90=?, saticilar=? WHERE urun_id=? AND gun=?",
                    (h["y30"], h["y90"], json.dumps(h["saticilar"], ensure_ascii=False), uid, now[:10]))


def yorum_gerekli(uid, now):
    """Yorum tarihleri günde bir kez okunur."""
    if not uid.startswith("ty:"):
        return False
    with db() as con:
        r = con.execute("SELECT y30 FROM hiz WHERE urun_id=? AND gun=?", (uid, now[:10])).fetchone()
    return not r or r["y30"] is None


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
    gorsel = None
    for g in p.get("images") or []:
        if not g or "placeholder" in g:
            continue
        if g.startswith("/"):
            g = "https://cdn.dsmcdn.com" + g
        if "cdn.dsmcdn.com/" in g and "/mnresize/" not in g:
            g = g.replace("cdn.dsmcdn.com/", "cdn.dsmcdn.com/mnresize/300/300/", 1)
        gorsel = g
        break
    return {
        "gorsel": gorsel,
        "urun_id": p.get("id"),
        "ad": p.get("name"),
        "kod": p.get("productCode"),
        "satici": (ml.get("merchant") or {}).get("name"),
        "fiyat": _price(price),
        "liste_fiyat": (price.get("originalPrice") or {}).get("value"),
        "stok": 1 if (wv.get("inStock", p.get("inStock"))) else 0,
        "diger": others,
        "hiz": ty_hiz(p),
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
        "gorsel": ((p.get("media") or [{}])[0].get("url") or "").replace("{size}", "300") or None,
        "hiz": {"degerlendirme": (p.get("reviews") or {}).get("customerReviewCount")},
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
        with db() as con:   # hiç okunmamış ürünler önce
            okunan = {r[0] for r in con.execute("SELECT DISTINCT urun_id FROM olcum WHERE hata IS NULL")}
        sira = sorted(cfg["urunler"], key=lambda u: url_id(u) in okunan)
        n = 0
        while oncelik or sira:
            url = oncelik.pop(0) if oncelik else sira.pop(0)
            if n:
                time.sleep(random.uniform(2, 5))  # siteyi yormamak için
            n += 1
            uid = url_id(url)
            if not uid:
                continue
            try:
                html = http_get(url)
                d = parse_hb(html) if uid and uid.startswith("hb:") else parse_product(html)
                d["urun_id"] = uid
                err = None
                if yorum_gerekli(uid, now):
                    try:
                        d["hiz"].update(yorumlari_cek(uid))
                    except Exception as e:   # yorumlar okunamasa da buybox takibi sürsün
                        print("Yorumlar okunamadı:", uid, str(e)[:120])
            except Exception as e:
                d, err = None, str(e)[:300]
            with lock, db() as con:
                if d is None:
                    con.execute("INSERT INTO olcum(zaman,urun_id,url,hata) VALUES(?,?,?,?)", (now, uid, url, err))
                    continue
                prev = last_ok(con, d["urun_id"])
                con.execute("""INSERT INTO olcum(zaman,urun_id,url,ad,kod,satici,fiyat,liste_fiyat,stok,diger_saticilar,gorsel)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                            (now, d["urun_id"], url, d["ad"], d["kod"], d["satici"], d["fiyat"],
                             d["liste_fiyat"], d["stok"], json.dumps(d["diger"], ensure_ascii=False), d.get("gorsel")))
                hiz_kaydet(con, uid, now, d["hiz"])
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
    """Telefon uygulamasıyla aynı biçimde veri (ortak panel arayüzü için)."""
    cfg = load_config()
    rows = []
    with db() as con:
        for url in cfg["urunler"]:
            uid = url_id(url)
            if not uid:
                continue
            last = con.execute("SELECT hata FROM olcum WHERE urun_id=? ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
            ok = last_ok(con, uid)
            hist = [h["fiyat"] for h in con.execute(
                "SELECT fiyat FROM olcum WHERE urun_id=? AND hata IS NULL AND fiyat IS NOT NULL ORDER BY id DESC LIMIT 300",
                (uid,)).fetchall()][::-1]
            img = con.execute("SELECT gorsel FROM olcum WHERE urun_id=? AND gorsel IS NOT NULL ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
            change = con.execute("SELECT zaman FROM olay WHERE urun_id=? ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
            row = {"url": url, "urun_id": uid, "site": site_of(uid), "gecmis": hist,
                   "diger": json.loads(ok["diger_saticilar"]) if ok and ok["diger_saticilar"] else [],
                   "hata": last["hata"] if last else None,
                   "gorsel": img["gorsel"] if img else None,
                   "son_degisim": change["zaman"] if change else None}
            if ok:
                row.update(ad=ok["ad"], kod=ok["kod"], satici=ok["satici"], fiyat=ok["fiyat"],
                           liste_fiyat=ok["liste_fiyat"], stok=ok["stok"], zaman=ok["zaman"])
            row["hiz"] = [{**dict(h), "saticilar": json.loads(h["saticilar"] or "[]")} for h in con.execute(
                """SELECT gun,satis3g,satis_metin,degerlendirme,yorum,y30,y90,saticilar FROM hiz
                   WHERE urun_id=? ORDER BY gun DESC LIMIT 90""", (uid,)).fetchall()][::-1]
            if hist:
                row.update(min=min(hist), max=max(hist))
            rows.append(row)
        events = [dict(r) for r in con.execute("SELECT zaman, ad, mesaj FROM olay ORDER BY id DESC LIMIT 50")]
    ay = {"aralik_dakika": cfg.get("aralik_dakika"), "benim_magazam": cfg.get("benim_magazam", ""),
          "bildirim": bool(cfg.get("masaustu_bildirim")), "telegram_bot_token": cfg.get("telegram_bot_token", ""),
          "telegram_chat_id": cfg.get("telegram_chat_id", ""), "tarayici_goster": False,
          "yorum_katsayi": cfg.get("yorum_katsayi") or 20}
    return {"urunler": rows, "olaylar": events, "ayarlar": ay,
            "taraniyor": state["taraniyor"], "son_tarama": state["son_tarama"],
            "surum": SURUM, "uyari": UYARI}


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
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            self.send(panel_html(), "text/html; charset=utf-8")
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
                if state["taraniyor"]:
                    oncelik.append(url)
                else:
                    wake.set()
        elif path == "/api/sil":
            uid = body.get("urun_id")
            cfg["urunler"] = [u for u in cfg["urunler"] if url_id(u) != uid]
            save_config(cfg)
        elif path == "/api/ayar":
            if "bildirim" in body:
                body["masaustu_bildirim"] = bool(body["bildirim"])
            for k in ("aralik_dakika", "benim_magazam", "masaustu_bildirim", "telegram_bot_token", "telegram_chat_id", "yorum_katsayi"):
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
        elif path == "/api/kapat":   # yeni sürüm açılınca eskisini kapatabilsin
            self.send(json.dumps({"ok": True}))
            threading.Thread(target=lambda: (time.sleep(0.5), os._exit(0)), daemon=True).start()
            return
        self.send(json.dumps({"ok": True}))


# Panel, telefon uygulamasıyla aynı arayüzü kullanır (app/src/main/assets/index.html).
# Aradaki "Android" köprüsü burada sunucuya istek atan küçük bir betikle taklit edilir.
SHIM = r"""<script>
document.addEventListener('DOMContentLoaded',()=>document.body.classList.add('desk'));
function _req(m,u,b){const x=new XMLHttpRequest();x.open(m,u,false);if(b!==undefined)x.setRequestHeader('Content-Type','application/json');x.send(b===undefined?null:JSON.stringify(b));return x}
function _later(f){setTimeout(()=>{try{load()}catch(e){}},f||900)}
window.Android={
 data(){return _req('GET','/api/veri').responseText},
 scanNow(){_req('POST','/api/tara',{});_later()},
 add(u){const x=_req('POST','/api/ekle',{url:u});if(x.status!==200){try{return JSON.parse(x.responseText).hata}catch(e){return 'Eklenemedi'}}_later(1500);return ''},
 remove(id){_req('POST','/api/sil',{urun_id:id});_later(200)},
 saveSettings(j){_req('POST','/api/ayar',JSON.parse(j));alert('Ayarlar kaydedildi')},
 testNotify(){_req('POST','/api/test_bildirim',{})},
 open(u){window.open(u,'_blank')},
 exportCsv(){location.href='/api/csv'}
};
</script>"""


def panel_html():
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(getattr(sys, "_MEIPASS", here), "index.html"),
                 os.path.join(here, "index.html"),
                 os.path.join(here, "..", "app", "src", "main", "assets", "index.html")):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                html = f.read()
            return html.replace("<script>", SHIM + "\n<script>", 1)
    return "<h1>Panel dosyası (index.html) bulunamadı</h1>"


def start_server():
    """8765'i dener; doluysa (eski sürüm açık) önce kapatmayı dener, olmazsa boş bir porta geçer."""
    global UYARI
    try:
        return ThreadingHTTPServer(("127.0.0.1", PORT), H), PORT
    except OSError:
        pass
    try:   # 2.3 ve sonrası sürümler bu istekle kendini kapatır
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/kapat", data=b"{}", method="POST")
        urllib.request.urlopen(req, timeout=3)
        for _ in range(10):
            time.sleep(0.5)
            try:
                return ThreadingHTTPServer(("127.0.0.1", PORT), H), PORT
            except OSError:
                pass
    except Exception:
        pass
    for port in range(PORT + 1, PORT + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), H)
            UYARI = ("Programın eski bir sürümü hâlâ açık ve aynı anda tarama yapıyor. "
                     "Görev çubuğundaki eski siyah pencereyi (ya da Baslat.bat penceresini) kapatın.")
            print("UYARI: " + UYARI)
            return srv, port
        except OSError:
            continue
    raise SystemExit("Boş port bulunamadı. Açık olan Buybox Takip pencerelerini kapatıp tekrar deneyin.")


def main():
    load_config()
    init_db()
    srv, port = start_server()
    threading.Thread(target=scheduler, daemon=True).start()
    url = f"http://localhost:{port}"
    print(f"Buybox Takip {SURUM} çalışıyor → {url}")
    print("Bu pencere açık kaldığı sürece takip devam eder. Kapatmak için pencereyi kapatın.")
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
