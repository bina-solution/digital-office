package il.co.digitaloffice.app;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.util.Base64;

import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.UnknownHostException;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * The one way out for the machine's fetch (DGO-3613): a CONNECT proxy on loopback whose every connection is
 * opened on the phone's network as it is now — on the internet and NOT metered — never the owner's data plan.
 * Android alone can bind a socket to a network (Network.bindSocket); the fetch itself is the native core's
 * (`libdgo.so be-child machine`, a child process built without cgo), which goes out only through here, so its
 * TLS is end to end and this sees bytes it cannot read. A tunnel whose network turns metered, or goes, is cut;
 * a CONNECT then is refused, and GET /network says why ({"network": "unmetered"|"metered"|"none"}) — the core
 * turns that into its refusal's code. Its token (random, per proxy) keeps the phone's other apps out; the core
 * is given it in its environment. Port 443 alone.
 */
final class Unmetered implements Closeable {

    static final String UNMETERED = "unmetered", METERED = "metered", NONE = "none";
    /** Where the core reads the proxy (machine.ProxyEnv). */
    static final String ENV = "DGO_MACHINE_PROXY";

    private final ConnectivityManager cm;
    private final ServerSocket server;
    private final String token;
    private final String auth;
    private final Set<Socket> open = ConcurrentHashMap.newKeySet();
    private volatile boolean closed;

    private Unmetered(ConnectivityManager cm) throws IOException {
        this.cm = cm;
        byte[] raw = new byte[24];
        new SecureRandom().nextBytes(raw);
        StringBuilder t = new StringBuilder();
        for (byte b : raw) t.append(String.format(Locale.ROOT, "%02x", b));
        token = t.toString();
        auth = "Basic " + Base64.encodeToString(("dgo:" + token).getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP);
        server = new ServerSocket(0, 16, InetAddress.getLoopbackAddress());
        Thread a = new Thread(this::accept, "unmetered");
        a.setDaemon(true);
        a.start();
    }

    static Unmetered open(Context c) throws IOException {
        return new Unmetered(c.getSystemService(ConnectivityManager.class));
    }

    /** The proxy as the core is given it: http://dgo:<token>@127.0.0.1:<port>. */
    String url() {
        return "http://dgo:" + token + "@127.0.0.1:" + server.getLocalPort();
    }

    /** The phone's network now, if a fetch may go out on it: on the internet and not metered; else null. */
    private Network network() {
        Network net = cm == null ? null : cm.getActiveNetwork();
        return net != null && still(net) ? net : null;
    }

