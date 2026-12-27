package io.pulselab.agent;

import android.content.SharedPreferences;
import android.graphics.Typeface;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.Locale;
import org.json.JSONObject;

import static io.pulselab.agent.MainActivity.*;

/** Reuses each card while changing the four pinned metrics to match the live source. */
final class MetricGrid {
    private static final String[] BASIC = {"fps", "refresh_hz", "battery_c", "power_w"};
    private static final String[] LIVE = {"fps", "ft", "low", "cpu"};
    private final MainActivity screen;
    private final SharedPreferences prefs;
    private final Runnable changed;
    private final TextView[] values = new TextView[Readout.ALL.length];
    private final TextView[] pins = new TextView[Readout.ALL.length];
    private final LinearLayout[] tiles = new LinearLayout[Readout.ALL.length];
    private final LinearLayout[] rows = new LinearLayout[(Readout.ALL.length + 1) / 2];
    private String[] order;

    MetricGrid(MainActivity screen, SharedPreferences prefs, Runnable changed) {
        this.screen = screen;
        this.prefs = prefs;
        this.changed = changed;
        for (int i = 0; i < tiles.length; i++) tiles[i] = tile(i);
    }

    void addRows(LinearLayout parent, boolean top) {
        for (int i = top ? 0 : 2; i < (top ? 2 : rows.length); i++) {
            LinearLayout pair = rows[i] = screen.row();
            pair.setBaselineAligned(false);
            screen.add(parent, pair, 9);
        }
    }

    private LinearLayout tile(int index) {
        Readout reading = Readout.ALL[index];
        LinearLayout cell = screen.column();
        cell.setPadding(screen.dp(12), screen.dp(10), screen.dp(12), screen.dp(10));
        LinearLayout line = screen.row();
        line.addView(screen.label(reading.name, 12, MUTED, false), screen.flex());
        pins[index] = screen.label("", 12, GREEN, true);
        line.addView(pins[index]);
        screen.add(cell, line, 0);
        TextView value = values[index] = screen.label("—", 21, FG, true);
        value.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        value.setFontFeatureSettings("tnum");
        value.setMaxLines(1);
        value.setAutoSizeTextTypeUniformWithConfiguration(12, 22, 1,
                android.util.TypedValue.COMPLEX_UNIT_SP);
        value.setMinHeight(screen.dp(34));
        screen.add(cell, value, 3);
        cell.setOnClickListener(v -> {
            prefs.edit().putBoolean(reading.key, !reading.selected(prefs)).apply();
            style(cell, index);
            changed.run();
        });
        cell.setFocusable(true);
        style(cell, index);
        return cell;
    }

    private void style(LinearLayout cell, int index) {
        boolean selected = Readout.ALL[index].selected(prefs);
        pins[index].setText(selected ? "✓" : "＋");
        pins[index].setTextColor(selected ? GREEN : MUTED);
        pins[index].setContentDescription(selected ? "已加入浮窗" : "加入浮窗");
        cell.setBackground(screen.ripple(screen.round(selected ? TINT : CARD, 14,
                selected ? 0xff26584f : 0xff24313d)));
        cell.setSelected(selected);
    }

    private void arrange(String[] priority) {
        if (order == priority) return;
        order = priority;
        boolean[] pinned = new boolean[tiles.length];
        int position = 0;
        for (LinearLayout line : rows) line.removeAllViews();
        for (String key : priority) {
            for (int i = 0; i < tiles.length; i++) {
                if (Readout.ALL[i].key.equals(key)) {
                    place(i, position++);
                    pinned[i] = true;
                    break;
                }
            }
        }
        for (int i = 0; i < tiles.length; i++) if (!pinned[i]) place(i, position++);
    }

    private void place(int index, int position) {
        LinearLayout.LayoutParams slot = screen.flex();
        if (position % 2 != 0) slot.leftMargin = screen.dp(9);
        rows[position / 2].addView(tiles[index], slot);
    }

    void update(JSONObject data, boolean advanced, boolean paused, String frameStatus) {
        arrange(advanced ? LIVE : BASIC);
        for (int i = 0; i < values.length; ++i) {
            Readout readout = Readout.ALL[i];
            String key = readout.key;
            String text = readout.formatted(data) + " " + readout.unit;
            if (data.isNull(key)) {
                if ("fps".equals(key)) text = frameStatus;
                else if ("refresh_hz".equals(key)) {
                    try {
                        float hz = screen.getWindowManager().getDefaultDisplay().getRefreshRate();
                        if (Float.isFinite(hz) && hz > 0) text = String.format(Locale.ROOT, "%.1f Hz", hz);
                    } catch (RuntimeException unavailable) { /* Keep the missing value. */ }
                } else if ("power_w".equals(key) && data.optBoolean("charging")) text = "外接供电";
                else if ("low".equals(key) && !data.isNull("fps")) text = "等待 100 帧";
                else if (paused && ("ft".equals(key) || "low".equals(key))) text = "已暂停";
            }
            values[i].setTextColor(data.isNull(key) ? MUTED : "fps".equals(key) ? GREEN : FG);
            renderText(values[i], text);
        }
    }
}
