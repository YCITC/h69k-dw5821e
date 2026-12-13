# H69K (iStoreOS) 網路設定與排查：LAN DHCP、純 LAN、4G 模組（脫離 FTM、4G WAN）

環境：H69K，iStoreOS 25.12.6（rockchip/armv8）；電腦端指令以 Ubuntu + NetworkManager 為例，USB 網卡 `enx6c1ff725d661` 接 H69K。

## 症狀

- iStoreOS 首頁顯示「地址分配錯誤」
- 筆電接上 H69K 後一直停在 `connecting (getting IP configuration)`，拿不到 IPv4

## H69K 網口對應（原始：主路由模式）

| 機身印刷 | 介面 | MAC | 角色 |
|---|---|---|---|
| ETH0 | `eth0` | `7e:32:6b:2e:10:86` | WAN（接光貓） |
| ETH1 | `eth1` | `7e:32:6b:2e:10:87` | LAN（`br-lan`） |
| ETH2 | `eth2` | `7e:32:6b:2e:10:89` | LAN（`br-lan`） |

機身印刷與系統介面名稱一致。

LAN IP：`192.168.100.1/24`

---

## Part 1：在沒有 DHCP 的情況下連進 H69K

### Step 1. 確認筆電有線網卡的狀態

```sh
ip -br link
nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device
```

找出接 H69K 的網卡，例如 `enx6c1ff725d661`。若它是 `UP` 但狀態停在 `connecting (getting IP configuration)`，表示線路通、但沒拿到 DHCP。

### Step 2. 用 IPv6 link-local 找出線另一端的設備

不需要 IPv4，只要線路通就能用 IPv6 multicast 找到對方：

```sh
ping -6 -c1 ff02::2%enx6c1ff725d661     # all-routers
ip -6 neigh show dev enx6c1ff725d661
```

結果：`fe80::7c32:6bff:fe2e:1087`，即 H69K。

### Step 3. 確認接到的是 LAN 口還是 WAN 口

```sh
# SSH banner
timeout 5 bash -c 'exec 3<>/dev/tcp/fe80::7c32:6bff:fe2e:1087%enx6c1ff725d661/22 && head -c 20 <&3'
```

- 回應 `SSH-2.0-dropbear`：LAN 口
- `Connection refused`：WAN 口（防火牆擋掉），要換口

本例中 `…10:86`（eth0）是 WAN，`…10:87`（eth1）是 LAN。

### Step 4. 給筆電一個暫時的固定 IP，避免介面一直重設

DHCP 每 45 秒失敗一次，NetworkManager 會把介面重設，連 link-local 位址也會被清掉，導致 ssh 出現 `Network is unreachable`。建一個暫時 profile：

```sh
nmcli con add type ethernet ifname enx6c1ff725d661 con-name h69k-debug autoconnect no \
  ipv4.method manual ipv4.addresses 192.168.100.100/24 ipv4.never-default yes \
  ipv6.method link-local
nmcli con up h69k-debug
ping -c2 192.168.100.1
```

`ipv4.never-default yes` 讓筆電仍走 Wi-Fi 上網，不受影響。

### Step 5. SSH 進入 H69K

```sh
ssh root@192.168.100.1
```

---

## Part 2：找出原因並開啟 DHCP

### Step 1. 檢查網路與 DHCP 設定

```sh
uci show network | grep -E "device|ports|proto|ipaddr"
uci show dhcp.lan
grep -h dhcp-range /var/etc/dnsmasq.conf*
```

發現：

```
dhcp.lan.dhcpv4='disabled'
dhcp.lan.dhcpv6='disabled'
dhcp.lan.ra='disabled'
```

且 dnsmasq 設定中沒有 `dhcp-range`，表示 LAN 的 DHCP 被關掉（常見於跑過「旁路由模式」設定）。

### Step 2. 開啟 LAN 的 DHCPv4 / DHCPv6 / RA

```sh
uci set dhcp.lan.dhcpv4='server'
uci set dhcp.lan.dhcpv6='server'
uci set dhcp.lan.ra='server'
uci changes dhcp            # 確認只改了這三項
uci commit dhcp
/etc/init.d/dnsmasq restart
/etc/init.d/odhcpd restart
```

重啟時出現 `udhcpc: no lease, failing` 是 dnsmasq 在檢查 LAN 上有沒有其他 DHCP server，屬正常。

### Step 3. 確認 DHCP 已生效（H69K 端）

```sh
grep -h dhcp-range /var/etc/dnsmasq.conf*
```

應看到：

```
dhcp-range=set:lan,192.168.100.100,192.168.100.249,255.255.255.0,12h
```

### Step 4. 筆電改回自動取得 IP 並驗證

```sh
nmcli con down h69k-debug
nmcli con up "Wired connection 2"
nmcli -f IP4.ADDRESS,IP4.GATEWAY,IP4.DNS device show enx6c1ff725d661
```

結果：拿到 `192.168.100.226/24`，閘道與 DNS 為 `192.168.100.1`。

### Step 5. 刪除暫時 profile

```sh
nmcli con delete h69k-debug
```

---

## 補充：首頁「地址分配錯誤」

此訊息指的是 **WAN（eth0）拿不到 IP**。若維持主路由模式，將光貓接到 WAN 口：

- 光貓為路由模式：WAN 維持 DHCP 即可
- 光貓為橋接模式：WAN 改為 PPPoE，填入 ISP 帳號密碼

手邊沒有上游時，可改成 Part 3 的純 LAN 模式。

---

## Part 3：改成純 LAN（ETH0/ETH1/ETH2 都發 IP）

把 WAN 口 `eth0` 併入 `br-lan`，並刪除 WAN 介面。三個口都是 LAN、都會發 IP，但**沒有對外出口，無法上網**。

> 筆電須接在 ETH1 或 ETH2 操作：WAN 口（ETH0）會被防火牆擋掉 ssh。

### Step 1. 查看目前設定

```sh
ssh root@192.168.100.1
uci show network.@device[0].ports    # 'eth1' 'eth2'
uci show network.wan                 # device='eth0', proto='dhcp'
uci show network.wan6                # device='eth0', proto='dhcpv6'
```

### Step 2. 備份設定檔

```sh
cp /etc/config/network /etc/config/network.bak-before-pure-lan
cp /etc/config/dhcp    /etc/config/dhcp.bak-before-pure-lan
```

### Step 3. 把 eth0 加入 br-lan，刪除 WAN

```sh
uci add_list network.@device[0].ports='eth0'
uci delete network.wan
uci delete network.wan6
uci delete dhcp.wan
uci changes
```

`uci changes` 應只看到：

```
-dhcp.wan
network.cfg030f15.ports+='eth0'
-network.wan
-network.wan6
```

### Step 4. 套用

```sh
uci commit network
uci commit dhcp
service network reload
/etc/init.d/dnsmasq restart
```

ETH1 上的 ssh 不會斷線（`br-lan` 的 IP 不變）。

### Step 5. 確認（H69K 端）

```sh
uci show network.@device[0].ports       # 'eth1' 'eth2' 'eth0'
ls /sys/class/net/br-lan/brif/          # eth0  eth1  eth2
ip -br addr show br-lan                 # 192.168.100.1/24
grep -h dhcp-range /var/etc/dnsmasq.conf*
```

BusyBox 沒有 `bridge` 指令，用 `/sys/class/net/br-lan/brif/` 查看實際成員。

### Step 6. 筆電改插 ETH0 驗證

```sh
# 筆電
nmcli -f IP4.ADDRESS,IP4.GATEWAY device show enx6c1ff725d661
ping -c2 192.168.100.1

# H69K
cat /sys/class/net/eth0/carrier          # 1
logread | grep DHCPACK | tail -3
```

結果：筆電在 ETH0 上拿到 `192.168.100.226/24`，H69K 日誌有對應的 `DHCPACK(br-lan)`。

### 改成純 LAN 後的網口對應

| 機身印刷 | 介面 | 角色 |
|---|---|---|
| ETH0 | `eth0` | LAN（`br-lan`） |
| ETH1 | `eth1` | LAN（`br-lan`） |
| ETH2 | `eth2` | LAN（`br-lan`） |

### 注意事項

- 沒有 WAN，H69K 無法 NTP 對時，系統時間會不準（日誌時間不可信）。
- 防火牆的 `wan` zone 保留未刪，此時沒有對應介面，不影響運作。zone 的 `network` 清單仍留有已刪除的 `wan`、`wan6`（無效引用，無影響）；Part 6 之後再加入 `wwan`，目前為 `wan wan6 wwan`。

### 還原成主路由模式

```sh
cp /etc/config/network.bak-before-pure-lan /etc/config/network
cp /etc/config/dhcp.bak-before-pure-lan    /etc/config/dhcp
service network reload
/etc/init.d/dnsmasq restart
```

