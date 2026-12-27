# 给自研 iOS Metal 应用记录实际呈现时间

将 [PulseLabFrames.swift](PulseLabFrames.swift) 加入你的 iOS 测试目标。此示例只测当前应用的一个呈现流。它不需要额外的手机端 PulseLab，也无法读取其他应用的 drawable。请按原有流程对自己的测试应用签名。

1. 在场景开始时创建 `let frames = PulseLabFrames()`，由场景控制器持有，直到导出完成。每次测试新建一个实例。
2. 只在渲染器确定将提交的那一个 drawable 上注册一次，随后执行原有的呈现流程。不能把两个窗口或多个图层混在一起。

~~~swift
// 下面三行在现有渲染器中使用，只增加第一行。
frames.observe(drawable)
commandBuffer.present(drawable)
commandBuffer.commit()
~~~

3. 停止提交本次场景的帧，保留 recorder，在渲染线程外导出。使用文件分享或开发环境将 CSV 取回。应用自行决定文件分享方式。

~~~swift
let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
let file = folder.appendingPathComponent("frames-\(UUID().uuidString).csv")
do {
    let skipped = try frames.finish(to: file)
    print(file.lastPathComponent, "无有效呈现时间的回调", skipped)
} catch PulseLabFrames.RecordingError.waitingForCallbacks(let count) {
    // 等尚未返回的呈现回调结束后，再用同一个实例重试。设置有限等待时间。
    print("待完成", count)
} catch {
    print("采集未完成", error)
}
~~~

4. 在电脑停止同一场景的 iOS 会话，在「区间分析」导入文件。CSV 的 0 是首个有效呈现时刻。若它在工作台会话开始后 2.25 秒发生，偏移填 `2.25`。建议在两端对齐同一场景标记并记录误差。工具不会自动校正两台设备的时钟漂移。

[Apple 的呈现回调](https://developer.apple.com/documentation/metal/mtldrawable/addpresentedhandler%28_%3A%29)提供 [presentedTime](https://developer.apple.com/documentation/metal/mtldrawable/presentedtime)。只有实际呈现的时间戳才参与排序，未呈现或无效的回调单独计数。排队、编码结束、GPU 指令完成及显示刷新频率都不能代替这一时间。重复时间、异常跨度、超过 100 万个间隔或 16 MiB 会拒绝导出。若回调丢失或忽略数异常，请复测。建议单独对照启用采集前后的开销。

[统计及对齐规则](../../docs/帧率与资源对比.md) · [桌面 CLI](../../docs/CLI.md)
