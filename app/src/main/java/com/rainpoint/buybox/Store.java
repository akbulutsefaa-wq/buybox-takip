package com.rainpoint.buybox;

import android.content.Context;
import android.content.SharedPreferences;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import org.json.JSONArray;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Ayarlar (SharedPreferences) ve geçmiş (SQLite). */
public class Store extends SQLiteOpenHelper {

    static final String[] DEFAULT_URLS = {
        "https://www.trendyol.com/rainpoint/bahce-sulama-zamanlayicisi-musluk-tipi-pilli-elektronik-dijital-zamanlayici-yuksek-kalite-p-953775524",
        "https://www.trendyol.com/rainpoint/bahce-sulama-zamanlayicisi-1-cikisli-musluk-tipi-pilli-elektronik-dijital-zamanlayici-p-1163822641",
        "https://www.trendyol.com/rainpoint/bahce-sulama-zamanlayicisi-musluk-tipi-pilli-elektronik-analog-zamanlayici-yuksek-kalite-p-1138196356",
        "https://www.trendyol.com/rainpoint/2-cikisli-akilli-sulama-zamanlayici-bahce-musluk-timer-ip65-su-gecirmez-otomatik-sulama-p-1124078727",
        "https://www.trendyol.com/rainpoint/4-cikisli-akilli-sulama-zamanlayici-itv447-bahce-musluk-timer-ip65-su-gecirmez-otomatik-sulama-p-1124148011",
        "https://www.trendyol.com/rainpoint/itv105-mini-dijital-1-cikisli-hortum-su-zamanlayicisi-p-1098445408",
        "https://www.trendyol.com/rainpoint/itv305-mini-dijital-3-cikisli-hortum-su-zamanlayicisi-p-1100204874",
    };

    static final String[] HB_URLS = {
        "https://www.hepsiburada.com/bahce-sulama-zamanlayicisi-musluk-tipi-pilli-elektronik-dijital-zamanlayici-yuksek-kalite-pm-HBC00009B0W4B",
        "https://www.hepsiburada.com/bahce-sulama-zamanlayicisi-musluk-tipi-pilli-elektronik-analog-zamanlayici-yuksek-kalite-pm-HBC0000F2EAWT",
        "https://www.hepsiburada.com/rainpoint-2-cikisli-akilli-sulama-zamanlayici-bahce-musluk-timer-ip65-su-gecirmez-otomatik-sulama-pm-HBC0000E5WQCT",
        "https://www.hepsiburada.com/itv105-mini-dijital-1-cikisli-hortum-su-zamanlayicisi-pm-HBC0000CZSNXP",
        "https://www.hepsiburada.com/itv205-mini-dijital-2-cikisli-hortum-su-zamanlayicisi-pm-HBC0000CZSL0N",
        "https://www.hepsiburada.com/rainpoint-itv305-mini-dijital-3-cikisli-hortum-su-zamanlayicisi-pm-HBC0000ODWECZ",
        "https://www.hepsiburada.com/itv405-mini-dijital-4-cikisli-hortum-su-zamanlayicisi-pm-HBC0000CZSGW0",
        "https://www.hepsiburada.com/htv213frf-mini-dijital-2-cikisli-wifi-li-kablosuz-hortum-su-zamanlayicisi-ve-mini-bux-hub-pm-HBC0000CZSW2B",
        "https://www.hepsiburada.com/htv107b-mini-dijital-1-cikisli-bluetooth-lu-kablosuz-hortum-su-zamanlayicisi-pm-HBC0000CZS6AK",
    };

    private static Store instance;

    static synchronized Store get(Context c) {
        if (instance == null) instance = new Store(c.getApplicationContext());
        return instance;
    }

    private Store(Context c) { super(c, "buybox.db", null, 4); }

