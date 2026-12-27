package io.pulselab.agent;

import android.graphics.Bitmap;
import android.graphics.Matrix;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.Locale;

import static io.pulselab.agent.MainActivity.*;

final class CameraPanel {
    private final MainActivity page;
    private final LinearLayout cameraPanel;
    private final TextView camStatus, cameraButton;
    private final ImageView preview;
    private final int[] pixels = new int[Frames.WIDTH * Frames.HEIGHT];
    private Frames.Frame drawn;

    CameraPanel(MainActivity page, LinearLayout parent, Runnable clicked) {
        this.page = page;
        cameraPanel = page.panel();
        page.add(parent, cameraPanel, 16);
        page.add(cameraPanel, page.label("光学复核", 19, FG, true), 0);
        page.add(cameraPanel, page.label("对准测试屏并固定机位。授权后，电脑可通过 USB 启停后置相机并读取 64 × 36 灰度帧。切到后台将撤销授权。", 13, MUTED, false), 8);
        preview = new ImageView(page);
        preview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        preview.setBackground(page.round(0xff080c10, 10, 0));
        preview.setContentDescription("后置相机灰度取景");
        LinearLayout.LayoutParams lens = new LinearLayout.LayoutParams(-1, page.dp(194));
        lens.topMargin = page.dp(12);
        cameraPanel.addView(preview, lens);
        camStatus = page.label("", 13, GREEN, false);
        page.add(cameraPanel, camStatus, 10);
        cameraButton = page.action("");
        page.add(cameraPanel, cameraButton, 12);
        cameraButton.setOnClickListener(v -> clicked.run());
    }

    void clear() {
        if (drawn == null) return;
        preview.setImageDrawable(null);
        drawn = null;
    }

    void draw(OpticalCamera camera) {
        Frames.Frame frame = camera.frames.latest();
        if (frame == null || frame == drawn) return;
        drawn = frame;
        for (int i = 0; i < pixels.length; i++) pixels[i] = 0xff000000 | (frame.data[i] & 255) * 0x010101;
        Bitmap raw = Bitmap.createBitmap(pixels, Frames.WIDTH, Frames.HEIGHT, Bitmap.Config.ARGB_8888);
        Matrix transform = new Matrix();
        int rotation = camera.rotation - 90 * page.getWindowManager().getDefaultDisplay().getRotation();
        transform.postRotate(rotation);
        preview.setImageBitmap(Bitmap.createBitmap(raw, 0, 0, Frames.WIDTH, Frames.HEIGHT, transform, true));
    }

    void update(AgentService service, boolean cameraMode) {
        cameraPanel.setVisibility(cameraMode ? View.VISIBLE : View.GONE);
        if (cameraMode) {
            OpticalCamera camera = service.camera;
            boolean authorized = service.isAuthorized();
            if (camera == null) {
                camStatus.setText(authorized ? "已暂停 · 电脑可重新开启" : "等待本机授权");
            } else {
                camStatus.setText(camera.closed ? camera.state : String.format(Locale.ROOT, "%s   ·   %.1f 帧/秒", camera.state, camera.frames.rate()));
            }
            boolean failed = camera != null && camera.closed;
            cameraButton.setText(failed ? "重新开启相机" : authorized ? "停止并撤销本次授权" : "允许本次拍摄");
            page.style(cameraButton, authorized && !failed ? 0xff392d26 : GREEN, authorized && !failed ? WARN : DARK);
        }
    }
}
