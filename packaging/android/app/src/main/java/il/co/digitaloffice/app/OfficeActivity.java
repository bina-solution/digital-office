package il.co.digitaloffice.app;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.text.TextUtils;
import android.webkit.ConsoleMessage;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;

/**
 * One office, full screen: its console, signed in through the office's own sign-in (its cookies are
 * kept), every app it serves inside it — as the console is in a browser. Links that are not the web
 * (mail, phone, a store) go to the phone; uploads use the phone's picker; downloads go to Downloads
 * with the office's session.
 */
public class OfficeActivity extends Activity {

    static final String URL = "url";
    private static final int PICK = 1;

    private WebView web;
    private ValueCallback<Uri[]> picked;
    // a page's camera and microphone (PageMedia): asked by the address this screen was opened on
    private final PageMedia media = new PageMedia(this, () -> getIntent().getStringExtra(URL));

    /** What every page of the DGO needs of its WebView: the console is a JavaScript app, signed in by its cookies. */
    @SuppressLint("SetJavaScriptEnabled")
    static WebSettings settings(WebView web) {
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);   // a meeting's audio and video
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);
        return s;
    }

    /**
     * The one way to an office's page, and one window for all of them (DGO-4040). Every open used to put another
     * OfficeActivity, with a WebView of its own, on top of the last: the console opened first stayed alive underneath,
     * and came back into view, old, on the way between apps. The window already there takes the address instead
     * ({@link #onNewIntent}), and the screens above it end.
     */
    static void show(android.content.Context c, String url) {
        // NEW_TASK: from Azaria's sheet (a task of its own, DGO-4180) the console opens in the app's one window,
        // not as a second one in the sheet's task; from the app's own screens it is the same task as before
        c.startActivity(new Intent(c, OfficeActivity.class).putExtra(URL, url)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
    }

    /** Another page of an office asked for: this window goes there. The bare console, while it is shown, stays as it is. */
    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        String url = intent.getStringExtra(URL);
        if (url == null) return;
        setIntent(intent);   // the camera, the sign-in and «is this phone's office running» read the address opened
        if (web == null) return;
        String now = web.getUrl();
        if (url.equals(MainActivity.CONSOLE) && now != null && now.startsWith(MainActivity.CONSOLE + "/")) return;
        web.loadUrl(url);
    }

    private static final java.util.concurrent.atomic.AtomicBoolean WARM =
            new java.util.concurrent.atomic.AtomicBoolean();

    /**
     * The WebView's own library, loaded before the screen that needs it — once a process, off the main thread.
     * The first WebView of a process loads Chromium on whichever thread asks for it, and {@link #onCreate}
     * asked on the main one: on a slow phone that was more than five seconds in which the opening screen could
     * not hand over the focus, and Android drew «isn't responding» over the app's very first screen (the
     * trace: OfficeActivity.onCreate → WebView.&lt;init&gt; → WebViewLibraryLoader.loadNativeLibrary →
     * dlopen, DGO-3686). {@link WebSettings#getDefaultUserAgent} is the framework's own way in from any
     * thread; the screens that come before this one call this while they wait for the core. A phone with no
     * WebView at all throws here and says so where the WebView is made, as before.
     */
    static void warm(android.content.Context c) {
        if (!WARM.compareAndSet(false, true)) return;
        final android.content.Context app = c.getApplicationContext();
        new Thread(() -> {
            try {
                WebSettings.getDefaultUserAgent(app);
            } catch (Throwable ignored) {
                // nothing to do here: the screen that makes the WebView meets the same failure and shows it
            }
        }, "webview-warm").start();
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (startOffice(true)) return;
        web = new WebView(this);
        WebSettings s = settings(web);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                String scheme = u.getScheme();
                // Google refuses its sign-in inside a WebView (disallowed_useragent): the phone's browser
                // takes it. A connection made there completes there, not in this session — the
                // console's own sign-in does not go through Google.
                if ("accounts.google.com".equals(u.getHost()) || !("http".equals(scheme) || "https".equals(scheme))) {
                    open(u);
                    return true;
                }
                // a /login that redirects to /setup with no code: the phone's own one-time link (ownerLink)
                String owner = r.isForMainFrame() ? ownerLink(u) : null;
                if (owner != null) {
                    v.loadUrl(owner);
                    return true;
                }
                return false;
            }

            // …and what never passes the hook above: a back press, a restored tab. The dead page is in the history
            // by then: once the owner's page has loaded, the history goes, so back never lands on it again
            @Override
            public void onPageStarted(WebView v, String url, android.graphics.Bitmap icon) {
                String owner = url == null ? null : ownerLink(Uri.parse(url));
                if (owner != null) {
                    v.stopLoading();
                    clearOn = owner;
                    v.loadUrl(owner);
                }
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (clearOn != null && clearOn.equals(url)) {
                    clearOn = null;
                    v.clearHistory();
                }
            }

            // nothing answers on this phone's own office's port: the core ended, or starts again, under the page.
            // The WebView's «Webpage not available» never tries again; the first screen waits and comes back (DGO-4487)
            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                Uri u = r.getUrl();
                if (r.isForMainFrame() && e.getErrorCode() == ERROR_CONNECT && !isFinishing()
                        && Returned.toNoOffice(u.getScheme(), u.getHost(), u.getPort(), false, false)) {
                    toFirstScreen();
                }
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            // a page this WebView cannot even parse stays white: say why, once, whatever its version. Only a
            // script that does not parse, of the office's own host: a JSON that is a sign-in page, a bad
            // selector or an app's logged error are SyntaxErrors too, and say nothing about the WebView
            @Override
            public boolean onConsoleMessage(ConsoleMessage m) {
                String said = m.message() == null ? "" : m.message();
                String page = web.getUrl() == null ? null : Uri.parse(web.getUrl()).getHost();
                String from = m.sourceId() == null ? null : Uri.parse(m.sourceId()).getHost();
                if (m.messageLevel() == ConsoleMessage.MessageLevel.ERROR && said.startsWith("Uncaught SyntaxError:")
                        && !said.contains("JSON") && !said.contains("Failed to execute") && !said.contains("Unexpected token '<'")
                        && page != null && page.equals(from)) {
                    oldWebView(false);
                }
                return false;
            }

            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (picked != null) picked.onReceiveValue(null);
                picked = callback;
                // any file: an accept list of extensions (".pdf") is no MIME type, and would match no picker
                Intent pick = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
                if (params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try {
                    startActivityForResult(pick, PICK);
                } catch (ActivityNotFoundException e) {
                    picked = null;
                    return false;
                }
                return true;
            }

            // A page's getUserMedia reaches the app here, and the WebView's default answer is no: every scan of the
            // join screen said the browser blocks the camera (DGO-3799), and hear's «הקלטה» said «אין גישה
            // למיקרופון» (DGO-4247). See PageMedia.
            @Override
            public void onPermissionRequest(PermissionRequest r) {
                media.ask(r);
            }

            @Override
            public void onPermissionRequestCanceled(PermissionRequest r) {
                media.canceled(r);
            }
        });
        web.setDownloadListener((url, agent, disposition, mime, length) -> download(url, agent, disposition, mime));

        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(getColor(R.color.tile));
        frame.addView(web);
        Edges.pad(frame);
        setContentView(frame);
        if (saved == null || web.restoreState(saved) == null) web.loadUrl(getIntent().getStringExtra(URL));
        int major = webViewMajor(s);
        if (major > 0 && major < MIN_WEBVIEW) oldWebView(true);
    }

    /**
     * The office's setup page without its code is a dead end on a phone (forward-auth: «open the link the device
     * that started it showed» — there is no other device). While there is no owner, any way there is the phone's
     * own one-time link instead, the one sign-in this phone has (DGO-1723): the core's (NativeService), or, for an
     * office the machine runs, the link this screen was opened with. Where the page was going (its rd, on the
     * office's own hosts) is kept. Null: not that page, or no link to send it to.
     */
    private String ownerLink(Uri u) {
        if (!"signin.localhost".equals(u.getHost()) || !"/setup".equals(u.getPath()) || u.getQueryParameter("code") != null) {
            return null;
        }
        String link = NativeService.firstRunUrl(this);
        String opened = getIntent().getStringExtra(URL);
        if (link == null && opened != null && opened.startsWith("http://signin.localhost:8080/setup?code=")) link = opened;
        if (link == null) return null;
        String rd = u.getQueryParameter("rd");
        String rdHost = rd == null ? null : Uri.parse(rd).getHost();
        if (rdHost == null || !(rdHost.equals("localhost") || rdHost.endsWith(".localhost"))) return link;
        // rd as it was written (its encoding kept: a decoded `+` would come back a space)
        String raw = null;
        for (String kv : String.valueOf(u.getEncodedQuery()).split("&")) {
            if (kv.startsWith("rd=")) raw = kv.substring(3);
        }
        Uri l = Uri.parse(link);
        return l.getScheme() + "://" + l.getEncodedAuthority() + l.getEncodedPath()
                + "?code=" + Uri.encode(l.getQueryParameter("code")) + "&rd=" + (raw != null ? raw : Uri.encode(rd));
    }

    private String clearOn;   // the owner's page loaded in place of a dead one: the history goes once it is up

    /** Android's answer to a permission dialog: the page's camera and microphone are PageMedia's to answer. */
    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        if (!media.answered(request, permissions, results)) super.onRequestPermissionsResult(request, permissions, results);
    }

    /**
     * Below this major the office's sign-in does not load at all — measured on Android 11's own WebView,
     * 83.0.4103.106: "Uncaught SyntaxError: Unexpected token '='" (the logical assignments, ??= and ||=,
     * are Chrome 85's), a white page. A phone updates its WebView from the store; this one says to.
     */
    private static final int MIN_WEBVIEW = 85;
    private boolean warned;

    /**
     * The Chromium major this phone's WebView renders with, read from its own user agent ("Chrome/83.…"):
     * a maker's WebView package may number its builds its own way. 0 when it does not say.
     */
    private static int webViewMajor(WebSettings s) {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("Chrome/(\\d+)").matcher(String.valueOf(s.getUserAgentString()));
        try {
            return m.find() ? Integer.parseInt(m.group(1)) : 0;
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    /** Says the WebView is too old to show the office, with its version and a way to update it — once. */
    private void oldWebView(boolean before) {
        if (warned || isFinishing() || isDestroyed()) return;
        warned = true;
        android.content.pm.PackageInfo p = WebView.getCurrentWebViewPackage();
        String pkg = p == null ? "com.google.android.webview" : p.packageName;
        String version = p == null || p.versionName == null ? "?" : p.versionName;
        new AlertDialog.Builder(this)
                .setTitle(R.string.webview_old_title)
                .setMessage(getString(before ? R.string.webview_old : R.string.webview_failed, version))
                .setPositiveButton(R.string.webview_update, (d, w) -> {
                    if (!open(Uri.parse("market://details?id=" + pkg))
                            && !open(Uri.parse("https://play.google.com/store/apps/details?id=" + pkg))) {
                        Toast.makeText(this, R.string.webview_no_store, Toast.LENGTH_LONG).show();
                    }
                })
                .setNegativeButton(R.string.webview_continue, null)
                .show();
    }

    /** A file the office serves, into Downloads, asked for with the office's cookies (it sits behind the sign-in). */
    private void download(String url, String agent, String disposition, String mime) {
        Uri u = Uri.parse(url);
        String host = u.getHost() == null ? "" : u.getHost();
        boolean fetchable = "http".equals(u.getScheme()) || "https".equals(u.getScheme());
        // This phone's own office, and every app its links give, answers under `localhost`, where only this WebView
        // is signed in: the phone's browser never was, so a file of theirs handed to it opened the phone's sign-in
        // (signin.localhost:8080) with nothing to sign in with, never the file (DGO-4352: a linked office's app that
        // served its page as a file). The system's download service cannot fetch it either: it resolves names with
        // the platform's resolver, which knows `localhost` but not `console.localhost`. It is fetched here.
        if ("http".equals(u.getScheme()) && host.endsWith(".localhost")) {
            fetchHere(u, agent, disposition, mime);
            return;
        }
        // …and left to the browser: a file the page made itself (blob:, data: — nothing to fetch again), an https one
        // under `localhost` (the core serves none), and Android 8–9, where the public Downloads needs a storage
        // permission this app does not ask for.
        if (!fetchable || host.endsWith(".localhost") || Build.VERSION.SDK_INT < 29) {
            if (!open(u)) Toast.makeText(this, R.string.no_download, Toast.LENGTH_LONG).show();
            return;
        }
        String name = URLUtil.guessFileName(url, disposition, mime);
        DownloadManager.Request r = new DownloadManager.Request(u)
                .setMimeType(mime)
                .setTitle(name)
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
        String cookies = CookieManager.getInstance().getCookie(url);
        if (cookies != null) r.addRequestHeader("Cookie", cookies);
        r.addRequestHeader("User-Agent", agent);
        DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
        try {
            if (dm == null) throw new IllegalStateException("no download service");
            dm.enqueue(r);
            Toast.makeText(this, name, Toast.LENGTH_SHORT).show();
        } catch (RuntimeException e) {   // the system's Download Manager switched off: enqueue throws
            if (!open(u)) Toast.makeText(this, R.string.no_download, Toast.LENGTH_LONG).show();
        }
    }

    /**
     * A file of this phone's office into Downloads, asked for as the WebView asked for it: from the core's edge on
     * 127.0.0.1, which answers by the Host the page used ({@link MainActivity#signInAnswers} asks it the same way),
     * with the WebView's own cookies. Off the main thread; a toast names the file, and says so if it did not come.
     */
    private void fetchHere(Uri u, String agent, String disposition, String mime) {
        Context app = getApplicationContext();
        String url = u.toString();
        String name = URLUtil.guessFileName(url, disposition, mime);
        String cookies = CookieManager.getInstance().getCookie(url);
        Toast.makeText(this, name, Toast.LENGTH_SHORT).show();
        new Thread(() -> {
            boolean kept = false;
            HttpURLConnection c = null;
            try {
                int port = u.getPort() > 0 ? u.getPort() : 80;
                String path = TextUtils.isEmpty(u.getEncodedPath()) ? "/" : u.getEncodedPath();
                if (u.getEncodedQuery() != null) path += "?" + u.getEncodedQuery();
                // NO_PROXY: a Wi-Fi proxy would take 127.0.0.1 elsewhere
                c = (HttpURLConnection) new java.net.URL("http", "127.0.0.1", port, path).openConnection(Proxy.NO_PROXY);
                c.setRequestProperty("Host", u.getPort() > 0 ? u.getHost() + ":" + port : u.getHost());
                if (cookies != null) c.setRequestProperty("Cookie", cookies);
                if (agent != null) c.setRequestProperty("User-Agent", agent);
                c.setInstanceFollowRedirects(false);   // a redirect here is the sign-in (the session ended), not the file
                c.setConnectTimeout(10000);
                c.setReadTimeout(60000);
                if (c.getResponseCode() == 200) {
                    try (InputStream in = c.getInputStream()) {
                        kept = keep(app, name, bare(c.getContentType(), mime), in);
                    }
                }
            } catch (IOException | RuntimeException e) {
                kept = false;
            } finally {
                if (c != null) c.disconnect();
            }
            String said = kept ? app.getString(R.string.download_kept, name) : app.getString(R.string.no_download);
            new Handler(Looper.getMainLooper()).post(() -> Toast.makeText(app, said, Toast.LENGTH_LONG).show());
        }, "download").start();
    }

    /** A MIME type without its parameters (`text/html; charset=utf-8` is `text/html`): the answer's, else the page's. */
    private static String bare(String answered, String asked) {
        String t = TextUtils.isEmpty(answered) ? asked : answered;
        if (TextUtils.isEmpty(t)) return null;
        int semi = t.indexOf(';');
        t = (semi >= 0 ? t.substring(0, semi) : t).trim();
        return t.isEmpty() ? null : t;
    }

    /**
     * The bytes into Downloads under that name: MediaStore's from Android 10, which needs no permission; before it the
     * app's own Downloads folder, which needs none either. Never a half file: one that fails on the way is removed.
     */
    private static boolean keep(Context app, String name, String type, InputStream in) throws IOException {
        if (Build.VERSION.SDK_INT >= 29) {
            ContentResolver r = app.getContentResolver();
            ContentValues v = new ContentValues();
            v.put(MediaStore.Downloads.DISPLAY_NAME, name);
            if (type != null) v.put(MediaStore.Downloads.MIME_TYPE, type);
            v.put(MediaStore.Downloads.IS_PENDING, 1);
            Uri item = r.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
            if (item == null) return false;
            try (OutputStream out = r.openOutputStream(item)) {
                if (out == null) throw new IOException("Downloads gave nowhere to write");
                copy(in, out);
            } catch (IOException | RuntimeException e) {
                r.delete(item, null, null);
                throw e;
            }
            v.clear();
            v.put(MediaStore.Downloads.IS_PENDING, 0);
            r.update(item, v, null, null);
            return true;
        }
        File dir = app.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
        if (dir == null || !(dir.isDirectory() || dir.mkdirs())) return false;
        File f = new File(dir, name);
        try (OutputStream out = new FileOutputStream(f)) {
            copy(in, out);
        } catch (IOException | RuntimeException e) {
            //noinspection ResultOfMethodCallIgnored
            f.delete();
            throw e;
        }
        return true;
    }

    private static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] b = new byte[64 * 1024];
        for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
    }

    private boolean open(Uri uri) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri));
            return true;
        } catch (ActivityNotFoundException ignored) {
            return false;   // nothing on the phone opens it: the page stays where it is
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (request == PICK && picked != null) {
            Uri[] files = null;
            if (result == RESULT_OK && data != null) {
                ClipData many = data.getClipData();
                if (many != null) {
                    files = new Uri[many.getItemCount()];
                    for (int i = 0; i < files.length; i++) files[i] = many.getItemAt(i).getUri();
                } else if (data.getData() != null) {
                    files = new Uri[]{data.getData()};
                }
            }
            picked.onReceiveValue(files);
            picked = null;
            return;
        }
        super.onActivityResult(request, result, data);
    }

    /**
     * This phone's own office, and nothing runs it: Android ended the app's process and came back to this screen, or
     * the office stopped while it was away ({@link Returned}). The first screen starts the office and opens it here
     * again; a page drawn with nothing behind it never recovers (DGO-4023). True when this screen gave way.
     *
     * @param opening there is no page yet: a core that is only starting is no office either. «פתיחת הלשכה» on the
     *                status screen, tapped after an update while the core started (26 s, measured), opened a page
     *                that was refused for good (DGO-4487). A machine that is the office itself, no core before it,
     *                answers as it did. A page already drawn stays: it finds the core again by itself.
     */
    private boolean startOffice(boolean opening) {
        String opened = getIntent().getStringExtra(URL);
        Uri u = opened == null ? null : Uri.parse(opened);
        boolean coming = opening && NativeService.running() && !NativeService.serving(this);
        if (u == null || !Returned.toNoOffice(u.getScheme(), u.getHost(), u.getPort(),
                NativeService.running() && !coming, EngineService.running() && !(coming && EngineService.behindCore()))) {
            return false;
        }
        toFirstScreen();
        return true;
    }

    /** The app's first screen instead of this one: it starts the office, waits until it answers, and opens it here. */
    private void toFirstScreen() {
        startActivity(new Intent(this, MainActivity.class));
        finish();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (web != null) web.saveState(out);   // none was made when the screen gave way to the first one
    }

    @Override
    @SuppressWarnings("deprecation")   // the framework Activity's own back, kept for Android 8–12
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onResume() {
        super.onResume();
        WakeService.resume(this);   // «היי עזריה», stopped since a restart while its switch is on (DGO-4180)
        if (startOffice(false)) return;
        NativeService.inFront(this);   // what kept the machine from starting, asked again once
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();   // a sign-in survives the app being closed
    }
}
