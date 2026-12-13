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

    private static Store instance;

    static synchronized Store get(Context c) {
        if (instance == null) instance = new Store(c.getApplicationContext());
        return instance;
    }

    private Store(Context c) { super(c, "buybox.db", null, 1); }

    @Override public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE olcum(id INTEGER PRIMARY KEY AUTOINCREMENT, zaman TEXT, urun_id INTEGER, url TEXT," +
                " ad TEXT, kod TEXT, satici TEXT, fiyat REAL, liste_fiyat REAL, stok INTEGER, diger_saticilar TEXT, hata TEXT)");
        db.execSQL("CREATE INDEX ix_urun ON olcum(urun_id, id)");
        db.execSQL("CREATE TABLE olay(id INTEGER PRIMARY KEY AUTOINCREMENT, zaman TEXT, urun_id INTEGER, ad TEXT, mesaj TEXT)");
    }

    @Override public void onUpgrade(SQLiteDatabase db, int o, int n) { }

    // ---------------------------------------------------------- ayarlar
    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("ayarlar", Context.MODE_PRIVATE); }

    static List<String> urls(Context c) {
        List<String> out = new ArrayList<>();
        String raw = prefs(c).getString("urunler", null);
        if (raw == null) {
            for (String u : DEFAULT_URLS) out.add(u);
            return out;
        }
        try {
            JSONArray a = new JSONArray(raw);
            for (int i = 0; i < a.length(); i++) out.add(a.getString(i));
        } catch (Exception ignored) { }
        return out;
    }

    static void setUrls(Context c, List<String> urls) {
        JSONArray a = new JSONArray();
        for (String u : urls) a.put(u);
        prefs(c).edit().putString("urunler", a.toString()).apply();
    }

    static int interval(Context c) { return Math.max(1, prefs(c).getInt("aralik_dakika", 15)); }
    static String myStore(Context c) { return prefs(c).getString("benim_magazam", "").trim(); }
    static boolean notifyOn(Context c) { return prefs(c).getBoolean("bildirim", true); }
    static String tgToken(Context c) { return prefs(c).getString("telegram_bot_token", "").trim(); }
    static String tgChat(Context c) { return prefs(c).getString("telegram_chat_id", "").trim(); }

    private static final Pattern ID = Pattern.compile("-p-(\\d+)");

    static long urlId(String url) {
        Matcher m = ID.matcher(url);
        return m.find() ? Long.parseLong(m.group(1)) : -1;
    }
}
