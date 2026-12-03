#!/bin/bash
# ABOUTME: Bench 2026-11-30: receive-only 433.92 MHz capture for one of the operator's own sensors.
# ABOUTME: rtl_433 decodes to a JSON log for DECODE_S seconds, then rtl_sdr records RAW_S seconds of IQ.
set -u
DECODE_S=${1:-120}; RAW_S=${2:-10}
D=~/bench-20261130/cap433-$(date -u +%H%MZ); mkdir -p "$D"
# Same lock the course uses for the RTL-SDR, so nothing else opens the radio meanwhile.
flock -w 10 /tmp/sigint101-sdr.lock bash -c "
  timeout ${DECODE_S} rtl_433 -f 433.92M -F json:$D/decode.json -M level -M time:iso:utc > $D/rtl_433.log 2>&1
  timeout $((RAW_S + 5)) rtl_sdr -f 433920000 -s 1024000 -n $((RAW_S * 1024000)) $D/iq-433.92M-1024k.cu8 > $D/rtl_sdr.log 2>&1
" ; echo "rc=$? dir=$D"
echo "decoded lines: $(wc -l < "$D/decode.json" 2>/dev/null || echo 0)"; tail -3 "$D/decode.json" 2>/dev/null
ls -la "$D" | tail -n +2
