# RainPoint Buybox Takip (Trendyol + Hepsiburada)

Trendyol ve Hepsiburada'daki RainPoint musluk tipi sulama zamanlayıcılarının buybox satıcısını ve fiyatını takip eder.

**Satış hızı** sekmesi, eklenen linkin satış hızını yorumlar: Trendyol'un "3 günde X+ satıldı" bilgisi varsa onu, yoksa son 30/90 günün yorumlarını kullanır. Veriler `hiz` tablosuna günde bir satır kaydedilir.

- `app/` — Android uygulaması → **BuyboxTakip.apk**
- `masaustu/` — Bilgisayar programı → **BuyboxTakip.exe** (Windows) ya da `python masaustu/buybox_takip.py`

Her `main` push'unda GitHub Actions ikisini de derler ve **Releases** sayfasına koyar.
