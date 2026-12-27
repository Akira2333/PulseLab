package io.pulselab.agent;

import android.annotation.TargetApi;
import android.content.Context;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import android.os.Build;
import android.os.SystemClock;

import java.net.Inet6Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.SocketException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.ReentrantLock;

/** Worker-thread lookup for this phone only. No socket, port scan, shell, or service registration. */
final class SelfDiscovery {
    private static final String CONNECT = "_adb-tls-connect._tcp.";
    private static final String PAIRING = "_adb-tls-pairing._tcp.";
    private static final ReentrantLock LEGACY = new ReentrantLock(true);

    private SelfDiscovery() { }

    static int find(Context context, boolean pairing, int timeoutMs) throws InterruptedException {
        if (Thread.interrupted()) throw new InterruptedException();
        if (context == null || timeoutMs <= 0) return 0;
        long end = SystemClock.elapsedRealtime() + timeoutMs;
        boolean locked = false;
        try {
            // Older Android versions permit just one outstanding NSD resolution per client.
            if (Build.VERSION.SDK_INT < 34) {
                locked = LEGACY.tryLock(timeoutMs, TimeUnit.MILLISECONDS);
                if (!locked) return 0;
            }
            NsdManager nsd = context.getSystemService(NsdManager.class);
            ConnectivityManager cm = context.getSystemService(ConnectivityManager.class);
            if (nsd == null || cm == null || SystemClock.elapsedRealtime() >= end) return 0;
            return lookup(nsd, cm, pairing ? PAIRING : CONNECT, end);
        } catch (RuntimeException unavailable) {
            return 0;
        } finally {
            if (locked) LEGACY.unlock();
        }
    }

    // DNS-SD implementations differ on leading/trailing dots and the local suffix.
    private static boolean matches(String wanted, NsdServiceInfo service) {
        if (service == null || service.getServiceName() == null || service.getServiceName().isEmpty()) return false;
        String type = service.getServiceType();
        if (type == null) return false;
        if (type.startsWith(".")) type = type.substring(1);
        if (!type.endsWith(".")) type += ".";
        return type.equalsIgnoreCase(wanted) || type.equalsIgnoreCase(wanted + "local.");
    }

    private static String key(NsdServiceInfo info) {
        Network network = Build.VERSION.SDK_INT >= 33 ? info.getNetwork() : null;
        return (network == null ? "-" : Long.toString(network.getNetworkHandle())) + ":" + info.getServiceName();
    }