    private String state() {
        Network net = cm == null ? null : cm.getActiveNetwork();
        NetworkCapabilities caps = net == null ? null : cm.getNetworkCapabilities(net);
        if (caps == null || !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) return NONE;
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) ? UNMETERED : METERED;
    }

    /** net still on the internet and unmetered: a tunnel's network, asked as its bytes flow. */
    private boolean still(Network net) {
        NetworkCapabilities caps = cm.getNetworkCapabilities(net);
        return caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED);
    }

    private void accept() {
        while (!closed) {
            Socket s;
            try {
                s = server.accept();
            } catch (IOException e) {
                return;   // closed
            }
            Thread t = new Thread(() -> serve(s), "unmetered-conn");
            t.setDaemon(true);
            t.start();
        }
    }

    private void serve(Socket client) {
        open.add(client);
        Socket up = null;
        try {
            client.setSoTimeout(20_000);
            InputStream in = client.getInputStream();
            OutputStream out = client.getOutputStream();
            String head = head(in);
            if (head == null) return;
            String[] lines = head.split("\r\n");
            String[] first = lines[0].split(" ");
            if (first.length != 3) {
                answer(out, "400 Bad Request", null);
                return;
            }
            if ("GET".equals(first[0]) && "/network".equals(first[1])) {
                if (!token(header(lines, "authorization"))) {
                    answer(out, "401 Unauthorized", null);
                    return;
                }
                answer(out, "200 OK", "{\"network\":\"" + state() + "\"}");
                return;
            }
            if (!"CONNECT".equals(first[0])) {
                answer(out, "405 Method Not Allowed", null);
                return;
            }
            if (!token(header(lines, "proxy-authorization"))) {
                answer(out, "407 Proxy Authentication Required", null);
                return;
            }
            int colon = first[1].lastIndexOf(':');
            String host = colon > 0 ? first[1].substring(0, colon) : "";
            if (host.startsWith("[") && host.endsWith("]")) host = host.substring(1, host.length() - 1);
            if (host.isEmpty() || !first[1].substring(colon + 1).equals("443")) {
                answer(out, "403 Forbidden", null);
                return;
            }
            Network net = network();
            if (net == null) {   // a data plan, or no network: GET /network says which
                answer(out, "403 Forbidden", null);
                return;
            }
            up = connect(net, host);
            open.add(up);
            client.setSoTimeout(0);
            out.write("HTTP/1.1 200 Connection established\r\n\r\n".getBytes(StandardCharsets.ISO_8859_1));
            out.flush();
            Socket u = up;
            Thread back = new Thread(() -> pump(u, client, net), "unmetered-back");
            back.setDaemon(true);
            back.start();
            pump(client, up, net);
        } catch (Exception ignored) {
            // the core sees its connection end, and asks /network why
        } finally {
            close(client);
            close(up);
            open.remove(client);
            if (up != null) open.remove(up);
        }
    }

    /** host:443 on net, its name resolved on net too: the socket bound to it, so it never moves to another. */
    private static Socket connect(Network net, String host) throws IOException {
        IOException last = null;
        for (InetAddress a : net.getAllByName(host)) {
            Socket s = new Socket();
            try {
                net.bindSocket(s);
                s.connect(new InetSocketAddress(a, 443), 20_000);
                return s;
            } catch (IOException e) {
                last = e;
                close(s);
            }
        }
        throw last != null ? last : new UnknownHostException(host);
    }

    /** from into to, until either ends — or net turns metered or goes (asked every two seconds): then both are cut. */
    private void pump(Socket from, Socket to, Network net) {
        try {
            InputStream in = from.getInputStream();
            OutputStream out = to.getOutputStream();
            byte[] buf = new byte[1 << 16];
            long asked = System.currentTimeMillis();
            for (int n; (n = in.read(buf)) > 0; ) {
                long now = System.currentTimeMillis();
                if (now - asked > 2000) {
                    asked = now;
                    if (!still(net)) break;
                }
                out.write(buf, 0, n);
            }
        } catch (IOException ignored) {
            // either side gone
        } finally {
            close(from);
            close(to);
        }
    }

    /** The request's head, to its blank line (at most 8 KiB), read a byte at a time: nothing after it is taken. */
    private static String head(InputStream in) throws IOException {
        StringBuilder b = new StringBuilder();
        while (b.length() < 8192) {
            int c = in.read();
            if (c < 0) return null;
            b.append((char) c);
            int n = b.length();
            if (n >= 4 && b.charAt(n - 4) == '\r' && b.charAt(n - 3) == '\n' && b.charAt(n - 2) == '\r' && b.charAt(n - 1) == '\n') {
                return b.substring(0, n - 4);
            }
        }
        return null;
    }

    /** The header carries this proxy's token: compared in constant time. */
    private boolean token(String given) {
        return given != null && java.security.MessageDigest.isEqual(
                auth.getBytes(StandardCharsets.US_ASCII), given.getBytes(StandardCharsets.US_ASCII));
    }

    private static String header(String[] lines, String name) {
        for (int i = 1; i < lines.length; i++) {
            int c = lines[i].indexOf(':');
            if (c > 0 && lines[i].substring(0, c).trim().equalsIgnoreCase(name)) return lines[i].substring(c + 1).trim();
        }
        return null;
    }

    private static void answer(OutputStream out, String status, String json) throws IOException {
        byte[] body = json == null ? new byte[0] : json.getBytes(StandardCharsets.UTF_8);
        String h = "HTTP/1.1 " + status + "\r\nContent-Length: " + body.length + "\r\nConnection: close\r\n"
                + (json == null ? "" : "Content-Type: application/json\r\n") + "\r\n";
        out.write(h.getBytes(StandardCharsets.ISO_8859_1));
        out.write(body);
        out.flush();
    }

    private static void close(Socket s) {
        if (s == null) return;
        try {
            s.close();
        } catch (IOException ignored) {
            // closed
        }
    }

    @Override
    public void close() {
        closed = true;
        try {
            server.close();
        } catch (IOException ignored) {
            // closed
        }
        for (Socket s : open) close(s);
        open.clear();
    }
}
