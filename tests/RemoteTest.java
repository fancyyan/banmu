package io.github.fancyyan.banmu;

import java.io.*;
import java.net.InetAddress;
import java.util.Arrays;
import static java.nio.charset.StandardCharsets.*;

public final class RemoteTest {
    static final String HOST = "192.168.1.8:8765";
    static final String PIN = "X-Pair: 01234567\r\n";
    static int calls;
    static String command;
    static byte[] file;
    static final Remote.Endpoint api = new Remote.Endpoint(HOST, "01234567", "page".getBytes(UTF_8),
        (cmd, bytes) -> { calls++; command = cmd; file = bytes; return "{\"ok\":true}"; });
    static void check(boolean ok) { if (!ok) throw new AssertionError(); }
    static String request(int code, String line, String headers, String payload) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        int before = calls;
        byte[] request = (line+" HTTP/1.1\r\nHost: "+HOST+"\r\n"+headers+"\r\n"+payload).getBytes(UTF_8);
        api.handle(new ByteArrayInputStream(request), out);
        String result = out.toString("UTF-8");
        check(result.contains("Referrer-Policy: same-origin\r\n"));
        check(result.startsWith("HTTP/1.1 "+code+" "));
        String body = result.substring(result.indexOf("\r\n\r\n")+4);
        check(result.contains("Content-Length: " + body.getBytes(UTF_8).length+"\r\n"));
        if (code != 200) check(body.contains("\"ok\":false") && calls == before);
        return body;
    }
    public static void main(String[] args) throws Exception {
        InetAddress a = InetAddress.getByName("192.168.1.8"), b = InetAddress.getByName("192.168.1.130");
        check(Remote.allowed(a,24,b) && !Remote.allowed(a,25,b));
        check(!Remote.allowed(a,24,InetAddress.getByName("127.0.0.1")));
        check("page".equals(request(200,"GET /","","")));
        String ctrl="POST /control", sub="POST /srt", size="Content-Length: 4\r\n";
        request(200,ctrl,PIN+size+"Origin: http://"+HOST+"\r\n","play");
        check(calls==1 && "play".equals(command) && file==null);
        String raw="字幕\r\n";
        request(200,sub,PIN+"Content-Length: 8\r\n",raw);
        check(calls==2 && "upload".equals(command) && Arrays.equals(file,raw.getBytes(UTF_8)));
        request(404,"GET /srt","","");
        request(404,"OPTIONS /control","","");
        request(403,ctrl,PIN+size+"Origin: http://other\r\n","play");
        request(403,ctrl,PIN+size+"Origin: null\r\n","play");
        request(400,ctrl,PIN+size+"Host: fake\r\n","play");
        request(400,ctrl,PIN+size+size,"play");
        request(400,ctrl,PIN+size+"Transfer-Encoding: chunked\r\n","play");
        request(400,ctrl,PIN+size,"ab");
        request(400,ctrl,PIN+size,"a中");
        request(413,sub,PIN+"Content-Length: 4194305\r\n","");
        request(415,sub,PIN+size+"Content-Type: multipart/form-data\r\n","abcd");
        for (int i=0;i<6;i++) request(403,ctrl,size+"X-Pair: 99999999\r\n","play");
        request(429,ctrl,size+PIN,"play");
        System.out.println("RemoteTest OK");
    }
}
