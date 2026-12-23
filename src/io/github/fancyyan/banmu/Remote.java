package io.github.fancyyan.banmu;

import java.io.*;
import java.net.*;
import java.security.SecureRandom;
import java.util.*;
import java.util.concurrent.*;
import static java.nio.charset.StandardCharsets.*;

/** HTTP only, for temporary use on a trusted home network. */
public final class Remote implements Closeable {
    public interface Target { String respond(String command, byte[] srt); }

    private final ServerSocket listener;
    private final InterfaceAddress network;
    private final Endpoint endpoint;
    private final Thread acceptor;
    private final Set<Socket> clients = Collections.newSetFromMap(new ConcurrentHashMap<Socket,Boolean>());
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(0, 4, 10, TimeUnit.SECONDS,
            new SynchronousQueue<Runnable>(), r -> new Thread(r, "SrtClient"));
    private final ScheduledExecutorService timers = Executors.newSingleThreadScheduledExecutor(
            r -> new Thread(r, "SrtDeadline"));

    public Remote(byte[] html, Target target) throws IOException {
        if (html == null || target == null) throw new IllegalArgumentException();
        network = lan();
        String host = network.getAddress().getHostAddress() + ":8765";
        String code = String.format(Locale.US, "%08d", new SecureRandom().nextInt(100000000));
        endpoint = new Endpoint(host, code, html, target);
        listener = new ServerSocket();
        try {
            listener.setReuseAddress(true);
            listener.bind(new InetSocketAddress(network.getAddress(), 8765), 6);
            acceptor = new Thread(this::accept, "SrtRemote");
            acceptor.start();
        } catch (IOException | RuntimeException e) {
            release(listener);
            throw e;
        }
    }

    public String url() { return "http://" + endpoint.host + "/"; }
    public String pin() { return endpoint.pin; }

    private static InterfaceAddress lan() throws IOException {
        Enumeration<NetworkInterface> all = NetworkInterface.getNetworkInterfaces();
        while (all != null && all.hasMoreElements()) {
            NetworkInterface n = all.nextElement();
            if (n == null || !n.getName().matches("(eth|wlan|en|wifi)[0-9]+") ||
                    !n.isUp() || n.isLoopback() || n.isPointToPoint()) continue;
            for (InterfaceAddress a : n.getInterfaceAddresses()) {
                if (a != null && allowed(a.getAddress(), a.getNetworkPrefixLength(), a.getAddress())) return a;
            }
        }
        throw new IOException("请连接家庭 Wi-Fi 或有线局域网");
    }

    static boolean allowed(InetAddress local, int bits, InetAddress peer) {
        if (!(local instanceof Inet4Address) || !(peer instanceof Inet4Address) ||
                !local.isSiteLocalAddress() || !peer.isSiteLocalAddress() || bits < 8 || bits > 32) return false;
        byte[] a = local.getAddress(), b = peer.getAddress();
        for (int i = 0; i < bits; i++)
            if (((a[i / 8] ^ b[i / 8]) & (128 >> (i % 8))) != 0) return false;
        return true;
    }

    private void accept() {
        try {
            while (!listener.isClosed()) {
                Socket s = listener.accept();
                clients.add(s);
                if (listener.isClosed() || !allowed(network.getAddress(), network.getNetworkPrefixLength(), s.getInetAddress())) {
                    drop(s);
                    continue;
                }
                try { workers.execute(() -> serve(s)); }
                catch (RejectedExecutionException e) { drop(s); }
            }
        } catch (IOException ignored) {
            if (!listener.isClosed()) close();
        }
    }

    private void serve(Socket s) {
        ScheduledFuture<?> deadline = null;
        try {
            deadline = timers.schedule(() -> release(s), 30, TimeUnit.SECONDS);
            s.setSoTimeout(5000);
            endpoint.handle(new BufferedInputStream(s.getInputStream()), s.getOutputStream());
        } catch (IOException | RejectedExecutionException ignored) {
            // The client left, the deadline expired or the owner stopped the service.
        } finally {
            if (deadline != null) deadline.cancel(false);
            drop(s);
        }
    }

    private static void release(Closeable c) { try { c.close(); } catch (IOException ignored) {} }
    private void drop(Socket s) { release(s); clients.remove(s); }
    @Override public void close() {
        release(listener);
        workers.shutdownNow();
        for (Socket s : clients) drop(s);
        timers.shutdownNow();
        acceptor.interrupt();
    }

    static final class Endpoint {
        final String host, pin;
        final byte[] html;
        final Target target;
        private long start;
        private int failures;
        Endpoint(String host, String pin, byte[] html, Target target) {
            this.host = host; this.pin = pin; this.html = html; this.target = target;
        }

