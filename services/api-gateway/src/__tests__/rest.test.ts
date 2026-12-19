import http from 'http';
import { createApp } from '../index';
import { AppDeps } from '../deps';
import { JWTVerifier } from '../auth/jwt';

const SECRET = 'test-secret-key-at-least-32-bytes-long!';

function makeDeps(): AppDeps {
  const jwtVerifier = new JWTVerifier(SECRET);
  return {
    redis: {
      ping: jest.fn().mockResolvedValue('PONG'),
      quit: jest.fn().mockResolvedValue('OK'),
    } as any,
    pubsub: {} as any,
    kafkaConsumer: {
      disconnect: jest.fn().mockResolvedValue(undefined),
    } as any,
    rateLimiter: {
      check: jest.fn().mockResolvedValue({ allowed: true, remaining: 99, resetMs: Date.now() + 60000 }),
    } as any,
    jwtVerifier,
    upstream: {
      signals: {
        getLatestSignal: jest.fn().mockResolvedValue({
          signal: {
            signalId: 'sig-1',
            curve: 1,
            breakProb1y: 0.12,
            breakProb5y: 0.41,
            expectedConstant: 1.7,
            confidence: 0.9,
            evidenceIds: ['ev-1'],
            modelVersion: 'v1.0',
          },
        }),
        listSignalHistory: jest.fn().mockResolvedValue({
          signals: [
            {
              signalId: 'sig-1',
              curve: 1,
              breakProb1y: 0.12,
              breakProb5y: 0.41,
              expectedConstant: 1.7,
              confidence: 0.9,
              evidenceIds: ['ev-1'],
              modelVersion: 'v1.0',
            },
          ],
          nextPageToken: '',
        }),
      },
      portfolio: {
        optimize: jest.fn().mockResolvedValue({
          positions: [{ symbol: 'BTC', weight: 0.6 }, { symbol: 'ETH', weight: 0.4 }],
          expectedPortfolioReturn: 0.18,
        }),
        estimateBetas: jest.fn(),
        computeHedge: jest.fn(),
      },
      pricing: {
        priceDigitalOption: jest.fn().mockResolvedValue({ price: 0.42, delta: 0.31 }),
        priceCatBond: jest.fn().mockResolvedValue({ price: 98.5 }),
        priceVarianceSwap: jest.fn().mockResolvedValue({ fairStrike: 0.05 }),
      },
      backtest: {
        runBacktest: jest.fn().mockResolvedValue({ backtestId: 'bt-123' }),
        getBacktestResult: jest.fn().mockResolvedValue({
          backtestId: 'bt-123',
          status: 'COMPLETED',
          metrics: { sharpeRatio: 1.8, maxDrawdown: -0.12, totalReturn: 0.35, totalTrades: 42 },
        }),
      },
      alertRules: {
        listRules: jest.fn().mockResolvedValue({
          rules: [{ ruleId: 'rule-1', name: 'High Risk', severity: 'high', enabled: true }],
        }),
        createRule: jest.fn().mockResolvedValue({
          rule: { ruleId: 'rule-1', name: 'High Risk', severity: 'high', enabled: true },
        }),
        getRule: jest.fn().mockResolvedValue({
          rule: { ruleId: 'rule-1', name: 'High Risk', severity: 'high', enabled: true },
        }),
        deleteRule: jest.fn().mockResolvedValue({ deleted: true }),
      },
      marketData: {
        getOhlcv: jest.fn(),
        getTicks: jest.fn(),
        getLatestTick: jest.fn(),
        listSymbols: jest.fn(),
      },
    },
  };
}

