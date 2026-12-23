package io.github.fancyyan.banmu;

import android.app.*;
import android.content.*;
import android.graphics.*;
import android.graphics.drawable.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.TextUtils;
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
    Button grant,play,remote,test,choose,second,third;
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
    void showSettings(){
        new AlertDialog.Builder(this).setTitle("自动跟随设置")
            .setItems(new String[]{"管理悬浮窗权限","刷新字幕库","解除 Mac 配对"},(d,i)->{
                if(i==0)permission();
                if(i==1)queue("refresh");
                if(i==2)new AlertDialog.Builder(this).setTitle("解除后需要重新配对")
                    .setPositiveButton("解除",(a,b)->s.forgetMac()).setNegativeButton("取消",null).show();
            }).show();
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
        label("伴幕",98,25,94,50,27,TEXT,true);
        label("电视外挂字幕",186,31,200,40,16,SOFT,false);
        status=label("",566,28,352,44,15,MINT,true);status.setGravity(Gravity.CENTER_VERTICAL|Gravity.RIGHT);
        View left=put(new View(this),40,94,372,326);left.setBackground(box(0xff101f36,16));
        View right=put(new View(this),430,94,490,326);right.setBackground(box(0xff101f36,16));
        subtitle=label("字幕来源",62,107,318,39,19,TEXT,true);
        grant=btn("允许显示悬浮窗",62,154,328,()->{
            if(!Settings.canDrawOverlays(this))permission();
            else if(s.automatic)s.stopAuto(true);else s.startAuto();
        });
        grant.setOnLongClickListener(v->{if(s!=null)showSettings();return true;});
        test=btn("运行 90 秒 HDMI 测试",62,205,328,()->{if(s.automatic)search();else{s.loadDemo();s.act("play");}});
        choose=btn("从本机或 U 盘选择 SRT",62,256,328,()->{if(s.automatic)pick(false);else select();});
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
        boolean auto=s.automatic, pairing=auto&&s.house!=null&&!s.house.paired();
        if(auto)set(status,s.online()?"●   Mac 已连接":pairing?"○   等待配对":"○   等待 Mac");
        set(grant,!allowed?"允许显示悬浮窗":auto?"关闭自动跟随":"开启自动跟随");
        set(subtitle,auto?"自动跟随   ·   长按首项管理":"字幕来源");
        set(test,auto?"搜索电影或剧集":"运行 90 秒 HDMI 测试");
        set(choose,auto?"选择已下载的字幕":"从本机或 U 盘选择 SRT");
        if(!pairing)set(clip,auto?s.panel.optString("film","HBO Max"):s.label);
        set(play,auto?"恢复跟随":s.clock.playing?"暂停":"开始");
        set(second,auto?"选择结果":"从头播放");set(third,auto?"隐藏字幕":"停止");
        if(!pairing)set(progress,Screen.time(s.pos())+" / "+Screen.time(s.track==null?0:s.track.endMs()));
        if(!pairing)set(tips,auto?"切换到 Apple TV 的 HDMI 输入，字幕会自动跟随":"字幕比对白慢时按 +1 秒，快时按 −1 秒");
        remote.setEnabled(!auto || (s.house!=null && !pairing));
        set(remote,s.remote!=null?"关闭局域网遥控":"开启局域网遥控");
        set(remoteInfo,s.remote==null?"可选。仅在可信家庭网络使用\n网页遥控保持 4 小时":s.remote.url()+"\n网页配对码   "+s.remote.pin());
        if(!pairing)set(message,s.syncNote());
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
    @Override protected void onStop(){visible=false;if(s!=null)s.home(false);super.onStop();}
    @Override protected void onResume(){
        super.onResume();ui.removeCallbacks(poll);poll.run();
    }
    @Override protected void onPause(){ui.removeCallbacks(poll);super.onPause();}
    @Override protected void onDestroy(){
        if(linked)unbindService(connection);s=null;super.onDestroy();
    }
}
