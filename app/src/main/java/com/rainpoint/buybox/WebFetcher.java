package com.rainpoint.buybox;

import android.annotation.SuppressLint;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.webkit.CookieManager;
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
            web.setWebViewClient(new WebViewClient());
            web.layout(0, 0, 1080, 1920);
            return null;
        });
    }

    void close() {
        try {
            runOnMain(() -> {
                if (web != null) {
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
        runOnMain(() -> { web.loadUrl(url); return null; });
        String js = "(function(){try{var p=window['__envoy__SHARED_PROPS'];" +
                "if(p&&p.product&&String(p.product.id)==='" + productId + "')return JSON.stringify(p);" +
                "var t=(document.title||'')+' '+((document.body&&document.body.innerText)||'').slice(0,200);" +
                "return 'WAIT:'+t;}catch(e){return 'WAIT:'+e}})()";
        String last = "";
        for (int i = 0; i < 30; i++) {           // en fazla ~30 sn bekle (Cloudflare kontrolü dahil)
            Thread.sleep(1000);
            String raw = runOnMain(js);
            if (raw == null || raw.equals("null")) continue;
            String val = new JSONArray("[" + raw + "]").optString(0, "");
            if (!val.startsWith("WAIT:") && !val.isEmpty()) return val;
            last = val.length() > 5 ? val.substring(5) : "";
        }
        throw new Exception("Sayfa 30 sn içinde yüklenmedi" + (last.isEmpty() ? "" : " (" + last.trim().replaceAll("\\s+", " ") + ")"));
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
