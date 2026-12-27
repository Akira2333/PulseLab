package io.pulselab.agent;

/** Optional same-name layer check. No extra dumps for a single layer or moving content.
 * A stale alternative cannot replace an actual zero reading based on one old buffer. */
final class LocalTwin {
    private final LocalSignals observation = new LocalSignals();
    private String selected, other;
    private int zeros;
    private long retry;

    void reset() {
        selected = other = null;
        zeros = 0;
        retry = 0;
        observation.resetFrames();
    }

    void scan(String text, String current) {
        String next = LocalSignals.sibling(text, current);
        if (next == null || !next.equals(other) || !current.equals(selected)) reset();
        selected = current;
        other = next;
    }

    String request(LocalSignals primary, long now) {
        if (other == null) return null;
        if (primary.fps == null || primary.fps != 0.0) {
            zeros = 0;
            retry = 0;
            observation.resetFrames();
            return null;
        }
        if (zeros < 2) zeros++;
        return zeros == 2 && now >= retry ? other : null;
    }

    boolean accept(LocalSignals primary, String snapshot, long now) {
        if (other == null || zeros < 2 || now < retry || primary.fps == null || primary.fps != 0.0) return false;
        boolean hadEarlier = observation.haveBaseline();
        boolean valid = observation.present(snapshot);
        if (valid && !hadEarlier) return false;
        if (valid && observation.fps != null && observation.fps > 0 && observation.fps <= 999) {
            primary.adoptFrames(observation);
            reset();
            return true;
        }
        observation.resetFrames();
        retry = now + 8000;
        return false;
    }
}