還原後 ETH0 恢復為 WAN，筆電需改接 ETH1 或 ETH2。

---

## Part 4：4G 模組 DW5821e（Foxconn T77W968）排查

### 硬體

- 擴充板 `HINLINK-X6K-LTE_V3`，M.2 Key-B（走 USB）
- 模組：Dell DW5821e / Foxconn T77W968，Snapdragon X20 LTE，USB ID `413c:81d7`
- 韌體：`T77W968.F1.0.0.5.2.VZ.013`（Verizon carrier config）
- SIM：中華電信（MCC/MNC `46692`），無 PIN1 鎖

模組有兩種 USB configuration：

| config | 模式 | 驅動 |
|---|---|---|
| 1 | QMI | `qmi_wwan` |
| 2 | MBIM（預設） | `cdc_mbim` |

iStoreOS 25.12.6 已內建所需套件（`kmod-usb-net-cdc-mbim`、`kmod-usb-net-qmi-wwan`、`umbim`、`uqmi`、`qmi-utils`、`modemmanager`、`luci-proto-*`），不需另外安裝。套件管理為 `apk`，不是 `opkg`。

### Step 1. 確認模組識別

```sh
lsusb | grep 413c
cat /sys/bus/usb/devices/1-1/bConfigurationValue      # 2 = MBIM
for i in /sys/bus/usb/devices/1-1/1-1:*; do
  echo "$(basename $i) class=$(cat $i/bInterfaceClass) drv=$(basename $(readlink $i/driver 2>/dev/null) 2>/dev/null)"
done
ls -l /dev/cdc-wdm* /dev/ttyUSB*
ip -br link show wwan0
```

問題現象：只有 `ttyUSB0-3`（`option` 驅動），**沒有 `/dev/cdc-wdm0`、`wwan0`**；ModemManager 回報 `No modems were found`；AT port 寫不進去。

### Step 2. 找出原因：usbmode 規則把模組設成 config 0

```sh
dmesg | grep -iE "cdc_mbim|usbmode"
grep -n -A5 '"413c:81d7"' /etc/usb-mode.json
```

dmesg：

```
cdc_mbim 1-1:2.0 wwan0: unregister 'cdc_mbim' ...
usb 1-1: usbfs: interface 1 claimed by usbfs while 'usbmode' sets config #0
（反覆出現）
```

`/etc/usb-mode.json`（由 `usb-modeswitch` 套件提供，每次 USB hotplug 經 `/etc/hotplug.d/usb/20-usb_mode` 套用）：

```json
"413c:81d7": {
    "*": {
        "msg": [  ],
        "config": 0
    }
},
```

USB configuration 0 表示「未設定」，所有介面失效。`wwan0` 剛建立就被移除，模組卡在半掛狀態。

### Step 3. 停用規則並重開

```sh
cp /etc/usb-mode.json /etc/usb-mode.json.bak
sed -i '/"413c:81d7": {/,+5d' /etc/usb-mode.json
grep -c '413c:81d7' /etc/usb-mode.json                     # 0
wc -l /etc/usb-mode.json.bak /etc/usb-mode.json            # 少 6 行
jsonfilter -i /etc/usb-mode.json -e '@.devices' >/dev/null && echo JSON OK
sync; reboot
```

> 注意：`usb-modeswitch` 套件升級可能會覆蓋 `/etc/usb-mode.json`，需重新處理。

重開後確認：

```sh
ls -l /dev/cdc-wdm0
ip -br link show wwan0
dmesg | grep -E "usbmode|cdc_mbim"      # 不再有 usbmode 訊息
mmcli -L                                # 出現 DW5821e
```

結果：`/dev/cdc-wdm0`、`wwan0` 正常出現，ModemManager 接管（primary port `cdc-wdm0`，`ttyUSB0/1` 為 AT、`ttyUSB2` 為 GPS）。

### Step 4. 查 SIM 與模組狀態

ModemManager 已接管 `cdc-wdm0`，改用 `mmcli` 查詢，避免 `umbim` 與 ModemManager 同時操作造成衝突。

```sh
mmcli -m 0
mmcli -i 0
```

- SIM 讀得到，IMSI `46692...`（中華電信）
- `lock: sim-pin2`、`enabled locks: fixed-dialing`：PIN2 / FDN，不影響數據
- `state: disabled`、`power state: low`

### Step 5. 開啟無線電失敗

```sh
mmcli -m 0 -e
# error: couldn't enable the modem: ... Invalid transition
```

開啟 debug log 查原因：

```sh
mmcli -G debug
mmcli -m 0 -e
logread | grep ModemManager | grep -iE "radio|fcc|OperationNotAllowed|HwRadioState|SwRadioState"
mmcli -G info
```

關鍵訊息：

```
HwRadioState = 'on'                         # 不是 W_DISABLE# 硬體飛航
SwRadioState = 'off'
RadioState = 'on' (set) -> status error = 'OperationNotAllowed'
attempting FCC unlock...
Cannot run fcc unlock operation from .../fcc-unlock.d/413c:81d7: file doesn't exist
```

ModemManager 沒有 `413c:81d7` 的 FCC unlock 腳本（`/usr/share/ModemManager/fcc-unlock.available.d/` 只有其他型號）。

### Step 6. 嘗試 Foxconn FCC unlock（v1）

參考內建 Foxconn 腳本 `105b` 的 v1 方法：

```sh
qmicli --device-open-proxy --device=/dev/cdc-wdm0 --dms-foxconn-set-fcc-authentication=0
# Successfully run Foxconn FCC authentication
mmcli -m 0 -e
# 仍然 Invalid transition
```

解鎖指令成功，但無線電仍無法開啟，表示另有原因。

### Step 7. 找到真正原因：模組卡在 Factory Test Mode

```sh
qmicli -p -d /dev/cdc-wdm0 --dms-get-operating-mode
#   Mode: 'factory-test'
#   HW restricted: 'no'
```

AT port（`ttyUSB1`）確認：

```
AT+CMEE=2   -> OK
AT+CFUN?    -> +CFUN: 5          (FTM)
AT+CFUN=1   -> +CME ERROR: phone failure
```

BusyBox 沒有 `timeout`，AT 測試用 `gcom` 腳本並以 `& sleep; kill` 控制逾時。

### Step 8. 嘗試切換工作模式

```sh
qmicli -p -d /dev/cdc-wdm0 --dms-set-operating-mode=online    # DeviceNotReady
qmicli -p -d /dev/cdc-wdm0 --dms-set-operating-mode=offline   # 成功
qmicli -p -d /dev/cdc-wdm0 --dms-set-operating-mode=reset     # 成功，模組重新列舉
qmicli -p -d /dev/cdc-wdm0 --dms-get-operating-mode           # 又是 factory-test
```

| 切換 | 結果 | 說明 |
|---|---|---|
| FTM → online | 拒絕（`DeviceNotReady`） | FTM 下不允許直接上線 |
| FTM → offline | 成功 | |
| offline → reset | 成功 | 模組重開 |
| 重開後 | 回到 FTM | 開機時讀取 NV 中的 FTM 旗標 |

工作模式只影響當次開機；FTM 旗標寫在模組 NV（一般為 NV item 453），開機時重新套用，因此切換無效。以上操作均未寫入 NV，模組狀態與操作前相同。

### 結論與後續選項

> **此結論已被 Part 5 推翻，保留作為紀錄**：不需要 Windows，在 H69K 上透過 DIAG 埠把 NV 2497 寫成 `0x01` 即可脫離 FTM（Part 5 Step 5）；關鍵不是 NV 453。脫離 FTM 後也不需要 FCC unlock（Part 5 Step 7）。以下清單請勿照做。

4G 無法使用的根本原因：**DW5821e 的 NV 中設定了 Factory Test Mode**（常見於拆機 / 翻新模組），與 SIM、擴充板、iStoreOS 無關。

需清除 FTM 旗標才能使用，以下皆會**永久修改模組**，需在 Windows 上進行並先備份 NV：

1. QPST / QXDM 將 NV 453 設為 0
2. 刷完整 Dell / Foxconn 韌體（可同時換成通用版，取代 Verizon 版）
3. 更換模組

不建議在 H69K 上用 AT / QMI 直接寫 NV：無法先完整備份，寫錯可能導致模組無法開機或遺失 IMEI。

若模組恢復正常，另需處理：

- FCC unlock：每次開機需執行 Step 6 的指令，可做成 `/etc/ModemManager/fcc-unlock.d/413c:81d7` 腳本
- 建立 4G WAN 介面（ModemManager / MBIM 撥號，中華電信 APN `internet`）
- H69K 目前為純 LAN 模式，屆時 4G 介面需加入防火牆 `wan` zone

---

## Part 5：讓 DW5821e 脫離 Factory Test Mode（已成功）

