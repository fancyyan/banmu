package io.github.fancyyan.banmu;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.io.*;
import java.net.*;
import java.security.*;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.*;
import java.util.concurrent.*;
import javax.net.ssl.*;
import javax.security.auth.x500.X500Principal;
import static java.nio.charset.StandardCharsets.*;

/** Native LAN client only. The Mac must pin the TV certificate before sending any secret. */
public final class HouseLink implements Closeable {
    private static final String STORE="AndroidKeyStore", ALIAS="banmu.lan.ec.v1";
    private static final String PREF="house_link", VERIFIER="verifier";
    private static final int PORT=8768;
    private static final Object LOCK=new Object();
    private static final SecureRandom RNG=new SecureRandom();
    private static long epoch;
    private final SharedPreferences prefs;
    private final Remote.Target target;
    private final String fingerprint, host;
    private final InterfaceAddress network;
    private final SSLSocketFactory tls;
    private final ServerSocket server=new ServerSocket();
    private final Set<Socket> clients=Collections.newSetFromMap(new ConcurrentHashMap<Socket,Boolean>());
    private final ThreadPoolExecutor pool=new ThreadPoolExecutor(0,3,15,TimeUnit.SECONDS,
            new SynchronousQueue<Runnable>(),r->new Thread(r,"HouseClient"));
    private final ScheduledThreadPoolExecutor timer=new ScheduledThreadPoolExecutor(
            1,r->new Thread(r,"HouseDeadline"));
    private long pinEpoch=-1, window;
    private String code;
    private int failures;
    private volatile boolean closed;

    public HouseLink(Context context, Remote.Target target) throws Exception {
        if(target==null) throw new IllegalArgumentException();
        this.target=target;
        prefs=context.getSharedPreferences(PREF,Context.MODE_PRIVATE);
        network=lan();
        host=network.getAddress().getHostAddress()+":"+PORT;
        Identity identity=identity();
        fingerprint=hex(sha(identity.cert.getEncoded()));
        SSLContext ssl=SSLContext.getInstance("TLS");
        ssl.init(new KeyManager[]{identity},null,RNG);
        tls=ssl.getSocketFactory();
        timer.setRemoveOnCancelPolicy(true);
        try {
            server.setReuseAddress(true);
            server.bind(new InetSocketAddress(network.getAddress(),PORT),5);
            new Thread(this::accept,"HouseLink").start();
        } catch(IOException|RuntimeException e) { close(); throw e; }
    }

    public boolean currentInterface(){
        try{return !closed && network.equals(lan());}
        catch(IOException|RuntimeException e){return false;}
    }
    public String url(){return "https://"+host+"/";}
    public String fingerprint(){return fingerprint;}
    static boolean remembered(Context c){return c.getSharedPreferences(PREF,Context.MODE_PRIVATE).contains(VERIFIER);}
    public boolean paired(){return prefs.contains(VERIFIER);}
    public String pin(){
        synchronized(LOCK){
            if(closed||paired())return "";
            if(pinEpoch!=epoch){
                code=String.format(Locale.US,"%08d",RNG.nextInt(100000000));
                pinEpoch=epoch; failures=0;
            }
            return code;
        }
    }

    /** Revoke the Mac and invalidate any old or in-flight PIN. Keep the TV certificate. */
    public static void forget(Context context){
        synchronized(LOCK){
            epoch++;
            if(!context.getSharedPreferences(PREF,Context.MODE_PRIVATE).edit().remove(VERIFIER).commit())
                throw new IllegalStateException("无法保存解除配对状态");
        }
    }

    private static byte[] sha(byte[] data){
        try{return MessageDigest.getInstance("SHA-256").digest(data);}
        catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }
    private static String hex(byte[] bytes){
        StringBuilder out=new StringBuilder(bytes.length*2);
        for(byte b:bytes)out.append(Character.forDigit((b&255)>>>4,16)).append(Character.forDigit(b&15,16));
        return out.toString();
    }

