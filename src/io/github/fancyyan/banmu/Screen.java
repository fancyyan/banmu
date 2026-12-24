package io.github.fancyyan.banmu;

import android.app.*;
import android.content.*;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.provider.Settings;
import android.util.*;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.util.Locale;
import java.util.concurrent.*;
import org.json.JSONObject;
import org.json.JSONArray;
import java.util.ArrayDeque;

/** Only renders user-provided text. It never accesses playback or the display buffer. */
public final class Screen extends Service {
    final class Link extends Binder { Screen service(){return Screen.this;} }
    final Link link=new Link();
    final Handler ui=new Handler(Looper.getMainLooper());
    final Clock clock=new Clock();
    final ExecutorService io=Executors.newSingleThreadExecutor();
    Track track;
    String label="未载入字幕";
    String note="先运行测试，再切换到 Apple TV 的 HDMI 输入";
    Remote remote;
    boolean automatic, homeVisible;
    Direct direct;
    private volatile boolean directMode;
    private volatile int directId;
    boolean pinPending;
    JSONArray devices;
    String directStatus="", alert="";
    private long alertUntil;
    private boolean directConnected;
    boolean standalone(){return directMode;}
    boolean paired(){return direct!=null && direct.paired();}
    void clearPrompt(){
        devices=null;pinPending=false;
    }
    void announce(String text){
        alert=text;alertUntil=text.isEmpty()?0:SystemClock.elapsedRealtime()+9000;
    }
    String visibleMessage(){
        return directMode && SystemClock.elapsedRealtime()<alertUntil ? alert : syncNote();
    }
    private void disconnect(){
        directConnected=false;lastContact=0;inbox.clear();speechAt=0;panel=new JSONObject();
        if(clock.playing)perform("pause");
    }
    // DirectController delivers events on the main thread. Keep PIN/discovery
    // prompts here so returning from the HDMI input can recreate the activity.
    void directEvent(String type,String text){
        if(closed || !directMode)return;
        switch(type){
            case "devices":
                try{devices=new JSONArray(text);}catch(Exception bad){devices=new JSONArray();}
                directStatus="请选择 Apple TV 或手动输入地址";
                return;
            case "pin":
                pinPending=true;devices=null;
                directStatus="切换到 HDMI 查看验证码，再回伴幕输入";
                return;
            case "paired":
                clearPrompt();
                getSharedPreferences("automatic",0).edit().putBoolean("directWanted",true).apply();
                announce("Apple TV 配对成功，切换到 HDMI 播放 HBO Max");
                break;
            case "error":
                clearPrompt();announce(text);break;
            case "key":
                announce(text);return;
            case "connected":
                directConnected=true;lastContact=SystemClock.elapsedRealtime();break;
            case "disconnected":
                disconnect();break;
            case "state":
                break;
            default:return;
        }
        directStatus=text;
    }
    HouseLink house;
    private boolean creatingHouse;
    private int houseId;
    private final ArrayDeque<String> inbox=new ArrayDeque<>();
    JSONObject panel=new JSONObject();
    private long lastContact;
    boolean online(){return (!directMode||directConnected) && lastContact>0 && SystemClock.elapsedRealtime()-lastContact<16000;}
    String syncNote(){
        if(!automatic)return note;
        if(directMode)return online() ? panel.optString("sync","已连接，等待 HBO Max 正片") : directStatus;
        if(house==null)return note;
        if(!house.paired())return "请在可信家庭网络完成一次配对。开启后会在电视开机时尝试恢复自动跟随。";
        if(!online())return "已记住 Mac，等待后台连接。请保持 Mac 登录并连接家庭网络";
        return panel.optString("sync","已连接，等待 HBO Max 正片");
    }
    String enqueue(String cmd){
        if(!automatic || !online())return directMode?"等待 Apple TV 连接":"等待 Mac 连接";
        if(directMode && (cmd.equals("resetTiming") ||
                cmd.matches("align:[a-f0-9]{16}:[0-9]{1,9}:[0-9]{1,9}"))){
            if(inbox.size()>=12)return "指令过多，请稍候";
            inbox.add(cmd);return "";
        }
        if(!cmd.matches("(?:search:[!-~]{1,960}|choose:[1-9][0-9]{0,2}|bind:[1-9][0-9]{0,2}|offset:-?(?:500|1000|5000)|refresh|mute|resumeAuto)"))
            return "不支持的指令";
        if(inbox.size()>=12)return "指令过多，请稍候";
        inbox.add(cmd);return "";
    }
    private final Runnable checkHouse=new Runnable(){
        public void run(){
            if(!automatic || closed)return;
            if(directMode){
                if(!online() && clock.playing)perform("pause");
                ui.postDelayed(this,2500);
                return;
            }
            if(house!=null && !online() && !house.currentInterface()){
                house.close();house=null;houseId++;inbox.clear();lastContact=0;
            }
            if(house==null)openHouse();
            if(clock.playing && !online())perform("pause");
            ui.postDelayed(this,5000);
        }
    };
    private void openHouse(){
        if(creatingHouse||closed||!automatic||directMode||house!=null)return;
        creatingHouse=true;
        final int g=++houseId;
        io.execute(()->{
            try{
                HouseLink h=new HouseLink(getApplicationContext(),(cmd,data)->request(g,cmd,data,true));
                if(closed){h.close();return;}
                ui.post(()->{
                    creatingHouse=false;
                    if(closed||!automatic||g!=houseId){h.close();return;}
                    house=h;
                });
            }catch(Exception e){
                ui.post(()->{creatingHouse=false;if(automatic&&g==houseId)note="暂时无法建立安全连接，等待家庭网络后自动重试";});
            }
        });
    }
    void startAuto(){startAuto(false);}
    void startAuto(boolean local){
        if(closed||automatic)return;
        if(!Settings.canDrawOverlays(this)){note="请先允许悬浮窗";return;}
        if(local&&direct==null){note="此版本未包含直连组件";return;}
        if(clock.playing)perform("pause");
        automatic=true;directId++;directMode=local;
        if(remote!=null||opening)closeRemote();
        alertUntil=0;directStatus=paired()?"正在连接 Apple TV":"请查找 Apple TV，或手动输入它的 IP 地址";
        note="正在准备自动跟随";
        try{
            manage();
            getSharedPreferences("automatic",0).edit().putBoolean("wanted",!local)
                .putBoolean("directWanted",local&&paired()).apply();
            checkHouse.run();
            if(local)direct.start();
        }
        catch(RuntimeException e){stopAuto(true);note="请在电视上重新打开伴幕";}
    }
    void stopAuto(boolean remember){
        if(remember)getSharedPreferences("automatic",0).edit().putBoolean("wanted",false).putBoolean("directWanted",false).apply();
        if(!automatic)return;
        if(remote!=null||opening)closeRemote();
        automatic=false;houseId++;ui.removeCallbacks(checkHouse);
        if(directMode){
            directMode=false;directId++;clearPrompt();directConnected=false;direct.stop();
        }
        if(house!=null)house.close();
        house=null;inbox.clear();speechAt=0;panel=new JSONObject();lastContact=0;
        clock.reset(0);remove();track=null;label="未载入字幕";note="自动跟随已关闭";manage();
    }
    void forgetApple(){
        if(!directMode)return;
        getSharedPreferences("automatic",0).edit().putBoolean("directWanted",false).apply();
        if(remote!=null||opening)closeRemote();
        clearPrompt();disconnect();
        directStatus="正在解除配对…";alertUntil=0;direct.forget();
    }
    void forgetMac(){
        if(!directMode)stopAuto(true);
        try{HouseLink.forget(getApplicationContext());note="已解除 Mac 配对";}
        catch(IllegalStateException e){note="未能保存，请重试解除配对";}
    }
    void home(boolean visible){
        homeVisible=visible;
        if(visible){
            ui.removeCallbacks(afterSwitch);
            hideHint.run();
        }else if(hintUntil>SystemClock.elapsedRealtime())scheduleHint();
        if(automatic&&visible&&clock.playing)perform("pause");
    }
    private WindowManager windows;
    private TextView overlay, pairingHint;
    private long speechAt, hintUntil;
    // Some Xiaomi firmware closes apps with an existing overlay when
    // leaving the launcher. Attach the PIN only once the switch is over.
    private final Runnable afterSwitch=this::showPairingHint;
    private void scheduleHint(){
        ui.removeCallbacks(afterSwitch);
        if(!homeVisible)ui.postDelayed(afterSwitch,2000);
    }
    private void cancelHint(){
        hintUntil=0;
        ui.removeCallbacks(afterSwitch);
        ui.removeCallbacks(hideHint);
        hideHint.run();
    }
    private final Runnable hideHint=()->{
        if(pairingHint!=null){
            try{windows.removeViewImmediate(pairingHint);}catch(RuntimeException ignored){}
            pairingHint=null;
        }
    };
    // Only after an explicit user request to open the LAN remote. The PIN is
    // displayed locally, above HDMI, until the phone pairs or two minutes pass.
    private void showPairingHint(){
        long remaining=hintUntil-SystemClock.elapsedRealtime();
        if(homeVisible || remaining<=0 || !directMode || remote==null ||
                pairingHint!=null || !Settings.canDrawOverlays(this))return;
        try{
            DisplayMetrics dm=new DisplayMetrics();
            windows.getDefaultDisplay().getRealMetrics(dm);
            float u=Math.min(dm.widthPixels/960f,dm.heightPixels/540f);
            TextView v=new TextView(this);
            v.setText("伴幕  ·  手机遥控      "+remote.url()+"      配对码   "+remote.pin());
            v.setTextSize(TypedValue.COMPLEX_UNIT_PX,16*u);
            v.setTextColor(Color.WHITE);v.setGravity(Gravity.CENTER);
            v.setPadding((int)(16*u),(int)(8*u),(int)(16*u),(int)(8*u));
            v.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            GradientDrawable bg=new GradientDrawable();bg.setColor(0xe6192438);
            bg.setCornerRadius(10*u);v.setBackground(bg);
            int flags=WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE|WindowManager.LayoutParams.FLAG_SECURE;
            WindowManager.LayoutParams params=new WindowManager.LayoutParams(-2,-2,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,flags,PixelFormat.TRANSLUCENT);
            params.gravity=Gravity.TOP|Gravity.CENTER_HORIZONTAL;params.y=(int)(20*u);
            windows.addView(v,params);
            pairingHint=v;
            ui.postDelayed(hideHint,remaining);
        }catch(RuntimeException ignored){} // PIN stays accessible in Home.
    }
    private String submitSpeech(String cmd){
        if(!directMode || !online() || !panel.optBoolean("canListen") ||
           !cmd.matches("speech:[a-f0-9]{16}:[0-9]{1,5}:[A-Za-z0-9%']{10,960}") ||
           !cmd.substring(7,23).equals(panel.optString("listenId")))
            return "播放进度已变化，请在对白时重新听写";
        if(!inbox.isEmpty() || speechAt!=0)return "请等上次操作完成后重试";
        speechAt=SystemClock.elapsedRealtime();
        inbox.add(cmd);
        return "";
    }
    private JSONArray pendingCommands(){
        JSONArray result=new JSONArray();
        for(String cmd:inbox){
            if(cmd.startsWith("speech:")){
                String[] split=cmd.split(":",4);
                long age=Integer.parseInt(split[2])+SystemClock.elapsedRealtime()-speechAt;
                if(age>36000)continue;
                cmd="speech:"+split[1]+":"+age+":"+split[3];
            }
            result.put(cmd);
        }
        inbox.clear();speechAt=0;
        return result;
    }
    private String shown="";
    private int font=22, bottom=10;
    private boolean foreground, opening;
    private volatile boolean closed;
    private int generation;
    private static final String CHANNEL="subtitle";
    private static final String END="io.github.fancyyan.banmu.END";
    private static final long LIMIT=4*60*60*1000L;
    private final Runnable expire=()->{closeRemote();note="遥控已自动关闭，需要时可重新开启";};
    private final Runnable tick=new Runnable(){
        public void run(){
            if(!clock.playing||closed)return;
            long now=SystemClock.elapsedRealtime(), pos=clock.now(now);
            if(pos>=track.endMs()){
                clock.pause(now); remove(); note="字幕已结束"; manage(); return;
            }
            try{ show(track.textAt(pos)); }
            catch(RuntimeException e){ failOverlay();return; }
            ui.postDelayed(this,80);
        }
    };
    private void failOverlay(){
        clock.pause(SystemClock.elapsedRealtime()); remove();
        note="悬浮字幕无法显示，请检查系统悬浮窗权限"; manage();
    }
    @Override public IBinder onBind(Intent intent){return link;}
    @Override public void onCreate(){
        super.onCreate();
        windows=(WindowManager)getSystemService(WINDOW_SERVICE);
        if(Build.VERSION.SDK_INT>=26){
            NotificationChannel ch=new NotificationChannel(CHANNEL,"字幕播放",NotificationManager.IMPORTANCE_LOW);
            getSystemService(NotificationManager.class).createNotificationChannel(ch);
        }
        direct=Direct.create(this);
        SharedPreferences prefs=getSharedPreferences("automatic",0);
        if(prefs.getBoolean("directWanted",false)&&paired())startAuto(true);
        else if(HouseLink.remembered(this)&&prefs.getBoolean("wanted",false))startAuto();
    }
    @Override public int onStartCommand(Intent i,int flags,int id){
        if(i!=null && END.equals(i.getAction())) finishAll();
        if(!foreground)stopSelf(id);
        return automatic ? START_STICKY : START_NOT_STICKY;
    }
    private void manage(){
        boolean needed=!closed && (automatic || clock.playing || remote!=null);
        if(needed && !foreground){
            Intent home=new Intent(this,Home.class);
            Intent end=new Intent(this,Screen.class).setAction(END);
            PendingIntent tap=PendingIntent.getActivity(this,0,home,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            PendingIntent stop=PendingIntent.getService(this,1,end,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            Notification.Builder b=Build.VERSION.SDK_INT>=26?new Notification.Builder(this,CHANNEL):new Notification.Builder(this);
            Notification n=b.setContentTitle("伴幕").setContentText("返回伴幕可调整字幕或关闭遥控").setSmallIcon(R.drawable.mark)
                .setOngoing(true).setContentIntent(tap).addAction(0,"全部停止",stop).build();
            startForeground(11,n); foreground=true;
            startService(new Intent(this,Screen.class));
        }else if(!needed && foreground){
            stopForeground(true); foreground=false;stopSelf();
        }
    }
    private void remove(){
        ui.removeCallbacks(tick);
        if(overlay!=null){
            try{windows.removeViewImmediate(overlay);}catch(RuntimeException ignored){}
            overlay=null;
        }
        shown="";
    }
    private void show(String text){
        if(overlay==null){
            if(!Settings.canDrawOverlays(this))throw new IllegalStateException();
            DisplayMetrics dm=new DisplayMetrics();
            windows.getDefaultDisplay().getRealMetrics(dm);
            float u=Math.min(dm.widthPixels/960f,dm.heightPixels/540f);
            TextView v=new TextView(this);
            v.setTextColor(Color.WHITE);
            v.setTextSize(TypedValue.COMPLEX_UNIT_PX,font*u);
            v.setMaxWidth((int)(dm.widthPixels*0.90));
            v.setMaxLines(4);
            v.setGravity(Gravity.CENTER);
            v.setTextDirection(View.TEXT_DIRECTION_LOCALE);
            v.setShadowLayer(3*u,0,u,0xff000000);
            v.setPadding((int)(10*u),(int)(2*u),(int)(10*u),(int)(2*u));
            GradientDrawable bg=new GradientDrawable();bg.setColor(0xaa000000);bg.setCornerRadius(5*u);v.setBackground(bg);
            v.setVisibility(View.INVISIBLE);
            int type=Build.VERSION.SDK_INT>=26 ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY : WindowManager.LayoutParams.TYPE_PHONE;
            int flags=WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;
            WindowManager.LayoutParams params=new WindowManager.LayoutParams(-2,-2,type,flags,PixelFormat.TRANSLUCENT);
            params.gravity=Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL;
            params.y=dm.heightPixels*bottom/100;
            windows.addView(v,params);
            overlay=v;
        }
        if(!text.equals(shown)){
            shown=text;overlay.setText(text);
            overlay.setVisibility(text.isEmpty()?View.INVISIBLE:View.VISIBLE);
        }
    }
    private void redraw(){
        remove();
        if(clock.playing)tick.run();
    }
    void load(Track next,String name){
        track=next;label=name;clock.reset(track.endMs());remove();
        note="已载入 "+track.size()+" 条字幕，第一条在 "+time(track.firstMs())+"。请对齐影片时间后开始";
        manage();
    }
    void loadDemo(){
        try(InputStream in=getAssets().open("test.srt")){load(Track.read(in),"90 秒显示测试");}
        catch(IOException ex){note="无法读取测试字幕";}
    }
    void loadFile(android.net.Uri uri){
        note="正在检查字幕文件";
        io.execute(()->{
            try(InputStream in=getContentResolver().openInputStream(uri)){
                if(in==null)throw new IOException();
                Track t=Track.read(in);
                ui.post(()->{if(!closed&&!automatic)load(t,"本地 SRT");});
            }catch(Exception e){ui.post(()->note="无法读取，需小于等于 4 MB 的 SRT 文件");}
        });
    }
    static String time(long ms){
        long s=ms/1000;
        return String.format(Locale.US,"%02d:%02d:%02d",s/3600,s/60%60,s%60);
    }
    long pos(){return clock.now(SystemClock.elapsedRealtime());}
    String perform(String cmd){
        long t=SystemClock.elapsedRealtime();
        if("status".equals(cmd))return "";
        if("demo".equals(cmd)){loadDemo();return "";}
        if(track==null)return "请先载入 SRT 或测试字幕";
        if("play".equals(cmd)||"restart".equals(cmd)){
            if(!Settings.canDrawOverlays(this))return "请在电视上允许伴幕显示悬浮窗";
            if("restart".equals(cmd))clock.seek(t,0);
            clock.play(t);
            try {manage();note="字幕计时中。切换输入源前请暂停，回到 HDMI 后再用网页开始";redraw();}
            catch(RuntimeException ex){failOverlay();}
            return clock.playing ? "" : note;
        }
        if("stop".equals(cmd)||"pause".equals(cmd)){
            clock.pause(t);if("stop".equals(cmd))clock.seek(t,0);
            remove();note="stop".equals(cmd)?"已停止，字幕时间归零":"已暂停";
            manage();return "";
        }
        try{
            if(cmd.startsWith("step:"))clock.step(t,Math.max(-3600000,Math.min(3600000,Long.parseLong(cmd.substring(5)))));
            else if(cmd.startsWith("seek:"))clock.seek(t,Long.parseLong(cmd.substring(5)));
            else if("up".equals(cmd))bottom=Math.min(70,bottom+4);
            else if("down".equals(cmd))bottom=Math.max(2,bottom-4);
            else if("larger".equals(cmd))font=Math.min(38,font+2);
            else if("smaller".equals(cmd))font=Math.max(14,font-2);
            else return "未知操作";
        }catch(NumberFormatException ex){return "时间无效";}
        note="字幕时间 "+time(pos())+"     字号 "+font+"     距底部 "+bottom+"%";
        redraw();manage();return "";
    }
    void act(String cmd){
        String error=perform(cmd);
        if(!error.isEmpty())note=error;
    }
    private byte[] page() throws IOException {
        try(InputStream in=getAssets().open("remote.html"); ByteArrayOutputStream buf=new ByteArrayOutputStream()){
            byte[] b=new byte[4096];int n;
            while((n=in.read(b))>0)buf.write(b,0,n);
            return buf.toByteArray();
        }
    }
    void toggleRemote(){
        if(remote!=null){closeRemote();note="网页遥控已关闭";return;}
        if(opening)return;
        opening=true;int g=++generation;note="正在查找家庭网络";
        io.execute(()->{
            try{
                Remote r=new Remote(page(),(c,s)->request(g,c,s,false));
                ui.post(()->{
                    opening=false;
                    if(closed||g!=generation){r.close();return;}
                    remote=r;
                    try{manage();note="同网浏览器配对。先暂停字幕，切回 HDMI 再从网页开始。仅在可信网络使用，4 小时后关闭";
                        ui.postDelayed(expire,LIMIT);
                        if(directMode){
                            hintUntil=SystemClock.elapsedRealtime()+120000;
                            scheduleHint();
                        }
                    }catch(RuntimeException ex){closeRemote();note="启动失败，请回到主界面后重试";}
                });
            }catch(Exception e){ui.post(()->{opening=false;note="未找到可用的内网地址，请检查 Wi-Fi 或网线";});}
        });
    }
    String directRequest(String command,byte[] data){
        int token=directId;
        if(!directMode || closed || Looper.myLooper()==Looper.getMainLooper())return error("直连已关闭");
        return request(token,command,data,true,true);
    }
    private String request(int g,String command,byte[] data,boolean secure){
        return request(g,command,data,secure,false);
    }
    private String request(int g,String command,byte[] data,boolean secure,boolean local){
        try{
            Track incoming=data==null?null:Track.read(new ByteArrayInputStream(data));
            FutureTask<String> task=new FutureTask<>(()->{
                if(closed || (secure ? !automatic || (local ? !directMode || g!=directId
                        : directMode || house==null || g!=houseId) : g!=generation||remote==null))
                    return error("连接已关闭");
                if(secure)lastContact=SystemClock.elapsedRealtime();
                else if(hintUntil!=0)cancelHint();
                boolean poll=secure && "inbox".equals(command);
                String why="";
                if(secure&&command!=null&&command.startsWith("panel:")){
                    byte[] bytes=Base64.decode(command.substring(6),Base64.NO_WRAP);
                    panel=new JSONObject(new String(bytes,"UTF-8"));
                }else if(automatic && !secure && !"status".equals(command)
                         && !command.matches("up|down|smaller|larger")){
                    if(data!=null)return error("自动跟随已开启，请在电视关闭后再手动上传");
                    if(command.equals("resetTiming") || command.startsWith("align:"))
                        return error("请在电视上选择对白");
                    why=command.startsWith("speech:")?submitSpeech(command):enqueue(command);
                }else if(!poll){
                    if(incoming!=null)load(incoming,local?"电视直连 SRT":"局域网 SRT");
                    else if(secure && homeVisible && "play".equals(command))why="";
                    else why=perform(command);
                }
                JSONObject response=new JSONObject().put("ok",why.isEmpty()).put("message",why.isEmpty()?note:why)
                    .put("loaded",track!=null).put("label",label).put("playing",clock.playing)
                    .put("pos",pos()).put("end",track==null?0:track.endMs())
                    .put("auto",automatic).put("direct",directMode).put("online",online()).put("home",homeVisible);
                if(poll){
                    response.put("commands",pendingCommands());
                }
                if(!secure && automatic){
                    response.put("sync",syncNote());
                    if(directMode){
                        // Only the paired phone sees the media clock. Engine
                        // relies on the raw SRT clock in the secure response.
                        boolean live=online() && panel.has("mediaPosMs");
                        boolean active=live && track!=null && panel.optBoolean("trackActive");
                        response.put("trackActive",active).put("loaded",active)
                                .put("label",active?label:"").put("playing",active && clock.playing)
                                .put("pos",live?panel.optLong("mediaPosMs"):0)
                                .put("end",live?panel.optLong("mediaDurationMs"):0);
                        if(live){
                            for(String field : new String[]{"mediaPosMs","mediaDurationMs","paused",
                                    "provider","speechState","canListen","listenId","movieReview",
                                    "offsetMs","timingSaved"})
                                if(panel.has(field))response.put(field,panel.opt(field));
                        }
                    }
                    if(online())response.put("choices",panel.optJSONArray("choices")).put("files",panel.optJSONArray("files"));
                }
                return response.toString();
            });
            ui.post(task);
            try{return task.get(4,TimeUnit.SECONDS);}finally{task.cancel(false);}
        }catch(IOException e){return error("SRT 读取失败，请检查时间轴或编码");}
        catch(Exception e){return error("电视暂无响应");}
    }
    private static String error(String msg){return "{\"ok\":false,\"message\":"+JSONObject.quote(msg)+"}";}
    private void closeRemote(){
        generation++;ui.removeCallbacks(expire);
        cancelHint();
        if(speechAt!=0){inbox.removeIf(c->c.startsWith("speech:"));speechAt=0;}
        if(remote!=null)remote.close();
        remote=null;manage();
    }
    // Android system service diagnostics only. Omit titles, text, addresses and identifiers.
    @Override protected void dump(FileDescriptor fd,PrintWriter out,String[] args){
        if(args==null || args.length!=1 || !"banmu-status".equals(args[0])){
            super.dump(fd,out,args);return;
        }
        if(directMode && direct!=null){
            out.println("opensubtitles="+direct.hasKey()+" movieReview="+panel.optString("movieReview","idle"));
            String source=panel.optString("provider","");
            if(!source.matches("OpenSubtitles[.]com|OpenSubtitles v3|The Subtitle DB|本地字幕库"))source="unknown";
            out.println("source="+source+" speech="+panel.optString("speechState","idle")+
                " ready="+panel.optBoolean("canListen")+" remote="+(remote!=null)+" hint="+(pairingHint!=null));
            out.println("mediaLive="+(online() && panel.has("mediaPosMs"))+
                " trackActive="+(online() && track!=null && panel.optBoolean("trackActive"))+
                " choices="+(panel.has("choices")?panel.optJSONArray("choices").length():0));
            String pin=direct.importPin();
            if(!pin.isEmpty())out.println("importPin="+pin);
        }
        out.println("direct="+directMode+" connected="+online()+" loaded="+(track!=null)
            +" playing="+clock.playing+" overlay="+(overlay!=null)+" home="+homeVisible);
        out.println("offsetMs="+panel.optInt("offsetMs",0)+" saved="+panel.optBoolean("timingSaved",false)
            +" paused="+panel.optBoolean("paused",false));
    }
    void finishAll(){
        stopAuto(!closed);
        clock.reset(0);remove();track=null;label="未载入字幕";
        closeRemote();note="字幕和遥控已关闭";
    }
    @Override public void onDestroy(){
        closed=true; finishAll();if(direct!=null)direct.destroy();io.shutdownNow();ui.removeCallbacksAndMessages(null);super.onDestroy();
    }
}