Part 4 的結論「需在 Windows 上處理」已被推翻：**在 H69K 上直接透過 DIAG 埠改 NV 即可**，關鍵是 **NV 2497**，不是 NV 453。

### 背景

- Windows 的 QPST 改 NV 走的是 Qualcomm DIAG 協定；Windows 需要驅動只是為了讓 DIAG 介面出現成 COM 埠。H69K 的 `option` 驅動已把它變成 `/dev/ttyUSB3`，可直接操作。
- DIAG 封包格式：`payload + CRC-16/X.25（little-endian）`，`0x7E`/`0x7D` 以 `0x7D` 跳脫（XOR `0x20`），結尾 `0x7E`。
- NV 讀寫封包：`cmd(1) | item:u16 LE | data[128] | status:u16`，讀 `0x26`、寫 `0x27`。

腳本放在 `scripts/`（筆電），執行時複製到 H69K 的 `/tmp`：

| 檔案 | 用途 |
|---|---|
| `scripts/diag_nv_read.py` | 唯讀讀取 NV（`0x26`），先送版本查詢確認是 DIAG 埠 |
| `scripts/diag_nv_write.py` | 寫入單一 NV 的第一個 byte（`0x27`），寫前寫後都讀回 |
| `scripts/diag_cmd.py` | 送任意 DIAG 封包（hex）並印出回應 |

### Step 1. 在 H69K 安裝 python3（暫時借筆電上網）

H69K 為純 LAN，無法上網。筆電（接在 H69K LAN）把 Wi-Fi 分享給它：

```sh
# 筆電（需 sudo）
sudo sh -c 'iptables -t nat -A POSTROUTING -s 192.168.100.0/24 -o wlp0s20f3 -j MASQUERADE &&
  iptables -I FORWARD 1 -i enx6c1ff725d661 -o wlp0s20f3 -j ACCEPT &&
  iptables -I FORWARD 2 -i wlp0s20f3 -o enx6c1ff725d661 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT'

# H69K（皆為 runtime 設定，重開即消失）
ip route add default via 192.168.100.226 dev br-lan
echo "nameserver 8.8.8.8" > /tmp/resolv.conf.d/resolv.conf.auto
ntpd -q -n -p pool.ntp.org          # 系統時間不準會導致 https 驗證失敗
apk update
apk add python3 python3-pyserial
```

裝完撤除：

```sh
# H69K
ip route del default via 192.168.100.226 dev br-lan
: > /tmp/resolv.conf.d/resolv.conf.auto

# 筆電：把上面三條 iptables 的 -A / -I 改成 -D
```

### Step 2. 確認 DIAG 埠

```sh
for t in /sys/class/tty/ttyUSB*; do echo "$(basename $t) -> $(basename $(readlink -f $t/device/..))"; done
# ttyUSB3 -> 1-1:2.5   (ModemManager Dell 規則：if05 = QCDM/DIAG)
```

> pyserial 開埠時會設定 DTR，DIAG 埠會回 `Broken pipe`；腳本改用 `os.open` + `termios` 原始讀寫。

### Step 3. 唯讀檢查 NV 與校正資料

```sh
cd /tmp
python3 diag_nv_read.py /dev/ttyUSB3 453 2497 569 571 572
python3 diag_cmd.py /dev/ttyUSB3 "4b 0f 00 00"        # CM state，第 2 個 u32 = oper_mode（1=FTM, 5=online）
```

修改前的值：

| NV | 名稱 | 值 | 說明 |
|---|---|---|---|
| 453 | `NV_FTM_MODE_I` | `01` | FTM 旗標 |
| 2497 | `NV_FACTORY_DATA_1_I` | `4c` + 127 × `00` | 社群文件稱為 Foxconn QTUNER 開關 |
| 569 | `NV_RF_CAL_VER_I` | `41 14 13 06 13` | 校正資料存在 |
| 572 | `NV_RF_NV_LOADED_DATE_I` | `20180104` | 2018-01-04 載入過校正 |

EFS 射頻校正檔 `/nv/item_files/rfnv/00028874` 存在（1272 bytes），表示不是空白模組。

### Step 4. 無效的嘗試（記錄用）

| 嘗試 | 結果 |
|---|---|
| `qmicli --dms-set-operating-mode=online` | `DeviceNotReady` |
| offline → reset | 重開後仍為 FTM |
| NV 453 寫 0 → reset | 重開後 NV 453 被改回 1 |
| NV 453 寫 0 → 不重開直接 online | `DeviceNotReady` |
| DIAG `DIAG_CONTROL_F`（`29 04 00`，mode 4 = online） | 有回應但 `oper_mode` 仍為 1 |

`DeviceNotReady` 實際代表 **RF 初始化未就緒**（Qualcomm CM 的 `CM_PH_CMD_ERR_RF_NOT_READY`），不是「因為在 FTM」。RF 初始化失敗時韌體會把模組留在 FTM，所以單改 NV 453 無效。

### Step 5. 寫 NV 2497 = 0x01（關鍵步驟）

依 DW5821e 社群文件（等同 AT 指令 `at^nv=2497,1,"01"` + `AT+RESET`）：

```sh
cd /tmp
python3 diag_nv_write.py /dev/ttyUSB3 2497 1
# before: NV 2497 status=0 DONE (ok) value=76
# write:  NV 2497 <- 1, status=0 DONE (ok)
# after:  NV 2497 status=0 DONE (ok) value=1
```

還原方式（若需要）：`python3 diag_nv_write.py /dev/ttyUSB3 2497 76`（原值 `0x4C`，其餘 byte 為 0）。

### Step 6. 重開模組並確認

```sh
qmicli -p -d /dev/cdc-wdm0 --dms-set-operating-mode=offline
qmicli -p -d /dev/cdc-wdm0 --dms-set-operating-mode=reset
# 等模組重新列舉（dmesg: usb 1-1: new high-speed USB device）

qmicli -p -d /dev/cdc-wdm0 --dms-get-operating-mode       # Mode: 'online'
python3 /tmp/diag_cmd.py /dev/ttyUSB3 "4b 0f 00 00"         # oper_mode = 05
python3 /tmp/diag_nv_read.py /dev/ttyUSB3 453 2497          # 453 = 0（已保留）, 2497 = 1
```

結果：

| 項目 | 之前 | 之後 |
|---|---|---|
| 工作模式 | factory-test | **online** |
| `oper_mode` | 1 | **5** |
| NV 453 | 重開後回到 1 | **0（保留）** |
| ModemManager power state | low | **on** |

### Step 7. 開啟模組

```sh
M=$(mmcli -L | grep -o "Modem/[0-9]*" | cut -d/ -f2)
mmcli -m $M -e          # successfully enabled the modem
mmcli -m $M
```

模組已可 enable（state: enabled），不再需要 FCC unlock 即可開啟無線電。

### 參考來源

- DW5821e 社群文件（NV 2497）：https://github.com/1alessandro1/DW5821e-T77W968-documentation/blob/a1088ec1ca26054a3057885699edafd3447ea062/README.md#L66
- MikroTik 論壇同韌體案例：https://forum.mikrotik.com/t/dell-dw5821e-foxconn-t77w968-lte-4g-isnt-working/270126
- NV 編號：https://github.com/openpst/libopenpst/blob/8e803580df764851177d9958ba48d9883c0fb763/include/qualcomm/dm_nv.h
- DIAG 封包定義（libqcdm）：https://gitlab.freedesktop.org/mobile-broadband/ModemManager/-/blob/main/libqcdm/src/dm-commands.h
- Qualcomm CM RF-not-ready 檢查（MSM8909 原始碼鏡像）：https://github.com/ele7enxxh/msm8909w-law-2-0_amss_standard_oem/blob/ca41861635caf943f2e214a0654c8f22122679aa/modem_proc/mmcp/mmode/cm/src/cmph.c#L12695-12719

### Step 8. 開啟後的射頻狀態（尚未註冊）

```sh
qmicli -p -d /dev/cdc-wdm0 --nas-get-signal-info
qmicli -p -d /dev/cdc-wdm0 --nas-get-serving-system
qmicli -p -d /dev/cdc-wdm0 --nas-get-rf-band-info
```

- 射頻已正常收訊：LTE B3（EARFCN 1275），RSSI -42 dBm、RSRP -75 dBm、RSRQ -14 dB、SNR 7.2 dB
- 註冊狀態 `not-registered-searching`，PS `detached`；目前看到的 PLMN 為 `466-97`（台灣大哥大），SIM 為 `466-92`（中華電信）
- 已解決：見 Step 9

### Step 9. 電信設定 Verizon → GCF，成功註冊中華電信

原因：ModemManager 的 `mm-foxconn-t77w968-carrier-mapping.conf` 沒有 `46692`，應 fallback 到 `generic=GCF`，但每次初始化都失敗（`logread`：`couldn't setup carrier config: No such file or directory`），所以一直停在 Verizon，只 camp 在 466-97 / 466-01 的 limited service。

