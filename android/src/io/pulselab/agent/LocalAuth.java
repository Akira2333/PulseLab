package io.pulselab.agent;

import java.io.DataInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.Socket;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;

/** Mutual authentication over a single loopback socket. No telemetry before authentication. */
final class LocalAuth {
    private static byte[] proof(String token, byte role, byte[] client, byte[] server) throws IOException {
        try {
            Mac m = Mac.getInstance("HmacSHA256");
            m.init(new SecretKeySpec(token.getBytes(StandardCharsets.US_ASCII),"HmacSHA256"));
            m.update(role);
            m.update(client);
            return m.doFinal(server);
        } catch (GeneralSecurityException e) {
            throw new IOException("local authentication unavailable",e);
        }
    }

    static boolean server(Socket socket, String token) throws IOException {
        if (!socket.getInetAddress().isLoopbackAddress()) return false;
        DataInputStream in = new DataInputStream(socket.getInputStream());
        OutputStream out = socket.getOutputStream();
        byte[] client = new byte[32], server = new byte[32], response = new byte[32];
        in.readFully(client);
        new SecureRandom().nextBytes(server);
        out.write(server);
        out.write(proof(token,(byte)1,client,server));
        out.flush();
        in.readFully(response);
        return MessageDigest.isEqual(response,proof(token,(byte)2,client,server));
    }

    static boolean client(Socket socket, String token) throws IOException {
        DataInputStream in = new DataInputStream(socket.getInputStream());
        OutputStream out = socket.getOutputStream();
        byte[] client = new byte[32], server = new byte[32], response = new byte[32];
        new SecureRandom().nextBytes(client);
        out.write(client);
        out.flush();
        in.readFully(server);
        in.readFully(response);
        if (!MessageDigest.isEqual(response,proof(token,(byte)1,client,server))) return false;
        out.write(proof(token,(byte)2,client,server));
        out.flush();
        return true;
    }
}
