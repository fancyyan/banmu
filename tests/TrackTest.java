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

    private static void dialoguePicker() throws IOException {
        Track cues = track("00:04:00,000 --> 00:04:01,000\n末句\n\n"
                + "00:00:00,000 --> 00:00:01,000\n开场\n\n"
                + "00:02:00,000 --> 00:02:03,000\n第一行\n第二行\n\n"
                + "00:04:00,001 --> 00:04:01,000\n范围外\n", "UTF-8");
        // Hearing at 03:35 with subtitles delayed by 95s places us around 02:00.
        Track.Nearby choices = cues.nearby(215000, -95000);
        check(3, choices.lines.size());
        check(1, choices.closest);
        check("第一行 第二行", choices.lines.get(1).text);
        check(120000L, choices.lines.get(1).startMs);
        check("开场", choices.lines.get(0).text);
        check("末句", choices.lines.get(2).text);
        check("第一行\n第二行", cues.textAt(120000));
        check(1, cues.nearby(100000, 20000).closest);
        check(0, cues.nearby(60000, 0).closest); // Ties favor the earlier cue.
        check(0, cues.nearby(1000, -2000).closest);
        check(2, cues.nearby(300000, -300000).lines.size());
        check(2, cues.nearby(540000, -300000).lines.size());
        check(-1, cues.nearby(900000, 0).closest);
        check(-1, cues.nearby(-1, 0).closest);
        check(-1, cues.nearby(0, Long.MIN_VALUE).closest);
        check(-1, cues.nearby(Long.MAX_VALUE, 0).closest);
        check(-1, cues.nearby(0, 300001).closest);
        StringBuilder dense = new StringBuilder();
        for (int i = 0; i < 500; i++) {
            dense.append("00:00:01,").append(100 + i)
                    .append(" --> 00:00:02,000\n测试").append(i).append("\n\n");
        }
        Track.Nearby compact = track(dense.toString(), "UTF-8").nearby(1350, 0);
        check(121, compact.lines.size());
        check(60, compact.closest);
        check(1350L, compact.lines.get(compact.closest).startMs);
        check("测试250", compact.lines.get(compact.closest).text);
        try {
            compact.lines.clear();
            throw new AssertionError("不应允许修改列表");
        } catch (UnsupportedOperationException expected) {}
    }

    public static void main(String[] args) throws Exception {
        dialoguePicker();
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
