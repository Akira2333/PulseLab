package io.pulselab.agent;

import android.app.AlertDialog;
import android.app.KeyguardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.PixelFormat;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;
import java.util.Arrays;

import static io.pulselab.agent.MainActivity.*;

/** One-time, user-entered pairing. Never copy a code into preferences, bundles,
 *  display text, the clipboard, IME history, intents or diagnostics. */
final class SelfPanel {
    private static volatile boolean floating;
    static boolean floating() { return floating; }

    private final MainActivity page;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final WindowManager windows;
    private final Context app;
    private final LinearLayout root, details, inline;
    private final TextView summary, status, retry, forget;
    private final EditText connect;
    private final Switch automatic;
    private Pad pad;
    private boolean waitingPermission, visible, busy;
    private long expiry, permissionStop, request;

    SelfPanel(MainActivity page, LinearLayout parent) {
        this.page = page;
        app = page.getApplicationContext();
        windows = app.getSystemService(WindowManager.class);
        root = page.column();
        page.add(parent, root, 9);
        summary = button("", true, v -> showDetails(!detailsVisible()));
        page.add(root, summary, 0);
        status = page.label("", 12, MUTED, false);
        page.add(root, status, 5);
        details = page.column();
        details.setVisibility(View.GONE);
        page.add(root, details, 0);
        page.add(details, page.label("打开配对小窗，在开发者选项中开启无线调试，点「使用配对码配对设备」。在小窗输入 6 位码，点「配对」。", 13, FG, false), 9);
        sideBySide(details, button("打开配对小窗", true, v -> prepare(this::overlayPermission)),
                button("无线调试设置", false, v -> settings()));
        page.add(details, page.label("保持系统弹窗打开，看到「已配对」才算成功。端口自动查找，失败时点「端口」手填弹窗里的端口。小窗可拖动，90 秒后关闭。无法悬浮时可与设置分屏。", 12, MUTED, false), 6);
        page.add(details, button("在分屏中输入配对码", false, v -> prepare(() -> showPad(false))), 6);
        inline = page.column();
        page.add(details, inline, 0);

        automatic = new Switch(page);
        automatic.setText("启动监测时自动连接");
        automatic.setTextColor(FG);
        automatic.setMinHeight(page.dp(46));
        automatic.setOnClickListener(v -> {
            try { SelfActivation.setEnabled(app, automatic.isChecked()); }
            catch (RuntimeException e) { page.message("无法保存自动连接选项"); }
            update();
        });
        page.add(details, automatic, 8);
        page.add(details, page.label("结束监测会断开连接，保留配对。重新启动监测时请确保无线调试已开启。已配对后仍需连接采样器才能读取跨应用帧率。", 12, MUTED, false), 1);

        LinearLayout advanced = page.column();
        advanced.setVisibility(View.GONE);
        TextView more = button("高级 · 指定连接端口", false, v ->
                advanced.setVisibility(advanced.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE));
        page.add(details, more, 8);
        page.add(details, advanced, 0);
        connect = new EditText(page);
        connect.setHint("留空自动发现");
        connect.setHintTextColor(MUTED);
        connect.setTextColor(FG);
        connect.setInputType(InputType.TYPE_CLASS_NUMBER);
        connect.setSingleLine(true);
        connect.setSaveEnabled(false);
        connect.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        connect.setFilters(new InputFilter[]{new InputFilter.LengthFilter(5)});
        page.add(advanced, page.label("重试时使用无线调试主页「IP 地址和端口」的端口。配对弹窗中的端口仅用于首次配对。", 12, MUTED, false), 6);
        page.add(advanced, connect, 3);
        retry = button("重新连接", true, v -> reconnect());
        forget = button("忘记授权", false, v -> forget());
        sideBySide(details, retry, forget);
    }

    private TextView button(String text, boolean primary, View.OnClickListener listener) {
        TextView b = page.action(text);
        page.style(b, primary ? TINT : DARK, primary ? GREEN : FG);
        b.setOnClickListener(listener);
        return b;
    }

