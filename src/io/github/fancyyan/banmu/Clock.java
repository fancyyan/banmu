package io.github.fancyyan.banmu;

/** All times in milliseconds. No wall clock, media session or playback inspection. */
final class Clock {
    private long base, anchor;
    private long end;
    boolean playing;
    void reset(long duration){end=duration; base=0; anchor=0; playing=false;}
    long now(long t){return Math.min(end,base+(playing?Math.max(0,t-anchor):0));}
    void play(long t){
        if (end==0 || playing) return;
        if (base>=end) base=0;
        anchor=t; playing=true;
    }
    void pause(long t){base=now(t); playing=false;}
    void seek(long t,long where){
        base=Math.max(0,Math.min(end,where)); anchor=t;
        if (base==end) playing=false;
    }
    void step(long t,long delta){seek(t,now(t)+delta);}
}
