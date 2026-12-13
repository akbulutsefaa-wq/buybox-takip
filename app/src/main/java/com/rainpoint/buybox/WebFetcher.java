package com.rainpoint.buybox;

import android.annotation.SuppressLint;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.graphics.Bitmap;
import android.view.Gravity;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.widget.FrameLayout;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONArray;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Trendyol sayfalarını telefonun gerçek tarayıcı motoruyla (görünmez WebView) açar.
 * Cloudflare, düz HTTP isteklerini 403 ile reddettiği için bu yol kullanılıyor.
 * Arka plan iş parçacığından çağrılmalıdır; WebView işlemleri ana iş parçacığında yapılır.
 */
public class WebFetcher {

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Context ctx;
    private WebView web;
    private volatile String status = "başlamadı";

    WebFetcher(Context c) { ctx = c.getApplicationContext(); }

    @SuppressLint("SetJavaScriptEnabled")
    void open() throws Exception {
        runOnMain(() -> {
            web = new WebView(ctx);
            WebSettings s = web.getSettings();
            s.setJavaScriptEnabled(true);
            s.setDomStorageEnabled(true);
            s.setLoadsImagesAutomatically(false);
            s.setBlockNetworkImage(true);
            s.setMediaPlaybackRequiresUserGesture(true);
            CookieManager.getInstance().setAcceptCookie(true);
            web.setWebViewClient(new WebViewClient() {
                @Override public void onPageStarted(WebView v, String url, Bitmap f) { status = "yükleniyor"; }
                @Override public void onPageFinished(WebView v, String url) {
                    status = "yüklendi, başlık: '" + v.getTitle() + "'";
                }
                @Override public void onReceivedHttpError(WebView v, WebResourceRequest r, WebResourceResponse resp) {
                    if (r.isForMainFrame()) status = "Trendyol HTTP " + resp.getStatusCode() + " döndü";
                }
                @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                    if (r.isForMainFrame()) status = "bağlantı hatası: " + e.getDescription();
                }
            });
            // Uygulama açıksa tarayıcıyı ekrana iliştir (görünmez 1px ya da "Tarayıcıyı göster" açıksa alt yarıda)
            MainActivity a = MainActivity.current;
            if (a != null && a.root != null) {
                boolean show = Store.prefs(ctx).getBoolean("tarayici_goster", false);
                FrameLayout.LayoutParams lp = show
                        ? new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                            (int) (a.root.getHeight() * 0.55), Gravity.BOTTOM)
                        : new FrameLayout.LayoutParams(1, 1, Gravity.BOTTOM);
                a.root.addView(web, lp);
            } else {
                web.layout(0, 0, 1080, 1920);
            }
            return null;
        });
    }

    void close() {
        try {
            runOnMain(() -> {
                if (web != null) {
                    if (web.getParent() instanceof ViewGroup) ((ViewGroup) web.getParent()).removeView(web);
                    web.stopLoading();
                    web.destroy();
                    web = null;
                }
                CookieManager.getInstance().flush();
                return null;
            });
        } catch (Exception ignored) { }
    }

    /** Ürün sayfasını açar ve sayfadaki ürün verisini (JSON metni) döndürür. */
    String fetchProps(String url, long productId) throws Exception {
        status = "başlamadı";
        runOnMain(() -> { web.loadUrl(url); return null; });
        String js = "(function(){try{var p=window['__envoy__SHARED_PROPS'];" +
                "if(p&&p.product&&String(p.product.id)==='" + productId + "')return JSON.stringify(p);" +
                "var t=(document.title||'')+' '+((document.body&&document.body.innerText)||'').slice(0,200);" +
                "return 'WAIT:'+t;}catch(e){return 'WAIT:'+e}})()";
        String last = "";
        int max = Store.prefs(ctx).getBoolean("tarayici_goster", false) ? 120 : 40;
        int nulls = 0;
        for (int i = 0; i < max; i++) {           // Cloudflare kontrolü dahil bekle
            Thread.sleep(1000);
            String raw = runOnMain(js);
            if (raw == null || raw.equals("null")) { nulls++; continue; }
            String val = new JSONArray("[" + raw + "]").optString(0, "");
            if (!val.startsWith("WAIT:") && !val.isEmpty()) return val;
            last = val.length() > 5 ? val.substring(5) : "";
        }
        String txt = last.trim().replaceAll("\\s+", " ");
        if (txt.length() > 120) txt = txt.substring(0, 120);
        throw new Exception("Sayfa " + max + " sn içinde okunamadı. Durum: " + status
                + (txt.isEmpty() ? "" : " · Sayfada: " + txt)
                + (nulls > 0 ? " · JS yanıtsız: " + nulls : ""));
    }

    // ---------------------------------------------------------- yardımcılar
    interface Job<T> { T run() throws Exception; }

    private <T> T runOnMain(Job<T> job) throws Exception {
        AtomicReference<T> res = new AtomicReference<>();
        AtomicReference<Exception> err = new AtomicReference<>();
        CountDownLatch latch = new CountDownLatch(1);
        main.post(() -> {
            try { res.set(job.run()); } catch (Exception e) { err.set(e); }
            latch.countDown();
        });
        if (!latch.await(20, TimeUnit.SECONDS)) throw new Exception("Tarayıcı yanıt vermedi");
        if (err.get() != null) throw err.get();
        return res.get();
    }

    private String runOnMain(String script) throws Exception {
        AtomicReference<String> res = new AtomicReference<>();
        CountDownLatch latch = new CountDownLatch(1);
        main.post(() -> {
            if (web == null) { latch.countDown(); return; }
            web.evaluateJavascript(script, v -> { res.set(v); latch.countDown(); });
        });
        latch.await(10, TimeUnit.SECONDS);
        return res.get();
    }
}