    private void sideBySide(LinearLayout parent, TextView a, TextView b) {
        LinearLayout line = page.row();
        line.addView(a, page.flex());
        LinearLayout.LayoutParams params = page.flex();
        params.leftMargin = page.dp(6);
        line.addView(b, params);
        page.add(parent, line, 8);
    }

    private boolean detailsVisible() { return details.getVisibility() == View.VISIBLE; }

    void expand() { showDetails(true); }
    void reconnect() { prepare(this::activate); }

    private void showDetails(boolean expand) {
        if (!expand) cancelPairing();
        details.setVisibility(expand ? View.VISIBLE : View.GONE);
        update();
    }

    void refresh(boolean camera) {
        if (camera || Build.VERSION.SDK_INT < 30) {
            root.setVisibility(View.GONE);
            cancelPairing();
            return;
        }
        root.setVisibility(View.VISIBLE);
        update();
    }

    private void update() {
        if (Build.VERSION.SDK_INT < 30 || root.getVisibility() != View.VISIBLE) return;
        try {
            boolean paired = SelfActivation.paired(app);
            renderText(summary, (paired ? "无线调试 · 已配对" : "无需电脑 · 本机配对") +
                    (detailsVisible() ? "   收起" : "   ›"));
            String feedback = SelfActivation.message(app);
            String text = feedback == null || feedback.isEmpty() ?
                    (paired ? "已保存本机授权，可重新连接" : "Android 11 及以上可在本机授权跨应用 FPS") :
                    feedback.replace("自动激活", "自动连接").replace("手动激活", "手动连接");
            if (!text.contentEquals(status.getText()))
                status.setText(text.replaceAll("(?<![0-9])[0-9]{6}(?![0-9])", "••••••"));
            boolean auto = SelfActivation.enabled(app);
            if (automatic.isChecked() != auto) automatic.setChecked(auto);
            retry.setEnabled(paired);
            forget.setEnabled(true);
            retry.setAlpha(paired ? 1f : .5f);
            forget.setAlpha(1f);
        } catch (RuntimeException unavailable) {
            status.setText("本机配对暂不可用，可继续普通监测");
        }
    }

    // Start the service only in response to an explicit foreground action.
    private void prepare(Runnable next) {
        if (!visible || busy) return;
        if (!app.getSharedPreferences(Readout.PREFS, Context.MODE_PRIVATE)
                .getBoolean(AgentService.LOCAL_ENABLED, true)) {
            page.message("请先允许本地性能采集");
            return;
        }
        if (AgentService.current != null) {
            if (!AgentService.current.isCameraMode()) next.run();
            return;
        }
        try {
            final long version = AgentService.stopVersion(app);
            final long ticket = ++request;
            page.startForegroundService(new Intent(page, AgentService.class));
            busy = true;
            ui.post(new Runnable() {
                int attempts;
                @Override public void run() {
                    if (ticket != request) return;
                    if (!busy || !visible || AgentService.stopVersion(app) != version) { busy = false; return; }
                    if (AgentService.current == null && ++attempts < 20) {
                        ui.postDelayed(this, 120);
                        return;
                    }
                    busy = false;
                    if (AgentService.current == null) page.message("请先启动本机监测，再重试");
                    else if (!AgentService.current.isCameraMode()) next.run();
                }
            });
        } catch (RuntimeException denied) { page.message("系统限制启动服务，请先开启本机监测"); }
    }

    private void activate() {
        String text = connect.isShown() ? connect.getText().toString().trim() : "";
        int port = text.isEmpty() ? 0 : port(text);
        if (port < 0) { connect.setError("输入 1024 至 65535，或留空"); return; }
        try { SelfActivation.start(app, port); }
        catch (RuntimeException unavailable) { page.message("无法连接，请检查无线调试"); }
        update();
    }

    private void forget() {
        new AlertDialog.Builder(page).setTitle("忘记本机配对？")
            .setMessage("清除本机保存的授权后需重新配对。若要撤销系统授权，请同时在无线调试的已配对设备中移除 PulseLab。")
            .setNegativeButton("取消", null)
            .setPositiveButton("忘记", (dialog, which) -> {
                cancelPairing();
                connect.setText("");
                try { SelfActivation.forget(app); }
                catch (RuntimeException unavailable) { page.message("未能清除授权，请在系统设置中核对"); }
                update();
            }).show();
    }

