package io.pulselab.agent;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.math.BigInteger;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Arrays;
import java.util.Date;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.security.auth.x500.X500Principal;
import org.bouncycastle.x509.X509V3CertificateGenerator;

/** A dedicated ADB identity, separate from all desktop pairings. No pairing code is stored.
 * Conscrypt needs a software TLS key. Only its Keystore-encrypted form is persisted. */
final class SelfIdentity {
    private static final String ALIAS = "pulselab_local_adb_v1";
    private static final String ANDROID = "AndroidKeyStore";
    final PrivateKey key;
    final Certificate certificate;

    private SelfIdentity(PrivateKey key, Certificate cert) {
        this.key = key;
        this.certificate = cert;
    }
    private static AtomicFile file(Context c) {
        return new AtomicFile(new File(c.getNoBackupFilesDir(),"monitor-adb.bin"));
    }
    private static KeyStore store() throws Exception {
        KeyStore ks = KeyStore.getInstance(ANDROID);
        ks.load(null);
        return ks;
    }
    static void erase(Context c) throws Exception {
        file(c).delete();
        store().deleteEntry(ALIAS);
    }

    static SelfIdentity open(Context c, boolean create) throws Exception {
        AtomicFile file = file(c);
        if (file.getBaseFile().isFile()) {
            try (DataInputStream in = new DataInputStream(file.openRead())) {
                int n = in.readUnsignedShort();
                if (n<100 || n>8192) throw new IOException();
                byte[] cert = new byte[n], iv = new byte[12];
                in.readFully(cert);
                in.readFully(iv);
                byte[] encrypted = new byte[in.readUnsignedShort()];
                in.readFully(encrypted);
                Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                cipher.init(Cipher.DECRYPT_MODE, store().getKey(ALIAS,null), new GCMParameterSpec(128,iv));
                cipher.updateAAD(cert);
                byte[] plain = cipher.doFinal(encrypted);
                try {
                    return new SelfIdentity(KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(plain)),
                            CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(cert)));
                } finally { Arrays.fill(plain, (byte)0); }
            } catch (Exception invalid) {
                if (!create) throw invalid;
                erase(c);
            }
        }
        if (!create) throw new IOException("Pairing required");
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        KeyPair kp = generator.generateKeyPair();
        long now = System.currentTimeMillis();
        X500Principal principal = new X500Principal("CN=PulseLab Android");
        X509V3CertificateGenerator builder = new X509V3CertificateGenerator();
        builder.setIssuerDN(principal);
        builder.setSubjectDN(principal);
        builder.setSerialNumber(BigInteger.valueOf(now));
        builder.setNotBefore(new Date(now-86400000L));
        builder.setNotAfter(new Date(now+315360000000L));
        builder.setPublicKey(kp.getPublic());
        builder.setSignatureAlgorithm("SHA256withRSA");
        Certificate certificate = builder.generate(kp.getPrivate());
        byte[] cert = certificate.getEncoded();
        KeyGenerator wrapping = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID);
        wrapping.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).build());
        SecretKey key = wrapping.generateKey();
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,key);
        cipher.updateAAD(cert);
        byte[] plain = kp.getPrivate().getEncoded(), encrypted;
        try { encrypted = cipher.doFinal(plain); }
        finally { Arrays.fill(plain,(byte)0); }
        if (cipher.getIV().length != 12) throw new IOException();
        FileOutputStream stream = file.startWrite();
        try {
            DataOutputStream out = new DataOutputStream(stream);
            out.writeShort(cert.length);
            out.write(cert);
            out.write(cipher.getIV());
            out.writeShort(encrypted.length);
            out.write(encrypted);
            out.flush();
            file.finishWrite(stream);
        } catch (Exception e) {
            file.failWrite(stream);
            throw e;
        }
        return new SelfIdentity(kp.getPrivate(),certificate);
    }
}
