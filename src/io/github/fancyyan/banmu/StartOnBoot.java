package io.github.fancyyan.banmu;
import android.content.*;
import android.os.Build;
import android.provider.Settings;

public final class StartOnBoot extends BroadcastReceiver {
    @Override public void onReceive(Context c,Intent intent){
        if(!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction()) || !Settings.canDrawOverlays(c))return;
        SharedPreferences prefs=c.getSharedPreferences("automatic",0);
        if(!prefs.getBoolean("directWanted",false) && !(prefs.getBoolean("wanted",false)&&HouseLink.remembered(c)))return;
        Intent service=new Intent(c,Screen.class);
        try{
            if(Build.VERSION.SDK_INT>=26)c.startForegroundService(service);else c.startService(service);
        }catch(RuntimeException ignored){ /* TV may require the user to reopen the app. */ }
    }
}
