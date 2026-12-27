package io.pulselab.agent;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Shader;
import android.view.View;
import java.util.Arrays;
import org.json.JSONObject;

final class PowerTrace extends View {
    /** Sampling and drawing have independent clocks. Keep an actual minute
     *  of battery samples even when the monitor redraws only every five seconds. */
    static final class History {
        private final double[] watts = new double[60];
        private long latest = -1;

        History() { Arrays.fill(watts, Double.NaN); }

        synchronized void add(JSONObject sample) {
            long time = sample.optLong("elapsed_ms", -1);
            if (time < 0) return;
            long next = time / 1000;
            if (next <= latest) return;
            int gap = (int)Math.min(watts.length, next - latest);
            for (int i = 1; i < gap; i++) watts[(int)((next - i) % watts.length)] = Double.NaN;
            watts[(int)(next % watts.length)] = sample.optDouble("power_w", Double.NaN);
            latest = next;
        }

        synchronized long copy(double[] out, long previous) {
            if (latest == previous) return previous;
            int start = (int)((latest + 1) % watts.length);
            System.arraycopy(watts, start, out, 0, watts.length - start);
            System.arraycopy(watts, 0, out, watts.length - start, start);
            return latest;
        }
    }

    private final double[] history = new double[60];
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path line = new Path();
    private long lastSecond = -1;
    private History lastSource;

    PowerTrace(Context context) {
        super(context);
        Arrays.fill(history, Double.NaN);
    }

    void update(History source) {
        if (source != lastSource) {
            lastSource = source;
            lastSecond = Long.MIN_VALUE;
        }
        if (source == null) {
            if (lastSecond == -1) return;
            Arrays.fill(history, Double.NaN);
            lastSecond = -1;
        } else {
            long second = source.copy(history, lastSecond);
            if (second == lastSecond) return;
            lastSecond = second;
        }
        invalidate();
    }

    @Override protected void onDraw(Canvas canvas) {
        float w = getWidth(), h = getHeight(), density = getResources().getDisplayMetrics().density;
        paint.setShader(null);
        paint.setColor(0xff273541);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(density);
        for (int i = 0; i < 4; i++) {
            float y = density * 4 + i * (h - density * 8) / 3;
            canvas.drawLine(0, y, w, y, paint);
        }
        double peak = 1;
        for (double v : history) if (Double.isFinite(v)) peak = Math.max(peak, v * 1.1);
        LinearGradient fill = new LinearGradient(0, 0, 0, h, 0x6654e2bc, 0x0054e2bc, Shader.TileMode.CLAMP);
        int index = 0;
        while (index < history.length) {
            if (!Double.isFinite(history[index])) { ++index; continue; }
            line.reset();
            int first = index;
            float firstX = 0, x = 0, y = 0;
            while (index < history.length && Double.isFinite(history[index])) {
                x = 4 * density + index * (w - 8 * density) / (history.length - 1);
                y = h - density * 4 - (float)(history[index] / peak) * (h - 8 * density);
                if (first == index) { line.moveTo(x, y); firstX = x; }
                else line.lineTo(x, y);
                ++index;
            }
            paint.setShader(null);
            paint.setColor(0xff54e2bc);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(2 * density);
            canvas.drawPath(line, paint);
            paint.setStyle(Paint.Style.FILL);
            canvas.drawCircle(x, y, 3 * density, paint);
            line.lineTo(x, h);
            line.lineTo(firstX, h);
            line.close();
            paint.setShader(fill);
            canvas.drawPath(line, paint);
        }
    }
}
