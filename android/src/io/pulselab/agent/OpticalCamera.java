package io.pulselab.agent;

import android.content.Context;
import android.graphics.ImageFormat;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Range;
import android.util.Size;
import java.util.Collections;

/** One explicitly authorized foreground capture. No audio or persistent photographs. */
final class OpticalCamera {
    final Frames frames = new Frames();
    final HandlerThread thread = new HandlerThread("Optical");
    private final CameraManager manager;
    private final Handler worker;
    private CameraDevice device;
    private ImageReader reader;
    private CameraCaptureSession session;
    private Range<Integer> range;
    private boolean realtime;
    private long offset = Long.MIN_VALUE;
    volatile boolean closed;
    volatile int rotation;
    volatile String state = "相机正在启动";
    volatile int targetFps;

    OpticalCamera(Context app) {
        manager = app.getSystemService(CameraManager.class);
        thread.start();
        worker = new Handler(thread.getLooper());
        worker.post(this::open);
    }

    private void open() {
        if (closed) return;
        try {
            String back = null;
            for (String id : manager.getCameraIdList()) {
                CameraCharacteristics c = manager.getCameraCharacteristics(id);
                if (Integer.valueOf(CameraCharacteristics.LENS_FACING_BACK)
                        .equals(c.get(CameraCharacteristics.LENS_FACING))) {
                    back = id;
                    break;
                }
            }
            if (back == null) { fail("未发现后置相机"); return; }
            CameraCharacteristics c = manager.getCameraCharacteristics(back);
            Integer angle = c.get(CameraCharacteristics.SENSOR_ORIENTATION);
            rotation = angle == null ? 0 : angle;
            realtime = Integer.valueOf(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME)
                    .equals(c.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE));
            StreamConfigurationMap map = c.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            Size size = bestSize(map, c.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES));
            if (size == null) { fail("后置相机不支持普通 YUV 输出"); return; }
            reader = ImageReader.newInstance(size.getWidth(), size.getHeight(), ImageFormat.YUV_420_888, 4);
            reader.setOnImageAvailableListener(this::readImage, worker);
            // The main looper outlives this capture. If the user leaves while openCamera
            // is pending, its late callback must still be able to release the device.
            manager.openCamera(back, new CameraDevice.StateCallback() {
                @Override public void onOpened(CameraDevice camera) {
                    if (closed || !worker.post(() -> {
                        if (closed) { camera.close(); return; }
                        device = camera;
                        configure();
                    })) camera.close();
                }
                @Override public void onDisconnected(CameraDevice camera) {
                    camera.close();
                    fail("相机连接中断");
                }
                @Override public void onError(CameraDevice camera, int reason) {
                    camera.close();
                    fail("相机不可用，错误码 " + reason);
                }
            }, new Handler(Looper.getMainLooper()));
        } catch (Exception ex) {
            fail("无法开启相机，请检查授权与占用情况");
        }
    }

    private Size bestSize(StreamConfigurationMap map, Range<Integer>[] options) {
        // Prefer the fastest ordinary YUV configuration, then a small near-16:9 output.
        Size best = null;
        double bestScore = -Double.MAX_VALUE;
        for (Size size : map.getOutputSizes(ImageFormat.YUV_420_888)) {
            int w = size.getWidth(), h = size.getHeight();
            if (w < Frames.WIDTH || h < Frames.HEIGHT) continue;
            long min = map.getOutputMinFrameDuration(ImageFormat.YUV_420_888, size);
            double achievable = min <= 0 ? Double.MAX_VALUE : 1_000_000_000.0 / min;
            Range<Integer> target = null;
            if (options != null) for (Range<Integer> candidate : options) {
                if (candidate.getLower() > achievable + 0.5) continue;
                if (target == null || candidate.getUpper() > target.getUpper()
                        || (candidate.getUpper().equals(target.getUpper()) &&
                            candidate.getLower() > target.getLower())) target = candidate;
            }
            int fps = target == null ? 30 : target.getUpper();
            double score = 1000 * Math.round(Math.min(fps, achievable))
                    - Math.abs((double) w / h - 16.0 / 9.0) * 20
                    - Math.abs((double) w * h - 640 * 360) / 100000.0;
            if (score > bestScore) {
                bestScore = score;
                best = size;
                range = target;
            }
        }
        return best;
    }

    private void configure() {
        try {
            device.createCaptureSession(Collections.singletonList(reader.getSurface()),
                new CameraCaptureSession.StateCallback() {
                    @Override public void onConfigured(CameraCaptureSession ready) {
                        if (closed) { ready.close(); return; }
                        session = ready;
                        try {
                            repeat(range);
                        } catch (Exception rejected) {
                            try { repeat(null); }
                            catch (Exception ex) { fail("相机无法连续采样"); }
                        }
                    }
                    @Override public void onConfigureFailed(CameraCaptureSession failed) {
                        fail("相机不支持此采集配置");
                    }
                }, worker);
        } catch (Exception ex) {
            fail("相机初始化失败");
        }
    }

    private void repeat(Range<Integer> target) throws Exception {
        CaptureRequest.Builder request = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
        request.addTarget(reader.getSurface());
        if (target != null) request.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, target);
        session.setRepeatingRequest(request.build(), null, worker);
        targetFps = target == null ? 0 : target.getUpper();
        state = "正在采集";
    }

    private void readImage(ImageReader source) {
        if (closed) return;
        try (Image image = source.acquireLatestImage()) {
            if (image == null) return;
            long time = image.getTimestamp();
            if (offset == Long.MIN_VALUE) offset = realtime ? 0 : SystemClock.elapsedRealtimeNanos() - time;
            Image.Plane y = image.getPlanes()[0];
            byte[] thumbnail = Frames.thumbnail(y.getBuffer(), y.getRowStride(), y.getPixelStride(),
                                               image.getWidth(), image.getHeight());
            if (!closed) frames.push(time + offset, thumbnail);
        } catch (RuntimeException ex) {
            if (!closed) fail("相机图像读取失败");
        }
    }

    private void fail(String message) {
        if (closed) return;
        state = message;
        close();
    }

    synchronized void close() {
        if (closed) return;
        closed = true;
        frames.reset();
        worker.post(() -> {
            if (session != null) session.close();
            if (device != null) device.close();
            if (reader != null) reader.close();
            frames.reset();
            thread.quitSafely();
        });
    }
}