    private static int port(String text) {
        if (!text.matches("[0-9]{1,5}")) return -1;
        int value = Integer.parseInt(text);
        return value >= 1024 && value <= 65535 ? value : -1;
    }

    private boolean open(Intent intent) {
        try { page.startActivity(intent); return true; }
        catch (RuntimeException unavailable) { return false; }
    }

    private void settings() {
        if (open(new Intent("android.settings.WIRELESS_DEBUGGING_SETTINGS").setPackage("com.android.settings"))) return;
        if (open(new Intent().setClassName("com.android.settings", "com.android.settings.Settings$WirelessDebuggingActivity"))) return;
        if (open(new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS))) return;
        if (!open(new Intent(Settings.ACTION_SETTINGS))) page.message("请在系统设置中找到开发者选项和无线调试");
    }

    private void overlayPermission() {
        cancelPairing();
        if (Settings.canDrawOverlays(page)) { showPad(true); return; }
        permissionStop = AgentService.stopVersion(app);
        waitingPermission = true;
        if (open(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + page.getPackageName())))) return;
        waitingPermission = false;
        page.message("系统不支持配对小窗，请改用分屏输入");
    }

    void onResume() {
        visible = true;
        if (waitingPermission) {
            waitingPermission = false;
            final long version = permissionStop;
            if (AgentService.stopVersion(app) != version) return;
            final long ticket = ++request;
            if (Settings.canDrawOverlays(page)) ui.post(() -> {
                if (ticket == request && AgentService.stopVersion(app) == version)
                    prepare(() -> showPad(true));
            });
            else page.message("未授予小窗权限，仍可在分屏中输入");
        }
    }

    void onStop() {
        visible = false;
        request++;
        busy = false;
        if (pad != null && !pad.popup) cancelPairing();
    }

    void destroy() {
        visible = false;
        cancelPairing();
        ui.removeCallbacksAndMessages(null);
    }

    private void showPad(boolean popup) {
        cancelPairing();
        if (floating) { page.message("已有配对小窗，请先关闭"); return; }
        Pad created = new Pad(popup);
        pad = created;
        if (popup) {
            floating = true;
            if (AgentService.current != null) AgentService.current.refreshOverlay();
            try {
                windows.addView(created.body, created.params);
            } catch (RuntimeException denied) {
                cancelPairing();
                page.message("系统限制悬浮窗，请在分屏中输入");
                return;
            }
        } else {
            inline.addView(created.body, new LinearLayout.LayoutParams(-1, -2));
            inline.post(() -> {
                if (pad == created) inline.requestRectangleOnScreen(
                    new android.graphics.Rect(0, 0, inline.getWidth(), inline.getHeight()), true);
            });
        }
        expiry = SystemClock.elapsedRealtime() + 90_000;
        ui.postDelayed(checkPad, 500);
        if (popup) settings();
    }

    private final Runnable checkPad = new Runnable() {
        @Override public void run() {
            if (pad == null) return;
            PowerManager power = page.getSystemService(PowerManager.class);
            KeyguardManager lock = page.getSystemService(KeyguardManager.class);
            if (pad.stopped() || WhiteActivity.isShowing()
                    || SystemClock.elapsedRealtime() >= expiry || power == null || !power.isInteractive()
                    || lock == null || lock.isKeyguardLocked() || (pad.popup && !Settings.canDrawOverlays(page))) {
                cancelPairing();
                return;
            }
            pad.checkResult();
            ui.postDelayed(this, 500);
        }
    };

    void cancelPairing() {
        request++;
        waitingPermission = false;
        busy = false;
        ui.removeCallbacks(checkPad);
        Pad old = pad;
        pad = null;
        if (old == null) return;
        old.wipe();
        if (old.popup) {
            try { windows.removeViewImmediate(old.body); } catch (RuntimeException ignored) {}
            floating = false;
            if (AgentService.current != null) AgentService.current.refreshOverlay();
        } else inline.removeAllViews();
    }

    /** A non-focusable pad leaves the system pairing dialog in control of
     *  its window. The same pad can instead be embedded in split screen. */
    private final class Pad {
        final boolean popup;
        final LinearLayout body = page.column();
        final LinearLayout controls = page.column();
        final TextView number, pin, hint, submit, close;
        final WindowManager.LayoutParams params;
        final AgentService owner = AgentService.current;
        final long version = AgentService.stopVersion(app);
        private final char[] digits = new char[6];
        private int length;
        private String portText = "";
        private boolean editingCode = true, submitting;
        private long previousReceipt;

        Pad(boolean popup) {
            this.popup = popup;
            int margin = page.dp(7);
            body.setPadding(margin, margin, margin, margin);
            body.setSaveFromParentEnabled(false);
            body.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
            if (Build.VERSION.SDK_INT >= 29)
                body.setImportantForContentCapture(View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
            body.setBackground(page.round(DARK, 15, 0xff38685f));
            params = new WindowManager.LayoutParams(Math.min(page.dp(272),
                    page.getResources().getDisplayMetrics().widthPixels - 2 * margin), -2,
                    WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                    | WindowManager.LayoutParams.FLAG_SECURE, PixelFormat.TRANSLUCENT);
            params.gravity = Gravity.TOP | Gravity.LEFT;
            params.x = margin;
            // Keep the system code near the middle of the screen unobstructed.
            params.y = Math.max(margin, page.getResources().getDisplayMetrics().heightPixels - page.dp(312));
            LinearLayout header = page.row();
            TextView grip = page.label(popup ? "PulseLab  ·  拖动此处" : "PulseLab  ·  本机配对", 13, GREEN, true);
            grip.setMinHeight(page.dp(36));
            grip.setGravity(Gravity.CENTER_VERTICAL);
            header.addView(grip, page.flex());
            if (popup) draggable(grip);
            close = key("关闭", v -> cancelPairing());
            header.addView(close, new LinearLayout.LayoutParams(page.dp(58), -2));
            page.add(body, header, 0);
            hint = page.label("", 12, MUTED, false);
            page.add(body, hint, 3);
            page.add(body, controls, 3);
            number = key("端口 · 自动", v -> { editingCode = false; render(); });
            pin = key("配对码", v -> { editingCode = true; render(); });
            LinearLayout fields = page.row();
            fields.addView(pin, page.flex());
            LinearLayout.LayoutParams field = page.flex();
            field.leftMargin = page.dp(4);
            fields.addView(number, field);
            page.add(controls, fields, 0);
            submit = key("配对", v -> next());
            page.style(submit, GREEN, DARK);
            // Two rows leave room for the pairing dialog even on short displays.
            for (int i = 0; i < 10; i += 5) {
                LinearLayout line = page.row();
                for (int j = i; j < i + 5; j++) {
                    char digit = j == 9 ? '0' : (char)('1' + j);
                    TextView key = key(String.valueOf(digit), v -> append(digit));
                    LinearLayout.LayoutParams cell = page.flex();
                    if (j > i) cell.leftMargin = page.dp(4);
                    line.addView(key, cell);
                }
                page.add(controls, line, 4);
            }
            sideBySide(controls, key("退格", v -> back()), submit);
            render();
        }

        private TextView key(String title, View.OnClickListener listener) {
            TextView key = button(title, false, listener);
            key.setMinHeight(page.dp(40));
            key.setFilterTouchesWhenObscured(true);
            page.style(key, CARD, FG);
            return key;
        }

        private void draggable(View grip) {
            grip.setOnTouchListener(new View.OnTouchListener() {
                float startX, startY;
                int x, y;
                @Override public boolean onTouch(View v, MotionEvent event) {
                    if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
                        startX = event.getRawX(); startY = event.getRawY();
                        x = params.x; y = params.y;
                    } else if (event.getActionMasked() == MotionEvent.ACTION_MOVE) {
                        android.util.DisplayMetrics bounds = page.getResources().getDisplayMetrics();
                        params.x = Math.max(0, Math.min(bounds.widthPixels - body.getWidth(),
                                x + Math.round(event.getRawX() - startX)));
                        params.y = Math.max(0, Math.min(bounds.heightPixels - body.getHeight(),
                                y + Math.round(event.getRawY() - startY)));
                        try { windows.updateViewLayout(body, params); }
                        catch (RuntimeException unavailable) { cancelPairing(); }
                    }
                    return true;
                }
            });
        }

        private void append(char value) {
            if (editingCode) {
                if (length < digits.length) digits[length++] = value;
            } else if (portText.length() < 5) {
                portText += value;
                if (portText.length() == 5 && port(portText) > 0) editingCode = true;
            }
            render();
        }

        private void back() {
            if (editingCode && length > 0) digits[--length] = 0;
            else if (!editingCode && !portText.isEmpty()) portText = portText.substring(0, portText.length() - 1);
            render();
        }

        private void render() {
            number.setText(portText.isEmpty() ? "端口 · 自动" : "端口 " + portText);
            pin.setText(length == 0 ? "6 位配对码" : "●●●●●●".substring(0, length));
            page.style(number, editingCode ? CARD : TINT, editingCode ? MUTED : GREEN);
            page.style(pin, editingCode ? TINT : CARD, editingCode ? GREEN : MUTED);
            hint.setText(editingCode ? "输入 6 位码，保持系统配对弹窗打开" : "填配对弹窗中冒号后的端口，留空自动");
            submit.setText(editingCode ? "配对" : "返回配对码");
        }

        private boolean stopped() {
            return owner == null || owner != AgentService.current || version != AgentService.stopVersion(app)
                    || owner.isCameraMode() || !owner.localEnabled();
        }

        // Keep the non-focusable overlay small until the worker reports a result.
        // An old stored pairing alone must never confirm a new attempt.
        private void checkResult() {
            if (!submitting) return;
            String stage = SelfActivation.diagnostic();
            if ("pairing".equals(stage)) return;
            submitting = false;
            close.setText("关闭");
            // A previous sampler can still be connected after a failed re-pair.
            // For re-pairing, require the explicit PAIR acknowledgement.
            if (SelfActivation.paired(app) && SelfActivation.pairingReceipts() != previousReceipt) {
                hint.setText("已配对 · 请回到 PulseLab 查看连接");
                hint.setTextColor(GREEN);
                expiry = Math.min(expiry, SystemClock.elapsedRealtime() + 3500);
                update();
                return;
            }
            editingCode = !stage.startsWith("discover");
            controls.setVisibility(View.VISIBLE);
            render();
            hint.setText(editingCode ? "未确认配对，请获取新码后重试" : "未发现端口，请手填配对弹窗中的端口");
            update();
        }

        private void next() {
            if (submitting || pad != this) return;
            int pairingPort = portText.isEmpty() ? 0 : port(portText);
            if (pairingPort < 0) {
                editingCode = false;
                render();
                hint.setText("配对端口须为 1024 至 65535");
                return;
            }
            if (!editingCode) { editingCode = true; render(); return; }
            if (length != digits.length) { hint.setText("请完整输入 6 位配对码"); return; }
            try {
                if (SystemClock.elapsedRealtime() >= expiry || stopped()) {
                    page.message("请先启动监测并允许本地性能采集");
                    cancelPairing();
                    return;
                }
                if ("pairing".equals(SelfActivation.diagnostic())) {
                    hint.setText("已有配对任务，请稍后重试");
                    return;
                }
                previousReceipt = SelfActivation.pairingReceipts();
                SelfActivation.pair(app, pairingPort, new String(digits));
                submitting = "pairing".equals(SelfActivation.diagnostic());
                if (submitting) {
                    controls.setVisibility(View.GONE);
                    close.setText("收起");
                    hint.setText("配对中，请保持系统弹窗打开\n看到「已配对」才算成功");
                } else hint.setText("配对未启动，请回到 PulseLab 查看提示");
            } catch (RuntimeException unavailable) {
                hint.setText("无法提交，请重新获取本机配对码");
            } finally {
                wipe();
                pin.setText("6 位配对码");
                number.setText("端口 · 自动");
                update();
            }
        }

        private void wipe() {
            Arrays.fill(digits, (char)0);
            length = 0;
            portText = "";
        }
    }
}
