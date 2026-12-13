# h69k-dw5821e

這個 repo 記錄 Hinlink H69K（RK3568）在 iStoreOS 25.12.6（OpenWrt，apk 套件管理）上的設定與排查過程，搭配的 4G 模組是 Dell DW5821e（Foxconn T77W968，Snapdragon X20）。內容包括：

- LAN DHCP、改成純 LAN
- 讓模組脫離 Factory Test Mode（FTM）
- 切換到 GCF carrier config，註冊中華電信
- 建立 4G WAN
- 載波聚合排查、鎖定頻段、測試天線
- 解析模組的 LTE CA 組合表（NV 28874）
- 開機後自動重試 4G 連線與對時

## 環境

| 項目 | 內容 |
|---|---|
| 主機 | Hinlink H69K + HINLINK-X6K-LTE_V3 擴充板（M.2 Key-B，4 根外接天線） |
| 系統 | iStoreOS 25.12.6（OpenWrt），ModemManager 1.24，libqmi 1.36（basic collection） |
| 模組 | Dell DW5821e / Foxconn T77W968，USB `413c:81d7`，MBIM 模式 |
| 韌體 | `T77W968.F1.0.0.5.2.GC.013`（carrier config 由 Verizon 切成 GCF） |
| SIM | 中華電信，只有 LTE |
| ModemManager | 維持 debug 模式（`LOG_LEVEL="DEBUG"`），以便用 `mmcli --command` 送 AT 指令；還原見 Part 7 Step 2 |

## 檔案

### `h69k-enable-lan-dhcp.md`

完整的操作步驟，由本 repo 作者在排查時逐步記錄。分成 Part 1–8，每個 Part 的 Step 都從 1 開始編號（引用時寫成「Part 5 Step 5」），每一步都附指令和輸出，會改動設定的步驟附還原方法。

### `scripts/`

這些是在排查時自己寫的 Python 腳本，在 H69K 上用 `python3`（OpenWrt 套件 `python3`、`python3-pyserial`）執行，透過模組的 DIAG 埠（`/dev/ttyUSB3`）操作。

`diag_efs_*.py`、`diag_nv_write.py`、`diag_cmd.py` 會 import `diag_nv_read.py`，要一起複製到 H69K 的同一個目錄（例如 `/tmp`），否則會出現 `ModuleNotFoundError`：

```sh
# 在 repo 目錄執行（dropbear 沒有 sftp，用 ssh + cat）
for f in diag_nv_read.py diag_efs_read.py; do
  ssh root@192.168.100.1 "cat > /tmp/$f" < scripts/$f
done
```

| 檔案 | 用途 | 會不會寫入模組 |
|---|---|---|
| `diag_nv_read.py` | 用 DIAG `NV_READ_F`（0x26）讀 NV item。內含 HDLC 編解碼、CRC-16/X.25，以及 raw tty 讀寫；pyserial 設定 DTR 時會回 EPIPE，所以改用 raw tty | 否 |
| `diag_nv_write.py` | 用 DIAG `NV_WRITE_F`（0x27）寫入 NV item 的第一個 byte，寫前寫後各讀一次 | **是** |
| `diag_cmd.py` | 送出一個原始的 DIAG 封包（hex），印出回應 | 看送什麼封包 |
| `diag_efs_read.py` | 透過 EFS2 subsystem（0x13）的 OPEN、READ（cmd 4）、CLOSE，從 EFS 複製一個檔案出來 | 否 |
| `diag_efs_stat.py` | 用 EFS2 STAT（cmd 15）查詢 EFS 檔案的權限、大小、時間戳。注意 mtime 不會隨寫入更新，不能用來判斷檔案有沒有被改過 | 否 |
| `diag_efs_write.py` | 用 EFS2 OPEN（`0o1101`）、WRITE（cmd 5，每次 1024 bytes）、CLOSE，把本機檔案寫成 EFS 檔案 | **是** |
| `at_query.py` | 用 raw tty 送 AT 指令。ModemManager 佔用 AT 埠時會讀不到回應，這種情況請改用 `mmcli --command`（MM 要開 debug 模式） | 看送什麼指令 |

封包格式的參考來源：

