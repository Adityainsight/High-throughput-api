#!/bin/sh
# Run against a live stack:  sh tests/integration.sh http://localhost:8080
B=${1:-http://localhost:8080}; fail=0
t() { got=$(curl -s -o /dev/null -w '%{http_code}' $3 "$B$2"); if [ "$got" = "$1" ]; then r=PASS; else r=FAIL; fail=1; fi; echo "$r $2 expected $1 got $got"; }
t 200 /healthz
t 200 /items/1
t 200 /items/1
t 404 /items/999999
t 422 /items/abc
got=$(curl -s -o /dev/null -w '%{http_code}' -X PUT -H 'content-type: application/json' -d '{"name":"new","price":5}' "$B/items/2"); echo "PUT $got"; [ "$got" = 200 ] || fail=1
curl -s "$B/items/2" | grep -q '"new"' && echo "PASS read-after-write" || { echo "FAIL read-after-write"; fail=1; }
got=$(curl -s -o /dev/null -w '%{http_code}' -H 'content-type: application/json' -d '{"item_id":1,"kind":"view"}' "$B/events"); echo "POST $got"; [ "$got" = 202 ] || fail=1
exit $fail
