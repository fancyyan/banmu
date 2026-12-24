package io.github.fancyyan.banmu;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.Charset;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** A read-only, time-indexed SRT file. Times are in milliseconds. */
public final class Track {
    private static final int MAX_BYTES = 4 * 1024 * 1024;
    private static final int MAX_CUES = 40000;
    private static final int MAX_CHARS = 4096;
    private static final String CLOCK = "(\\d{1,4}):([0-5]\\d):([0-5]\\d)[,.](\\d{1,3})";
    private static final Pattern TIMING = Pattern.compile(
            "^" + CLOCK + "\\s*-->\\s*" + CLOCK + "(?:\\s+.*)?$");
    private static final Pattern NUMBER = Pattern.compile("[0-9]{1,9}");
    private static final Pattern TAG = Pattern.compile(
            "(?i)</?(?:b|i|u|s|strike|font|span)\\b[^>]*>|\\{\\\\[^}]*\\}");
    private static final Pattern BREAK = Pattern.compile("(?i)<br\\s*/?>");

    private static final class Cue implements Comparable<Cue> {
        final long start, end;
        final String text;

        Cue(long start, long end, String text) {
            this.start = start;
            this.end = end;
            this.text = text;
        }

        @Override public int compareTo(Cue other) {
            return Long.compare(start, other.start);
        }
    }

    private final Cue[] cues;
    private final long[] lastEnd;

    private Track(List<Cue> list) {
        Collections.sort(list); // Preserve file order for simultaneous lines.
        cues = list.toArray(new Cue[list.size()]);
        lastEnd = new long[cues.length];
        long latest = 0;
        for (int i = 0; i < cues.length; i++) {
            lastEnd[i] = latest = Math.max(latest, cues[i].end);
        }
    }

    public int size() { return cues.length; }
    public long firstMs() { return cues[0].start; }
    public long endMs() { return lastEnd[cues.length - 1]; }

    /** Immutable snapshots for a local-only dialogue picker. No file or player access. */
    static final class Dialogue {
        final long startMs;
        final String text;

        Dialogue(Cue cue) {
            startMs = cue.start;
            String oneLine = cue.text.replaceAll("[\\p{Cc}\\p{Cf}\\p{Z}]+", " ").trim();
            int count = oneLine.codePointCount(0, oneLine.length());
            text = count > 54 ? oneLine.substring(0, oneLine.offsetByCodePoints(0, 54)) + "…" : oneLine;
        }
    }

    static final class Nearby {
        final List<Dialogue> lines;
        final int closest;
        Nearby(List<Dialogue> lines, int closest) {
            this.lines = Collections.unmodifiableList(lines);
            this.closest = closest;
        }
    }

    Nearby nearby(long positionMs, long offsetMs) {
        ArrayList<Dialogue> lines = new ArrayList<>();
        if (positionMs < 0 || positionMs > 86400000L || offsetMs < -300000 || offsetMs > 300000)
            return new Nearby(lines, -1);
        long target = positionMs + offsetMs;
        // Also bound the final absolute correction to the calibration store's limit.
        long begin = Math.max(target - 120000, positionMs - 300000);
        long end = Math.min(target + 120000, positionMs + 300000);
        int lo = 0, hi = cues.length;
        while (lo < hi) {
            int mid = (lo + hi) >>> 1;
            if (cues[mid].start < target) lo = mid + 1;
            else hi = mid;
        }
        // Expand around the insertion point, limiting allocations for dense SRTs.
        int left = lo, right = lo;
        while (right - left < 121) {
            boolean earlier = left > 0 && cues[left - 1].start >= begin;
            boolean later = right < cues.length && cues[right].start <= end;
            if (!earlier && !later) break;
            if (earlier && (!later || target - cues[left - 1].start <= cues[right].start - target))
                left--;
            else right++;
        }
        int closest = -1;
        long distance = Long.MAX_VALUE;
        for (int i = left; i < right; i++) {
            Dialogue line = new Dialogue(cues[i]);
            if (line.text.isEmpty()) continue;
            long delta = Math.abs(line.startMs - target);
            if (delta < distance) {
                closest = lines.size();
                distance = delta;
            }
            lines.add(line);
        }
        return new Nearby(lines, closest);
    }

    /** Intervals include the start and exclude the end. Seeks can go either way. */
    public String textAt(long positionMs) {
        // First possible active cue, including one spanning several shorter cues.
        int lo = 0, hi = cues.length;
        while (lo < hi) {
            int mid = (lo + hi) >>> 1;
            if (lastEnd[mid] <= positionMs) lo = mid + 1;
            else hi = mid;
        }
        if (lo == cues.length || cues[lo].start > positionMs) return "";
        String first = cues[lo].text;
        StringBuilder overlap = null;
        for (int i = lo + 1; i < cues.length && cues[i].start <= positionMs; i++) {
            if (cues[i].end <= positionMs) continue;
            if (overlap == null) overlap = new StringBuilder(first);
            // Avoid generating huge strings per frame for pathological files.
            if (overlap.length() + cues[i].text.length() + 1 > 2 * MAX_CHARS) break;
            overlap.append('\n').append(cues[i].text);
        }
        return overlap == null ? first : overlap.toString();
    }