    // Compare binary addresses; do not resolve names or accept another host on the same subnet.
    private static boolean ownAddress(ConnectivityManager cm, Network source, InetAddress ip) {
        if (ip == null || ip.isAnyLocalAddress() || ip.isMulticastAddress()) return false;
        if (ip.isLoopbackAddress()) return true;
        Network[] networks = source != null ? new Network[]{source} : cm.getAllNetworks();
        for (Network network : networks) {
            NetworkCapabilities caps = cm.getNetworkCapabilities(network);
            if (caps == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                    || caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
                    || !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)) continue;
            LinkProperties links = cm.getLinkProperties(network);
            if (links == null) continue;
            for (LinkAddress link : links.getLinkAddresses()) {
                if (!ip.equals(link.getAddress())) continue;
                // Inet6Address.equals excludes scope. Reject a different link for scoped addresses.
                if (ip instanceof Inet6Address && ip.isLinkLocalAddress()) {
                    int scope = ((Inet6Address)ip).getScopeId();
                    if (scope > 0) {
                        String name = links.getInterfaceName();
                        if (name == null) continue;
                        try {
                            NetworkInterface nic = NetworkInterface.getByName(name);
                            if (nic == null || nic.getIndex() != scope) continue;
                        } catch (SocketException unavailable) { continue; }
                    }
                }
                return true;
            }
        }
        return false;
    }

    @SuppressWarnings("deprecation")
    private static int localPort(ConnectivityManager cm, NsdServiceInfo info) {
        int port = info.getPort();
        if (port < 1024 || port > 65535) return 0;
        Network source = Build.VERSION.SDK_INT >= 33 ? info.getNetwork() : null;
        if (Build.VERSION.SDK_INT >= 34) {
            for (InetAddress ip : info.getHostAddresses())
                if (ownAddress(cm, source, ip)) return port;
        } else if (ownAddress(cm, source, info.getHost())) return port;
        return 0;
    }

    private static final int FOUND = 1, LOST = 2, REPLY = 3, END = 4;

    private static final class Event {
        final int kind;
        final NsdServiceInfo info;
        final Probe probe;

        Event(int kind, NsdServiceInfo info, Probe probe) {
            this.kind = kind;
            this.info = info;
            this.probe = probe;
        }
    }

    /** NSD callback threads only enqueue bounded events. The caller owns every resource and map. */
    private static final class Inbox implements NsdManager.DiscoveryListener {
        final ArrayBlockingQueue<Event> events = new ArrayBlockingQueue<>(128);
        volatile boolean closed;

        void send(int kind, NsdServiceInfo info, Probe probe) {
            if (!closed) events.offer(new Event(kind, info, probe));
        }

        @Override public void onDiscoveryStarted(String type) { }
        @Override public void onDiscoveryStopped(String type) { send(END, null, null); }
        @Override public void onStartDiscoveryFailed(String type, int reason) { send(END, null, null); }
        @Override public void onStopDiscoveryFailed(String type, int reason) { send(END, null, null); }
        @Override public void onServiceFound(NsdServiceInfo info) { send(FOUND, info, null); }
        @Override public void onServiceLost(NsdServiceInfo info) { send(LOST, info, null); }
    }

    /** No Context references. Pre-34 offers no cancellation of an already submitted resolve;
     * detaching the inbox makes a late callback harmless and releases the entire search. */
    @SuppressWarnings("deprecation")
    private static class Probe implements NsdManager.ResolveListener {
        final String key;
        final String name;
        final Network network;
        volatile Inbox inbox;
        long expires;
        boolean lost;

        Probe(Inbox inbox, NsdServiceInfo service, long end) {
            this.inbox = inbox;
            this.key = key(service);
            this.name = service.getServiceName();
            this.network = Build.VERSION.SDK_INT >= 33 ? service.getNetwork() : null;
            this.expires = end;
        }

        boolean corresponds(NsdServiceInfo info) {
            if (!name.equalsIgnoreCase(info.getServiceName())) return false;
            // Some platform resolvers omit the originating network in one callback.
            return Build.VERSION.SDK_INT < 33 || network == null || info.getNetwork() == null
                    || network.equals(info.getNetwork());
        }

        void start(NsdManager manager, NsdServiceInfo info) { manager.resolveService(info, this); }
        void detach(NsdManager manager) { inbox = null; }
        final void reply(NsdServiceInfo info) {
            Inbox target = inbox;
            if (target != null) target.send(REPLY, info, this);
        }
        @Override public void onServiceResolved(NsdServiceInfo info) { reply(info); }
        @Override public void onResolveFailed(NsdServiceInfo info, int error) { reply(null); }
    }

    @TargetApi(34)
    private static final class Watch extends Probe implements NsdManager.ServiceInfoCallback {
        Watch(Inbox inbox, NsdServiceInfo service, long end) { super(inbox, service, end); }

        @Override void start(NsdManager manager, NsdServiceInfo info) {
            // Leave room for unrelated services if a device advertises an unresolvable name.
            expires = Math.min(expires, SystemClock.elapsedRealtime() + 1600);
            manager.registerServiceInfoCallback(info, Runnable::run, this);
        }
        @Override void detach(NsdManager manager) {
            super.detach(manager);
            try { manager.unregisterServiceInfoCallback(this); } catch (RuntimeException alreadyRemoved) { }
        }
        @Override public void onServiceUpdated(NsdServiceInfo info) { reply(info); }
        @Override public void onServiceLost() { reply(null); }
        @Override public void onServiceInfoCallbackRegistrationFailed(int code) { reply(null); }
        @Override public void onServiceInfoCallbackUnregistered() { reply(null); }
    }

    private static int lookup(NsdManager nsd, ConnectivityManager cm, String type, long end)
            throws InterruptedException {
        final boolean modern = Build.VERSION.SDK_INT >= 34;
        Inbox inbox = new Inbox();
        Map<String,NsdServiceInfo> waiting = new LinkedHashMap<>();
        Map<String,Probe> running = new LinkedHashMap<>();
        try {
            nsd.discoverServices(type, NsdManager.PROTOCOL_DNS_SD, inbox);
            while (SystemClock.elapsedRealtime() < end) {
                if (Thread.interrupted()) throw new InterruptedException();
                long now = SystemClock.elapsedRealtime();
                for (Probe p : new ArrayList<>(running.values())) {
                    if (now >= p.expires) {
                        running.remove(p.key);
                        p.detach(nsd);
                    }
                }
                while (!waiting.isEmpty() && running.size() < (modern ? 4 : 1)) {
                    String id = waiting.keySet().iterator().next();
                    NsdServiceInfo service = waiting.remove(id);
                    Probe p = modern ? new Watch(inbox, service, end) : new Probe(inbox, service, end);
                    running.put(id, p);
                    try { p.start(nsd, service); }
                    catch (RuntimeException unavailable) {
                        running.remove(id);
                        p.detach(nsd);
                    }
                }
                long next = end;
                for (Probe p : running.values()) next = Math.min(next, p.expires);
                long delay = next - SystemClock.elapsedRealtime();
                if (delay <= 0) continue;
                Event event = inbox.events.poll(delay, TimeUnit.MILLISECONDS);
                if (event == null) continue;
                if (event.kind == END) return 0;
                if (event.kind == REPLY) {
                    Probe p = event.probe;
                    if (running.get(p.key) != p) continue; // expired, lost, or superseded
                    NsdServiceInfo answer = event.info;
                    if (!p.lost && matches(type, answer) && p.corresponds(answer)) {
                        try {
                            int port = localPort(cm, answer);
                            if (port != 0 && SystemClock.elapsedRealtime() < end) return port;
                        } catch (RuntimeException networkChanged) { /* continue with other records */ }
                        // Do not let fully resolved remote phones occupy all local lookup slots.
                        if (Build.VERSION.SDK_INT >= 34 && answer.getHostAddresses().isEmpty()) continue;
                    }
                    running.remove(p.key);
                    p.detach(nsd);
                    continue;
                }
                if (!matches(type, event.info)) continue;
                String id = key(event.info);
                if (event.kind == FOUND) {
                    if (event.info.getPort() > 0) {
                        try {
                            int port = localPort(cm, event.info);
                            if (port != 0 && SystemClock.elapsedRealtime() < end) return port;
                        } catch (RuntimeException networkChanged) { /* resolve fresh addresses */ }
                    }
                    Probe existing = running.get(id);
                    if ((existing == null || existing.lost) && waiting.size() < 128) waiting.put(id, event.info);
                } else {
                    waiting.remove(id);
                    Probe p = running.get(id);
                    if (p != null) {
                        p.lost = true;
                        if (modern) {
                            running.remove(id);
                            p.detach(nsd);
                        }
                    }
                }
            }
            return 0;
        } finally {
            inbox.closed = true;
            for (Probe p : running.values()) p.detach(nsd);
            try { nsd.stopServiceDiscovery(inbox); } catch (RuntimeException alreadyStopped) { }
            inbox.events.clear();
        }
    }
}
