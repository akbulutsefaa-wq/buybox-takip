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
            // Bilgisayar tarayıcısı gibi görün: Trendyol telefona farklı yapıda mobil sayfa gönderiyor
            s.setUserAgentString("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36");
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
    String fetchProps(String url, String key) throws Exception {
        String productId = key.substring(3);
        status = "başlamadı";
        runOnMain(() -> { web.loadUrl(url); return null; });
        String js = key.startsWith("hb:") ? hbScript(productId) : "(function(){try{var id='" + productId + "';" +
                "function ok(o){return o&&o.product&&String(o.product.id)===id&&o.product.merchantListing}" +
                "var p=window['__envoy__SHARED_PROPS'];if(ok(p))return JSON.stringify({product:p.product});" +
                "var ks=Object.keys(window).filter(function(k){return /PROPS|STATE|DATA/i.test(k)});" +
                "for(var i=0;i<ks.length;i++){try{var o=window[ks[i]];if(ok(o))return JSON.stringify({product:o.product});" +
                "if(o&&ok(o.props))return JSON.stringify({product:o.props.product});}catch(e){}}" +
                "var sc=document.querySelectorAll('script');for(var j=0;j<sc.length;j++){var t=sc[j].textContent||'';" +
                "var a=t.indexOf('{\\\"product\\\":{\\\"id\\\":'+id);if(a>=0&&t.indexOf('merchantListing')>0){" +
                "var d=0,b=a;for(;b<t.length;b++){var c=t[b];if(c=='\\\"'){b++;while(b<t.length&&t[b]!='\\\"'){if(t[b]=='\\\\')b++;b++}}" +
                "else if(c=='{')d++;else if(c=='}'){d--;if(d==0)break}}" +
                "try{var q=JSON.parse(t.slice(a,b+1));if(ok(q))return JSON.stringify({product:q.product});}catch(e){}}}" +
                "return 'WAIT:'+document.title+' | anahtarlar: '+ks.slice(0,12).join(',');}catch(e){return 'WAIT:'+e}})()";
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
        if (txt.length() > 260) txt = txt.substring(0, 260);
        throw new Exception("Sayfa " + max + " sn içinde okunamadı. Durum: " + status
                + (txt.isEmpty() ? "" : " · Sayfada: " + txt)
                + (nulls > 0 ? " · JS yanıtsız: " + nulls : ""));
    }

    /**
     * Açık duran Trendyol sayfasından yorumları yeniden eskiye okur; son 30/90 günün adedini ve satıcı dağılımını döndürür.
     * Masaüstündeki yorum_ozeti() ile aynı hesap.
     */
    org.json.JSONObject fetchReviews(String id) throws Exception {
        runOnMain(REVIEWS.replace("__ID__", id));
        for (int i = 0; i < 40; i++) {
            Thread.sleep(700);
            String raw = runOnMain("window.__yorumSonuc||''");
            String val = raw == null ? "" : new JSONArray("[" + raw + "]").optString(0, "");
            if (val.startsWith("HATA")) throw new Exception(val);
            if (!val.isEmpty()) return new org.json.JSONObject(val);
        }
        throw new Exception("Yorumlar okunamadı");
    }

    static final String REVIEWS = "(function(){window.__yorumSonuc='';(async function(){try{" +
            "var G=864e5,now=Date.now(),y30=0,y90=0,ok=0,eski=now,bitti=false,s={};" +
            "for(var n=0;n<15&&!bitti;n++){" +
            "var r=await fetch('https://apigw.trendyol.com/discovery-storefront-trproductgw-service/api/review-read/product-reviews/detailed" +
            "?contentId=__ID__&page='+n+'&pageSize=20&order=DESC&orderBy=LastModifiedDate&channelId=1&culture=tr-TR&storefrontId=1&countryCode=TR&language=tr');" +
            "if(!r.ok)throw 'HTTP '+r.status;var l=((await r.json()).result||{}).reviews||[];if(!l.length){bitti=true;break}" +
            "for(var i=0;i<l.length;i++){var x=l[i];eski=Math.min(eski,x.lastModifiedAt);" +
            "if(now-x.lastModifiedAt>90*G){bitti=true;break}ok++;var a=now-x.createdAt;" +
            "if(a<=90*G){y90++;var ad=x.seller&&x.seller.name;if(ad)s[ad]=(s[ad]||0)+1}if(a<=30*G)y30++}}" +
            "if(!bitti){var g=Math.max((now-eski)/G,0.5);y90=null;if(g<30)y30=Math.round(ok/g*30)}" +
            "window.__yorumSonuc=JSON.stringify({y30:y30,y90:y90,saticilar:Object.keys(s).map(function(k){return{ad:k,adet:s[k]}})" +
            ".sort(function(a,b){return b.adet-a.adet}).slice(0,5)});" +
            "}catch(e){window.__yorumSonuc='HATA '+e}})();return 1})()";

    /** Hepsiburada sayfasında buybox verisi id="reduxStore" betiğinde durur. */
    static String hbScript(String id) {
        return "(function(){try{var id='" + id + "';var el=document.getElementById('reduxStore');" +
                "if(el){var s=JSON.parse(el.textContent).productState;var p=s&&s.product;" +
                "if(p&&(String(p.productId).toUpperCase()===id||String(p.sku).toUpperCase()===id)){return JSON.stringify({product:{productId:p.productId,name:p.name,sku:p.sku," +
                "merchantName:p.merchantName,prices:p.prices,isInStock:p.isInStock,reviews:p.reviews,media:(p.media||[]).slice(0,1),listings:(p.listings||[]).map(function(l){" +
                "return{merchantName:l.merchantName,prices:l.prices}})}})}}" +
                "return 'WAIT:'+document.title;}catch(e){return 'WAIT:'+e}})()";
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