手動切換（GCF 的 ID 取自 `--pdc-list-configs=software`）：

```sh
qmicli -p -d /dev/cdc-wdm0 --pdc-list-configs=software
qmicli -p -d /dev/cdc-wdm0 --pdc-activate-config=software,7E6C43BB0811263F63DB632F4BEC5FEF426935D2
# Successfully requested config activation
# error: operation failed: endpoint hangup / Segmentation fault  <- 模組自行重開，屬正常
```

切回 Verizon：`--pdc-activate-config=software,64A32D5FC658FEDD238AA93AE3A78CA6A805DDB6`

重開後：

```sh
M=$(mmcli -L | grep -o "Modem/[0-9]*" | cut -d/ -f2)
mmcli -m $M | grep -E "firmware revision|carrier config"   # T77W968.F1.0.0.5.2.GC.013 / GCF
qmicli -p -d /dev/cdc-wdm0 --dms-get-operating-mode          # online（NV 2497 / 453 修改有保留）
mmcli -m $M -e
mmcli -m $M
```

結果：

```
state: registered
access tech: lte
signal quality: 48%
operator id: 46692
operator name: Chunghwa Telecom
registration: home
packet service state: attached
```

下一步：見 Part 6。

---

## Part 6：建立 4G WAN（ModemManager）

### Step 1. 備份設定檔

```sh
cp /etc/config/network  /etc/config/network.bak-before-wwan
cp /etc/config/firewall /etc/config/firewall.bak-before-wwan
```

### Step 2. 新增 wwan 介面並加入防火牆 wan zone

取得模組的 sysfs 路徑（`proto 'modemmanager'` 的 `device` 必填）：

```sh
M=$(mmcli -L | grep -o "Modem/[0-9]*" | cut -d/ -f2)
mmcli -m $M | grep physdev
# /sys/devices/platform/fd000000.usb/xhci-hcd.8.auto/usb1/1-1
```

防火牆的 `wan` zone 在改純 LAN 時保留了（`input REJECT`、`forward DROP`、`masq 1`），直接把 `wwan` 加進去：

```sh
uci set network.wwan=interface
uci set network.wwan.proto='modemmanager'
uci set network.wwan.device='/sys/devices/platform/fd000000.usb/xhci-hcd.8.auto/usb1/1-1'
uci set network.wwan.apn='internet'
uci set network.wwan.iptype='ipv4'
uci add_list firewall.@zone[1].network='wwan'
uci changes
```

`uci changes` 應只看到：

```
firewall.cfg03dc81.network+='wwan'
network.wwan='interface'
network.wwan.proto='modemmanager'
network.wwan.device='/sys/devices/platform/fd000000.usb/xhci-hcd.8.auto/usb1/1-1'
network.wwan.apn='internet'
network.wwan.iptype='ipv4'
```

- 中華電信 APN：`internet`（中華電信官網 ZyXEL LTE3316 手冊第 8 頁）
- `iptype` 先用 `ipv4`；中華電信此 APN 是否支援 `ipv4v6` 未驗證
- 模組換 USB 埠時 sysfs 路徑會變，需更新 `device`

### Step 3. 套用並確認

```sh
uci commit network
uci commit firewall
service network reload
service firewall reload
ifstatus wwan
ip route | grep default
```

結果：

| 項目 | 值 |
|---|---|
| `up` | `true` |
| `l3_device` | `wwan0` |
| IP | `10.196.131.78` |
| gateway | `10.196.131.77` |
| DNS | `168.95.1.1`、`168.95.192.1`（中華電信） |
| 預設路由 | `default via 10.196.131.77 dev wwan0` |

連線測試：

```sh
# H69K
ping -c3 8.8.8.8                     # 0% loss, avg ~39 ms
nslookup www.google.com              # 正常解析
```

H69K 本身能透過 4G 上網。

### 還原（移除 4G WAN）

```sh
cp /etc/config/network.bak-before-wwan  /etc/config/network
cp /etc/config/firewall.bak-before-wwan /etc/config/firewall
service network reload
service firewall reload
```

### Step 4. H69K 重開機後驗證

```sh
sync; reboot
# 開機後
M=$(mmcli -L | grep -o "Modem/[0-9]*" | cut -d/ -f2)
mmcli -m $M | grep -E "firmware revision|carrier config:|state:|registration|operator name"
qmicli -p -d /dev/cdc-wdm0 --dms-get-operating-mode
ifstatus wwan | grep -E '"up"|"address"'
ping -c2 8.8.8.8
dmesg | grep -c usbmode            # 0
```

| 項目 | 重開後 |
|---|---|
| 韌體 / 電信設定 | `T77W968.F1.0.0.5.2.GC.013` / `GCF`（保留） |
| 工作模式 | `online`（NV 2497 / 453 保留） |
| 模組狀態 | `connected`，中華電信，`registration: home` |
| wwan | `up`，IP 由電信重新配發（例：`10.229.73.58`） |
| usbmode | 不再干擾模組 |
| 系統時間 | 經 4G 自動 NTP 對時，正確 |

開機約 1 分鐘內 4G 就自動連上，H69K 本身可上網。（後來的重開機曾出現 wwan 因 `SIM missing` 沒連上、也沒對時的情況，處理方式見 Part 8。）LAN 端裝置在開機初期曾 ping 不通，約 1 分鐘後恢復正常（推測為防火牆載入時序，未深究）。

注意：H69K 的 DHCP 會發預設閘道給 LAN 端，同時接 Wi-Fi 的電腦可能改走 H69K 的 4G 上網，會消耗行動數據。

---

## Part 7：4G 速度排查（載波聚合）

現象：同一張中華電信 4G SIM，手機測速 263 Mbps，經 H69K 只有約 80 Mbps。

### Step 1. 確認瓶頸在 4G 這段

```sh
# H69K 直接下載 50 MB
curl -s -o /dev/null -w '%{speed_download} B/s\n' 'https://speed.cloudflare.com/__down?bytes=50000000'
# 8968339 B/s ≈ 72 Mbps
```

H69K 本身直接下載就只有約 72 Mbps，所以瓶頸在 4G 這段，不在 LAN 端。模組走 USB 2.0（480 Mbps），也不是目前的瓶頸。

注意：手機的 263 Mbps 是測速 App（多連線）的結果，這裡是 `curl` 單一連線，方法不同；Step 11 證實單一連線會低估約 40%。但當時只有 20 MHz、RI 1（Step 2），理論峰值也只有約 75 Mbps，瓶頸在 4G 的結論不變。

### Step 2. 用 AT 指令查載波聚合（ModemManager debug 模式）

ModemManager 一直開著 `ttyUSB0/1` 並讀取，直接開 AT 埠會被搶走回應（腳本卡在 `read`）。改讓 ModemManager 以 debug 模式執行，用 `mmcli --command` 代送：

```sh
cp /etc/init.d/modemmanager /tmp/modemmanager.init.bak
sed -i 's/^LOG_LEVEL="INFO"/LOG_LEVEL="DEBUG"/' /etc/init.d/modemmanager
/etc/init.d/modemmanager restart          # 4G 斷線約 1 分鐘後自動重連

M=$(mmcli -L | grep -o "Modem/[0-9]*" | cut -d/ -f2)
mmcli -m $M --command='AT^CA_INFO?'
mmcli -m $M --command='AT^DEBUG?'
```

還原為一般模式：

```sh
cp /tmp/modemmanager.init.bak /etc/init.d/modemmanager   # 或把 LOG_LEVEL 改回 "INFO"
/etc/init.d/modemmanager restart
```

結果（無流量 / 下載中相同）：

```
PCC info: Band is LTE_B8, Band_width is 10.0 MHz
SCC1 info: Band is LTE_B3, Band_width is 10.0 MHz
```

| 項目 | 值 |
|---|---|
| PCell | B8，10 MHz，EARFCN 3750 |
| SCell | B3，10 MHz，EARFCN 1400，RSRP -72.5，SNR 11–12 dB |
| 總頻寬 | 20 MHz |
| `rx_diversity` | `3 (-74.2, -81.3, -256, -256)`：B8 只用 2 路接收 |
| RI | 1（單一資料流） |
| CQI | 閒置 13，下載中 3（`AT^DEBUG?` 單次取樣；未確認是哪個載波的 CQI，CQI 3 單獨看撐不到 72 Mbps，僅供參考） |

判讀：

