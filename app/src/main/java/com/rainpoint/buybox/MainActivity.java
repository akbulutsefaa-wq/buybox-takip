package com.rainpoint.buybox;

import android.Manifest;
import android.app.Activity;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

public class MainActivity extends Activity {

    private WebView web;
    static volatile MainActivity current;
    FrameLayout root;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private boolean visible = false;

    // Uygulama açıkken, ayarlanan aralıkta (1 dk'ya kadar) tarar.
    private final Runnable loop = new Runnable() {
        @Override public void run() {
            if (!visible) return;
            scanAsync();
            handler.postDelayed(this, Store.interval(MainActivity.this) * 60_000L);
        }
    };

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        web.addJavascriptInterface(new Bridge(), "Android");
        web.loadUrl("file:///android_asset/index.html");
        root = new FrameLayout(this);
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        current = this;

        Scanner.ensureChannel(this);
        if (Build.VERSION.SDK_INT >= 33 &&
                checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
        ScanJob.schedule(this);
    }

    @Override protected void onDestroy() {
        if (current == this) current = null;
        super.onDestroy();
    }

    @Override protected void onResume() {
        super.onResume();
        visible = true;
        handler.removeCallbacks(loop);
        handler.post(loop);
    }

    @Override protected void onPause() {
        super.onPause();
        visible = false;
        handler.removeCallbacks(loop);
    }

    @Override public void onBackPressed() {
        moveTaskToBack(true);
    }

    void refreshUi() { handler.post(() -> web.evaluateJavascript("load()", null)); }

    void scanAsync() {
        if (Scanner.running) return;
        refreshUi();
        new Thread(() -> { Scanner.scan(getApplicationContext()); refreshUi(); }).start();
    }

    void toast(String m) { handler.post(() -> Toast.makeText(this, m, Toast.LENGTH_SHORT).show()); }

    static final Pattern VALID = Pattern.compile("https://(www\\.)?(trendyol|hepsiburada)\\.com/.+");

    class Bridge {
        @JavascriptInterface public String data() { return Scanner.dashboard(getApplicationContext()); }

        @JavascriptInterface public void scanNow() { scanAsync(); }

        @JavascriptInterface public String add(String url) {
            url = url == null ? "" : url.trim();
            int q = url.indexOf('?');
            if (q > 0) url = url.substring(0, q);
            // Uygulamadan "Paylaş" ile gelen ty.gl kısa linkleri için metin içindeki linki ayıkla
            java.util.regex.Matcher m = Pattern.compile("https://\\S+").matcher(url);
            if (m.find()) url = m.group();
            if (!VALID.matcher(url).matches())
                return "Geçerli bir Trendyol ya da Hepsiburada ürün linki girin";
            List<String> urls = Store.urls(getApplicationContext());
            String id = Store.key(url);
            if (id == null) return "Bu bir ürün sayfası linki değil (Trendyol: …-p-123456, Hepsiburada: …-pm-HBC…)";
            for (String u : urls) if (id.equals(Store.key(u))) return "Bu ürün zaten listede";
            urls.add(url);
            Store.setUrls(getApplicationContext(), urls);
            if (Scanner.running) Scanner.oncelik.add(url); else scanAsync();
            return "";
        }

        @JavascriptInterface public void remove(String id) {
            List<String> urls = Store.urls(getApplicationContext());
            urls.removeIf(u -> id.equals(Store.key(u)));
            Store.setUrls(getApplicationContext(), urls);
            refreshUi();
        }

        @JavascriptInterface public void saveSettings(String json) {
            try {
                JSONObject o = new JSONObject(json);
                Store.prefs(getApplicationContext()).edit()
                        .putInt("aralik_dakika", Math.max(1, o.optInt("aralik_dakika", 15)))
                        .putInt("yorum_katsayi", Math.max(1, o.optInt("yorum_katsayi", 20)))
                        .putString("benim_magazam", o.optString("benim_magazam", ""))
                        .putBoolean("bildirim", o.optBoolean("bildirim", true))
                        .putString("telegram_bot_token", o.optString("telegram_bot_token", ""))
                        .putString("telegram_chat_id", o.optString("telegram_chat_id", ""))
                        .putBoolean("tarayici_goster", o.optBoolean("tarayici_goster", false))
                        .apply();
                ScanJob.schedule(getApplicationContext());
                handler.removeCallbacks(loop);
                handler.postDelayed(loop, Store.interval(MainActivity.this) * 60_000L);
                toast("Ayarlar kaydedildi");
            } catch (Exception e) { toast("Kaydedilemedi: " + e.getMessage()); }
        }

        @JavascriptInterface public void testNotify() {
            new Thread(() -> Scanner.notify(getApplicationContext(), 7, "Buybox Takip", "Test bildirimi çalışıyor ✓")).start();
        }

        @JavascriptInterface public void open(String url) {
            handler.post(() -> startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))));
        }

        @JavascriptInterface public void exportCsv() {
            new Thread(() -> {
                String csv = Scanner.csv(getApplicationContext());
                String name = "buybox_gecmis_" + new SimpleDateFormat("yyyyMMdd_HHmm", Locale.US).format(new Date()) + ".csv";
                try {
                    if (Build.VERSION.SDK_INT >= 29) {
                        ContentValues cv = new ContentValues();
                        cv.put(MediaStore.Downloads.DISPLAY_NAME, name);
                        cv.put(MediaStore.Downloads.MIME_TYPE, "text/csv");
                        Uri uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
                        try (OutputStream o = getContentResolver().openOutputStream(uri)) {
                            o.write(csv.getBytes(StandardCharsets.UTF_8));
                        }
                        toast("İndirilenler klasörüne kaydedildi: " + name);
                    } else {
                        Intent i = new Intent(Intent.ACTION_SEND);
                        i.setType("text/plain");
                        i.putExtra(Intent.EXTRA_SUBJECT, name);
                        i.putExtra(Intent.EXTRA_TEXT, csv);
                        handler.post(() -> startActivity(Intent.createChooser(i, "CSV paylaş")));
                    }
                } catch (Exception e) { toast("CSV kaydedilemedi: " + e.getMessage()); }
            }).start();
        }
    }
}
