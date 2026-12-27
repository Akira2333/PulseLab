package io.pulselab.agent;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.Choreographer;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.FileDescriptor;
import java.io.PrintWriter;
import java.util.Locale;

/** Controlled offline workload. No access to, or injection into, measured FPS. */
public final class MotionActivity extends Activity implements Choreographer.FrameCallback {
    private static final int INK = 0xffe8edf4, AQUA = 0xff42e4ce, MUTED = 0xff9caec1;
    private int goal;
    private long epoch, slot, start, draws;
    private double observed;
    private boolean visible;
    private Track track;
    private TextView heading;
    private final Button[] choices = new Button[3];
    private final int[] rates = {0,30,60};

    private int dp(int n) { return Math.round(getResources().getDisplayMetrics().density*n); }

    private TextView text(LinearLayout page, String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        if (bold) view.setTypeface(Typeface.DEFAULT_BOLD);
        view.setPadding(0,dp(6),0,dp(6));
        page.addView(view);
        return view;
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setStatusBarColor(0xff0b1320);
        getWindow().setNavigationBarColor(0xff0b1320);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setGravity(Gravity.CENTER_VERTICAL);
        page.setBackgroundColor(0xff0b1320);
        page.setPadding(dp(22),dp(24),dp(22),dp(18));
        text(page,"PULSELAB    /    FRAME CHECK",13,AQUA,true).setGravity(Gravity.END);
        heading = text(page,"",27,INK,true);
        heading.setGravity(Gravity.END);
        track = new Track();
        page.addView(track, new LinearLayout.LayoutParams(-1,0,1));
        text(page,"本页直接统计动画绘制次数。若已连接系统采样器，可对照浮窗中的呈现帧率。",14,MUTED,false);
        LinearLayout row = new LinearLayout(this);
        for (int i=0; i<choices.length; i++) {
            int rate=rates[i];
            Button b = choices[i] = new Button(this);
            b.setText(rate==0 ? "静止" : rate+" FPS");
            b.setOnClickListener(v -> choose(rate));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0,dp(48),1);
            lp.setMargins(0,0,dp(4),0);
            row.addView(b,lp);
        }
        page.addView(row);
        Button exit = new Button(this);
        exit.setText("返回监测");
        exit.setOnClickListener(v -> finish());
        page.addView(exit);
        setContentView(page);
        choose(getIntent().getIntExtra("rate",30));
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        choose(intent.getIntExtra("rate",30));
    }

    private void choose(int rate) {
        goal = rate==60 ? 60 : rate==0 ? 0 : 30;
        heading.setText(goal==0 ? "静止画面" : "目标  "+goal+" FPS");
        for (int i=0;i<choices.length;i++) {
            boolean active = rates[i]==goal;
            choices[i].setTextColor(active ? Color.BLACK : INK);
            choices[i].setBackgroundColor(active ? AQUA : 0xff1a2b40);
        }
        reset();
    }

    private void reset() {
        Choreographer c = Choreographer.getInstance();
        c.removeFrameCallback(this);
        start = SystemClock.elapsedRealtime();
        epoch = draws = 0;
        slot = -1;
        observed = 0;
        track.invalidate();
        if (visible && goal>0) c.postFrameCallback(this);
    }

    @Override public void doFrame(long time) {
        if (!visible || goal==0) return;
        if (epoch==0) epoch=time;
        long n = ((time-epoch)*goal+5000000L)/1000000000L;
        if (n!=slot) {
            slot=n;
            track.invalidate();
        }
        Choreographer.getInstance().postFrameCallback(this);
    }

    private final class Track extends View {
        final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        Track() { super(MotionActivity.this); }
        @Override protected void onDraw(Canvas c) {
            draws++;
            long elapsed=SystemClock.elapsedRealtime()-start;
            observed = (draws-1)*1000.0/Math.max(1L,elapsed);
            float w=getWidth(), h=getHeight();
            paint.setColor(0xff1c3045);
            for (int i=0;i<13;i++) c.drawLine(0,h*i/12,w,h*i/12,paint);
            float at = goal==0 ? 0.5f : ((float)Math.max(0L,slot)/goal)%2f;
            float x = dp(16)+(w-dp(32))*(1f-Math.abs(at-1f));
            paint.setColor(AQUA);
            c.drawRoundRect(x-dp(2),h*.2f,x+dp(2),h*.8f,dp(2),dp(2),paint);
            c.drawCircle(x,h*.5f,dp(11),paint);
            paint.setColor(INK);
            c.drawCircle(x,h*.5f,dp(4),paint);
            paint.setTextSize(dp(16));
            c.drawText(goal == 0 ? "动画已暂停" : elapsed < 750 ? "正在统计绘制次数" :
                    String.format(Locale.ROOT,"本页绘制均值  %.1f 次/秒",observed),dp(8),h*.92f,paint);
        }
    }
    @Override protected void onResume() {
        super.onResume();
        visible = true;
        AgentService.motionVisible(true);
        reset();
    }
    @Override protected void onPause() {
        visible = false;
        Choreographer.getInstance().removeFrameCallback(this);
        AgentService.motionVisible(false);
        super.onPause();
    }
    @Override public void dump(String prefix, FileDescriptor fd, PrintWriter writer, String[] args) {
        super.dump(prefix,fd,writer,args);
        writer.printf(Locale.ROOT,"PULSEMOTION goal=%d draws=%d elapsed=%d draw_fps=%.2f%n",
                goal,draws,SystemClock.elapsedRealtime()-start,observed);
    }
}