- 只聚合 B8 10 MHz + B3 10 MHz，總頻寬小，且 RI = 1，理論速度約 70–80 Mbps，與實測吻合
- B8 只用 2 路接收屬正常（經銷商資料：DW5821e 的 B8 為 2x2，非官方）
- T77W968 原廠 CA 組合中，含 B8 的都至少 3CA（如 1-3-8、3-7-8），沒有 B8 的 2CA 組合（cacombos.com；本機組合表解析結果相同，見 `combos/00028874_2ant.txt`）。實際連上的 B8+B3 2CA 應是從 `1A-3A-3A-8A` 等較大組合退一步（fallback）得到的（未驗證）
- 改善方向：讓 B3 / B7 當 PCell、提升 RI（天線擺放）

### Step 3. 鎖定 LTE 頻段為 B1 / B3 / B7（不讓 B8 當 PCell）

先記錄原值（`AT^SLBAND?` 與 `AT^BAND_PREF_EXT?` 結果相同）：

```
WCDMA,Enable Bands :1,2,4,5,6,8,9,19,
LTE,Enable Bands :1,2,3,4,5,7,8,12,13,14,17,18,19,20,25,26,28,29,30,32,38,39,40,41,42,43,46,66,
```

`mmcli -m $M` 沒有列出 supported/current bands，因此不用 `mmcli --set-current-bands`；改用 Foxconn AT 指令（OpenWrt modemband 套件對 `413c81d7` 使用同一指令）：

```sh
mmcli -m $M --command='AT^SLBAND=LTE,2,1,3,7'   # 2 = 只啟用列出的頻段
mmcli -m $M --command='AT^SLBAND?'              # LTE,Enable Bands :1,3,7,
mmcli -m $M --command='AT+RESET'                # 重開模組後生效；4G 約 1 分鐘自動重連
```

還原：

```sh
mmcli -m $M --command='AT^SLBAND=LTE,2,1,2,3,4,5,7,8,12,13,14,17,18,19,20,25,26,28,29,30,32,38,39,40,41,42,43,46,66'
mmcli -m $M --command='AT+RESET'
```

結果（下載中）：

| 項目 | 鎖頻前 | 鎖頻後 |
|---|---|---|
| PCell | B8 10 MHz | **B3 20 MHz**（EARFCN 1750） |
| SCell | B3 10 MHz | B3 10 MHz（EARFCN 1400） |
| 總頻寬 | 20 MHz | **30 MHz** |
| RI | 1 | **2** |
| CQI（下載中） | 3 | **11** |
| `rx_diversity` | 2 路 | 2 路（第 3、4 路仍為 -256） |
| H69K 下載 50 MB | 72 Mbps | **96 Mbps** |

注意：

- 拿掉 B8 後室內收訊可能變差；若無法註冊需還原
- 鎖頻設定重開後會保留：2026-12-13 H69K 重開後 `AT^SLBAND?` 仍為 `LTE,Enable Bands :1,3,7,`
- B3 仍只用 2 路接收（第 3、4 路為 -256），4x4 未啟用（後續見 Step 5–7：換成 4 天線組合表後 `rx_diversity` 變 15，但 chain 2、3 大多仍為 -256；Step 10–12 B7 當 PCell 時 `rx_diversity` 又是 3）
- ModemManager 刻意維持 debug 模式（`/etc/init.d/modemmanager` 的 `LOG_LEVEL="DEBUG"`），因為之後的步驟都靠 `mmcli --command` 送 AT 指令；不需要時依 Step 2 還原

### Step 4. 確認哪幾根天線在使用（逐根拔除測試）

監看（每 3 秒讀一次 `rx_diversity`）：

```sh
while true; do
  echo "$(date +%T) $(mmcli -m $M --command='AT^DEBUG?' | grep -oE 'rx_diversity: [0-9]+ \([^)]*\)|RI: [0-9]+' | tr '\n' ' ')"
  sleep 3
done
```

外接天線自行編號 1–4，一次拔一根約 15 秒再裝回：

| 外接天線 | 拔除時變化 | 對應 |
|---|---|---|
| 天線 1 | chain 1：-84 → **-122 ~ -128 dBm** | chain 1 |
| 天線 2 | 無明顯變化 | 未使用 |
| 天線 3 | 無明顯變化 | 未使用 |
| 天線 4 | chain 0：-78 → **-124 dBm**，RI 降為 1 | chain 0（主天線） |

結論：天線 1、4 接線正常；模組只啟用 2 路接收（`rx_diversity: 3` = bitmask `0011`；4 路全開時為 `15`，見 MikroTik 論壇的輸出範例），天線 2、3 當時沒有作用，拔除測試無法判斷它們的接線是否正常（Step 9 B7 單載波時 chain 2、3 有數值，只能說明至少有接收路徑）。調整天線位置時以天線 1、4 為主。模組上 Main/Aux1/Aux2/Aux3 的對應需拆殼確認。

### Step 5. 讀出模組的 RFNV CA 組合檔（唯讀）

```sh
# H69K
python3 /tmp/diag_efs_read.py /dev/ttyUSB3 /nv/item_files/rfnv/00028874 /tmp/00028874.bin
md5sum /tmp/00028874.bin     # 4ca87cb396836bad6633660607017fb7
```

EFS 讀檔：OPEN `4B 13 02 00` + oflag(0) + mode(0) + path\0；READ `4B 13 04 00` + fd + nbytes + offset；CLOSE `4B 13 03 00` + fd（edl 的 `efs_read` 誤用 cmd 5，需用 4）。

| 檔案 | 大小 | MD5 |
|---|---|---|
| 模組上的 `00028874` | 1272 | `4ca87cb396836bad6633660607017fb7` |
| 社群 `00028874-dw5821e-originale`（原廠） | 1272 | 相同 |
| 社群 `00028874_4ant` | 2598 | 不同 |

來源：https://github.com/1alessandro1/Combo-00028874-DW5821e

備份：`backup/00028874-stock-from-modem.bin`（筆電）。

模組使用原廠 CA 組合檔；依社群 repo 的命名推測原廠檔為 2 天線版本，與只啟用 2 路接收一致（Step 6 已用 `/fx/00028874_2ant` 證實）。換成 4 天線版需寫入 EFS（社群做法並刪除 `/policyman/carrier_policy.xml`），已在 Step 7 完成（沒有刪 `carrier_policy.xml`）。

### Step 6. 讀出 `/fx/` 原廠備用組合檔與 carrier policy（唯讀）

```sh
cd /tmp
for f in /fx/00028874_2ant /fx/00028874_4ant /policyman/carrier_policy.xml; do
  python3 diag_efs_read.py /dev/ttyUSB3 $f /tmp/$(basename $f)
done
md5sum /tmp/00028874.bin /tmp/00028874_2ant /tmp/00028874_4ant /tmp/carrier_policy.xml
```

| 檔案 | 大小 | MD5 | 說明 |
|---|---|---|---|
| `/nv/item_files/rfnv/00028874`（使用中） | 1272 | `4ca87cb3…` | |
| `/fx/00028874_2ant` | 1272 | `4ca87cb3…` | **與當時使用中的相同** → 當時是 2 天線版 |
| `/fx/00028874_4ant` | 2598 | `5ddacfb9…` | 與社群 repo 的 `00028874_4ant` 相同 |
| `/policyman/carrier_policy.xml` | 44245 | `04da867e…` | 含多組 `ca_band_combos` |

筆電備份：`backup/fx-00028874_2ant`、`backup/fx-00028874_4ant`、`backup/00028874-stock-from-modem.bin`。

`carrier_policy.xml` 由廠商撰寫，可能有著作權疑慮，**沒有收進 repo**，只記錄 MD5（`04da867e2ec314dd6d94f447c16f07be`）。需要時從自己的模組讀出：

```sh
# H69K（需 python3、scripts/diag_efs_read.py 已複製到 /tmp）
python3 /tmp/diag_efs_read.py /dev/ttyUSB3 /policyman/carrier_policy.xml /tmp/carrier_policy.xml
md5sum /tmp/carrier_policy.xml

# 筆電：複製回來（dropbear 沒有 sftp，用 ssh + cat）
ssh root@192.168.100.1 'cat /tmp/carrier_policy.xml' > carrier_policy.xml
```

換成 4 天線版的方法：把 `/fx/00028874_4ant` 的內容寫到 `/nv/item_files/rfnv/00028874`，再 `AT+RESET`（已在 Step 7 完成，模組目前使用 4 天線版）。

### Step 7. 把 CA 組合檔換成 Foxconn 原廠 4 天線版

先查原檔的權限（唯讀，`scripts/diag_efs_stat.py`）。`/nv/item_files/rfnv/00028874`、`/fx/00028874_2ant`、`/fx/00028874_4ant`、`/policyman/carrier_policy.xml` 四個檔案都是 `mode=100777`，`mtime=315964800`（1980-01-06）。

注意：mtime 不能用來判斷檔案有沒有被改過。2026-12-13 再查一次，`00028874` 寫入 4 天線版之後（size 已變成 2598），mtime 仍是 315964800，表示模組寫 EFS 時不會更新 mtime。