describe('REST OpenAPI routes, /health, and /metrics', () => {
  let server: http.Server;
  let baseUrl: string;
  let deps: AppDeps;
  let adminToken: string;
  let researcherToken: string;
  let viewerToken: string;
  const originalFetch = global.fetch;

  beforeAll(async () => {
    deps = makeDeps();
    adminToken = deps.jwtVerifier.generate({ sub: 'admin-1', roles: ['admin'] });
    researcherToken = deps.jwtVerifier.generate({ sub: 'res-1', roles: ['researcher'] });
    viewerToken = deps.jwtVerifier.generate({ sub: 'view-1', roles: ['viewer'] });

    const created = await createApp(deps);
    server = created.httpServer;
    await new Promise<void>((resolve) => {
      server.listen(0, () => {
        const addr = server.address() as any;
        baseUrl = `http://127.0.0.1:${addr.port}`;
        resolve();
      });
    });
  });

  afterAll(async () => {
    global.fetch = originalFetch;
    await new Promise<void>((resolve) => server.close(() => resolve()));
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it('GET /health returns structured health status', async () => {
    const res = await originalFetch(`${baseUrl}/health`);
    expect(res.status).toBe(200);
    const body = (await res.json()) as any;
    expect(body.status).toBe('healthy');
    expect(body.checks.redis.status).toBe('healthy');
    expect(body.checks.kafka.status).toBe('healthy');
  });

  it('GET /metrics returns Prometheus text format', async () => {
    const res = await originalFetch(`${baseUrl}/metrics`);
    expect(res.status).toBe(200);
    expect(res.headers.get('content-type')).toContain('text/plain');
    const text = await res.text();
    expect(text).toContain('process_uptime_seconds');
    expect(text).toContain('process_resident_memory_bytes');
  });

  it('returns 401 without a token on protected REST routes', async () => {
    const res = await originalFetch(`${baseUrl}/signals/latest?curve=secp256k1`);
    expect(res.status).toBe(401);
  });

  it('returns 403 when viewer calls researcher/admin endpoints', async () => {
    const res = await originalFetch(`${baseUrl}/portfolio/optimize`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${viewerToken}`,
      },
      body: JSON.stringify({ expectedReturns: { BTC: 0.2 } }),
    });
    expect(res.status).toBe(403);
  });

  it('GET /signals/history rejects limit > 1000 with 400', async () => {
    const res = await originalFetch(`${baseUrl}/signals/history?curve=secp256k1&limit=1001`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    });
    expect(res.status).toBe(400);
  });

  it('GET /signals/latest and GET /signals/history return valid responses', async () => {
    const latest = await originalFetch(`${baseUrl}/signals/latest?curve=secp256k1`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    });
    expect(latest.status).toBe(200);
    const latestBody = (await latest.json()) as any;
    expect(latestBody.signalId).toBe('sig-1');

    const history = await originalFetch(`${baseUrl}/signals/history?curve=secp256k1&limit=10`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    });
    expect(history.status).toBe(200);
    const historyBody = (await history.json()) as any;
    expect(Array.isArray(historyBody)).toBe(true);
    expect(historyBody[0].signalId).toBe('sig-1');
  });

  it('POST /portfolio/optimize and POST /derivatives/price return valid responses', async () => {
    const opt = await originalFetch(`${baseUrl}/portfolio/optimize`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${researcherToken}`,
      },
      body: JSON.stringify({ expectedReturns: { BTC: 0.2, ETH: 0.15 } }),
    });
    expect(opt.status).toBe(200);
    const optBody = (await opt.json()) as any;
    expect(optBody.weights).toHaveLength(2);

    const price = await originalFetch(`${baseUrl}/derivatives/price`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${researcherToken}`,
      },
      body: JSON.stringify({ instrumentType: 'digital_option', curve: 'secp256k1', notional: 100 }),
    });
    expect(price.status).toBe(200);
    const priceBody = (await price.json()) as any;
    expect(priceBody.price).toBe(0.42);
  });

  it('POST /backtests/run and GET /backtests/results/:jobId return valid responses', async () => {
    const run = await originalFetch(`${baseUrl}/backtests/run`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${researcherToken}`,
      },
      body: JSON.stringify({ strategyId: 'strat-1', initialCapital: 100000 }),
    });
    expect(run.status).toBe(202);
    const runBody = (await run.json()) as any;
    expect(runBody.jobId).toBe('bt-123');

    const res = await originalFetch(`${baseUrl}/backtests/results/bt-123`, {
      headers: { Authorization: `Bearer ${researcherToken}` },
    });
    expect(res.status).toBe(200);
    const resBody = (await res.json()) as any;
    expect(resBody.sharpeRatio).toBe(1.8);
  });

  it('Alert rules CRUD routes work with proper RBAC', async () => {
    const create = await originalFetch(`${baseUrl}/alerts/rules`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${adminToken}`,
      },
      body: JSON.stringify({ name: 'High Risk', severity: 'high' }),
    });
    expect(create.status).toBe(201);

    const list = await originalFetch(`${baseUrl}/alerts/rules`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    });
    expect(list.status).toBe(200);
    const listBody = (await list.json()) as any;
    expect(listBody[0].ruleId).toBe('rule-1');

    const get = await originalFetch(`${baseUrl}/alerts/rules/rule-1`, {
      headers: { Authorization: `Bearer ${viewerToken}` },
    });
    expect(get.status).toBe(200);

    const del = await originalFetch(`${baseUrl}/alerts/rules/rule-1`, {
      method: 'DELETE',
      headers: { Authorization: `Bearer ${adminToken}` },
    });
    expect(del.status).toBe(204);
  });

  it('Research proxy routes forward to RESEARCH_API_URL', async () => {
    global.fetch = jest.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/factors')) {
        return new Response(JSON.stringify({ cryptanalytic: ['break_prob'] }), { status: 200 });
      }
      if (url.includes('/factors/cryptanalytic/break_prob')) {
        return new Response(JSON.stringify({ name: 'break_prob', values: [0.1] }), { status: 200 });
      }
      if (url.endsWith('/models') && init?.method === 'GET') {
        return new Response(JSON.stringify([{ name: 'model-1', version: '1' }]), { status: 200 });
      }
      if (url.endsWith('/models') && init?.method === 'POST') {
        return new Response(JSON.stringify({ name: 'model-1', version: '1' }), { status: 201 });
      }
      return new Response('Not found', { status: 404 });
    }) as any;

    const factors = await originalFetch(`${baseUrl}/research/factors`, {
      headers: { Authorization: `Bearer ${researcherToken}` },
    });
    expect(factors.status).toBe(200);

    const factor = await originalFetch(`${baseUrl}/research/factors/cryptanalytic/break_prob`, {
      headers: { Authorization: `Bearer ${researcherToken}` },
    });
    expect(factor.status).toBe(200);

    const models = await originalFetch(`${baseUrl}/research/models`, {
      headers: { Authorization: `Bearer ${researcherToken}` },
    });
    expect(models.status).toBe(200);

    const reg = await originalFetch(`${baseUrl}/research/models`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${researcherToken}`,
      },
      body: JSON.stringify({ name: 'model-1', modelData: 'AQID' }),
    });
    expect(reg.status).toBe(201);
  });
});
