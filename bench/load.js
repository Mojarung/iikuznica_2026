import { sleep } from 'k6';
import execution from 'k6/execution';
import http from 'k6/http';
import { Counter, Rate, Trend } from 'k6/metrics';

const base = (__ENV.BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
const mode = __ENV.MODE || 'readers';
const warmupSeconds = envInt('WARMUP_SECONDS', 120, 0);
const measureSeconds = envInt('MEASURE_SECONDS', 600, 1);
const vus = envInt('VUS', mode === 'readers' ? 20 : mode === 'model' ? 5 : 1, 1);
const expectedLimits = {
  fleet: 300,
  diagnosis: 1000,
  search: 700,
  model_turn: 10000,
};
const monitored = {
  readers: ['fleet', 'card', 'dialog', 'diagnosis'],
  search: ['dialog', 'search'],
  model: ['dialog', 'model_turn'],
}[mode];
if (!monitored) throw new Error('MODE must be readers, search, or model');

const endpointMetrics = Object.fromEntries(monitored.map((endpoint) => [endpoint, {
  latency: new Trend(`${endpoint}_elapsed_ms`, true),
  requests: new Counter(`${endpoint}_requests`),
  successes: new Counter(`${endpoint}_successes`),
  errors: new Counter(`${endpoint}_errors`),
  timeouts: new Counter(`${endpoint}_timeouts`),
}]));
const failures = new Rate('unexpected_failure_rate');
const fallback = new Rate('model_fallback_rate');
const providerEvidence = {
  successes: new Counter('provider_successes'),
  bypasses: new Counter('provider_fallbacks'),
};
const thresholds = { unexpected_failure_rate: ['rate<0.01'] };
for (const endpoint of monitored) {
  thresholds[`${endpoint}_requests`] = ['count>0'];
  if (endpoint in expectedLimits) {
    thresholds[`${endpoint}_elapsed_ms`] = [`p(95)<=${expectedLimits[endpoint]}`];
  }
}
if (mode === 'model') thresholds.model_fallback_rate = ['rate<0.01'];

export const options = {
  scenarios: {
    demo: {
      executor: 'constant-vus',
      vus,
      duration: `${warmupSeconds + measureSeconds}s`,
      gracefulStop: '50s',
    },
  },
  systemTags: ['status', 'method', 'name', 'scenario', 'error_code', 'expected_response'],
  summaryTrendStats: ['count', 'min', 'med', 'p(95)', 'max'],
  thresholds,
};

const fixtures = [
  { vehicle_id: 'B418HK98', session_id: 'S-0009', status: 'anomaly' },
  { vehicle_id: 'P456AT178', session_id: 'S-0002', status: 'normal' },
  { vehicle_id: 'P456AT178', session_id: 'S-0003', status: 'check_failed' },
];
const questions = [
  'Как проверить тепловой зазор клапанов?',
  'Какой зазор при проверке клапанного механизма?',
  'Где в руководстве проверка и регулировка тепловых зазоров клапанов?',
];
const readerDialogs = new Map();
let conversation;

function envInt(name, fallbackValue, minimum) {
  const raw = __ENV[name];
  if (raw === undefined || raw === '') return fallbackValue;
  const value = Number(raw);
  if (!Number.isInteger(value) || value < minimum) throw new Error(`${name} requires an integer >= ${minimum}`);
  return value;
}

function request(method, endpoint, path, data, inspect) {
  const started = Date.now();
  const response = http.request(method, `${base}/api${path}`, data && JSON.stringify(data), {
    headers: { 'Content-Type': 'application/json', 'X-Demo-Profile': 'mechanic' },
    tags: { name: endpoint },
    redirects: 0,
    timeout: '15s',
  });
  const elapsed = Date.now() - started;
  let body;
  if (response.status >= 200 && response.status < 300) {
    try {
      body = response.json();
    } catch {
      // An HTML error body and a schema failure belong in the error count.
    }
  }
  const result = body && inspect(body);
  const state = result && result.model_status;
  const timedOut = response.error_code === 1050 || state === 'timeout';
  const valid = Boolean(result) && !timedOut;
  if (started >= execution.scenario.startTime + warmupSeconds * 1000) {
    const metrics = endpointMetrics[endpoint];
    metrics.latency.add(elapsed);
    metrics.requests.add(1);
    metrics.successes.add(Number(valid));
    metrics.errors.add(Number(!valid && !timedOut));
    metrics.timeouts.add(Number(timedOut));
    failures.add(!valid);
    if (endpoint === 'model_turn') {
      fallback.add(state !== 'ok');
      providerEvidence.successes.add(Number(state === 'ok'));
      providerEvidence.bypasses.add(Number(state !== 'ok'));
    }
  }
  return valid ? body : null;
}

function createDialog(fixture) {
  const { vehicle_id, session_id } = fixture;
  return request('POST', 'dialog', '/dialogs', { vehicle_id, session_id }, (body) =>
    body.dialog_id && Number.isInteger(body.version) &&
    body.vehicle_id === vehicle_id && body.session_id === session_id,
  );
}

function reader(iteration) {
  const fixture = fixtures[(execution.vu.idInTest + iteration) % fixtures.length];
  request('GET', 'fleet', '/fleet', null, (body) =>
    Array.isArray(body.vehicles) && body.vehicles.length === 50,
  );
  request('GET', 'card', `/fleet/${fixture.vehicle_id}`, null, (body) =>
    body.vehicle?.vehicle_id === fixture.vehicle_id &&
    body.sessions?.some((session) => session.session_id === fixture.session_id),
  );
  const key = fixture.session_id;
  if ((iteration + execution.vu.idInTest) % 12 < 3) readerDialogs.delete(key);
  const previous = readerDialogs.get(key);
  const dialog = previous ? request('GET', 'dialog', `/dialogs/${previous.dialog_id}`, null, (body) =>
    body.dialog_id === previous.dialog_id && Number.isInteger(body.version),
  ) : createDialog(fixture);
  if (!dialog) return;
  if (dialog.pending) return;
  const updated = request('POST', 'diagnosis', `/dialogs/${dialog.dialog_id}/diagnose`,
    { version: dialog.version }, (body) =>
      body.diagnosis?.status === fixture.status &&
      body.diagnosis?.vehicle_id === fixture.vehicle_id &&
      body.diagnosis?.session_id === fixture.session_id,
  );
  // A version conflict after a lost response can recover by opening the case again.
  if (updated) readerDialogs.set(key, updated);
  else readerDialogs.delete(key);
}

function ask(iteration) {
  if (iteration % 6 === 0 || !conversation) conversation = createDialog(fixtures[0]);
  if (!conversation) return;
  const { dialog_id, version } = conversation;
  const question = questions[(execution.vu.idInTest + iteration) % questions.length];
  conversation = request('POST', mode === 'model' ? 'model_turn' : 'search',
    `/dialogs/${dialog_id}/messages`, { version, question }, (body) => {
      const message = body.messages?.at(-1);
      const evidence = message?.evidence;
      if (mode === 'model' && message?.role === 'assistant' && message.model_status === 'timeout') return message;
      return message?.role === 'assistant' &&
        evidence?.some((source) => source.verified && source.pdf_page === 31 && source.manual.includes('236-3902150')) &&
        message;
    });
}

export default function () {
  const iteration = execution.vu.iterationInScenario;
  if (mode === 'readers') reader(iteration);
  else ask(iteration);
  sleep(0.35);
}

export function handleSummary(summary) {
  const value = (name, stat) => summary.metrics[name]?.values?.[stat] ?? null;
  const results = Object.fromEntries(monitored.map((endpoint) => [endpoint, {
    count: value(`${endpoint}_requests`, 'count') ?? 0,
    successes: value(`${endpoint}_successes`, 'count') ?? 0,
    errors: value(`${endpoint}_errors`, 'count') ?? 0,
    timeouts: value(`${endpoint}_timeouts`, 'count') ?? 0,
    p50_ms: value(`${endpoint}_elapsed_ms`, 'med'),
    p95_ms: value(`${endpoint}_elapsed_ms`, 'p(95)'),
    target_p95_ms: expectedLimits[endpoint] ?? null,
  }]));
  const report = {
    mode,
    warmup_seconds: warmupSeconds,
    measurement_seconds: measureSeconds,
    vus,
    unexpected_failure_rate: value('unexpected_failure_rate', 'rate'),
    results,
  };
  if (mode === 'model') {
    report.provider_successes = value('provider_successes', 'count') ?? 0;
    report.provider_fallbacks = value('provider_fallbacks', 'count') ?? 0;
  }
  const rendered = JSON.stringify(report, null, 2) + '\n';
  const output = { stdout: rendered };
  if (__ENV.SUMMARY_PATH) output[__ENV.SUMMARY_PATH] = rendered;
  return output;
}