```sh
cd /tmp
python3 diag_efs_stat.py /dev/ttyUSB3 /nv/item_files/rfnv/00028874
# 寫入（scripts/diag_efs_write.py：OPEN 0o1101、WRITE 每次 1024 bytes、CLOSE）
python3 diag_efs_write.py /dev/ttyUSB3 /nv/item_files/rfnv/00028874 /tmp/00028874_4ant 100777
# 讀回驗證
python3 diag_efs_read.py /dev/ttyUSB3 /nv/item_files/rfnv/00028874 /tmp/check.bin
md5sum /tmp/check.bin     # 5ddacfb9ec21a604e67fd16e826f1603
mmcli -m $M --command='AT+RESET'
```

`/tmp/00028874_4ant` 是 Step 6 從模組 `/fx/00028874_4ant` 讀出來的檔案。模組重開約 30 秒後，4G 就重新連上，工作模式是 online。`carrier_policy.xml` 沒有刪。

結果（下載中，頻段仍鎖定 B1/B3/B7）：

| 項目 | 2 天線版（Step 3） | 4 天線版 |
|---|---|---|
| `rx_diversity` bitmask | 3 | **15** |
| chain 2、3 | 一直是 -256 | 大多是 -256，偶爾出現數值（例如 -75.3、-88.7 dBm） |
| PCell / SCell | B3 20 MHz / B3 10 MHz | B3 10 MHz / B3 20 MHz（兩個載波對調，由網路決定） |
| RI | 2 | 1–2 |
| H69K 下載 50 MB | 96 Mbps | **114 Mbps** |

注意：

- 4 路接收已經啟用，但 chain 2、3 大部分時間仍是 -256，原因未查。不是因為組合表缺少 B3 頻段內的組合：4 天線版有 `3A4-3A4`、`3A4-3A2-7A2`、`3C4-7A2` 等（見 Step 8、`combos/00028874_4ant.txt`）。實際用幾層由網路決定，要查需看模組回報的 UE capability。
- 拔天線測試時的天線 2、3，對應的應該就是 chain 2、3（未驗證）。

還原成 2 天線版：

```sh
python3 diag_efs_write.py /dev/ttyUSB3 /nv/item_files/rfnv/00028874 /tmp/00028874_2ant 100777
mmcli -m $M --command='AT+RESET'
```

如果 H69K 已經重開機，`/tmp` 下的 `00028874_2ant` 就不在了，要從筆電的 `backup/fx-00028874_2ant` 重新上傳，或用 `diag_efs_read.py` 從模組的 `/fx/00028874_2ant` 再讀一次。

### Step 8. 4 天線版：測試解除鎖頻（含 B8）

4 天線版組合表裡，和中華電信頻段相關的組合有 `3A4-3A4`、`3A4-3A2-8A2`、`3C4-8A2`、`1A4-3A4`、`3A4-7A4` 等。當時的 B3+B3 本身就對應到 `3A4-3A4`。

解析方式：`python3 scripts/nv28874_parse.py backup/fx-00028874_4ant 1,3,7,8,28`（zlib 解壓縮後依 NV 28874 的 DL 137/201/333、UL 138/202/334 描述子解析；4 天線版有 137 型 125 筆、201 型 292 筆、138 型 855 筆）。完整清單在 `combos/`。

| 中華電信頻段（B1/B3/B7/B8/B28）的 DL 組合 | 4 天線版 | 2 天線版 |
|---|---|---|
| 2 載波 | 8B、1A4-3A4、1A4-7A4、3A4-3A4、3A4-7A4、7A4-7A4 | 8B |
| 3 載波 | 32 組，每組只有一個載波是 4 層（如 3A4-7A2-7A2、3A2-7A4-7A2、3A2-7C4、3C4-8A2） | 3A-7B、3C-7A、7B-28A、7C-28A |
| 4 載波 | 2 天線版的 10 組 + 6 組帶層數（如 1A4-3A2-7C2） | 10 組（如 3A-3A-7A-7A、3A-7A-7A-8A、3C-7C） |
| 5 載波 | 1A-3A-7C-28A、1A-3C-7C、3C-7C-28A | 同左 |

兩份都沒有 `3A-8A` 這種 B8 的 2 載波組合（見 Step 2）。

測試 A：用 `AT^SLBAND=LTE,2,<原始清單>` 恢復全部頻段，再 `AT+RESET`。

| 項目 | 結果 |
|---|---|
| PCell / SCell | B8 10 MHz / B3 10 MHz（沒有 3 載波） |
| `rx_diversity` | 3（B8 只用 2 路） |
| RI / CQI | 2 / 9 |
| H69K 下載 50 MB | **71 Mbps** |

結論：開放 B8 時，網路又把 B8 設為 PCell，速度變差。已改回 `AT^SLBAND=LTE,2,1,3,7` 並 `AT+RESET`，重新連上後是 B3 20 MHz + B3 10 MHz。

### Step 9. 4 天線版：測試只開 B1、B7

測試 B：`AT^SLBAND=LTE,2,1,7`，再 `AT+RESET`。重開後可以註冊中華電信。

| 項目 | 結果 |
|---|---|
| PCell / SCell | B7 10 MHz（EARFCN 3400），沒有 SCell；沒有出現 B1 |
| `rx_diversity` | **15 (-93.1, -87.9, -89.9, -93.3 dBm)**，4 路都有實際數值 |
| RSRP / SNR | -87.9 dBm / 6 dB |
| RI / CQI | 2 / 11 |
| H69K 下載 50 MB | **33 Mbps** |

結論：

- 在 B7 單載波（沒有 CA）時觀察到 4 路接收都有數值，天線 2、3 也有接收到訊號。B3 時 chain 2、3 大多為 -256，原因未查。
- 不能據此斷定 4 路接收是 4 天線組合表帶來的：單載波不在 CA 組合表的範圍內，也沒有在 2 天線版下測過 B7 單載波作對照。Step 10 中 B7 當 PCell（3CA）時 `rx_diversity` 又只有 3。
- 這次只連上 B7 10 MHz（EARFCN 3400）單載波、訊號較弱，也沒有和 B1 聚合，比 B3+B3 慢很多。同一位置也有 B7 20 MHz 載波（Step 10–12 多以它為 PCell），這次沒有被選到。
- 已改回 `AT^SLBAND=LTE,2,1,3,7` 並 `AT+RESET`，重新連上後是 B3 20 MHz + B3 10 MHz。

### Step 10. 再次測速（2026-12-13，4 天線版、鎖定 B1/B3/B7）

H69K 重開機後、4G 由 `wwan-boot-retry.sh` 帶起來（Part 8），頻段仍鎖定 B1/B3/B7，組合表讀回確認仍為 4 天線版（MD5 `5ddacfb9…`）。

```sh
# H69K
mmcli -m $M --command='AT^CA_INFO?'
curl -s -o /dev/null -w '%{speed_download} B/s\n' 'https://speed.cloudflare.com/__down?bytes=50000000'
mmcli -m $M --command='AT^DEBUG?'
```

| 項目 | 結果 |
|---|---|
| CA | **3CA，50 MHz**：PCell B7 20 MHz + SCell B3 20 MHz + SCell B7 10 MHz |
| 對應組合 | `3A2-7A4-7A2`、`3A4-7A2-7A2`，或 `3A2-7C4`、`3A4-7C2`（若兩個 B7 載波相鄰） |
| RSRP / SNR | PCell -94.8 dBm / 17 dB；另一載波 -78.8 dBm / 21.6 dB |
| RI | 1 |
| `rx_diversity`（PCell） | 3（只開 2 路） |
| H69K 下載 50 MB（3 次） | 53.7 / 134.1 / 108.8 Mbps |

判讀：

- 同樣鎖 B1/B3/B7，這次網路配的是 B7 PCell 的 3CA，和 Step 8、9 結尾的 B3+B3 不同；載波組合由網路決定，會變動。
- 總頻寬比 B3+B3（30 MHz）大，最高到 134 Mbps，但 RI 1、PCell 只開 2 路接收，速度起伏大。
- 組合表允許 B7 PCell 用 4 層（`3A2-7A4-7A2`），實際只有 2 路，原因光看組合表無法解釋（未查）。
- 約用掉 250 MB 行動數據。

### Step 11. 用 Speedtest CLI（Ookla）測速

Step 1、10 用 `curl` 單一連線下載 50 MB，以「總量 ÷ 總時間」計算，會把 DNS、TLS 交握、TCP 慢啟動都算進去，在高延遲的 4G 上會低估。Speedtest 改用固定時間（約 10–15 秒）、多條平行連線，並排除慢啟動，較能反映實際可用頻寬。

在 H69K 上安裝（放在 `/tmp`，重開機即消失）：

