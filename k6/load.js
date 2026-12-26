import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE_URL || 'http://localhost:8080';
const RPS = Number(__ENV.RPS || 1000);
const DURATION = __ENV.DURATION || '60s';
const SCENARIO = __ENV.SCENARIO || 'steady';
const arrival = { executor: 'ramping-arrival-rate', timeUnit: '1s', preAllocatedVUs: 200, maxVUs: 1000 };
const stages = {
  steady: [{ target: RPS, duration: '10s' }, { target: RPS, duration: DURATION }],
  ramp:   [{ target: RPS * 2, duration: DURATION }],
  spike:  [{ target: RPS / 5, duration: '10s' }, { target: RPS * 2, duration: '5s' },
           { target: RPS * 2, duration: '20s' }, { target: RPS / 5, duration: '5s' }],
};
export const options = {
  scenarios: { main: { ...arrival, startRate: Math.ceil(RPS / 10), stages: stages[SCENARIO] } },
  thresholds: { http_req_duration: ['p(99)<200'], checks: ['rate>0.99'], dropped_iterations: ['count<100'] },
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};
http.setResponseCallback(http.expectedStatuses(200, 202));

export default function () {
  // 80% of reads hit a 500-item hot set; 5% of traffic is writes.
  const id = 1 + Math.floor(Math.random() * (Math.random() < 0.8 ? 500 : 10000));
  const headers = { 'X-Client-Id': `c${Math.floor(Math.random() * 5000)}`, 'Content-Type': 'application/json' };
  const write = Math.random() < 0.05;
  const res = write
    ? http.post(`${BASE}/events`, JSON.stringify({ item_id: id, kind: 'view' }), { headers, tags: { name: 'write' } })
    : http.get(`${BASE}/items/${id}`, { headers, tags: { name: 'read' } });
  check(res, { ok: r => r.status === (write ? 202 : 200) });
}
