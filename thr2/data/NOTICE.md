# Bundled symbol table notice

`thr10ii_w_symbols_1_44_0_a.json` contains the 373 symbol names (in device index order)
for the Yamaha THR10II Wireless symbol table as documented for firmware 1.44.0a.

- **Source:** [hnikolov/THRII_USB_Pedal](https://github.com/hnikolov/THRII_USB_Pedal),
  `doc/thr10ii_w_symbol_table_1_44_0_a.txt` at commit
  `b2b949deacc489b42771ec66449336a31b285849`.
- **License:** MIT License, Copyright (c) 2023 Hristo Nikolov. The names here are a
  machine-readable conversion of that MIT-licensed list. No files from Yamaha's
  THR Remote application are copied into this repository.
- **Cross-check (2026-12-31, read-only):** the parsed names and order are identical to
  `/Applications/THR Remote.app/Contents/Resources/Y2MainSymTab.dat` from THR Remote
  1.7.0 (373 entries, declared length 8221 bytes, SHA-256
  `02c93891e3e107e83ba6e0aaf7beb931baf7a92b5217851c8765f2ab97d2e9f3`), and to THR
  Remote's local `~/Library/Application Support/CachedTHRSymbolTable`. Every entry's
  stored CRC-32 matches its string, offsets/lengths are in bounds, and the last 37
  bytes match the final frame (part 0x20) returned by a THR10II Wireless on firmware
  1.50.0b.
- **Scope:** `thr2.client` uses this bundled map only for THR-II family `0x24`,
  model `1` (THR10II Wireless), firmware word `0x01500062` (1.50.0b), because that
  firmware's native A `0x03` symbol-table download is broken (it sends only the last
  frame, part 0x20). Other models/firmwares still request the table from the device;
  a real downloaded cache (`symbols-<firmware>.json`) always takes precedence.
- **Assumption:** the 1.44.0a ordering is assumed to remain valid on 1.50.0b. The
  names/order match the official THR Remote 1.7.0 `Y2MainSymTab.dat` and all symbols
  exercised by current dumps/events/code are verified, but a full native 1.50.0b table
  cannot be read from the device because of the firmware bug.

## MIT License text (source repository)

```
MIT License

Copyright (c) 2023 Hristo Nikolov

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