```sh
mkdir -p /tmp/ookla && cd /tmp/ookla
curl -sSfL -o st.tgz https://install.speedtest.net/app/cli/ookla-speedtest-1.2.0-linux-aarch64.tgz
tar xzf st.tgz
./speedtest --version     # Speedtest by Ookla 1.2.0.84 ... aarch64-linux-musl
```

執行（第一次需同意授權：僅限個人、非商業用途；結果會上傳到 Ookla）：

```sh
/tmp/ookla/speedtest --accept-license --accept-gdpr -s 7429 -p no   # 7429 = Taipeinet - Taipei
```

固定伺服器，每次結果才能比較；附近可用的伺服器可用 `speedtest -L` 列出。

結果（2026-12-13，4 天線版、鎖定 B1/B3/B7）：

| 項目 | 結果 |
|---|---|
| CA | 與 Step 10 相同：PCell B7 20 MHz + SCell B3 20 MHz + SCell B7 10 MHz（50 MHz） |
| 伺服器 | Taipeinet - Taipei（id 7429） |
| 閒置延遲 | 17.9 ms（jitter 3.7 ms） |
| **下載** | **184.0 Mbps**（用掉 270 MB） |
| **上傳** | **17.1 Mbps**（用掉 30 MB） |
| 下載中延遲 | 平均 623 ms，最高 2321 ms |
| 上傳中延遲 | 平均 276 ms |
| 掉包 | 0% |
| 測完後 RI / `rx_diversity` | 2 / 3（-103.0、-95.7 dBm，chain 2、3 為 -256） |

開頭出現兩次 `Timeout occurred in connect`，是挑選伺服器時部分伺服器連不上，不影響結果。

判讀：

- 同一組 CA 下，Speedtest 184 Mbps 比 Step 10 `curl` 最高的 134 Mbps 高約 40%，單一連線的 `curl` 確實低估。
- 對照附錄的理論值：50 MHz、64QAM，2 層為 375 Mbps、1 層為 188 Mbps。184 Mbps 約為 2 層理論值的 49%；測試期間 RI 是否一直為 2 未知。
- 下載中延遲從閒置 18 ms 升到平均 623 ms，是典型的 bufferbloat（資料在模組或基地台緩衝區排隊），滿載時即時應用會卡。iStoreOS 可用 SQM（cake）緩解，未測試。
- 上傳 17 Mbps：LTE 上傳通常只有單一載波，屬合理範圍。
- 共用掉約 300 MB 行動數據。

### Step 12. 鎖頻段篩選：比較 5 組頻段的 CA 與速度

目的：換不同的鎖定頻段，看網路會配出哪一組 CA、速度有沒有差異。CA 由網路決定，模組端只能用鎖頻段間接引導。

腳本：[`scripts/ca-band-screen.sh`](scripts/ca-band-screen.sh)（BusyBox ash，在 H69K 上執行）。每次測試：

1. `AT^SLBAND=LTE,2,<頻段>`，`AT+RESET`
2. 等模組重新列舉（Modem 編號會變，重新取得）、wwan up（必要時 `ifup wwan`）且 ping 成功
3. 等 30 秒，記錄 `AT^CA_INFO?`、`AT^DEBUG?`
4. 跑 `speedtest -s 7429 -f json`，期間每 3 秒取樣一次 `AT^CA_INFO?`
5. 結果寫入 `$OUT/summary.tsv`；全部跑完（或中途出錯）自動改回 `1,3,7` 並 `AT+RESET`

執行（需先依 Step 11 安裝 speedtest；BusyBox 沒有 `nohup`，用 `setsid` 讓 SSH 斷線也不中斷）：

```sh
# 在 repo 目錄：複製到 H69K
ssh root@192.168.100.1 'cat > /tmp/ca-band-screen.sh' < scripts/ca-band-screen.sh

# H69K：先乾跑（不改頻段、不測速），再正式跑
DRY=1 sh /tmp/ca-band-screen.sh
mkdir -p /tmp/ca-test
(setsid sh /tmp/ca-band-screen.sh > /tmp/ca-test/nohup.out 2>&1 < /dev/null &)

# 只測特定頻段：用環境變數覆蓋
(OUT=/tmp/ca-test2 SETS="1,3,7,8,28" ROUNDS="1 2 3" setsid sh /tmp/ca-band-screen.sh > /dev/null 2>&1 < /dev/null &)
```

測試：5 組頻段 × 3 輪，每輪依序 `1,3,7` → `3,7` → `1,3,7,8` → `1,3,7,28` → `1,3,7,8,28`（輪流測，降低時段影響）；之後 `1,3,7,8,28` 再加測 3 輪。2026-12-13，雙北一處固定地點，4 天線版組合表。

測速結果（Speedtest，伺服器 7429）：

| 輪次 | 鎖定頻段 | 下載 (Mbps) | 上傳 (Mbps) | 閒置延遲 (ms) | 下載中延遲 (ms) |
|---|---|---|---|---|---|
| 1 | 1,3,7 | 150.7 | 19.4 | 20 | 634 |
| 1 | 3,7 | 156.3 | 19.2 | 23 | 683 |
| 1 | 1,3,7,8 | 105.8 | 19.8 | 17 | 865 |
| 1 | 1,3,7,28 | 179.8 | 21.7 | 16 | 555 |
| 1 | 1,3,7,8,28 | 144.9 | 18.0 | 15 | 586 |
| 2 | 1,3,7 | 189.0 | 15.9 | 19 | 610 |
| 2 | 3,7 | 162.4 | 18.0 | 18 | 590 |
| 2 | 1,3,7,8 | 163.5 | 20.3 | 19 | 632 |
| 2 | 1,3,7,28 | 131.8 | 12.1 | 21 | 656 |
| 2 | 1,3,7,8,28 | 177.3 | 22.2 | 16 | 580 |
| 3 | 1,3,7 | 129.4 | 22.7 | 17 | 791 |
| 3 | 3,7 | 142.6 | 22.9 | 19 | 538 |
| 3 | 1,3,7,8 | 198.7 | 22.1 | 15 | 544 |
| 3 | 1,3,7,28 | 49.3 | 16.7 | 19 | 961 |
| 3 | 1,3,7,8,28 | 215.3 | 21.1 | 18 | 702 |
| 加測 1 | 1,3,7,8,28 | 191.0 | 15.7 | 16 | 512 |
| 加測 2 | 1,3,7,8,28 | 143.8 | 19.1 | 20 | 548 |
| 加測 3 | 1,3,7,8,28 | 130.9 | 16.5 | 17 | 672 |

彙總：

| 鎖定頻段 | 次數 | 下載中位數 | 範圍 |
|---|---|---|---|
| 1,3,7 | 3 | 150.7 Mbps | 129.4–189.0 |
| 3,7 | 3 | 156.3 Mbps | 142.6–162.4 |
| 1,3,7,8 | 3 | 163.5 Mbps | 105.8–198.7 |
| 1,3,7,28 | 3 | 131.8 Mbps | 49.3–179.8 |
| 1,3,7,8,28 | 6 | 161.1 Mbps | 130.9–215.3 |

測速期間 CA 取樣（每 3 秒一筆，全部 154 筆）：

| CA | 筆數 |
|---|---|
| PCell B7 20 MHz + B3 20 MHz + B7 10 MHz | 100 |
| PCell B7 10 MHz + B3 20 MHz + B7 20 MHz | 37 |
| PCell B7 10 MHz（單載波） | 16 |
| PCell B3 10 MHz + B7 20 MHz + B7 10 MHz | 1 |

依取樣順序（每次測試從第 1 筆算起）：第 1 筆幾乎都是 B7 10 MHz 單載波（18 次中 16 次）；第 2–6 筆多為 PCell B7 10 MHz 的 3CA；第 7 筆起全部是 PCell B7 20 MHz + B3 20 MHz + B7 10 MHz。

判讀：

- 5 組頻段最後都穩定在同一組 CA（PCell B7 20 MHz + B3 20 MHz + B7 10 MHz），前面的不同狀態是連上後的過渡期；B8、B28 開放了也從未被使用，B8 也沒有像 Step 8 那樣搶到 PCell。
- 組內波動（例如 `1,3,7` 為 129–189 Mbps）大於組間差距，每輪最快的組合都不同（第 1 輪 `1,3,7,28`、第 2 輪 `1,3,7`、第 3 輪 `1,3,7,8,28`）。推測差異主要來自基地台負載（未驗證）。
- 每輪順序固定，`1,3,7,8,28` 永遠排最後，時段與頻段無法完全分開；加測 3 次中位數 143.8 Mbps，未延續第一輪的 177.3 Mbps。
- 連上後約前 20 秒 CA 還在變動（單載波 → PCell B7 10 MHz 的 3CA → PCell B7 20 MHz 的 3CA）。推測這也是剛連上就測速常偏低的原因之一（未驗證）。
- 18 次測完後 RI 都是 2；上傳 12–23 Mbps。
- 共用掉約 4.45 GB 行動數據（前 15 次 3.71 GB，加測 0.74 GB）。

