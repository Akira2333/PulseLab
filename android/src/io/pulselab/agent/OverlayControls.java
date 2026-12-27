package io.pulselab.agent;

import android.content.SharedPreferences;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;
import java.util.Locale;

import static io.pulselab.agent.MainActivity.*;

final class OverlayControls {
    private final Switch show;
    private final TextView preview, opacityLabel;

    OverlayControls(MainActivity page, LinearLayout parent, SharedPreferences prefs) {
        LinearLayout card = page.panel();
        page.add(parent, card, 14);
        LinearLayout header = page.row();
        header.addView(page.label("监测浮窗", 17, FG, true), page.flex());
        show = new Switch(page);
        show.setTextColor(FG);
        show.setContentDescription("在其他应用上方显示监测浮窗");
        show.setMinHeight(page.dp(48));
        show.setOnClickListener(v -> page.toggleOverlay(show.isChecked()));
        header.addView(show);
        page.add(card, header, 0);

        LinearLayout controls = page.row();
        opacityLabel = page.label("", 13, MUTED, true);
        controls.addView(opacityLabel);
        int stored = OverlayPolicy.opacity(prefs.getInt(OverlayPolicy.OPACITY, OverlayPolicy.DEFAULT_OPACITY));
        SeekBar slider = new SeekBar(page);
        slider.setMin(OverlayPolicy.MIN_OPACITY);
        slider.setMax(100);
        slider.setProgress(stored);
        slider.setMinHeight(page.dp(44));
        slider.setContentDescription("浮窗不透明度");
        controls.addView(slider, page.flex());
        page.add(card, controls, 0);

        LinearLayout test = page.row();
        test.setPadding(page.dp(10), page.dp(7), page.dp(10), page.dp(7));
        test.setBackground(page.round(0xff223343, 11, 0));
        preview = page.label("— FPS", 14, GREEN, true);
        preview.setBackground(page.round(0xff09131b, 8, 0xff346156));
        preview.setPadding(page.dp(10), page.dp(8), page.dp(10), page.dp(8));
        test.addView(preview);
        TextView guide = page.label("切出显示 · 点按精简\n拖动定位 · 右上角隐藏", 12, FG, false);
        guide.setPadding(page.dp(12), 0, 0, 0);
        test.addView(guide, page.flex());
        page.add(card, test, 1);
        previewAlpha(stored);
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onStartTrackingTouch(SeekBar bar) {}
            public void onStopTrackingTouch(SeekBar bar) {}
            public void onProgressChanged(SeekBar bar, int value, boolean user) {
                if (!user) return;
                previewAlpha(value);
                prefs.edit().putInt(OverlayPolicy.OPACITY, value).apply();
            }
        });
        page.add(card, page.label("从通知栏或此处恢复浮窗。点选读数卡片，勾选要显示的指标。", 12, MUTED, false), 9);
    }

    private void previewAlpha(int percent) {
        opacityLabel.setText(String.format(Locale.ROOT, "不透明度  %d%%", percent));
        preview.setAlpha(percent / 100f);
    }

    void checked(boolean visible) {
        if (show.isChecked() != visible) show.setChecked(visible);
        renderText(show, visible ? "已开启  " : "已隐藏  ");
    }

    void update(boolean visible, boolean camera, String frame) {
        checked(visible);
        show.setEnabled(!camera);
        renderText(preview, frame + " FPS");
    }
}
