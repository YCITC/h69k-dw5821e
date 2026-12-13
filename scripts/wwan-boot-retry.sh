#!/bin/sh
# Retry bringing up the 4G WAN (wwan) after boot, then sync the clock.
# At boot netifd may try wwan before the modem has read the SIM
# (MM_FAILED_REASON_SIM_MISSING) and never retries; ntpd also fails
# because there is no uplink yet.
# Install: /usr/sbin/wwan-boot-retry.sh, started from /etc/rc.local.

TAG=wwan-boot-retry
TRIES=20      # 20 x 15 s = 5 min
INTERVAL=15

is_up() {
	ifstatus wwan 2>/dev/null | grep -q '"up": true'
}

i=0
while ! is_up; do
	i=$((i + 1))
	if [ "$i" -gt "$TRIES" ]; then
		logger -t "$TAG" "wwan still down after $TRIES tries, giving up"
		exit 1
	fi
	logger -t "$TAG" "wwan down, ifup wwan (try $i/$TRIES)"
	ifup wwan
	sleep "$INTERVAL"
done
logger -t "$TAG" "wwan up"

peers=""
for s in $(uci -q get system.ntp.server); do
	peers="$peers -p $s"
done
if ntpd -q -n $peers; then
	logger -t "$TAG" "time synced: $(date)"
	hwclock -w -u
else
	logger -t "$TAG" "ntpd -q failed"
fi
/etc/init.d/sysntpd restart