### 附錄：依頻寬估算理論速度

理論速度看的是**頻寬**，不是頻率。B3（1800 MHz）、B7（2600 MHz）、B8（900 MHz）頻寬相同時峰值相同；頻率影響的是涵蓋與訊號強度，間接影響調變與層數。

每個載波分開算，再加總：

```
速度 ≈ RB 數 × 12 子載波 × 14 符號/ms × (1 − 開銷) × 每符號位元數 × 碼率 × 層數
```

| 頻寬 | RB 數 |
|---|---|
| 5 MHz | 25 |
| 10 MHz | 50 |
| 15 MHz | 75 |
| 20 MHz | 100 |

- 開銷：控制通道、參考訊號等，約 25%
- 每符號位元數 × 碼率：由 CQI / MCS 決定，64QAM 最高約 5.55，256QAM 最高約 7.4
- 層數：RI（1、2、4）

例：20 MHz、64QAM、1 層 ≈ 100 × 12 × 14 × 1000 × 0.75 × 5.55 ≈ 70 Mbps；3GPP TBS 表的峰值是 75 Mbps。

簡化：峰值 ≈ 每 MHz 每層速度 × 頻寬 × 層數。

| 調變 | 每 MHz 每層 | 20 MHz 1 層 | 20 MHz 2 層 | 20 MHz 4 層 |
|---|---|---|---|---|
| 64QAM | ≈ 3.75 Mbps | 75 | 150 | 300 |
| 256QAM | ≈ 4.9 Mbps | 98 | 196 | 392 |

套用到本 Part 的實測：

| 情境 | 總頻寬 × 層數 | 理論峰值（64QAM / 256QAM） | H69K 實測 |
|---|---|---|---|
| Step 2：B8 10 + B3 10，RI 1 | 20 MHz × 1 | 75 / 98 Mbps | 72 Mbps |
| Step 3：B3 20 + B3 10，RI 2 | 30 MHz × 2 | 225 / 294 Mbps | 96 Mbps |
| Step 9：B7 10 單載波，RI 2 | 10 MHz × 2 | 75 / 98 Mbps | 33 Mbps |
| Step 10：B7 20 + B3 20 + B7 10，RI 1 | 50 MHz × 1 | 188 / 245 Mbps | 54–134 Mbps（`curl`） |
| Step 11–12：同一組 CA，測完 RI 2 | 50 MHz × 2 | 375 / 490 Mbps | 49–215 Mbps，多在 150–160（Speedtest） |
| 假設 Step 10 的 B7 20 跑 4 層、其他 2 層（`3A2-7A4-7A2`） | 20×4 + 30×2 | 525 / 686 Mbps | — |

實際速度 ≈ 理論峰值 × (實際 CQI 效率 ÷ 最高效率) × 分到的 RB 比例：

- CQI：例如 CQI 11 的效率約 3.9（64QAM 最高的 70%），CQI 3 只有 0.38
- RB 比例：基地台上有其他用戶時分不到全部 RB，這可以解釋 Step 10 每次測速 54–134 Mbps 的落差
- RI：Step 10 的 RI 是 1，理論值少了一半
- RI 不是唯一原因：Step 11–12 測完 RI 已是 2，速度仍只有 2 層理論值 375 Mbps 的約 40–50%，訊號品質（CQI）與基地台分到的 RB 也是主要差距來源

Step 2 實測幾乎等於理論峰值，瓶頸就是頻寬小加上只有 1 層；其他情況實測約為理論值的 30–50%。中華電信是否開 256QAM 未驗證，所以兩種調變都列。DW5821e 規格為 LTE Cat 16（下行最高 1 Gbps）。

### 建議設定：台灣中華電信（雙北）鎖定 B1 / B3 / B7

台灣中華電信於雙北地區，以 `AT^SLBAND=LTE,2,1,3,7` 鎖定 B1/B3/B7 最適合（搭配 4 天線版組合表）。

依據（Step 12，2026-12-13，雙北一處固定地點）：

- 各組測試期間網路配的 CA 都相同（多為 PCell B7 20 MHz + B3 20 MHz + B7 10 MHz），B8、B28 開放了也從未被使用；組內波動大於組間差距，速度差異主要來自基地台負載。
- 開放 B8 有讓 B8 搶到 PCell、速度降到約 71 Mbps 的前例（Step 8），鎖定 1,3,7 可避免。
- 代價：B1/B3/B7 都收不到時無法退回 B8/B28，會斷線；若突然無法上網，先解除鎖頻（Step 3 的還原指令）。
- 只在一個地點、一天內測試；雙北其他地點的基地台頻段配置可能不同，換地點時建議重新確認 `AT^CA_INFO?`。

---

## Part 8：開機後 4G 自動重試與對時

### 症狀

- LAN 端能 ping、SSH、開 H69K 網頁，但經 H69K 連不到外網
- H69K 沒有預設路由；`ifstatus wwan` 為 `"up": false`，錯誤 `MM_FAILED_REASON_SIM_MISSING`
- H69K 系統時間與 RTC 慢約 12 小時 17 分（offset `+44220 s`）

`logread` 顯示開機時 netifd 太早啟動 wwan，模組尚未讀到 SIM：

```
netifd: wwan (10667): SIM missing
netifd: Interface 'wwan' is now down
```

之後 netifd 不會再重試（`autostart: false`）。此時 SIM 其實已正常（`mmcli -i 0` 讀得到 IMSI，`--dms-get-operating-mode` 為 `online`），手動 `ifup wwan` 即可連上。ntpd 也因為開機時沒有網路而對時失敗。

Part 6 Step 4 那次重開剛好沒遇到；這是開機時序問題，時好時壞。

### Step 1. 時區改成 Asia/Taipei

```sh
uci set system.@system[0].zonename='Asia/Taipei'
uci set system.@system[0].timezone='CST-8'
uci commit system
/etc/init.d/system reload
date        # ... CST 2026
```

原本是 `Asia/Shanghai`，同為 UTC+8，時間不變。

手動對時並寫回 RTC（RTC 存 UTC）：

```sh
ntpd -q -n -p 0.cn.pool.ntp.org -p time.google.com
/etc/init.d/sysntpd restart
hwclock -w -u
cat /sys/class/rtc/rtc0/time     # 原始值，應為 UTC
```

注意：busybox `hwclock -r -u` 讀回時會顯示成本地時間（多 8 小時），以 `/sys/class/rtc/rtc0/time` 為準。

### Step 2. 開機自動重試 ifup wwan 並對時

腳本：[`scripts/wwan-boot-retry.sh`](scripts/wwan-boot-retry.sh)

- 每 15 秒檢查 `ifstatus wwan`，沒連上就 `ifup wwan`，最多 20 次（約 5 分鐘）
- 連上後用 `uci get system.ntp.server` 的伺服器跑 `ntpd -q`，成功則 `hwclock -w -u`，最後重啟 sysntpd
- 以 `logger -t wwan-boot-retry` 記錄

安裝（在 repo 目錄執行）：

```sh
ssh root@192.168.100.1 'cat > /usr/sbin/wwan-boot-retry.sh && chmod 755 /usr/sbin/wwan-boot-retry.sh' < scripts/wwan-boot-retry.sh
ssh root@192.168.100.1 'cp /etc/rc.local /etc/rc.local.bak-before-wwan-retry'
```

在 H69K 的 `/etc/rc.local` 的 `exit 0` 前加一行（背景執行，避免卡住開機）：

```sh
/usr/sbin/wwan-boot-retry.sh &

exit 0
```

`rc.local` 在所有 init 腳本跑完後執行一次（由 `/etc/init.d/done` 呼叫），也可在網頁「系統 > 啟動項 > 本機啟動指令碼」編輯。

重開機驗證：

```sh
logread -e wwan-boot-retry
logread | grep -E "Interface .wwan."
ifstatus wwan | grep -E '"up"|"address"'
```

實測（10:05:31 reboot）：

| 時間 | 事件 |
|---|---|
| 10:06:09 | netifd 第一次啟動 wwan，失敗（開機時序問題重現） |
| 10:06:14 | retry 第 1 次 `ifup wwan`，失敗 |
| 10:06:30 | retry 第 2 次 `ifup wwan` |
| 10:06:33 | wwan up，中華電信 LTE，IP `10.40.202.191` |
| 10:06:48 | NTP 對時成功，寫回 RTC，sysntpd 重啟 |

開機約 1 分鐘內 4G 連上、時間正確。

### 還原

```sh
cp /etc/rc.local.bak-before-wwan-retry /etc/rc.local
rm /usr/sbin/wwan-boot-retry.sh
```
