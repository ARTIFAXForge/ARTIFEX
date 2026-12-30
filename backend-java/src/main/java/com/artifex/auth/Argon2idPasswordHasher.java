package com.artifex.auth;

import com.artifex.common.api.ApiException;
import org.bouncycastle.crypto.generators.Argon2BytesGenerator;
import org.bouncycastle.crypto.params.Argon2Parameters;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * PHC-encoded Argon2id password hasher 100% interoperable with Python
 * cryptography.hazmat.primitives.kdf.argon2.Argon2id (m=19456, t=2, p=1, len=32).
 */
@Component
public class Argon2idPasswordHasher {

    public static final int PASSWORD_MIN_LENGTH = 15;
    public static final int PASSWORD_MAX_LENGTH = 128;

    private static final int MEMORY_KIB = 19 * 1024;
    private static final int ITERATIONS = 2;
    private static final int PARALLELISM = 1;
    private static final int HASH_LENGTH = 32;
    private static final int SALT_LENGTH = 16;

    private static final Pattern PHC_PATTERN = Pattern.compile(
            "^\\$argon2id\\$v=19\\$m=(\\d+),t=(\\d+),p=(\\d+)\\$([A-Za-z0-9+/=]+)\\$([A-Za-z0-9+/=]+)$"
    );
    private static final Pattern EMAIL_PATTERN = Pattern.compile(
            "^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\\.[A-Za-z0-9-]+)+$"
    );

    private final SecureRandom secureRandom = new SecureRandom();
    private final String dummyHash;

    public Argon2idPasswordHasher() {
        this.dummyHash = hash("artifex-dummy-password");
    }

    public String dummyHash() {
        return dummyHash;
    }

    public static void validatePassword(String password) {
        if (password == null || password.length() < PASSWORD_MIN_LENGTH) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "INVALID_PASSWORD",
                    "密码至少需要 " + PASSWORD_MIN_LENGTH + " 个字符"
            );
        }
        if (password.length() > PASSWORD_MAX_LENGTH) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "INVALID_PASSWORD",
                    "密码最多允许 " + PASSWORD_MAX_LENGTH + " 个字符"
            );
        }
    }

    public static String normalizeEmail(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_EMAIL", "邮箱格式不合法");
        }
        String normalized = raw.trim().toLowerCase(Locale.ROOT);
        if (normalized.length() > 320 || !EMAIL_PATTERN.matcher(normalized).matches()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_EMAIL", "邮箱格式不合法");
        }
        return normalized;
    }

    public String hash(String password) {
        validatePassword(password);
        byte[] salt = new byte[SALT_LENGTH];
        secureRandom.nextBytes(salt);
        byte[] derived = derive(password, salt, MEMORY_KIB, ITERATIONS, PARALLELISM, HASH_LENGTH);
        Base64.Encoder noPad = Base64.getEncoder().withoutPadding();
        return "$argon2id$v=19$m=" + MEMORY_KIB + ",t=" + ITERATIONS + ",p=" + PARALLELISM
                + "$" + noPad.encodeToString(salt)
                + "$" + noPad.encodeToString(derived);
    }

    public boolean verify(String password, String phcHash) {
        if (password == null || phcHash == null) {
            return false;
        }
        Matcher m = PHC_PATTERN.matcher(phcHash.trim());
        if (!m.matches()) {
            return false;
        }
        try {
            int memory = Integer.parseInt(m.group(1));
            int iterations = Integer.parseInt(m.group(2));
            int lanes = Integer.parseInt(m.group(3));
            byte[] salt = Base64.getDecoder().decode(m.group(4));
            byte[] expected = Base64.getDecoder().decode(m.group(5));
            byte[] actual = derive(password, salt, memory, iterations, lanes, expected.length);
            return MessageDigest.isEqual(actual, expected);
        } catch (Exception ex) {
            return false;
        }
    }

    public boolean isUsableHash(String phcHash) {
        return phcHash != null && PHC_PATTERN.matcher(phcHash.trim()).matches();
    }

    public String newSecret(int bytesCount) {
        byte[] buf = new byte[bytesCount];
        secureRandom.nextBytes(buf);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(buf);
    }

    public String newIdentifier(String prefix) {
        byte[] buf = new byte[16];
        secureRandom.nextBytes(buf);
        return prefix + "_" + HexFormat.of().formatHex(buf);
    }

    public String newSlug(String prefix) {
        byte[] buf = new byte[6];
        secureRandom.nextBytes(buf);
        return prefix + "-" + HexFormat.of().formatHex(buf);
    }

    private static byte[] derive(
            String password,
            byte[] salt,
            int memoryKiB,
            int iterations,
            int lanes,
            int hashLength
    ) {
        Argon2Parameters params = new Argon2Parameters.Builder(Argon2Parameters.ARGON2_id)
                .withVersion(Argon2Parameters.ARGON2_VERSION_13)
                .withIterations(iterations)
                .withMemoryAsKB(memoryKiB)
                .withParallelism(lanes)
                .withSalt(salt)
                .build();
        Argon2BytesGenerator generator = new Argon2BytesGenerator();
        generator.init(params);
        byte[] output = new byte[hashLength];
        generator.generateBytes(password.getBytes(StandardCharsets.UTF_8), output);
        return output;
    }
}
