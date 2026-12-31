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

- GTK 环境运行 29 项测试，包含虚拟 CoreMIDI 双向 SysEx 回环。精简版 .venv 缺少 GI，会跳过 6 项蓝牙测试。
- 已验证演示渲染和无设备等待页。GTK 偶尔输出 skipped frame 警告。
- 当前仅匹配含 THR10II 或 THR30II 的同名输入输出端口。若系统端口名称不同，用以下命令查看。THR10II Wireless 1.50.0b 实测完成 20 次 USB 握手、当前音色、全局音量和五个预设名称读取。未测试写入或实体旋钮联动。
- 尚未移植 BlueZ 蓝牙直连和 PipeWire 录音电平表。

```sh
.venv/bin/python -c 'import rtmidi; print(rtmidi.MidiIn().get_ports(), rtmidi.MidiOut().get_ports())'
```

## THR10II Wireless 1.50.0b 兼容处理

本机通过 USB 请求符号表时只收到第 32 号尾包。使用同型号 [1.44.0a 符号表](https://github.com/hnikolov/THRII_USB_Pedal/blob/b2b949deacc489b42771ec66449336a31b285849/doc/thr10ii_w_symbol_table_1_44_0_a.txt) 作为本地兼容表。推算长度 8221 字节，最后 37 字节与设备回传一致。主要参数与实机读数相符，仍不能保证全部符号完全一致。

兼容表位于 ~/.cache/thr2/thr10ii-w-01500062-compat.json，单独命名。已有设备原生缓存时优先使用原生缓存。退出应用后移走兼容表即可重新尝试原生下载。清理缓存后可用以下命令恢复本机兼容表。

```sh
.venv/bin/python - <<'PY'
from pathlib import Path
from thr2.client import CACHE_DIR
import json
src = Path.home() / ".local/share/three-studio/ref.txt"
names = []
for line in src.read_text().splitlines():
    if " : " in line:
        name, index = line.split(" : ")
        assert int(index) == len(names)
        names.append(name)
assert len(names) == 373 and names[268] == "Amp" and names[316] == "GuitarProc"
CACHE_DIR.mkdir(exist_ok=True, parents=True)
(CACHE_DIR / "thr10ii-w-01500062-compat.json").write_text(json.dumps(names))
PY
```

桌面应用运行独立副本。日志见 ~/Library/Logs/THR-II-Control.log，重新打开时会覆盖。排查闪退时先保留日志。
