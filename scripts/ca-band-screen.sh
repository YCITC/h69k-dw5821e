#!/bin/sh
# LTE band-lock screening on H69K (DW5821e). POSIX / BusyBox ash.
# Runs 5 band sets x 3 rounds (round-robin); logs CA and Ookla speedtest results.
# Override with env: OUT=/tmp/ca-test SETS="1,3,7 3,7" ROUNDS="1 2 3"
# Restores band lock to 1,3,7 at the end.
# DRY=1: only check getm / AT^SLBAND? / AT^CA_INFO? / wait_wwan, no band change, no speedtest.

OUT=${OUT:-/tmp/ca-test}
SETS="${SETS:-1,3,7 3,7 1,3,7,8 1,3,7,28 1,3,7,8,28}"
ROUNDS="${ROUNDS:-1 2 3}"
RESTORE="1,3,7"
SPEEDTEST=/tmp/ookla/speedtest
SERVER=7429
SAMPLER_PID=""

mkdir -p "$OUT"

log() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$OUT/run.log"
}

getm() {
    i=0
    while [ $i -lt 120 ]; do
        m=$(mmcli -L 2>/dev/null | grep -o "Modem/[0-9]*" | head -n1 | cut -d/ -f2)
        if [ -n "$m" ]; then
            echo "$m"
            return 0
        fi
        sleep 2
        i=$((i + 2))
    done
    return 1
}

at() {
    m=$(getm) || return 1
    mmcli -m "$m" --command="$1" 2>&1
}

wwan_up() {
    ifstatus wwan 2>/dev/null | grep -q '"up": true'
}

wait_wwan() {
    t=0
    last_ifup=-30
    while [ $t -lt 300 ]; do
        if wwan_up; then
            if ping -c1 -W3 8.8.8.8 >/dev/null 2>&1; then
                log "wwan up and ping ok after ${t}s"
                return 0
            fi
        elif [ $t -ge 60 ] && [ $((t - last_ifup)) -ge 30 ]; then
            log "wwan still down at ${t}s, running ifup wwan"
            ifup wwan
            last_ifup=$t
        fi
        sleep 10
        t=$((t + 10))
    done
    log "wait_wwan timeout"
    return 1
}

# Print CA band/bandwidth list, e.g. "PCC:B7/20.0;SCC1:B3/20.0"
ca_brief() {
    at "AT^CA_INFO?" | tr '\n' ' ' | sed "s/response: '//; s/'\$//" |
        sed 's/\(PCC\|SCC[0-9]*\) info: Band is LTE_\(B[0-9]*\), Band_width is \([0-9.]*\) MHz */\1:\2\/\3;/g' |
        tr -d " '" | sed 's/;$//'
}

# Sampler line: CA brief, compact
ca_sampler() {
    while true; do
        log "SAMPLE CA $(ca_brief)"
        sleep 3
    done
}

log_dbg() {
    at "AT^DEBUG?" | grep -Ei 'RI:|CQI:|rx_diversity|RSRP|SNR|band|earfcn' |
        while IFS= read -r l; do log "DBG[$1] $l"; done
}

dbg_ri() {
    at "AT^DEBUG?" | grep -o 'RI: *[0-9]*' | head -n1 | tr -d ' RI:\r\n'
}

stop_sampler() {
    if [ -n "$SAMPLER_PID" ]; then
        kill "$SAMPLER_PID" 2>/dev/null
        wait "$SAMPLER_PID" 2>/dev/null
        SAMPLER_PID=""
    fi
}

restore() {
    trap - EXIT INT TERM
    stop_sampler
    if [ -z "$DRY" ]; then
        log "RESTORE band lock to $RESTORE"
        at "AT^SLBAND=LTE,2,$RESTORE" >> "$OUT/run.log" 2>&1
        at "AT+RESET" >> "$OUT/run.log" 2>&1
        sleep 20
        wait_wwan
        log "RESTORE check: $(at 'AT^SLBAND?' | tr '\n' ' ')"
    fi
    log "DONE"
}

trap restore EXIT
trap 'exit 1' INT TERM

if [ -n "$DRY" ]; then
    log "DRY RUN start"
    log "getm: $(getm)"
    log "SLBAND: $(at 'AT^SLBAND?' | tr '\n' ' ')"
    log "CA_INFO: $(at 'AT^CA_INFO?' | tr '\n' ' ')"
    log "ca_brief: $(ca_brief)"
    log_dbg dry
    log "RI: $(dbg_ri)"
    wait_wwan
    log "wait_wwan rc=$?"
    exit 0
fi

printf 'round\tset\tca_start\tdl_mbps\tul_mbps\tidle_lat_ms\tdl_lat_ms\tri_after\n' > "$OUT/summary.tsv"
log "RUN start sets=[$SETS] rounds=[$ROUNDS]"

for round in $ROUNDS; do
    for set in $SETS; do
        tag="r${round}-${set}"
        log "=== $tag: set band lock ==="
        at "AT^SLBAND=LTE,2,$set" >> "$OUT/run.log" 2>&1
        log "SLBAND? $(at 'AT^SLBAND?' | tr '\n' ' ')"
        at "AT+RESET" >> "$OUT/run.log" 2>&1
        sleep 20
        if ! wait_wwan; then
            log "SKIP $tag: wwan did not come back"
            printf '%s\t%s\tSKIPPED(wwan down)\t\t\t\t\t\n' "$round" "$set" >> "$OUT/summary.tsv"
            continue
        fi
        sleep 30
        ca_start=$(ca_brief)
        log "CA_INFO start: $ca_start"
        log_dbg start

        ca_sampler &
        SAMPLER_PID=$!
        "$SPEEDTEST" -s "$SERVER" -f json -p no > "$OUT/$tag.json" 2>> "$OUT/run.log"
        rc=$?
        stop_sampler
        log "speedtest rc=$rc"
        log_dbg end
        ri=$(dbg_ri)

        j="$OUT/$tag.json"
        dl=$(jsonfilter -i "$j" -e '@.download.bandwidth' 2>/dev/null)
        ul=$(jsonfilter -i "$j" -e '@.upload.bandwidth' 2>/dev/null)
        il=$(jsonfilter -i "$j" -e '@.ping.latency' 2>/dev/null)
        dll=$(jsonfilter -i "$j" -e '@.download.latency.iqm' 2>/dev/null)
        if [ -n "$dl" ] && [ -n "$ul" ]; then
            dlm=$(awk -v b="$dl" 'BEGIN{printf "%.1f", b*8/1e6}')
            ulm=$(awk -v b="$ul" 'BEGIN{printf "%.1f", b*8/1e6}')
        else
            dlm="FAIL"
            ulm="FAIL"
        fi
        printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$round" "$set" "$ca_start" "$dlm" "$ulm" "$il" "$dll" "$ri" >> "$OUT/summary.tsv"
        log "SUMMARY $tag dl=$dlm ul=$ulm"
    done
done

log "RUN finished"
