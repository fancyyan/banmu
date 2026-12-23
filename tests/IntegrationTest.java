package io.github.fancyyan.banmu;

import java.io.*;
import java.nio.file.*;
import static java.nio.charset.StandardCharsets.*;

public final class IntegrationTest {
    private static final String ADDRESS = "192.168.1.121:8765";
    private static final Clock timer = new Clock();
    private static Track captions;
    public static void main(String[] args) throws Exception {
        byte[] demo=Files.readAllBytes(Paths.get("assets/test.srt"));
        byte[] page=Files.readAllBytes(Paths.get("assets/remote.html"));
        Remote.Endpoint api=new Remote.Endpoint(ADDRESS,"31415926",page,(cmd,data)->{
            if("upload".equals(cmd)) {
                try { captions=Track.read(new ByteArrayInputStream(data)); }
                catch(IOException e){throw new AssertionError(e);}
                timer.reset(captions.endMs());
            }
            if("play".equals(cmd))timer.play(1000);
            if("pause".equals(cmd))timer.pause(17000);
            if(cmd.startsWith("step:"))timer.step(18000,Long.parseLong(cmd.substring(5)));
            return "{\"ok\":true}";
        });
        query(api,"srt",demo);
        assert captions.size()==18 && captions.firstMs()==0 && captions.endMs()==90000;
        query(api,"control","play".getBytes(UTF_8));
        assert captions.textAt(timer.now(8000)).contains("HDMI");
        query(api,"control","pause".getBytes(UTF_8));
        assert captions.textAt(timer.now(18000)).contains("HBO Max");
        query(api,"control","step:-5000".getBytes(UTF_8));
        assert timer.now(19000)==11000;
        assert captions.textAt(timer.now(20000)).contains("电视");
        StringBuilder movie=new StringBuilder();
        for(int i=0;i<2400;i++){
            long t=i*4L;
            movie.append(i+1).append('\n');
            movie.append(format(t)).append(" --> ").append(format(t+3)).append("\n第").append(i+1).append("行\n\n");
        }
        query(api,"srt",movie.toString().getBytes("UTF-8"));
        assert captions.size()==2400 && captions.textAt(9220000).equals("第2306行");
        assert captions.textAt(9599500).isEmpty();
        System.out.println("IntegrationTest passed: remote upload, 90s test, pause, resync, 160min synthetic SRT");
    }
    static String format(long t) {return String.format(java.util.Locale.ROOT,"%02d:%02d:%02d,000",t/3600,t/60%60,t%60);}
    static void query(Remote.Endpoint ep,String path,byte[] page) throws Exception {
        ByteArrayOutputStream b=new ByteArrayOutputStream(),result=new ByteArrayOutputStream();
        b.write(("POST /"+path+" HTTP/1.1\r\nHost: "+ADDRESS+"\r\nOrigin: http://"+ADDRESS+
              "\r\nX-Pair: 31415926\r\nContent-Length: "+page.length+"\r\n\r\n").getBytes(US_ASCII));
        b.write(page);
        ep.handle(new ByteArrayInputStream(b.toByteArray()),result);
        assert result.toString("UTF-8").endsWith("{\"ok\":true}");
    }
}