    /** Reads a bounded copy for encoding detection. The caller owns the stream. */
    public static Track read(InputStream in) throws IOException {
        byte[] bytes = new byte[32768];
        int len = 0;
        while (len < MAX_BYTES) {
            if (len == bytes.length) bytes = Arrays.copyOf(bytes, len * 2);
            int n = in.read(bytes, len, bytes.length - len);
            if (n < 0) break;
            if (n == 0) throw new IOException("字幕文件读取中断");
            len += n;
        }
        if (len == MAX_BYTES && in.read() != -1) throw new IOException("字幕文件不能超过 4 MB");
        if (len == 0) throw new IOException("字幕文件为空");

        int bom = len >= 2 ? ((bytes[0] & 255) << 8) | (bytes[1] & 255) : 0;
        try {
            if (bom == 0xfeff || bom == 0xfffe) return parse(bytes, len, "UTF-16");
            if (bom == 0xefbb && len >= 3 && (bytes[2] & 255) == 0xbf)
                return parse(bytes, len, "UTF-8");
            // Even without a BOM, the ASCII index and timestamps reveal byte order.
            int even = 0, odd = 0;
            for (int i = 0; i + 1 < Math.min(len, 96); i += 2) {
                if (bytes[i] == 0) even++;
                if (bytes[i + 1] == 0) odd++;
            }
            if (odd >= 8 && odd > 3 * even) return parse(bytes, len, "UTF-16LE");
            if (even >= 8 && even > 3 * odd) return parse(bytes, len, "UTF-16BE");
            try {
                return parse(bytes, len, "UTF-8");
            } catch (CharacterCodingException invalidUtf8) {
                if (!Charset.isSupported("GB18030"))
                    throw new IOException("此设备不支持 GB18030，请将字幕另存为 UTF-8");
                return parse(bytes, len, "GB18030");
            }
        } catch (CharacterCodingException badEncoding) {
            throw new IOException("无法识别字幕编码，请将字幕另存为 UTF-8", badEncoding);
        }
    }

    private static Track parse(byte[] bytes, int len, String encoding) throws IOException {
        InputStreamReader reader = new InputStreamReader(
                new ByteArrayInputStream(bytes, 0, len), Charset.forName(encoding).newDecoder());
        Parser parser = new Parser();
        StringBuilder line = new StringBuilder();
        char[] chunk = new char[8192];
        boolean afterCr = false;
        int n;
        while ((n = reader.read(chunk)) != -1) {
            for (int i = 0; i < n; i++) {
                char c = chunk[i];
                if (c == '\r' || c == '\n') {
                    if (c != '\n' || !afterCr) parser.line(line.toString().trim());
                    line.setLength(0);
                } else if (c != '\ufeff') {
                    if (line.length() >= MAX_CHARS) throw new IOException("字幕单行过长");
                    line.append(c);
                }
                afterCr = c == '\r';
            }
        }
        if (line.length() != 0) parser.line(line.toString().trim());
        parser.finish();
        if (parser.list.isEmpty()) throw new IOException("未找到有效字幕，请选择带时间码的 SRT 文件");
        return new Track(parser.list);
    }

    private static long time(Matcher m, int group) {
        long hours = Long.parseLong(m.group(group));
        int minutes = Integer.parseInt(m.group(group + 1));
        int seconds = Integer.parseInt(m.group(group + 2));
        String fraction = m.group(group + 3);
        int ms = Integer.parseInt(fraction) * (fraction.length() == 1 ? 100 :
                fraction.length() == 2 ? 10 : 1);
        return ((hours * 60 + minutes) * 60 + seconds) * 1000 + ms;
    }

    private static final class Parser {
        final List<Cue> list = new ArrayList<>();
        final StringBuilder text = new StringBuilder();
        long start = -1, end;
        String possibleIndex;

        void line(String s) throws IOException {
            if (s.isEmpty()) {
                finish();
                return;
            }
            if (s.contains("-->")) {
                Matcher m = TIMING.matcher(s);
                if (m.matches()) {
                    possibleIndex = null; // Allow missing blank lines between cues.
                    finish();
                    start = time(m, 1);
                    end = time(m, 5);
                    return;
                }
            }
            if (start < 0 || end <= start) return;
            if (possibleIndex != null) {
                append(possibleIndex);
                possibleIndex = null;
            }
            if (text.length() != 0 && NUMBER.matcher(s).matches()) possibleIndex = s;
            else append(s);
        }

        void append(String s) throws IOException {
            if (text.length() != 0) text.append('\n');
            if (text.length() + s.length() > MAX_CHARS) throw new IOException("单条字幕过长");
            text.append(s);
        }

        void finish() throws IOException {
            if (possibleIndex != null) {
                append(possibleIndex);
                possibleIndex = null;
            }
            if (text.length() > 0) {
                String clean = BREAK.matcher(TAG.matcher(text).replaceAll("")).replaceAll("\n")
                        .replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " ")
                        .replace("&quot;", "\"").replace("&apos;", "'").replace("&#39;", "'")
                        .replace("&amp;", "&").trim();
                if (!clean.isEmpty()) {
                    if (list.size() >= MAX_CUES) throw new IOException("字幕条数不能超过 40000 条");
                    list.add(new Cue(start, end, clean));
                }
                text.setLength(0);
            }
            start = -1;
        }
    }
}
