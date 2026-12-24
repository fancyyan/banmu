package io.github.fancyyan.banmu;

import android.app.*;
import android.content.*;
import android.graphics.*;
import android.graphics.drawable.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.TextUtils;
import android.text.InputType;
import android.view.inputmethod.EditorInfo;
import java.util.ArrayList;
import android.util.*;
import android.view.*;
import android.widget.*;
import java.util.Locale;

public final class Home extends Activity {
    static final int INK=0xff0A1324, MINT=0xff78edc3, TEXT=0xfff5f8ff, SOFT=0xffbdd0e7;
    float u;
    Screen s;
    Uri pending;
    boolean linked;
    final Handler ui=new Handler(Looper.getMainLooper());
    TextView status,clip,progress,message,remoteInfo;
    Button grant,play,remote,test,choose,second,third,settings;
    AlertDialog pinBox,deviceBox;
    boolean deferPin;
    boolean visible;
    TextView tips,subtitle;
    FrameLayout root;
    final ServiceConnection connection=new ServiceConnection(){
        public void onServiceConnected(ComponentName name,IBinder binder){
            s=((Screen.Link)binder).service();s.home(visible);if(pending!=null){s.loadFile(pending);pending=null;}refresh();
        }
        public void onServiceDisconnected(ComponentName name){s=null;}
    };
    int px(int n){return Math.round(n*u);}
    GradientDrawable box(int background,int radius){
        GradientDrawable g=new GradientDrawable();g.setColor(background);g.setCornerRadius(px(radius));return g;
    }
    <T extends View> T put(T v,int x,int y,int w,int h){
        FrameLayout.LayoutParams p=new FrameLayout.LayoutParams(px(w),px(h));
        p.leftMargin=px(x);p.topMargin=px(y);root.addView(v,p);return v;
    }
    TextView label(String str,int x,int y,int w,int h,int size,int color,boolean bold){
        TextView v=new TextView(this);
        v.setText(str);v.setSingleLine();v.setEllipsize(TextUtils.TruncateAt.END);
        v.setTextColor(color);v.setGravity(Gravity.LEFT|Gravity.CENTER_VERTICAL);
        v.setTextSize(TypedValue.COMPLEX_UNIT_PX,px(size));
        if(bold)v.setTypeface(Typeface.DEFAULT_BOLD);
        return put(v,x,y,w,h);
    }
    Button btn(String str,int x,int y,int w, Runnable action){
        Button b=new Button(this);
        b.setPadding(0,0,0,0);b.setSingleLine();b.setText(str);b.setAllCaps(false);
        b.setStateListAnimator(null);b.setMinWidth(0);b.setMinHeight(0);
        b.setTextSize(TypedValue.COMPLEX_UNIT_PX,px(16));b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setBackground(box(0xff243858,9));b.setTextColor(TEXT);b.setFocusable(true);
        b.setOnFocusChangeListener((v,f)->{
            b.setBackground(box(f?MINT:0xff243858,9));b.setTextColor(f?INK:TEXT);
        });
        b.setOnClickListener(v->{if(s!=null){action.run();refresh();}});
        return put(b,x,y,w,42);
    }
    Button command(String title,int x,int y,int w,String code){
        return btn(title,x,y,w,()->{
            if(s.automatic && code.startsWith("step:"))queue("offset:"+code.substring(5));
            else s.act(code);
        });
    }
    void queue(String cmd){
        String error=s.enqueue(cmd);
        if(!error.isEmpty())Toast.makeText(this,error,Toast.LENGTH_SHORT).show();
    }
    void pick(boolean results){
        org.json.JSONArray list=s.panel.optJSONArray(results?"choices":"files");
        if(list==null||list.length()==0){
            if(results)search();
            else {queue("refresh");Toast.makeText(this,"已刷新，请稍后再选",Toast.LENGTH_SHORT).show();}
            return;
        }
        String[] labels=new String[list.length()];
        for(int i=0;i<labels.length;i++)labels[i]=list.optString(i,"");
        new AlertDialog.Builder(this).setTitle(results?"选择电影或剧集":"选择并记住本地字幕")
            .setItems(labels,(d,i)->queue((results?"choose:":"bind:")+(i+1)))
            .setNegativeButton("返回",null).show();
    }
    void search(){
        EditText input=new EditText(this);input.setSingleLine(true);
        input.setHint("英文片名 年份 或 剧名 S01E02");
        input.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(75)});
        new AlertDialog.Builder(this).setTitle("搜索中文字幕").setView(input)
            .setPositiveButton("搜索",(d,i)->{
                String text=input.getText().toString().trim();
                if(!text.isEmpty())queue("search:"+Uri.encode(text));
            }).setNegativeButton("取消",null).show();
    }
    private AlertDialog modal(AlertDialog.Builder builder){
        AlertDialog d=builder.create();
        d.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        d.show();
        return d;
    }
    private void toast(String text){
        Toast.makeText(this,text,Toast.LENGTH_SHORT).show();
    }
    private void confirm(String title,String info,Runnable ok){
        modal(new AlertDialog.Builder(this).setTitle(title).setMessage(info)
            .setNegativeButton("取消",null).setPositiveButton("确定",(d,i)->{if(s!=null)ok.run();}));
    }
    private void activate(boolean local){
        if(!Settings.canDrawOverlays(this)){permission();return;}
        if(s.automatic)s.stopAuto(true);
        s.startAuto(local);
        if(s.standalone()&&!s.paired())discover();
    }
    private void discover(){
        if(!s.standalone()||s.paired())return;
        if(s.pinPending){deferPin=false;prompts();return;}
        s.clearPrompt();
        s.announce("");
        s.directStatus="正在查找同一网络中的 Apple TV…";
        s.direct.discover();
    }
    private void enterAddress(){
        if(!s.standalone()||s.paired())return;
        if(s.pinPending){cancelPin();return;}
        s.clearPrompt();
        s.direct.cancel();
        EditText input=new EditText(this);
        input.setSingleLine(true);
        input.setHint("在 Apple TV 的网络设置中查看 IPv4 地址");
        input.setKeyListener(android.text.method.DigitsKeyListener.getInstance("0123456789."));
        input.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(15)});
        AlertDialog dialog=modal(new AlertDialog.Builder(this).setTitle("手动连接 Apple TV")
            .setView(input).setNegativeButton("取消",null).setPositiveButton("配对",null));
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String ip=input.getText().toString().trim();
            if(!ip.matches("[0-9]{1,3}(?:[.][0-9]{1,3}){3}")){
                toast("请填写完整 IPv4 地址");return;
            }
            dialog.dismiss();
            if(s!=null&&s.standalone()&&!s.paired())s.direct.pair(ip);
        });
        input.requestFocus();
    }
    private void selectDevice(org.json.JSONArray items){
        ArrayList<String> labels=new ArrayList<>(),ips=new ArrayList<>();
        for(int i=0;i<items.length();i++){
            org.json.JSONObject row=items.optJSONObject(i);
            if(row==null)continue;
            String ip=row.optString("address","");
            if(ip.isEmpty())continue;
            labels.add(row.optString("name","Apple TV")+"   "+ip);ips.add(ip);
        }
        labels.add("手动输入 IP 地址");labels.add("重新查找");
        String title=ips.isEmpty()?"未发现设备，请确认 Apple TV 已唤醒":"选择要配对的 Apple TV";
        deviceBox=modal(new AlertDialog.Builder(this).setTitle(title)
            .setItems(labels.toArray(new String[0]),(d,i)->{
                if(s==null||!s.standalone()||s.paired())return;
                if(i<ips.size())s.direct.pair(ips.get(i));
                else if(i==ips.size())enterAddress();else discover();
            }).setNegativeButton("取消",null));
    }
    private void cancelPin(){
        if(s!=null&&s.standalone()&&s.pinPending){s.clearPrompt();s.direct.cancel();}
    }
    private void secret(boolean pin){
        if(!s.standalone())return;
        EditText input=new EditText(this);
        input.setSingleLine(true);
        input.setInputType(pin ? InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_VARIATION_PASSWORD
                : InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        input.setImeOptions(EditorInfo.IME_ACTION_DONE|EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        input.setSaveEnabled(false);input.setLongClickable(false);
        if(Build.VERSION.SDK_INT>=26)input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        input.setHint(pin?"4 位数字":"输入新的 API Key");
        input.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(pin?4:256)});
        AlertDialog.Builder builder=new AlertDialog.Builder(this)
            .setTitle(pin?"配对 Apple TV":"OpenSubtitles.com")
            .setMessage(pin?"请切到 Apple TV 的 HDMI 查看验证码，在 3 分钟内返回伴幕输入。离开时可选「稍后输入」。"
                  :"可选。只在电视本机输入 API Key，验证后保存。请勿输入网站密码。")
            .setView(input).setNegativeButton(pin?"取消配对":"取消",(v,i)->{if(pin)cancelPin();})
            .setPositiveButton(pin?"配对":"验证并保存",null);
        if(pin)builder.setNeutralButton("稍后输入",(v,i)->deferPin=true);
        AlertDialog d=modal(builder);
        if(pin)pinBox=d;
        d.setOnDismissListener(dialog->input.getText().clear());
        d.setOnCancelListener(dialog->{if(pin)deferPin=true;});
        d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String value=input.getText().toString().trim();
            if(!value.matches(pin?"[0-9]{4}":"[!-~]{1,256}")){
                toast(pin?"请输入 4 位数字":"请检查 API Key");return;
            }
            d.dismiss();
            if(s==null||!s.standalone())return;
            if(pin){
                if(s.pinPending){s.clearPrompt();s.direct.pin(value);}
            }else{s.announce("正在验证 OpenSubtitles.com");s.direct.setKey(value);}
        });
        input.setOnEditorActionListener((v,action,event)->{
            if(action!=EditorInfo.IME_ACTION_DONE)return false;
            d.getButton(AlertDialog.BUTTON_POSITIVE).performClick();return true;
        });
        input.requestFocus();
    }
    private void prompts(){
        if(!visible||isFinishing()||isDestroyed()||s==null)return;
        if(!s.pinPending){
            deferPin=false;
            if(pinBox!=null&&pinBox.isShowing())pinBox.dismiss();
        }
        if(s.pinPending){
            if(!deferPin&&(pinBox==null||!pinBox.isShowing()))secret(true);
        }else if(s.devices!=null){
            org.json.JSONArray list=s.devices;s.devices=null;
            if(deviceBox!=null&&deviceBox.isShowing())deviceBox.dismiss();
            selectDevice(list);
        }
    }
    private String timingId(){
        if(s==null||!s.standalone()||!s.online()||s.track==null)return "";
        Object id=s.panel.opt("timingId");
        return id instanceof String&&((String)id).matches("[0-9a-f]{16}")?(String)id:"";
    }
    private boolean sameEdition(Track track,String id){
        return !id.isEmpty()&&id.equals(timingId())&&s.track==track;
    }
    private long timingNumber(String field){
        Object value=s.panel.opt(field);
        if(value instanceof Integer||value instanceof Long)return ((Number)value).longValue();
        return Long.MIN_VALUE;
    }
    private void alignDialogue(Track track,String id){
        if(!sameEdition(track,id)){toast("播放内容已变化，请重新打开设置");return;}
        if(!Boolean.TRUE.equals(s.panel.opt("paused"))){
            toast("请在一句对白刚开始时暂停 HBO Max，再回来选择这句对白");return;
        }
        long position=timingNumber("positionMs"),offset=timingNumber("offsetMs");
        if(position<0||position>86400000L||offset< -300000||offset>300000){
            toast("暂未取得有效的暂停进度，请稍后重试");return;
        }
        Track.Nearby nearby=track.nearby(position,offset);
        if(nearby.lines.isEmpty()){
            toast("附近没有对白，请换一处有对白的片段暂停");return;
        }
        String[] labels=new String[nearby.lines.size()];
        for(int i=0;i<labels.length;i++){
            Track.Dialogue line=nearby.lines.get(i);
            labels[i]=Screen.time(line.startMs)+"   "+line.text;
        }
        AlertDialog dialog=modal(new AlertDialog.Builder(this)
            .setTitle("按对白校时 · 选择暂停时刚说的那一句")
            .setItems(labels,(d,i)->{
                if(i<0||i>=nearby.lines.size()||!sameEdition(track,id)
                        ||!Boolean.TRUE.equals(s.panel.opt("paused"))
                        ||timingNumber("positionMs")!=position||timingNumber("offsetMs")!=offset){
                    toast("影片、进度或字幕已变化，请重新选择");return;
                }
                queue("align:"+id+":"+position+":"+nearby.lines.get(i).startMs);
            }).setNegativeButton("取消",null));
        ListView list=dialog.getListView();
        list.requestFocus();
        list.post(()->{
            if(dialog.isShowing())list.setSelectionFromTop(nearby.closest,list.getHeight()/3);
        });
    }
    private void showSettings(){
        ArrayList<String> labels=new ArrayList<>();
        ArrayList<Runnable> actions=new ArrayList<>();
        if(s.standalone()){
            String id=timingId();
            Track current=s.track;
            if(!id.isEmpty()){
                labels.add("按对白校时");actions.add(()->alignDialogue(current,id));
                labels.add("恢复本片自动校时");actions.add(()->{
                    if(sameEdition(current,id))queue("resetTiming");
                    else toast("影片或字幕已变化，请重新打开设置");
                });
            }
            if(s.paired()){
                labels.add("重新连接 Apple TV");actions.add(()->activate(true));
                labels.add("解除 Apple TV 配对");actions.add(()->confirm("解除 Apple TV 配对","下次连接时需要重新输入验证码。",()->s.forgetApple()));
            }else if(s.pinPending){
                labels.add("输入 Apple TV 验证码");actions.add(this::discover);
                labels.add("取消本次配对");actions.add(this::cancelPin);
            }else{
                labels.add("查找 Apple TV");actions.add(this::discover);
                labels.add("手动输入 Apple TV 地址");actions.add(this::enterAddress);
            }
            labels.add(s.direct.hasKey()?"更新 OpenSubtitles.com API Key":"设置 OpenSubtitles.com API Key（可选）");
            actions.add(()->secret(false));
            if(s.direct.importing()){
                labels.add("取消从 Mac 导入密钥");actions.add(()->{
                    s.direct.cancelImport();s.announce("已取消导入");
                });
            }else{
                labels.add("从已授权的 Mac 导入 API Key");
                actions.add(()->confirm("从 Mac 导入 OpenSubtitles 密钥",
                    "仅在可信网络使用。接下来 90 秒内允许已授权的 ADB 连接向本机发送一次密钥。验证成功后才会保存。",
                    ()->{if(s.standalone())s.direct.importKey();}));
            }
            if(s.direct.hasKey()){
                labels.add("移除 API Key");actions.add(()->confirm("移除本机密钥","已下载的字幕保留，后续使用备用字幕源。",()->s.direct.setKey("")));
            }
        }else if(s.direct!=null){
            labels.add("开启 Apple TV 直连");actions.add(()->activate(true));
        }
        if(s.direct!=null&&(!s.automatic||s.standalone())){
            labels.add("切换到 Mac 跟随模式");actions.add(()->activate(false));
        }
        labels.add("管理悬浮窗权限");actions.add(this::permission);
        if(s.automatic){labels.add("刷新字幕库");actions.add(()->queue("refresh"));}
        if(!s.standalone()&&HouseLink.remembered(this)){
            labels.add("解除 Mac 配对");actions.add(()->confirm("解除 Mac 配对","下次连接时需要重新配对。",()->s.forgetMac()));
        }
        modal(new AlertDialog.Builder(this).setTitle("伴幕设置")
            .setItems(labels.toArray(new String[0]),(d,i)->{if(s!=null)actions.get(i).run();})
            .setNegativeButton("返回",null));
    }
    @Override protected void onCreate(Bundle saved){
        super.onCreate(saved);
        getWindow().setFlags(WindowManager.LayoutParams.FLAG_SECURE,WindowManager.LayoutParams.FLAG_SECURE);
        DisplayMetrics dm=getResources().getDisplayMetrics();
        u=Math.min(dm.widthPixels/960f,dm.heightPixels/540f);
        FrameLayout frame=new FrameLayout(this);frame.setBackgroundColor(INK);
        root=new FrameLayout(this);frame.addView(root,new FrameLayout.LayoutParams(px(960),px(540),Gravity.CENTER));
        setContentView(frame);
        ImageView mark=new ImageView(this);mark.setImageResource(R.drawable.mark);put(mark,39,27,47,47);
        String title=getApplicationInfo().loadLabel(getPackageManager()).toString();
        label(title,98,25,94,50,title.length()>2?20:27,TEXT,true);
        label("电视外挂字幕",186,31,200,40,16,SOFT,false);
        settings=btn("设置与配对",400,29,156,this::showSettings);
        status=label("",566,28,352,44,15,MINT,true);status.setGravity(Gravity.CENTER_VERTICAL|Gravity.RIGHT);
        View left=put(new View(this),40,94,372,326);left.setBackground(box(0xff101f36,16));
        View right=put(new View(this),430,94,490,326);right.setBackground(box(0xff101f36,16));
        subtitle=label("字幕来源",62,107,318,39,19,TEXT,true);
        grant=btn("允许显示悬浮窗",62,154,328,()->{
            if(!Settings.canDrawOverlays(this))permission();
            else if(s.automatic)s.stopAuto(true);else activate(s.direct!=null);
        });
        grant.setOnLongClickListener(v->{if(s!=null)showSettings();return true;});
        test=btn("运行 90 秒 HDMI 测试",62,205,328,()->{
            if(s.standalone()&&!s.online()){
                if(s.paired())activate(true);else discover();
            }else if(s.automatic)search();else{s.loadDemo();s.act("play");}
        });
        choose=btn("从本机或 U 盘选择 SRT",62,256,328,()->{
            if(s.standalone()&&!s.paired())enterAddress();
            else if(s.automatic)pick(false);else select();
        });
        remote=btn("开启局域网遥控",62,307,328,()->s.toggleRemote());
        remoteInfo=label("",62,351,329,64,14,SOFT,false);
        remoteInfo.setSingleLine(false);remoteInfo.setMaxLines(2);
        clip=label("",454,108,256,38,19,TEXT,true);
        progress=label("",455,148,445,46,25,MINT,true);
        progress.setTypeface(Typeface.MONOSPACE,Typeface.BOLD);
        play=btn("开始",454,205,141,()->{if(s.automatic)queue("resumeAuto");else s.act(s.clock.playing?"pause":"play");});
        second=btn("从头播放",605,205,140,()->{if(s.automatic)pick(true);else s.act("restart");});
        third=btn("停止",755,205,141,()->{if(s.automatic)queue("mute");else s.act("stop");});
        command("−5 秒",454,256,103,"step:-5000");command("−1 秒",567,256,103,"step:-1000");
        command("+1 秒",680,256,103,"step:1000");command("+5 秒",793,256,103,"step:5000");
        command("小一号",454,307,103,"smaller");command("大一号",567,307,103,"larger");
        command("上移",680,307,103,"up");command("下移",793,307,103,"down");
        tips=label("字幕比对白慢时按 +1 秒，快时按 −1 秒",454,357,444,42,15,SOFT,false);
        message=label("",45,431,705,64,16,SOFT,false);message.setSingleLine(false);message.setMaxLines(2);
        btn("全部关闭",771,441,149,()->s.finishAll());
        grant.requestFocus();
        linked=bindService(new Intent(this,Screen.class),connection,BIND_AUTO_CREATE);
    }
    void select(){
        for(String action:new String[]{Intent.ACTION_OPEN_DOCUMENT,Intent.ACTION_GET_CONTENT}){
            try{
                Intent pick=new Intent(action).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE);
                pick.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                startActivityForResult(pick,44);return;
            }catch(ActivityNotFoundException|SecurityException ignored){}
        }
        s.note="电视没有文件选择器，可在可信家庭网络开启局域网遥控并发送 SRT";
    }
    @Override protected void onActivityResult(int req,int result,Intent data){
        super.onActivityResult(req,result,data);
        if(req==44&&result==RESULT_OK&&data!=null&&data.getData()!=null){
            if(s!=null)s.loadFile(data.getData());else pending=data.getData();
        }
    }
    void permission(){
        Intent[] options={new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,Uri.parse("package:"+getPackageName())),
                new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION),
                new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+getPackageName()))};
        for(Intent i:options)try{startActivity(i);return;}catch(ActivityNotFoundException|SecurityException ignored){}
        s.note="请在电视的应用权限中查找「悬浮窗」或「显示在其他应用上层」";
    }
    void set(TextView view,String str){if(!TextUtils.equals(view.getText(),str))view.setText(str);}
    void refresh(){
        boolean allowed=Settings.canDrawOverlays(this);
        if(s==null||!s.automatic)set(status,allowed?"●   已允许悬浮字幕":"○   需要悬浮窗权限");
        status.setTextColor(allowed?MINT:0xffffce98);
        if(s==null){set(message,"正在连接本地字幕服务…");return;}
        prompts();
        boolean auto=s.automatic, local=s.standalone(),pairing=auto&&s.house!=null&&!s.house.paired();
        if(local)set(status,s.online()?"●   Apple TV 已连接":s.paired()?"○   正在连接 Apple TV":"○   等待 Apple TV 配对");
        else if(auto)set(status,s.online()?"●   Mac 已连接":pairing?"○   等待配对":"○   等待 Mac");
        set(grant,!allowed?"允许显示悬浮窗":local?"关闭 Apple TV 直连":auto?"关闭自动跟随":
                s.direct!=null?"开启 Apple TV 直连":"开启自动跟随");
        set(subtitle,local?"Apple TV   ·   电视直连":auto?"Mac   ·   自动跟随":"字幕来源");
        set(test,s.pinPending?"输入 Apple TV 验证码":local&&!s.online()?(s.paired()?"重试连接":"查找 Apple TV"):auto?"搜索电影或剧集":"运行 90 秒 HDMI 测试");
        set(choose,s.pinPending?"取消本次配对":local&&!s.paired()?"手动输入 Apple TV 地址":auto?"选择已下载的字幕":"从本机或 U 盘选择 SRT");
        if(!pairing){
            String film=s.panel.optString("film","");
            set(clip,auto?(film.isEmpty()?"HBO Max":film):s.label);
        }
        set(play,auto?"恢复跟随":s.clock.playing?"暂停":"开始");
        set(second,auto?"选择结果":"从头播放");set(third,auto?"隐藏字幕":"停止");
        if(!pairing)set(progress,Screen.time(s.pos())+" / "+Screen.time(s.track==null?0:s.track.endMs()));
        if(!pairing)set(tips,auto?"切换到 Apple TV 的 HDMI 输入，字幕会自动跟随":"字幕比对白慢时按 +1 秒，快时按 −1 秒");
        remote.setEnabled(!auto || (s.house!=null && !pairing) || (local&&s.paired()));
        set(remote,s.remote!=null?"关闭局域网遥控":"开启局域网遥控");
        set(remoteInfo,s.remote==null?"可选。仅在可信家庭网络使用\n网页遥控保持 4 小时":s.remote.url()+"\n网页配对码   "+s.remote.pin());
        if(!pairing)set(message,s.visibleMessage());
        message.setTypeface(pairing?Typeface.MONOSPACE:Typeface.DEFAULT);
        message.setTextSize(TypedValue.COMPLEX_UNIT_PX,px(pairing?18:16));
        if(pairing){
            set(clip,"首次连接 Mac");
            set(progress,"Mac 配对码   "+s.house.pin());
            set(tips,"电视地址   "+s.house.url());
            String fp=s.house.fingerprint();
            StringBuilder grouped=new StringBuilder("SHA-256  ");
            for(int i=0;i<64;i+=8){
                if(i==32)grouped.append("\n         ");
                else if(i>0)grouped.append(' ');
                grouped.append(fp,i,i+8);
            }
            set(message,grouped.toString());
        }
    }
    // Some TV builds stop a started service as soon as its last client is gone.
    // Preserve the remote session while the user switches from this screen to HDMI.
    @Override public void onBackPressed(){
        if(s!=null && (s.remote!=null||s.automatic) && (s.automatic||!s.clock.playing) && moveTaskToBack(true))return;
        super.onBackPressed();
    }
    final Runnable poll=new Runnable(){public void run(){refresh();ui.postDelayed(this,450);}};
    @Override protected void onStart(){super.onStart();visible=true;if(s!=null)s.home(true);}
    @Override protected void onStop(){
        visible=false;
        if(pinBox!=null)pinBox.dismiss();
        if(s!=null)s.home(false);
        super.onStop();
    }
    @Override protected void onResume(){
        super.onResume();deferPin=false;ui.removeCallbacks(poll);poll.run();
    }
    @Override protected void onPause(){ui.removeCallbacks(poll);super.onPause();}
    @Override protected void onDestroy(){
        if(pinBox!=null)pinBox.dismiss();
        if(deviceBox!=null)deviceBox.dismiss();
        if(linked)unbindService(connection);s=null;super.onDestroy();
    }
}
