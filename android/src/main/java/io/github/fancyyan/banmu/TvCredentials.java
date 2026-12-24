package io.github.fancyyan.banmu;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.security.KeyStore;
import java.nio.charset.StandardCharsets;
import java.util.function.BooleanSupplier;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Ciphertexts are private to this install. No plaintext fallback or LAN key endpoint. */
final class TvCredentials {
    private static final String ALIAS = "banmu.direct.v1";
    private static final String STORE = "AndroidKeyStore";
    private final SharedPreferences encrypted;

    TvCredentials(Context context) {
        encrypted = context.getSharedPreferences("direct_v1", Context.MODE_PRIVATE);
    }
    private static void check(String slot) {
        if (!"pair".equals(slot) && !"key".equals(slot)) throw new IllegalArgumentException();
    }
    boolean has(String slot) {
        check(slot);
        return encrypted.contains(slot);
    }
    private static synchronized SecretKey secret(boolean create) throws Exception {
        KeyStore store = KeyStore.getInstance(STORE);
        store.load(null);
        SecretKey result = (SecretKey)store.getKey(ALIAS, null);
        if (result != null) return result;
        if (!create) throw new IllegalStateException("Key unavailable");
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE);
        generator.init(new KeyGenParameterSpec.Builder(ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build());
        return generator.generateKey();
    }
    String read(String slot) throws Exception {
        check(slot);
        String value = encrypted.getString(slot, null);
        if (value == null) return "";
        String[] parts = value.split(":", 2);
        if (parts.length != 2) throw new IllegalStateException("Invalid record");
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        byte[] iv = Base64.decode(parts[0], Base64.NO_WRAP);
        cipher.init(Cipher.DECRYPT_MODE, secret(false), new GCMParameterSpec(128, iv));
        cipher.updateAAD(slot.getBytes(StandardCharsets.UTF_8));
        return new String(cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
    }
    boolean write(String slot, String value, BooleanSupplier valid) throws Exception {
        check(slot);
        if (value == null || value.length() > 16384) return false;
        if (value.isEmpty()) return valid.getAsBoolean() && encrypted.edit().remove(slot).commit();
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, secret(true));
        cipher.updateAAD(slot.getBytes(StandardCharsets.UTF_8));
        byte[] sealed = cipher.doFinal(value.getBytes(StandardCharsets.UTF_8));
        String encoded = Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP) + ":" +
                Base64.encodeToString(sealed, Base64.NO_WRAP);
        return valid.getAsBoolean() && encrypted.edit().putString(slot, encoded).commit();
    }
}
