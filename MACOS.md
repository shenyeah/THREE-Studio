# macOS 本地调试

本分支基于上游 1.0.3（8c61889）。macOS 通过 python-rtmidi 调用 CoreMIDI。Linux 仍走上游 ALSA / BlueZ 路径。

## 启动

在仓库根目录执行。首次使用建议先看演示。

```sh
./macos.command --demo
./macos.command
.venv/bin/thr2 --debug info
```

演示使用上游示例数据，红色 USB 图标也来自模拟状态。正常模式会自动尝试连接。连接前关闭 THR Remote，使用 USB 数据线连接一台 THR-II，开机后检查设备型号和固件。首次调试先读取状态和观察实体旋钮，避免覆盖音箱记忆槽。

## 重建本机环境

需要 uv 及 micromamba。本机 micromamba 位于 ~/.local/share/three-studio/bin/。GTK 环境放在同步目录外。

```sh
uv venv --python 3.12 .venv
uv pip install -e .
root="$HOME/.local/share/three-studio"
prefix="$root/gtk"
MAMBA_ROOT_PREFIX="$root/mamba" "$root/bin/micromamba" create -y -p "$prefix" -c conda-forge python=3.12 pygobject pycairo 'libadwaita>=1.7' gstreamer adwaita-icon-theme pip
"$prefix/bin/glib-compile-schemas" "$prefix/share/glib-2.0/schemas"
uv pip install --python "$prefix/bin/python" -e .
make check PYTHON="$prefix/bin/python"
```

## 验证范围

- GTK 环境运行 27 项测试，包含虚拟 CoreMIDI 双向 SysEx 回环。精简版 .venv 缺少 GI，会跳过 6 项蓝牙测试。
- 已验证演示渲染和无设备等待页。GTK 偶尔输出 skipped frame 警告。
- 当前仅匹配含 THR10II 或 THR30II 的同名输入输出端口。若系统端口名称不同，用以下命令查看。实际握手、旋钮同步、预设读写待实机验证。
- 尚未移植 BlueZ 蓝牙直连和 PipeWire 录音电平表。

```sh
.venv/bin/python -c 'import rtmidi; print(rtmidi.MidiIn().get_ports(), rtmidi.MidiOut().get_ports())'
```
