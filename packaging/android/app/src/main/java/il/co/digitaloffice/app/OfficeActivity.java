package il.co.digitaloffice.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.webkit.ConsoleMessage;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

/**
 * One office, full screen: its console, signed in through the office's own sign-in (its cookies are
 * kept), every app it serves inside it — as the console is in a browser. Links that are not the web
 * (mail, phone, a store) go to the phone; uploads use the phone's picker; downloads go to Downloads
 * with the office's session.
 */
public class OfficeActivity extends Activity {

    static final String URL = "url";
    private static final int PICK = 1;
    private static final int CAMERA = 2;

    private WebView web;
    private ValueCallback<Uri[]> picked;
    private PermissionRequest asking;   // a page's camera request, held while Android's own dialog is up
    private boolean dialog;             // Android's camera dialog is up (one requestPermissions at a time)

    /**
     * The one way to an office's page, and one window for all of them (DGO-4040). Every open used to put another
     * OfficeActivity, with a WebView of its own, on top of the last: the console opened first stayed alive underneath,
     * and came back into view, old, on the way between apps. The window already there takes the address instead
     * ({@link #onNewIntent}), and the screens above it end.
     */
    static void show(android.content.Context c, String url) {
        c.startActivity(new Intent(c, OfficeActivity.class).putExtra(URL, url)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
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

    @SuppressLint("SetJavaScriptEnabled")   // the console is a JavaScript app
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (startOffice()) return;
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);   // a meeting's audio and video
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);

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
            // join screen said the browser blocks the camera (DGO-3799). See camera().
            @Override
            public void onPermissionRequest(PermissionRequest r) {
                camera(r);
            }

            @Override
            public void onPermissionRequestCanceled(PermissionRequest r) {
                if (asking == r) asking = null;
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

    /**
     * The camera, and nothing else, to this DGO's own pages, once the owner gave it to the app (DGO-3799). The join
     * screen scans the QR the console shows; the WebView asks the app for VIDEO_CAPTURE, and the app asks Android —
     * its own dialog, the first time only — before it answers. Any other resource a page asks for (the microphone,
     * a protected media id) is refused as before, and so is every page that is not {@link #ours}.
     */
    private void camera(PermissionRequest r) {
        boolean video = false;
        for (String what : r.getResources()) {
            if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(what)) video = true;
        }
        String opened = getIntent().getStringExtra(URL);
        if (!video || !ours(r.getOrigin(), opened == null ? null : Uri.parse(opened))) {
            r.deny();
            return;
        }
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            r.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
            return;
        }
        // One dialog at a time. While Android's is up, a newer request takes the held one's place and is answered by
        // that same dialog: a second requestPermissions would be cancelled at once with empty results, and both
        // pages refused right after the owner pressed Allow (the second reader, DGO-3799).
        if (asking != null) asking.deny();
        asking = r;
        if (dialog) return;
        dialog = true;
        requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA);
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        if (request != CAMERA) {
            super.onRequestPermissionsResult(request, permissions, results);
            return;
        }
        dialog = false;
        PermissionRequest r = asking;
        asking = null;
        if (r == null) return;   // the page gave up meanwhile (onPermissionRequestCanceled)
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) {
            r.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
        } else {
            r.deny();   // the page says why (connect.js cameraFailed: NotAllowedError) and how to give it later
        }
    }

    /** Whether a page's origin is this DGO's own, by the rule of {@link CameraOrigins}. */
    private static boolean ours(Uri origin, Uri opened) {
        if (origin == null) return false;
        return CameraOrigins.ours(origin.getScheme(), origin.getHost(), origin.getPort(),
                opened == null ? null : opened.getScheme(), opened == null ? null : opened.getHost());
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
        // The system's download service resolves names with the platform's resolver, which knows `localhost`
        // but not `console.localhost` (the WebView resolves *.localhost itself): this phone's own office is
        // left to the browser, as are a file the page made itself (blob:, data: — nothing to fetch again)
        // and Android 8–9, where Downloads needs a storage permission this app does not ask for.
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
     */
    private boolean startOffice() {
        String opened = getIntent().getStringExtra(URL);
        Uri u = opened == null ? null : Uri.parse(opened);
        if (u == null || !Returned.toNoOffice(u.getScheme(), u.getHost(), u.getPort(), NativeService.running(), EngineService.running())) {
            return false;
        }
        startActivity(new Intent(this, MainActivity.class));
        finish();
        return true;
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
        if (startOffice()) return;
        NativeService.inFront(this);   // what kept the machine from starting, asked again once
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();   // a sign-in survives the app being closed
    }
}
