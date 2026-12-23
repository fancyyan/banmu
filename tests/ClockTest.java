package io.github.fancyyan.banmu;
public final class ClockTest {
 public static void main(String[] args){
    Clock c=new Clock();
    c.reset(90000); c.play(10); assert c.now(10010)==10000;
    c.pause(11010); assert c.now(21010)==11000;
    c.step(21010,-5000); assert c.now(21010)==6000;
    c.seek(21999,-1); assert c.now(21999)==0;
    c.play(22500); c.step(23500,1000); assert c.now(25500)==4000;
    c.play(25500); assert c.now(25500)==4000;
    c.seek(26000,89000); assert c.now(28000)==90000;
    c.pause(28000); c.play(30000); assert c.now(30100)==100;
    System.out.println("Clock OK");
 }
}