        // One shared limit also bounds attempts from multiple local addresses.
        private synchronized int auth(String code) {
            long now = System.nanoTime();
            if (failures == 0 || now - start >= TimeUnit.SECONDS.toNanos(30)) {
                start = now;
                failures = 0;
            }
            if (failures >= 6) return 429;
            if (pin.equals(code)) return 200;
            failures++;
            return 403;
        }

        void handle(InputStream in, OutputStream out) throws IOException {
            byte[] body;
            int status = 200;
            boolean page = false;
            try {
                String[] lines = headers(in);
                Map<String,String> h = new HashMap<>();
                for (int i = 1; i < lines.length; i++) {
                    int k = lines[i].indexOf(':');
                    if (k <= 0) throw bad();
                    String name = lines[i].substring(0, k).toLowerCase(Locale.US);
                    if (!name.matches("[a-z0-9-]+") || h.put(name, lines[i].substring(k+1).trim()) != null)
                        throw bad();
                }
                if (!host.equals(h.get("host")) || (h.containsKey("origin") &&
                        !("http://" + host).equals(h.get("origin")))) throw new Fault(403, "来源不符");
                if (h.containsKey("transfer-encoding") || h.containsKey("content-encoding") ||
                        h.containsKey("expect")) throw bad();
                String size = h.containsKey("content-length") ? h.get("content-length") : "0";
                if (!size.matches("[0-9]{1,9}")) throw bad();
                int length = Integer.parseInt(size);
                if ("GET / HTTP/1.1".equals(lines[0])) {
                    if (length != 0) throw bad();
                    page = true;
                    body = html;
                } else {
                    boolean upload = "POST /srt HTTP/1.1".equals(lines[0]);
                    if (!upload && !"POST /control HTTP/1.1".equals(lines[0])) throw new Fault(404,"请求路径或方法不支持");
                    if (h.containsKey("sec-fetch-site") && !"same-origin".equals(h.get("sec-fetch-site")))
                        throw new Fault(403, "来源不符");
                    if (h.containsKey("content-type") && h.get("content-type").toLowerCase(Locale.US).startsWith("multipart/"))
                        throw new Fault(415,"请直接发送字幕文件");
                    if (length == 0) throw bad();
                    if (length > (upload ? 4 * 1024 * 1024 : 1024)) throw new Fault(413, "内容过大");
                    int result = auth(h.get("x-pair"));
                    if (result != 200) throw new Fault(result, result == 429 ? "请等 30 秒再试" : "配对码错误");
                    byte[] data = new byte[length];
                    new DataInputStream(in).readFully(data);
                    String cmd = upload ? "upload" : new String(data, US_ASCII);
                    if (!upload && (!cmd.matches("[ -~]+") || cmd.trim().isEmpty() || "upload".equals(cmd.trim())))
                        throw bad();
                    body = target.respond(cmd, upload ? data : null).getBytes(UTF_8);
                }
            } catch (Fault e) {
                status = e.status; body = error(e.getMessage());
            } catch (SocketTimeoutException e) {
                status = 408; body = error("请求超时");
            } catch (EOFException e) {
                status = 400; body = error("内容不完整");
            } catch (RuntimeException e) {
                status = 500; body = error("操作失败");
            }
            String head = "HTTP/1.1 " + status + (status == 200 ? " OK" : " Error") +
                    "\r\nConnection: close\r\nCache-Control: no-store\r\nX-Frame-Options: DENY" +
                    "\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: same-origin" +
                    "\r\nContent-Security-Policy: default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'" +
                    "\r\nContent-Type: " + (page ? "text/html" : "application/json") +
                    "; charset=utf-8\r\nContent-Length: " + body.length + "\r\n\r\n";
            out.write(head.getBytes(US_ASCII)); out.write(body); out.flush();
        }

        private static String[] headers(InputStream in) throws IOException, Fault {
            byte[] buf = new byte[8192];
            for (int i = 0; i < buf.length; i++) {
                int b = in.read();
                if (b < 0) throw new EOFException();
                if (b == 13) {
                    if (in.read() != 10) throw bad();
                    if (i > 0 && buf[i-1] == 10)
                        return new String(buf, 0, i-1, US_ASCII).split("\n");
                    buf[i] = 10;
                } else {
                    if (b < 32 || b > 126) throw bad();
                    buf[i] = (byte)b;
                }
            }
            throw bad();
        }
        private static byte[] error(String message) {
            return ("{\"ok\":false,\"message\":\"" + message + "\"}").getBytes(UTF_8);
        }
        private static Fault bad() { return new Fault(400, "请求格式错误"); }
        private static final class Fault extends Exception {
            private static final long serialVersionUID = 1L;
            final int status;
            Fault(int status, String message) { super(message); this.status = status; }
        }
    }
}
