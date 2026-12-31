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

- GTK 环境运行 64 项测试，包含虚拟 CoreMIDI 双向 SysEx 回环与内置符号表校验。精简版 .venv 缺少 GI，会跳过蓝牙与 GUI 相关测试。
- 已验证演示渲染和无设备等待页。GTK 偶尔输出 skipped frame 警告。
- 当前仅匹配含 THR10II 或 THR30II 的同名输入输出端口。若系统端口名称不同，用以下命令查看。THR10II Wireless 1.50.0b 实测完成 20 次 USB 握手、当前音色、全局音量和五个预设名称读取。未测试写入或实体旋钮联动。
- 尚未移植 BlueZ 蓝牙直连和 PipeWire 录音电平表。

```sh
.venv/bin/python -c 'import rtmidi; print(rtmidi.MidiIn().get_ports(), rtmidi.MidiOut().get_ports())'
```

## THR10II Wireless 1.50.0b 兼容处理

在 1.50.0b 上通过 USB 请求符号表（A `0x03`）时，设备只返回 33 帧中的最后一帧
（part `0x20`，61 字节）；设备应答计数器仍向前走了 33 帧（例如 `0x30` → `0x51`），
说明是固件行为，不是 CoreMIDI 丢帧、分帧或请求参数问题。相同现象见
`averagenative/0xTHR-II` issue #2 与 `martinzw/THRII-direct-USB-pedalboard`
README / issue #5（Linux 原始 ALSA 读取同样只有尾帧）；官方 THR Remote 不依赖该
下载，而是在 `Contents/Resources/Y2MainSymTab.dat` 内置相同内容（8221 字节）的符号表。

因此 `thr2.client` 只对 **family `0x24`、model 1（THR10II Wireless）、固件
`0x01500062`（1.50.0b）** 使用仓库内置的
`thr2/data/thr10ii_w_symbols_1_44_0_a.json`（373 个符号名，来源
[hnikolov/THRII_USB_Pedal 1.44.0a 表](https://github.com/hnikolov/THRII_USB_Pedal/blob/b2b949deacc489b42771ec66449336a31b285849/doc/thr10ii_w_symbol_table_1_44_0_a.txt)，
MIT 许可与核对说明见 `thr2/data/NOTICE.md`）。该内置表与官方 THR Remote 1.7.0 的
`Y2MainSymTab.dat` 373 项名称/顺序完全一致（SHA-256
`02c93891e3e107e83ba6e0aaf7beb931baf7a92b5217851c8765f2ab97d2e9f3`），
且最后 37 字节与实机回传尾帧一致。

已有的设备原生缓存 `~/.cache/thr2/symbols-<firmware>.json` 仍优先使用；其他型号/固件
仍会向设备下载符号表，失败时给出明确错误，不会静默套用这张表。旧的本机
`~/.cache/thr2/thr10ii-w-01500062-compat.json` 不再需要，可自行删除。

桌面应用运行独立副本。日志见 ~/Library/Logs/THR-II-Control.log，重新打开时会覆盖。排查闪退时先保留日志。