- [bkerler/edl `qc_diag.py`](https://github.com/bkerler/edl/blob/2ce7cf2d8e7767e0d7f1bba9b25905a5095f85c4/edlclient/Tools/qc_diag.py)：EFS2 指令編號、`efs_open`、`efs_close`、`efs_read` 的封包格式。注意 edl 的 `efs_read` 誤用了 cmd 5（WRITE），本 repo 改用 cmd 4。
- [P1sec/QCSuper `efs_shell_commands`](https://github.com/P1sec/QCSuper/tree/65e14771804cec8fe70ffb55552da9d85721f0eb/src/qcsuper/modules/efs_shell_commands)：EFS 的 OPEN、WRITE、CLOSE、UNLINK 封包格式（`put.py`、`rm.py`）

另有 shell 腳本在 H69K 上執行：

| 檔案 | 用途 | 會不會寫入模組 |
|---|---|---|
| `wwan-boot-retry.sh` | 開機後每 15 秒檢查 wwan，沒連上就 `ifup wwan`（最多約 5 分鐘）；連上後 NTP 對時、寫回 RTC、重啟 sysntpd | 否 |
| `ca-band-screen.sh` | 鎖頻段篩選：依序切換 `AT^SLBAND` 頻段、`AT+RESET`、等 wwan、跑 Speedtest 並取樣 CA，結果寫入 `summary.tsv`，最後改回 `1,3,7`。可用 `SETS`、`ROUNDS`、`OUT` 環境變數覆蓋，`DRY=1` 乾跑（見 Part 7 Step 12） | 否（只改頻段設定） |

在筆電上執行（不需連模組）：

| 檔案 | 用途 | 會不會寫入模組 |
|---|---|---|
| `nv28874_parse.py` | 解析 NV 28874 組合表檔（zlib 解壓、DL 137/201/333、UL 138/202/334 記錄），列出每組 DL/UL 組合，例如 `DL 3A4-7A2-7A2  UL 3A`。可加頻段清單過濾：`python3 scripts/nv28874_parse.py backup/fx-00028874_4ant 1,3,7,8,28`。格式依 [uecapabilityparser `ImportNvItem.kt`](https://github.com/HandyMenny/uecapabilityparser/blob/8e32ffc440d15a53dfbe29018eea725619dee99a/src/main/java/it/smartphonecombo/uecapabilityparser/importer/ImportNvItem.kt) | 否 |

### `combos/`

用 `scripts/nv28874_parse.py` 解析 `backup/` 組合表檔的完整清單，每行一組不重複的 DL/UL 組合。寫法：`3A4` = B3、頻寬等級 A、4 層 MIMO；`7C` = B7 兩個相鄰載波；沒有數字表示該記錄不帶 MIMO 資訊。

| 檔案 | 來源 | DL 組合數（不重複） | DL/UL 組合數 |
|---|---|---|---|
| `00028874_4ant.txt` | `backup/fx-00028874_4ant`（目前使用中） | 417 | 855 |
| `00028874_2ant.txt` | `backup/fx-00028874_2ant`（原廠使用中的版本） | 191 | 406 |

### `backup/`

用 `scripts/diag_efs_read.py` 從本機模組的 EFS 讀出來的檔案，內容都沒有改過。這些是 Foxconn 和 Qualcomm 的原廠資料，放在這裡只是為了備份和比對。

| 檔案 | 模組上的來源路徑 | 大小 | MD5 |
|---|---|---|---|
| `00028874-stock-from-modem.bin` | `/nv/item_files/rfnv/00028874`（換成 4 天線版之前使用中的 LTE CA 組合表，NV 28874 `RFNV_LTE_CA_BW_CLASS_COMBO_I`） | 1272 | `4ca87cb396836bad6633660607017fb7` |
| `fx-00028874_2ant` | `/fx/00028874_2ant`（Foxconn 原廠的 2 天線組合表） | 1272 | `4ca87cb396836bad6633660607017fb7` |
| `fx-00028874_4ant` | `/fx/00028874_4ant`（Foxconn 原廠的 4 天線組合表） | 2598 | `5ddacfb9ec21a604e67fd16e826f1603` |
| （未收錄）`policyman-carrier_policy.xml` | `/policyman/carrier_policy.xml` | 44245 | `04da867e2ec314dd6d94f447c16f07be` |

比對結果：

- 換成 4 天線版之前，使用中的組合表和 `/fx/00028874_2ant` 完全相同，所以模組原本用的是 2 天線版。這和當時 `AT^DEBUG?` 顯示的 `rx_diversity: 3`（只開 2 路接收）一致。之後已換成 4 天線版（Part 7 Step 7），2026-12-13 讀回確認與 `/fx/00028874_4ant` 相同。
- `/fx/00028874_4ant` 和社群 repo [1alessandro1/Combo-00028874-DW5821e](https://github.com/1alessandro1/Combo-00028874-DW5821e) 的 `00028874_from_EFS/00028874_4ant` 完全相同。
- 換成 4 天線版之前使用中的組合表，也和同一個 repo 的 `00028874-dw5821e-originale` 完全相同。

`carrier_policy.xml` 由廠商撰寫，可能有著作權疑慮，所以這個 repo 不收錄，只列出 MD5。需要的話可以從自己的模組讀出來（先照 `scripts/` 一節把 `diag_nv_read.py`、`diag_efs_read.py` 複製到 H69K 的 `/tmp`）：

```sh
# H69K
python3 /tmp/diag_efs_read.py /dev/ttyUSB3 /policyman/carrier_policy.xml /tmp/carrier_policy.xml

# 在 repo 目錄：複製回來
ssh root@192.168.100.1 'cat /tmp/carrier_policy.xml' > carrier_policy.xml
```

## 重要結果摘要

| 項目 | 結果 | 文件位置 |
|---|---|---|
| 模組沒有出現 MBIM 介面 | `/etc/usb-mode.json` 裡 `413c:81d7` 的規則（`"config": 0`）會讓 USB 停在未設定狀態，刪掉那條規則就好 | Part 4 |
| 模組停在 FTM（CFUN=5） | 把 NV 2497（Foxconn QTUNER 旗標）從 `0x4C` 寫成 `0x01`，再 reset | Part 5 |
| 無法註冊中華電信 | 用 PDC 把 carrier config 從 Verizon 切成 GCF | Part 5 Step 9 |
| 速度 72 Mbps | PCell 是 B8 10 MHz、RI 1。用 `AT^SLBAND=LTE,2,1,3,7` 鎖頻後，PCell 變成 B3 20 MHz、RI 2，速度約 96 Mbps；鎖頻設定重開後會保留 | Part 7 Step 1–3 |
| 4 根天線只用到 2 根 | 逐根拔天線測試，確認只有 chain 0、1 有作用。模組用的是 2 天線組合表（`rx_diversity: 3`），這是原因之一；換成 4 天線版後 chain 2、3 仍大多為 -256，所以不是唯一原因 | Part 7 Step 4–6 |
| 換成 4 天線組合表 | 把 `/fx/00028874_4ant` 寫到 `/nv/item_files/rfnv/00028874`，當時（B3+B3）`rx_diversity` 由 3 變成 15，速度約 114 Mbps（chain 2、3 大多仍為 -256）。實際開幾路視載波組合而定，Step 10 B7 當 PCell 時又是 3 | Part 7 Step 7 |
| 解除鎖頻（含 B8） | PCell 又回到 B8，速度約 71 Mbps，已改回鎖定 B1/B3/B7 | Part 7 Step 8 |
| 只開 B1、B7 | 只有 B7 10 MHz 單載波，4 路接收都有數值，但速度約 33 Mbps，已改回鎖定 B1/B3/B7 | Part 7 Step 9 |
| 再次測速（2026-12-13） | 同樣鎖 B1/B3/B7，網路改配 3CA（B7 20 + B3 20 + B7 10 MHz，50 MHz），H69K 54–134 Mbps；RI 1、PCell 只開 2 路接收 | Part 7 Step 10 |
| Speedtest CLI（Ookla） | 同一組 3CA，下載 184 Mbps、上傳 17 Mbps，比單一連線的 `curl` 高約 40%；下載中延遲平均 623 ms（bufferbloat） | Part 7 Step 11 |
| 建議鎖頻（中華電信，雙北） | 鎖定 B1/B3/B7 最適合：5 組頻段鎖定實測 CA 都相同、速度無明顯差異，且可避免 B8 搶 PCell | Part 7 Step 12、建議設定 |
| 開機後 4G 沒連上、時間錯 | netifd 在模組讀到 SIM 前啟動 wwan（`SIM missing`）且不重試，ntpd 也因沒網路對時失敗。用 `rc.local` 背景跑 `wwan-boot-retry.sh` 重試 `ifup wwan` 並對時，重開實測約 1 分鐘連上；時區改為 `Asia/Taipei` | Part 8 Step 1–2 |

## 參考資料

### DW5821e / T77W968 社群文件

- [1alessandro1/DW5821e-T77W968-documentation](https://github.com/1alessandro1/DW5821e-T77W968-documentation/blob/a1088ec1ca26054a3057885699edafd3447ea062/README.md)：FTM 與 NV 2497（`at^nv=2497,1,"01"`）、`AT^BAND_PREF_EXT`、EARFCN/PCI lock、fastboot 重建 EFS、XQCN 還原
- [1alessandro1/Combo-00028874-DW5821e](https://github.com/1alessandro1/Combo-00028874-DW5821e)：2 天線、4 天線組合表，以及更換步驟（README L42–44）
  - [commit 6355ff86](https://github.com/1alessandro1/Combo-00028874-DW5821e/commit/6355ff86)：`_4ant` 來自模組 `/fx` 底下的原廠檔
  - [Releases](https://github.com/1alessandro1/Combo-00028874-DW5821e/releases)
- [lastik9/openwrt-dell-dw5821e](https://github.com/lastik9/openwrt-dell-dw5821e/blob/17fd95dd2787c6d310c86a2a3b02ab5df67a04e2/README.en.md)：OpenWrt 上使用 DW5821e；改頻段後要 reset 模組才會生效
- [Modem rakitan DW5821e（印尼文教學）](https://www.satriadykomunikasi.eu.org/2023/03/modem-rakitan.html)：備份 `/fx/00028874_2ant`、`_4ant`，以及換成 4 天線版的步驟

### 頻段設定

- [obsy/modemband `413c81d7`](https://github.com/obsy/modemband/blob/0a70ccfd06cd5915574b8b709ec841558f738b8a/modemband/files/usr/share/modemband/413c81d7)、[`_foxconn_common1`](https://github.com/obsy/modemband/blob/0a70ccfd06cd5915574b8b709ec841558f738b8a/modemband/files/usr/share/modemband/_foxconn_common1)：`AT^SLBAND` 的格式
- [wirelessjoint t=2809](https://wirelessjoint.com/viewtopic.php?t=2809)：`AT^SLBAND=LTE,1|2,...` 的意義、用不帶參數的 `AT^SLBAND` 還原（透過 archive.org 查閱）

### ModemManager / libqmi

- [ModemManager 1.24.0 `mm-shared-qmi.c`](https://gitlab.freedesktop.org/mobile-broadband/ModemManager/-/blob/1.24.0/src/mm-shared-qmi.c)：`--set-current-bands` 的實作
- [ModemManager 1.24.0 `mm-broadband-modem-mbim.c`](https://gitlab.freedesktop.org/mobile-broadband/ModemManager/-/blob/1.24.0/src/mm-broadband-modem-mbim.c)
- [libqmi 1.36.0 `qmicli-nas.c`](https://gitlab.freedesktop.org/mobile-broadband/libqmi/-/blob/1.36.0/src/qmicli/qmicli-nas.c)：`--nas-set-system-selection-preference` 不支援設定頻段
- [libqmi 1.36.0 `qmi-collection-basic.json`](https://gitlab.freedesktop.org/mobile-broadband/libqmi/-/blob/1.36.0/data/qmi-collection-basic.json)
- [openwrt/packages `modemmanager.sh`](https://github.com/openwrt/packages/blob/master/net/modemmanager/files/lib/netifd/proto/modemmanager.sh)

### Qualcomm DIAG / NV 28874

- [HandyMenny/uecapabilityparser `ImportNvItem.kt`](https://github.com/HandyMenny/uecapabilityparser/blob/8e32ffc440d15a53dfbe29018eea725619dee99a/src/main/java/it/smartphonecombo/uecapabilityparser/importer/ImportNvItem.kt)：NV 28874 的格式
- [bkerler/edl `qc_diag.py`](https://github.com/bkerler/edl/blob/2ce7cf2d8e7767e0d7f1bba9b25905a5095f85c4/edlclient/Tools/qc_diag.py)
- [P1sec/QCSuper](https://github.com/P1sec/QCSuper/tree/65e14771804cec8fe70ffb55552da9d85721f0eb)

### 論壇

- [MikroTik forum t=204966](https://forum.mikrotik.com/viewtopic.php?t=204966)：DW5821e 的 `rx_diversity: 15`（4 路接收）輸出範例
- [Whirlpool ROOter thread](https://forums.whirlpool.net.au/archive/3vx1k1r3-33)：「覆蓋 00028874 後 4x4 diversity 啟用」，只看過搜尋摘要，原文未驗證

## 免責

- NV 和 EFS 寫入有可能讓模組無法開機。寫入前請先備份，並確認有還原方法。
- `backup/` 裡的檔案，以及從它們解析出來的 `combos/` 清單，內容版權屬於原廠，這裡只用於備份和研究比對。