    @Override public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE olcum(id INTEGER PRIMARY KEY AUTOINCREMENT, zaman TEXT, urun_id TEXT, url TEXT," +
                " ad TEXT, kod TEXT, satici TEXT, fiyat REAL, liste_fiyat REAL, stok INTEGER, diger_saticilar TEXT, hata TEXT, gorsel TEXT)");
        db.execSQL("CREATE INDEX ix_urun ON olcum(urun_id, id)");
        db.execSQL("CREATE TABLE olay(id INTEGER PRIMARY KEY AUTOINCREMENT, zaman TEXT, urun_id TEXT, ad TEXT, mesaj TEXT)");
        hizTablosu(db);
    }

    /** Satış hızı verisi: ürün başına günde bir satır. */
    private static void hizTablosu(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE IF NOT EXISTS hiz(urun_id TEXT, gun TEXT, zaman TEXT, satis3g INTEGER, satis_metin TEXT," +
                " degerlendirme INTEGER, yorum INTEGER, y30 INTEGER, y90 INTEGER, saticilar TEXT, PRIMARY KEY(urun_id, gun))");
    }

    @Override public void onUpgrade(SQLiteDatabase db, int o, int n) {
        if (o >= 2) {
            if (o == 2) db.execSQL("ALTER TABLE olcum ADD COLUMN gorsel TEXT");
            hizTablosu(db);
            return;
        }
        db.execSQL("DROP TABLE IF EXISTS olcum");
        db.execSQL("DROP TABLE IF EXISTS olay");
        onCreate(db);
    }

    // ---------------------------------------------------------- ayarlar
    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("ayarlar", Context.MODE_PRIVATE); }

    static List<String> urls(Context c) {
        List<String> out = new ArrayList<>();
        String raw = prefs(c).getString("urunler", null);
        if (raw == null) {
            for (String u : DEFAULT_URLS) out.add(u);
            for (String u : HB_URLS) out.add(u);
            prefs(c).edit().putBoolean("hb_eklendi", true).apply();
            return out;
        }
        try {
            JSONArray a = new JSONArray(raw);
            for (int i = 0; i < a.length(); i++) out.add(a.getString(i));
        } catch (Exception ignored) { }
        if (!prefs(c).getBoolean("hb_eklendi", false)) {   // eski sürümden gelenlere Hepsiburada ürünlerini bir kez ekle
            for (String u : HB_URLS) out.add(u);
            setUrls(c, out);
            prefs(c).edit().putBoolean("hb_eklendi", true).apply();
        }
        return out;
    }

    static void setUrls(Context c, List<String> urls) {
        JSONArray a = new JSONArray();
        for (String u : urls) a.put(u);
        prefs(c).edit().putString("urunler", a.toString()).apply();
    }

    static int interval(Context c) { return Math.max(1, prefs(c).getInt("aralik_dakika", 15)); }
    /** Kaç satışa bir yorum geldiği (satış hızı tahmini için). */
    static int reviewRatio(Context c) { return Math.max(1, prefs(c).getInt("yorum_katsayi", 20)); }
    static String myStore(Context c) { return prefs(c).getString("benim_magazam", "").trim(); }
    static boolean notifyOn(Context c) { return prefs(c).getBoolean("bildirim", true); }
    static String tgToken(Context c) { return prefs(c).getString("telegram_bot_token", "").trim(); }
    static String tgChat(Context c) { return prefs(c).getString("telegram_chat_id", "").trim(); }

    private static final Pattern TY = Pattern.compile("trendyol\\.com/.*-p-(\\d+)");
    private static final Pattern HB = Pattern.compile("hepsiburada\\.com/.*-pm?-([A-Za-z0-9]+)$");

    /** Ürün anahtarı: "ty:953775524" ya da "hb:HBC00009B0W4B". Tanınmayan link için null. */
    static String key(String url) {
        String u = url.split("\\?")[0];
        Matcher m = TY.matcher(u);
        if (m.find()) return "ty:" + m.group(1);
        m = HB.matcher(u);
        if (m.find()) return "hb:" + m.group(1).toUpperCase(java.util.Locale.ROOT);
        return null;
    }
}
