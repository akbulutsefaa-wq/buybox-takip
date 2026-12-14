package com.rainpoint.buybox;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.Random;

/** Trendyol sayfalarını çeker, buybox'ı okur, değişiklikleri kaydeder ve bildirir. */
public class Scanner {

    static final String KEY = "window[\"__envoy__SHARED_PROPS\"]=";
    static final String UA = "Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 " +
            "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";

    static volatile boolean running = false;
    static volatile String lastScan = null;

    static String now() { return new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(new Date()); }

    // ---------------------------------------------------------- HTTP
    static String httpGet(String u) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(u).openConnection();
        c.setConnectTimeout(20000);
        c.setReadTimeout(30000);
        c.setInstanceFollowRedirects(true);
        c.setRequestProperty("User-Agent", UA);
        c.setRequestProperty("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8");
        c.setRequestProperty("Accept-Language", "tr-TR,tr;q=0.9,en;q=0.8");
        int code = c.getResponseCode();
        if (code != 200) throw new Exception("HTTP " + code);
        try (InputStream in = c.getInputStream()) {
            ByteArrayOutputStream bo = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
            return bo.toString("UTF-8");
        } finally {
            c.disconnect();
        }
    }

    // ---------------------------------------------------------- ayrıştırma
    static Double price(JSONObject p) {
        if (p == null) return null;
        for (String k : new String[]{"discountedPrice", "sellingPrice"}) {
            JSONObject o = p.optJSONObject(k);
            if (o != null && o.has("value") && !o.isNull("value")) return o.optDouble("value");
        }
        return null;
    }

    static class Result {
        String id, gorsel; String ad, kod, satici; Double fiyat, liste; boolean stok; JSONArray diger;
    }

    static Result parse(String html) throws Exception {
        int i = html.indexOf(KEY);
        if (i < 0) throw new Exception("Ürün verisi sayfada yok (Trendyol engellemiş ya da yapıyı değiştirmiş olabilir)");
        int end = html.indexOf("</script>", i);
        String s = html.substring(i + KEY.length(), end < 0 ? html.length() : end).trim();
        if (s.endsWith(";")) s = s.substring(0, s.length() - 1);
        return parseProps(s);
    }

    static Result parseProps(String json) throws Exception {
        JSONObject p = new JSONObject(json).getJSONObject("product");
        JSONObject ml = p.optJSONObject("merchantListing");
        if (ml == null) ml = new JSONObject();
        JSONObject wv = ml.optJSONObject("winnerVariant");
        if (wv == null) wv = new JSONObject();
        JSONObject pr = wv.optJSONObject("price");

        Result r = new Result();
        r.id = "ty:" + p.optLong("id");
        JSONArray imgs = p.optJSONArray("images");
        if (imgs != null) for (int k = 0; k < imgs.length() && r.gorsel == null; k++) {
            String g = imgs.optString(k, "");
            if (g.isEmpty() || g.contains("placeholder")) continue;
            if (g.startsWith("/")) g = "https://cdn.dsmcdn.com" + g;
            if (g.contains("cdn.dsmcdn.com/") && !g.contains("/mnresize/"))
                g = g.replace("cdn.dsmcdn.com/", "cdn.dsmcdn.com/mnresize/300/300/");
            r.gorsel = g;
        }
        r.ad = p.optString("name", null);
        r.kod = p.optString("productCode", "");
        JSONObject m = ml.optJSONObject("merchant");
        r.satici = m != null ? m.optString("name", null) : null;
        r.fiyat = price(pr);
        JSONObject op = pr != null ? pr.optJSONObject("originalPrice") : null;
        r.liste = op != null && op.has("value") ? op.optDouble("value") : null;
        r.stok = wv.optBoolean("inStock", p.optBoolean("inStock", true));

        List<JSONObject> others = new ArrayList<>();
        JSONArray om = ml.optJSONArray("otherMerchants");
        if (om != null) for (int k = 0; k < om.length(); k++) {
            JSONObject o = om.getJSONObject(k);
            JSONObject mp = o.optJSONObject("price");
            if (mp == null) {
                JSONArray vs = o.optJSONArray("variants");
                if (vs != null && vs.length() > 0) mp = vs.getJSONObject(0).optJSONObject("price");
            }
            JSONObject x = new JSONObject();
            x.put("satici", o.optString("name"));
            Double f = price(mp);
            x.put("fiyat", f == null ? JSONObject.NULL : f);
            others.add(x);
        }
        Collections.sort(others, (a, b) -> Double.compare(a.optDouble("fiyat", 1e12), b.optDouble("fiyat", 1e12)));
        r.diger = new JSONArray(others);
        return r;
    }

    /** Hepsiburada: sayfadaki reduxStore içinden gelen ürün nesnesi. */
    static Result parseHb(String json) throws Exception {
        JSONObject p = new JSONObject(json).getJSONObject("product");
        Result r = new Result();
        r.id = "hb:" + p.optString("productId");
        JSONArray md = p.optJSONArray("media");
        if (md != null && md.length() > 0) r.gorsel = md.getJSONObject(0).optString("url", "").replace("{size}", "300");
        r.ad = p.optString("name", null);
        r.kod = p.optString("sku", "");
        r.satici = p.optString("merchantName", null);
        JSONArray pr = p.optJSONArray("prices");
        r.fiyat = pr != null && pr.length() > 0 ? pr.getJSONObject(0).optDouble("value") : null;
        r.liste = null;
        r.stok = p.optBoolean("isInStock", true);
        List<JSONObject> others = new ArrayList<>();
        JSONArray ls = p.optJSONArray("listings");
        if (ls != null) for (int k = 0; k < ls.length(); k++) {
            JSONObject l = ls.getJSONObject(k);
            JSONArray lp = l.optJSONArray("prices");
            JSONObject x = new JSONObject();
            x.put("satici", l.optString("merchantName"));
            x.put("fiyat", lp != null && lp.length() > 0 ? lp.getJSONObject(0).optDouble("value") : JSONObject.NULL);
            others.add(x);
        }
        Collections.sort(others, (a, b) -> Double.compare(a.optDouble("fiyat", 1e12), b.optDouble("fiyat", 1e12)));
        r.diger = new JSONArray(others);
        return r;
    }

    static Result parseHbHtml(String html) throws Exception {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("<script[^>]*id=\"reduxStore\"[^>]*>([\\s\\S]*?)</script>").matcher(html);
        if (!m.find()) throw new Exception("Hepsiburada ürün verisi sayfada yok");
        JSONObject p = new JSONObject(m.group(1)).getJSONObject("productState").getJSONObject("product");
        return parseHb(new JSONObject().put("product", p).toString());
    }

    static String site(String key) { return key != null && key.startsWith("hb:") ? "Hepsiburada" : "Trendyol"; }

    // ---------------------------------------------------------- tarama
    static synchronized void scan(Context ctx) {
        running = true;
        String t = now();
        SQLiteDatabase db = Store.get(ctx).getWritableDatabase();
        String mine = Store.myStore(ctx).toLowerCase(Locale.ROOT);
        Random rnd = new Random();
        WebFetcher wf = new WebFetcher(ctx);
        boolean webOk;
        try { wf.open(); webOk = true; } catch (Exception e) { webOk = false; }
        try {
            List<String> urls = Store.urls(ctx);
            for (int n = 0; n < urls.size(); n++) {
                String url = urls.get(n);
                if (n > 0) try { Thread.sleep(1500 + rnd.nextInt(2000)); } catch (InterruptedException ignored) { }
                String uid = Store.key(url);
                if (uid == null) continue;
                boolean hb = uid.startsWith("hb:");
                Result r;
                try {
                    if (webOk) {
                        String j = wf.fetchProps(url, uid);
                        r = hb ? parseHb(j) : parseProps(j);
                    } else {
                        String h = httpGet(url);
                        r = hb ? parseHbHtml(h) : parse(h);
                    }
                    r.id = uid;   // geçmiş, linkteki anahtarla tutulur
                } catch (Exception e) {
                    ContentValues cv = new ContentValues();
                    cv.put("zaman", t); cv.put("urun_id", uid); cv.put("url", url);
                    String msg = e.getMessage() == null ? e.toString() : e.getMessage();
                    cv.put("hata", msg.length() > 300 ? msg.substring(0, 300) : msg);
                    db.insert("olcum", null, cv);
                    continue;
                }
                String prevSeller = null; Double prevPrice = null; boolean hasPrev = false;
                try (Cursor c = db.rawQuery("SELECT satici, fiyat FROM olcum WHERE urun_id=? AND hata IS NULL ORDER BY id DESC LIMIT 1",
                        new String[]{r.id})) {
                    if (c.moveToFirst()) {
                        hasPrev = true;
                        prevSeller = c.getString(0);
                        prevPrice = c.isNull(1) ? null : c.getDouble(1);
                    }
                }
                ContentValues cv = new ContentValues();
                cv.put("zaman", t); cv.put("urun_id", r.id); cv.put("url", url); cv.put("ad", r.ad); cv.put("kod", r.kod);
                cv.put("satici", r.satici); cv.put("fiyat", r.fiyat); cv.put("liste_fiyat", r.liste);
                cv.put("stok", r.stok ? 1 : 0); cv.put("diger_saticilar", r.diger.toString()); cv.put("gorsel", r.gorsel);
                db.insert("olcum", null, cv);

                List<String> msgs = new ArrayList<>();
                if (hasPrev) {
                    if (!eq(prevSeller, r.satici)) {
                        msgs.add("Buybox el değiştirdi: " + prevSeller + " → " + r.satici + " (" + tl(r.fiyat) + ")");
                    } else if (!eqD(prevPrice, r.fiyat)) {
                        msgs.add("Buybox fiyatı " + tl(prevPrice) + " → " + tl(r.fiyat) + " (" + r.satici + ")");
                    }
                    if (!mine.isEmpty() && prevSeller != null && prevSeller.toLowerCase(Locale.ROOT).equals(mine)
                            && (r.satici == null || !r.satici.toLowerCase(Locale.ROOT).equals(mine))) {
                        msgs.add("⚠ Buybox'ı kaybettiniz!");
                    }
                }
                for (String m : msgs) {
                    ContentValues ev = new ContentValues();
                    ev.put("zaman", t); ev.put("urun_id", r.id); ev.put("ad", r.ad); ev.put("mesaj", m);
                    db.insert("olay", null, ev);
                }
                if (!msgs.isEmpty()) {
                    String title = site(r.id) + ": " + (r.ad != null && r.ad.length() > 40 ? r.ad.substring(0, 40) + "…" : r.ad);
                    notify(ctx, Math.abs(r.id.hashCode() % 100000), title, String.join("\n", msgs));
                }
            }
        } finally {
            wf.close();
            lastScan = t;
            Store.prefs(ctx).edit().putString("son_tarama", t).apply();
            running = false;
        }
    }

    static boolean eq(String a, String b) { return a == null ? b == null : a.equals(b); }
    static boolean eqD(Double a, Double b) { return a == null ? b == null : (b != null && Math.abs(a - b) < 0.001); }

    static String tl(Double v) {
        if (v == null) return "-";
        return String.format(new Locale("tr", "TR"), "%,.2f TL", v);
    }

    // ---------------------------------------------------------- bildirim
    static void ensureChannel(Context c) {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager nm = c.getSystemService(NotificationManager.class);
            NotificationChannel ch = new NotificationChannel("buybox", "Buybox değişiklikleri", NotificationManager.IMPORTANCE_HIGH);
            nm.createNotificationChannel(ch);
        }
    }

    static void notify(Context c, int id, String title, String msg) {
        if (Store.notifyOn(c)) {
            try {
                ensureChannel(c);
                Intent i = new Intent(c, MainActivity.class);
                PendingIntent pi = PendingIntent.getActivity(c, 0, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
                Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(c, "buybox") : new Notification.Builder(c);
                b.setSmallIcon(R.drawable.ic_stat).setContentTitle(title).setContentText(msg)
                        .setStyle(new Notification.BigTextStyle().bigText(msg))
                        .setAutoCancel(true).setContentIntent(pi);
                c.getSystemService(NotificationManager.class).notify(id, b.build());
            } catch (Exception ignored) { }
        }
        String tok = Store.tgToken(c), chat = Store.tgChat(c);
        if (!tok.isEmpty() && !chat.isEmpty()) {
            try {
                HttpURLConnection h = (HttpURLConnection) new URL("https://api.telegram.org/bot" + tok + "/sendMessage").openConnection();
                h.setDoOutput(true);
                h.setConnectTimeout(15000);
                h.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
                String body = "chat_id=" + URLEncoder.encode(chat, "UTF-8") + "&text=" + URLEncoder.encode(title + "\n" + msg, "UTF-8");
                try (OutputStream o = h.getOutputStream()) { o.write(body.getBytes(StandardCharsets.UTF_8)); }
                h.getResponseCode();
                h.disconnect();
            } catch (Exception ignored) { }
        }
    }

    // ---------------------------------------------------------- panel verisi
    static String dashboard(Context ctx) {
        try {
            SQLiteDatabase db = Store.get(ctx).getReadableDatabase();
            JSONArray rows = new JSONArray();
            for (String url : Store.urls(ctx)) {
                String uid = Store.key(url);
                if (uid == null) continue;
                String sid = uid;
                JSONObject u = new JSONObject();
                u.put("url", url); u.put("urun_id", uid); u.put("site", site(uid));
                try (Cursor c = db.rawQuery("SELECT ad,kod,satici,fiyat,liste_fiyat,stok,diger_saticilar,zaman FROM olcum " +
                        "WHERE urun_id=? AND hata IS NULL ORDER BY id DESC LIMIT 1", new String[]{sid})) {
                    if (c.moveToFirst()) {
                        u.put("ad", c.getString(0)); u.put("kod", c.getString(1)); u.put("satici", c.getString(2));
                        u.put("fiyat", c.isNull(3) ? JSONObject.NULL : c.getDouble(3));
                        u.put("liste_fiyat", c.isNull(4) ? JSONObject.NULL : c.getDouble(4));
                        u.put("stok", c.getInt(5));
                        u.put("diger", c.isNull(6) ? new JSONArray() : new JSONArray(c.getString(6)));
                        u.put("zaman", c.getString(7));
                    } else u.put("diger", new JSONArray());
                }
                try (Cursor c = db.rawQuery("SELECT gorsel FROM olcum WHERE urun_id=? AND gorsel IS NOT NULL ORDER BY id DESC LIMIT 1", new String[]{sid})) {
                    if (c.moveToFirst()) u.put("gorsel", c.getString(0));
                }
                try (Cursor c = db.rawQuery("SELECT hata FROM olcum WHERE urun_id=? ORDER BY id DESC LIMIT 1", new String[]{sid})) {
                    if (c.moveToFirst() && !c.isNull(0)) u.put("hata", c.getString(0));
                }
                JSONArray hist = new JSONArray();
                double mn = Double.MAX_VALUE, mx = -Double.MAX_VALUE;
                try (Cursor c = db.rawQuery("SELECT fiyat FROM (SELECT id, fiyat FROM olcum WHERE urun_id=? AND hata IS NULL " +
                        "AND fiyat IS NOT NULL ORDER BY id DESC LIMIT 300) ORDER BY id", new String[]{sid})) {
                    while (c.moveToNext()) {
                        double f = c.getDouble(0);
                        hist.put(f); mn = Math.min(mn, f); mx = Math.max(mx, f);
                    }
                }
                u.put("gecmis", hist);
                if (hist.length() > 0) { u.put("min", mn); u.put("max", mx); }
                try (Cursor c = db.rawQuery("SELECT zaman FROM olay WHERE urun_id=? ORDER BY id DESC LIMIT 1", new String[]{sid})) {
                    if (c.moveToFirst()) u.put("son_degisim", c.getString(0));
                }
                rows.put(u);
            }
            JSONArray ev = new JSONArray();
            try (Cursor c = db.rawQuery("SELECT zaman, ad, mesaj FROM olay ORDER BY id DESC LIMIT 50", null)) {
                while (c.moveToNext()) {
                    JSONObject e = new JSONObject();
                    e.put("zaman", c.getString(0)); e.put("ad", c.getString(1)); e.put("mesaj", c.getString(2));
                    ev.put(e);
                }
            }
            JSONObject ay = new JSONObject();
            ay.put("aralik_dakika", Store.interval(ctx));
            ay.put("benim_magazam", Store.myStore(ctx));
            ay.put("bildirim", Store.notifyOn(ctx));
            ay.put("telegram_bot_token", Store.tgToken(ctx));
            ay.put("telegram_chat_id", Store.tgChat(ctx));
            ay.put("tarayici_goster", Store.prefs(ctx).getBoolean("tarayici_goster", false));
            JSONObject d = new JSONObject();
            d.put("urunler", rows); d.put("olaylar", ev); d.put("ayarlar", ay);
            d.put("taraniyor", running);
            d.put("son_tarama", Store.prefs(ctx).getString("son_tarama", null));
            return d.toString();
        } catch (Exception e) {
            return "{\"hata\":" + JSONObject.quote(e.toString()) + "}";
        }
    }

    static String csv(Context ctx) {
        StringBuilder sb = new StringBuilder("﻿zaman;urun_id;kod;ad;buybox_satici;buybox_fiyat;liste_fiyat;stok;diger_saticilar;hata\n");
        SQLiteDatabase db = Store.get(ctx).getReadableDatabase();
        try (Cursor c = db.rawQuery("SELECT zaman,urun_id,kod,ad,satici,fiyat,liste_fiyat,stok,diger_saticilar,hata FROM olcum ORDER BY id", null)) {
            while (c.moveToNext()) {
                String diger = "";
                if (!c.isNull(8)) try {
                    JSONArray a = new JSONArray(c.getString(8));
                    List<String> p = new ArrayList<>();
                    for (int i = 0; i < a.length(); i++) p.add(a.getJSONObject(i).optString("satici") + ": " + a.getJSONObject(i).opt("fiyat"));
                    diger = String.join(" | ", p);
                } catch (Exception ignored) { }
                String[] f = {c.getString(0), c.getString(1), c.getString(2), c.getString(3), c.getString(4),
                        c.isNull(5) ? "" : String.valueOf(c.getDouble(5)).replace('.', ','),
                        c.isNull(6) ? "" : String.valueOf(c.getDouble(6)).replace('.', ','),
                        c.getString(7), diger, c.getString(9)};
                for (int i = 0; i < f.length; i++) {
                    String v = f[i] == null ? "" : f[i].replace(";", ",").replace("\n", " ");
                    sb.append(v).append(i < f.length - 1 ? ";" : "\n");
                }
            }
        }
        return sb.toString();
    }
}
