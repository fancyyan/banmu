package io.github.fancyyan.banmu;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.util.Arrays;

/** Run with java io.github.fancyyan.banmu.TrackTest. Only synthetic cues are used. */
public final class TrackTest {
    private static void check(Object expected, Object actual) {
        if (!expected.equals(actual)) {
            throw new AssertionError("期望 " + expected + "，实际 " + actual);
        }
    }

    private static Track track(String data, String encoding) throws IOException {
        return Track.read(new ByteArrayInputStream(data.getBytes(encoding)));
    }

    private static void reject(byte[] data, String messagePart) throws IOException {
        try {
            Track.read(new ByteArrayInputStream(data));
            throw new AssertionError("错误文件未被拒绝");
        } catch (IOException expected) {
            if (!expected.getMessage().contains(messagePart)) throw expected;
        }
    }

    public static void main(String[] args) throws Exception {
        String sample = "1\r\n00:00:01,234 --> 00:00:02,000\r\n"
                + "{\\an8}<i>测试</i>&amp;<font color=\"red\">甲</font>\r\n"
                + "第二行<BR/>第三行\r\n\r\n"
                + "2\r\n00:00:02.000 --> 00:00:03.450 X1:10 X2:30\r\n123";
        for (String charset : new String[] {"UTF-8", "GB18030", "UTF-16",
                                            "UTF-16LE", "UTF-16BE"}) {
            Track t = track(sample, charset);
            check(2, t.size());
            check(1234L, t.firstMs());
            check(3450L, t.endMs());
            check("", t.textAt(-1));
            check("", t.textAt(1233));
            check("测试&甲\n第二行\n第三行", t.textAt(1234));
            check("123", t.textAt(2000));
            check("", t.textAt(3450));
            check("测试&甲\n第二行\n第三行", t.textAt(1999));
        }
        for (String charset : new String[] {"UTF-8", "UTF-16LE", "UTF-16BE"}) {
            check("123", track("\ufeff" + sample, charset).textAt(3000));
        }

        Track overlap = track("00:00:02,0 --> 00:00:03,00\n乙\n\n"
                + "00:00:01,0-->00:00:10,0\n甲\n2\n"
                + "00:00:02,0 --> 00:00:04,0\n丙\n\n"
                + "00:00:05,00 --> 00:00:06,01\n丁\n42\n", "UTF-8");
        check(4, overlap.size());
        check(1000L, overlap.firstMs());
        check(10000L, overlap.endMs());
        check("甲\n乙\n丙", overlap.textAt(2000));
        check("甲\n丙", overlap.textAt(3000));
        check("甲", overlap.textAt(4000));
        check("甲\n丁\n42", overlap.textAt(6009));
        check("甲", overlap.textAt(6010));
        check("", overlap.textAt(Long.MAX_VALUE));

        String odd = "1\r00:00:03,000 --> 00:00:02,000\r舍弃\r\r"
                + "2\r00:00:00,000 --> 00:00:01,000\r&lt;零&gt;\r\r"
                + "3\r01:01:10,005 --> 01:01:11,005\r末";
        Track gaps = track(odd, "UTF-8");
        check(2, gaps.size());
        check("<零>", gaps.textAt(0));
        check("", gaps.textAt(1000));
        check("末", gaps.textAt(3670005));

        reject(new byte[0], "为空");
        reject("000:94:00,000 --> 00:00:00,000\n错误".getBytes("UTF-8"), "SRT");
        reject(new byte[] {(byte) 0xef, (byte) 0xbb, (byte) 0xbf, (byte) 0xff}, "编码");
        reject(new byte[4 * 1024 * 1024 + 1], "4 MB");
        byte[] giant = new byte[4097];
        Arrays.fill(giant, (byte) 'a');
        reject(giant, "过长");
        System.out.println("TrackTest passed");
    }
}