    // Use the platform's non-exportable key directly, selecting only this app's LAN alias.
    private static synchronized Identity identity() throws Exception {
        KeyStore ks=KeyStore.getInstance(STORE);
        ks.load(null);
        if(!ks.containsAlias(ALIAS)){
            KeyPairGenerator gen=KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC,STORE);
            gen.initialize(new KeyGenParameterSpec.Builder(ALIAS,
                    KeyProperties.PURPOSE_SIGN|KeyProperties.PURPOSE_VERIFY)
                    .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_NONE,KeyProperties.DIGEST_SHA256,KeyProperties.DIGEST_SHA384)
                    .setCertificateSubject(new X500Principal("CN=Banmu LAN"))
                    .setCertificateNotBefore(new Date(0))
                    .setCertificateNotAfter(new Date(4102444800000L))
                    .build());
            gen.generateKeyPair();
        }
        X509Certificate cert=(X509Certificate)ks.getCertificate(ALIAS);
        PrivateKey key=(PrivateKey)ks.getKey(ALIAS,null);
        if(cert==null||key==null)throw new KeyStoreException("电视证书不可用");
        cert.verify(cert.getPublicKey());
        return new Identity(cert,key);
    }
    private static final class Identity extends X509ExtendedKeyManager {
        final X509Certificate cert;
        final PrivateKey key;
        Identity(X509Certificate cert,PrivateKey key){this.cert=cert;this.key=key;}
        public String[] getClientAliases(String t,Principal[] p){return null;}
        public String chooseClientAlias(String[] t,Principal[] p,Socket s){return null;}
        public String[] getServerAliases(String t,Principal[] p){
            return "EC".equals(t)?new String[]{ALIAS}:null;
        }
        public String chooseServerAlias(String t,Principal[] p,Socket s){return "EC".equals(t)?ALIAS:null;}
        public String chooseEngineServerAlias(String t,Principal[] p,SSLEngine e){return chooseServerAlias(t,p,null);}
        public X509Certificate[] getCertificateChain(String a){
            return ALIAS.equals(a)?new X509Certificate[]{cert}:null;
        }
        public PrivateKey getPrivateKey(String a){return ALIAS.equals(a)?key:null;}
    }

    private static InterfaceAddress lan() throws IOException {
        Enumeration<NetworkInterface> all=NetworkInterface.getNetworkInterfaces();
        while(all!=null&&all.hasMoreElements()){
            NetworkInterface n=all.nextElement();
            if(!n.getName().matches("(eth|wlan|en|wifi)[0-9]+")||!n.isUp()||n.isLoopback()||n.isPointToPoint())continue;
            for(InterfaceAddress a:n.getInterfaceAddresses())
                if(a!=null&&Remote.allowed(a.getAddress(),a.getNetworkPrefixLength(),a.getAddress()))return a;
        }
        throw new IOException("请连接家庭 Wi-Fi 或有线局域网");
    }
    private void accept(){
        try{
            while(!closed){
                Socket s=server.accept();
                clients.add(s);
                if(closed||!Remote.allowed(network.getAddress(),network.getNetworkPrefixLength(),s.getInetAddress())){
                    drop(s);continue;
                }
                try{pool.execute(()->serve(s));}
                catch(RejectedExecutionException e){drop(s);}
            }
        }catch(IOException ignored){if(!closed)close();}
    }
    private void serve(Socket raw){
        ScheduledFuture<?> deadline=null;
        try{
            deadline=timer.schedule(()->release(raw),25,TimeUnit.SECONDS);
            raw.setSoTimeout(5000);
            try(SSLSocket s=(SSLSocket)tls.createSocket(raw,raw.getInetAddress().getHostAddress(),raw.getPort(),true)){
                s.setUseClientMode(false);
                s.setEnabledProtocols(new String[]{"TLSv1.2"});
                s.setEnabledCipherSuites(new String[]{"TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256",
                                                     "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384"});
                s.setSoTimeout(5000);
                s.startHandshake();
                handle(new BufferedInputStream(s.getInputStream()),s.getOutputStream());
            }
        }catch(IOException|RuntimeException ignored){
            // Do not log headers, client addresses, pairing data or subtitle text.
        }finally{
            if(deadline!=null)deadline.cancel(false);
            drop(raw);
        }
    }
    private static void release(Closeable c){try{c.close();}catch(IOException ignored){}}
    private void drop(Socket s){release(s);clients.remove(s);}
    @Override public void close(){
        closed=true;
        release(server);
        pool.shutdownNow();
        for(Socket s:clients)drop(s);
        timer.shutdownNow();
    }

    private static final class Fault extends Exception {
        private static final long serialVersionUID=1L;
        final int status;
        Fault(int status,String message){super(message);this.status=status;}
    }
    private static Fault bad(){return new Fault(400,"请求格式错误");}
    private static Fault denied(){return new Fault(403,"未授权或配对已失效");}
    private static boolean same(String a,String b){
        return b!=null&&MessageDigest.isEqual(a.getBytes(US_ASCII),b.getBytes(US_ASCII));
    }
    private void limit() throws Fault {
        long now=System.nanoTime();
        if(failures==0||now-window>=TimeUnit.SECONDS.toNanos(60)){window=now;failures=0;}
        if(failures>=5)throw new Fault(429,"请等一分钟再试");
    }
    private String pair(String provided,byte[] body) throws Fault {
        synchronized(LOCK){
            if(closed||paired())throw denied();
            String expected=pin();
            limit();
            if(expected.isEmpty()||!same(expected,provided)||!new String(body,US_ASCII).matches("[0-9a-f]{64}")){
                failures++;throw denied();
            }
            if(!prefs.edit().putString(VERIFIER,hex(sha(body))).commit()){
                prefs.edit().remove(VERIFIER).commit();
                throw new Fault(500,"配对未能保存");
            }
            code=null;epoch++;failures=0;
            return "{\"ok\":true}";
        }
    }
    private void authorize(String auth) throws Fault {
        synchronized(LOCK){
            if(closed||!paired())throw denied();
            limit();
            if(auth==null||!auth.matches("Bearer [0-9a-f]{64}")||
                    !same(hex(sha(auth.substring(7).getBytes(US_ASCII))),prefs.getString(VERIFIER,null))){
                failures++;throw denied();
            }
        }
    }

    private static String[] headers(InputStream in) throws IOException,Fault {
        byte[] buf=new byte[8192];
        for(int i=0;i<buf.length;i++){
            int b=in.read();
            if(b<0)throw new EOFException();
            if(b==13){
                if(in.read()!=10)throw bad();
                if(i>0&&buf[i-1]==10)return new String(buf,0,i-1,US_ASCII).split("\n");
                buf[i]=10;
            }else{
                if(b<32||b>126)throw bad();
                buf[i]=(byte)b;
            }
        }
        throw bad();
    }
    private String request(InputStream in) throws IOException,Fault {
        String[] lines=headers(in);
        if(lines.length<2||lines.length>64)throw bad();
        Map<String,String> h=new HashMap<>();
        for(int i=1;i<lines.length;i++){
            int sep=lines[i].indexOf(':');
            if(sep<1)throw bad();
            String key=lines[i].substring(0,sep).toLowerCase(Locale.US);
            if(!key.matches("[a-z0-9-]+")||h.put(key,lines[i].substring(sep+1).trim())!=null)throw bad();
        }
        if(closed||!host.equals(h.get("host"))||h.containsKey("origin")||h.containsKey("sec-fetch-site"))
            throw denied();
        if(h.containsKey("transfer-encoding")||h.containsKey("content-encoding")||h.containsKey("expect"))
            throw bad();
        String size=h.containsKey("content-length")?h.get("content-length"):"0";
        if(!size.matches("[0-9]{1,9}"))throw bad();
        int length=Integer.parseInt(size);
        if("GET /identity HTTP/1.1".equals(lines[0])){
            if(length!=0)throw bad();
            return "{\"fingerprint\":\""+fingerprint+"\",\"paired\":"+paired()+"}";
        }
        boolean upload="POST /srt HTTP/1.1".equals(lines[0]), pairing="POST /pair HTTP/1.1".equals(lines[0]);
        if(!upload&&!pairing&&!"POST /control HTTP/1.1".equals(lines[0]))
            throw new Fault(404,"请求路径或方法不支持");
        if(length==0||(pairing&&length!=64))throw bad();
        if(length>(upload?4194304:32768))throw new Fault(413,"内容过大");
        if(h.containsKey("content-type")&&h.get("content-type").toLowerCase(Locale.US).startsWith("multipart/"))
            throw new Fault(415,"请直接发送文件");
        String auth=h.get("authorization");
        if(!pairing)authorize(auth);
        byte[] body=new byte[length];
        new DataInputStream(in).readFully(body);
        if(pairing)return pair(h.get("x-pair"),body);
        authorize(auth); // The user may have revoked this client during a transfer.
        if(upload)return target.respond("upload",body);
        for(byte b:body)if(b<32||b>126)throw bad();
        String command=new String(body,US_ASCII);
        if(command.trim().isEmpty()||"upload".equals(command.trim()))throw bad();
        if(length>128&&!command.startsWith("panel:"))throw new Fault(413,"指令过长");
        return target.respond(command,null);
    }
    private void handle(InputStream in,OutputStream out) throws IOException {
        String reply;
        int status=200;
        try{reply=request(in);}
        catch(Fault f){status=f.status;reply="{\"ok\":false,\"message\":\""+f.getMessage()+"\"}";}
        catch(SocketTimeoutException e){status=408;reply="{\"ok\":false,\"message\":\"请求超时\"}";}
        catch(EOFException e){status=400;reply="{\"ok\":false,\"message\":\"请求不完整\"}";}
        catch(RuntimeException e){status=500;reply="{\"ok\":false,\"message\":\"操作失败\"}";}
        byte[] body=reply.getBytes(UTF_8);
        String header="HTTP/1.1 "+status+(status==200?" OK":" Error")+
                "\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff"+
                "\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: "+body.length+"\r\n\r\n";
        out.write(header.getBytes(US_ASCII));out.write(body);out.flush();
    }
}
