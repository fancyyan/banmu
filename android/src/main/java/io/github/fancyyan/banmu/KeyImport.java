package io.github.fancyyan.banmu;

import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.os.SystemClock;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructPollfd;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InterruptedIOException;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.PrivateKey;
import java.security.spec.MGF1ParameterSpec;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.function.Consumer;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.OAEPParameterSpec;
import javax.crypto.spec.PSource;
import javax.crypto.spec.SecretKeySpec;

/** Single-use local ADB import. Only the public fingerprint goes into service diagnostics. */
final class KeyImport implements AutoCloseable {
    private static final String NAME = "io.github.fancyyan.banmu.direct.import.";
    private static final int LIFETIME_MS = 90_000;
    private final Consumer<String> onValue, onError;
    private volatile boolean closed;
    private volatile String fingerprint = "";
    private volatile long deadline;

    KeyImport(Consumer<String> onValue, Consumer<String> onError) {
        this.onValue = onValue;
        this.onError = onError;
    }

    synchronized void start() {
        if (closed || deadline != 0) return;
        deadline = SystemClock.elapsedRealtime() + LIFETIME_MS;
        new Thread(this::receive, "BanmuKeyImport").start();
    }

    String pin() {
        return !closed && SystemClock.elapsedRealtime() < deadline ? fingerprint : "";
    }

    @Override public void close() {
        closed = true;
        fingerprint = "";
    }

    private int remaining(long end) throws InterruptedIOException {
        long ms = end - SystemClock.elapsedRealtime();
        if (closed || ms <= 0) throw new InterruptedIOException();
        return (int) ms;
    }

    private static String hexDigest(byte[] der) throws Exception {
        StringBuilder result = new StringBuilder(64);
        for (byte b : MessageDigest.getInstance("SHA-256").digest(der)) {
            result.append(Character.forDigit((b & 255) >>> 4, 16));
            result.append(Character.forDigit(b & 15, 16));
        }
        return result.toString();
    }

    // Poll in short intervals so cancellation also works on devices where closing a
    // local socket from another thread does not wake a blocking accept/read.
    private void readable(java.io.FileDescriptor fd, long end) throws Exception {
        StructPollfd poll = new StructPollfd();
        poll.fd = fd;
        poll.events = (short) OsConstants.POLLIN;
        StructPollfd[] fds = {poll};
        while (Os.poll(fds, Math.min(250, remaining(end))) == 0) { }
        remaining(end);
        if ((poll.revents & OsConstants.POLLIN) == 0) throw new IOException();
    }

    private void receive() {
        String value = null;
        try {
            KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
            generator.initialize(2048);
            KeyPair keys = generator.generateKeyPair();
            byte[] der = keys.getPublic().getEncoded();
            String hash = hexDigest(der);
            remaining(deadline);
            try (LocalServerSocket server = new LocalServerSocket(NAME + hash)) {
                fingerprint = hash;
                readable(server.getFileDescriptor(), deadline);
                try (LocalSocket peer = server.accept()) {
                    fingerprint = "";
                    int uid = peer.getPeerCredentials().getUid();
                    if (uid != 2000 && uid != 0) throw new IOException();
                    peer.setSoTimeout(Math.min(3000, remaining(deadline)));
                    DataOutputStream out = new DataOutputStream(peer.getOutputStream());
                    out.writeShort(der.length);
                    out.write(der);
                    out.flush();
                    long end = Math.min(deadline, SystemClock.elapsedRealtime() + 30_000);
                    byte[] size = read(peer, 2, end);
                    int length = ((size[0] & 255) << 8) | (size[1] & 255);
                    if (length < 285 || length > 540) throw new IOException();
                    String result = decrypt(keys.getPrivate(), read(peer, length, end));
                    remaining(deadline);
                    value = result;
                    out.writeByte(1); // Receipt only. The controller verifies and stores the key.
                    out.flush();
                }
            }
        } catch (Exception ignored) {
            // Never log provider errors, key material or the received frame.
        } finally {
            fingerprint = "";
        }
        if (closed) return;
        if (value != null) onValue.accept(value);
        else onError.accept(SystemClock.elapsedRealtime() >= deadline
                ? "导入已超时，请重新开启。" : "未收到有效密钥，请重新开启导入。");
    }

    private byte[] read(LocalSocket peer, int length, long end) throws Exception {
        InputStream in = peer.getInputStream();
        byte[] data = new byte[length];
        for (int offset = 0; offset < length;) {
            readable(peer.getFileDescriptor(), end);
            int n = in.read(data, offset, length - offset);
            if (n <= 0) throw new IOException();
            offset += n;
        }
        return data;
    }

    // RSA-OAEP wraps a fresh AES key so the full 256-byte provider limit fits.
    private static String decrypt(PrivateKey privateKey, byte[] frame) throws Exception {
        Cipher rsa = Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding");
        rsa.init(Cipher.DECRYPT_MODE, privateKey, new OAEPParameterSpec(
                "SHA-256", "MGF1", MGF1ParameterSpec.SHA256, PSource.PSpecified.DEFAULT));
        byte[] key = rsa.doFinal(frame, 0, 256);
        byte[] plain = null;
        try {
            if (key.length != 32) throw new IOException();
            Cipher aes = Cipher.getInstance("AES/GCM/NoPadding");
            aes.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"),
                    new GCMParameterSpec(128, frame, 256, 12));
            plain = aes.doFinal(frame, 268, frame.length - 268);
            for (byte b : plain) if (b < 33 || b > 126) throw new IOException();
            return new String(plain, StandardCharsets.US_ASCII);
        } finally {
            Arrays.fill(key, (byte) 0);
            if (plain != null) Arrays.fill(plain, (byte) 0);
        }
    }
}
