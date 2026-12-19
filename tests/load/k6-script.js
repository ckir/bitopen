// k6 Load Test Script for Cryptographic Risk Platform API Gateway
// Run with: k6 run tests/load/k6-script.js -e BASE_URL=https://api.example.com -e JWT_TOKEN=xxx

import http from 'k6/http';
import ws from 'k6/ws';
import crypto from 'k6/crypto';
import encoding from 'k6/encoding';
import { check, sleep, group } from 'k6';
import { Rate, Trend, Counter } from 'k6/metrics';

// Configuration
const BASE_URL = __ENV.BASE_URL || 'http://localhost:8080';
const WS_URL = __ENV.WS_URL || BASE_URL.replace(/^http/, 'ws') + '/graphql';
const JWT_TOKEN = __ENV.JWT_TOKEN || '';
const JWT_SECRET = __ENV.JWT_SECRET || 'dev-secret-change-me';
const VUS = parseInt(__ENV.VUS) || 100;
const DURATION = __ENV.DURATION || '5m';
const RAMP_UP = __ENV.RAMP_UP || '30s';
const RAMP_DOWN = __ENV.RAMP_DOWN || '30s';

// Custom metrics
const graphqlErrors = new Rate('graphql_errors');
const restErrors = new Rate('rest_errors');
const wsErrors = new Rate('ws_errors');
const signalLatency = new Trend('signal_latency');
const portfolioLatency = new Trend('portfolio_latency');
const derivativeLatency = new Trend('derivative_latency');
const backtestSubmitLatency = new Trend('backtest_submit_latency');
const backtestResultsLatency = new Trend('backtest_results_latency');
const alertRuleLatency = new Trend('alert_rule_latency');
const factorLatency = new Trend('factor_latency');
const healthLatency = new Trend('health_latency');

const graphqlRequests = new Counter('graphql_requests_total');
const restRequests = new Counter('rest_requests_total');
const wsConnections = new Counter('ws_connections_total');

// Test data
const CURVES = ['secp256k1', 'P-256'];
const SYMBOLS = ['BTC-USD', 'ETH-USD', 'QRL-USD', 'SOL-USD', 'AVAX-USD'];
const STRATEGIES = ['EventDrivenMomentum', 'MigrationArbitrage', 'TailHedging'];

// Helper: Mint HS256 JWT
function mintHs256Jwt(secret, payload) {
  const header = encoding.b64encode(JSON.stringify({ alg: 'HS256', typ: 'JWT' }), 'rawurl');
  const body = encoding.b64encode(JSON.stringify(payload), 'rawurl');
  const signingInput = `${header}.${body}`;
  const sig = crypto.hmac('sha256', secret, signingInput, 'base64rawurl');
  return `${signingInput}.${sig}`;
}

// Helper: GraphQL request
function graphql(query, variables = {}, token = JWT_TOKEN) {
  const payload = JSON.stringify({ query, variables });
  const headers = {
    'Content-Type': 'application/json',
    'Authorization': `Bearer ${token}`,
  };
  const start = new Date();
  const res = http.post(`${BASE_URL}/graphql`, payload, { headers });
  const latency = new Date() - start;
  
  graphqlRequests.add(1);
  
  const success = check(res, {
    'status 200': (r) => r.status === 200,
    'no GraphQL errors': (r) => {
      try {
        const body = JSON.parse(r.body);
        return !body.errors;
      } catch {
        return false;
      }
    },
    'has data': (r) => {
      try {
        const body = JSON.parse(r.body);
        return body.data !== null && body.data !== undefined;
      } catch {
        return false;
      }
    },
  });
  
  graphqlErrors.add(!success);
  return { res, latency, success };
}

// Helper: REST request
function restGet(path, token = JWT_TOKEN) {
  const headers = {
    'Authorization': `Bearer ${token}`,
  };
  const start = new Date();
  const res = http.get(`${BASE_URL}${path}`, { headers });
  const latency = new Date() - start;
  
  restRequests.add(1);
  
  const success = check(res, {
    'status 200': (r) => r.status === 200,
  });
  
  restErrors.add(!success);
  return { res, latency, success };
}

// Test scenarios
export const options = {
  scenarios: {
    // Core API load: mixed GraphQL queries
    core_api: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: RAMP_UP, target: VUS },
        { duration: DURATION, target: VUS },
        { duration: RAMP_DOWN, target: 0 },
      ],
      exec: 'coreApi',
      tags: { scenario: 'core_api' },
    },
    // WebSocket subscriptions
    websocket: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: RAMP_UP, target: VUS / 10 }, // Fewer WS connections
        { duration: DURATION, target: VUS / 10 },
        { duration: RAMP_DOWN, target: 0 },
      ],
      exec: 'websocketTest',
      tags: { scenario: 'websocket' },
    },
    // Spike test
    spike: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '10s', target: VUS * 3 }, // 3x spike
        { duration: '30s', target: VUS * 3 },
        { duration: '10s', target: 0 },
      ],
      exec: 'coreApi',
      tags: { scenario: 'spike' },
      startTime: '2m', // Start after warmup
    },
  },
  thresholds: {
    // Latency thresholds (ms)
    'signal_latency': ['p(95)<100', 'p(99)<500'],
    'portfolio_latency': ['p(95)<500', 'p(99)<1000'],
    'derivative_latency': ['p(95)<1000', 'p(99)<2000'],
    'backtest_submit_latency': ['p(95)<2000', 'p(99)<5000'],
    'backtest_results_latency': ['p(95)<500', 'p(99)<1000'],
    'alert_rule_latency': ['p(95)<200', 'p(99)<500'],
    'factor_latency': ['p(95)<300', 'p(99)<600'],
    'health_latency': ['p(95)<50', 'p(99)<100'],
    
    // Error rate thresholds
    'graphql_errors': ['rate<0.01'], // <1% error rate
    'rest_errors': ['rate<0.01'],
    'ws_errors': ['rate<0.05'], // WS can have more errors
    
    // HTTP checks
    'checks': ['rate>0.99'], // 99% checks pass
  },
};

// Scenario 1: Core API load
export function coreApi(data) {
  const token = (data && data.token) || JWT_TOKEN;
  const curve = CURVES[Math.floor(Math.random() * CURVES.length)];
  const symbol = SYMBOLS[Math.floor(Math.random() * SYMBOLS.length)];
  const strategy = STRATEGIES[Math.floor(Math.random() * STRATEGIES.length)];
  
  group('Signal Queries', () => {
    // Latest signal
    const signalQuery = `
      query LatestSignal($curve: String!) {
        latestSignal(curve: $curve) {
          signalId
          curve
          breakProb1y
          breakProb5y
          expectedConstant
          confidence
          evidenceIds
          modelVersion
          timestamp
        }
      }
    `;
    const { latency } = graphql(signalQuery, { curve }, token);
    signalLatency.add(latency);
    
    sleep(0.1);
    
    // Signal history
    const historyQuery = `
      query SignalHistory($curve: String!, $limit: Int) {
        signalHistory(curve: $curve, limit: $limit) {
          edges {
            node {
              signalId
              breakProb1y
              confidence
              timestamp
            }
            cursor
          }
          pageInfo {
            hasPreviousPage
            startCursor
          }
        }
      }
    `;
    graphql(historyQuery, { curve, limit: 20 }, token);
    
    sleep(0.1);
  });
  
  group('Portfolio Optimization', () => {
    const optimizeQuery = `
      mutation OptimizePortfolio($input: PortfolioInput!) {
        optimizePortfolio(input: $input) {
          weights { asset weight }
          portfolioBeta
          expectedReturn
        }
      }
    `;
    
    const assets = SYMBOLS.slice(0, 4);
    const expectedReturns = {};
    const covariance = [];
    const cryptographicBetas = {};
    
    assets.forEach((asset, i) => {
      expectedReturns[asset] = 0.10 + Math.random() * 0.10;
      cryptographicBetas[asset] = 0.5 + Math.random() * 1.5;
      const row = [];
      assets.forEach((_, j) => {
        row.push(i === j ? 0.04 + Math.random() * 0.02 : 0.01 + Math.random() * 0.02);
      });
      covariance.push(row);
    });
    
    const { latency } = graphql(optimizeQuery, {
      input: {
        expectedReturns,
        covariance,
        cryptographicBetas,
        maxCryptoBeta: 0.3,
        maxWeight: 0.4,
      },
    }, token);
    portfolioLatency.add(latency);
    
    sleep(0.2);
  });
  
  group('Derivative Pricing', () => {
    const derivTypes = ['DIGITAL_OPTION', 'CAT_BOND', 'VARIANCE_SWAP'];
    const type = derivTypes[Math.floor(Math.random() * derivTypes.length)];
    
    let input = {
      type,
      notional: 1000000,
      expiry: 1.0,
      breakProb1y: 0.15,
      riskFreeRate: 0.05,
    };
    
    if (type === 'CAT_BOND') {
      input = { ...input, coupon: 0.08, maturity: 3.0, recoveryRate: 0.4 };
    } else if (type === 'VARIANCE_SWAP') {
      input = { ...input, strike: 0.04, kappa: 2.0, theta: 0.1, sigma: 0.3 };
    }
    
    const derivQuery = `
      query DerivativePrice($input: DerivativeInput!) {
        derivativePrice(input: $input) {
          price
          greeks { delta theta rho vega breakBeta }
        }
      }
    `;
    
    const { latency } = graphql(derivQuery, { input }, token);
    derivativeLatency.add(latency);
    
    sleep(0.2);
  });
  
  group('Backtest Operations', () => {
    // Submit backtest
    const submitQuery = `
      mutation RunBacktest($input: BacktestInput!) {
        runBacktest(input: $input)
      }
    `;
    
    const { latency: submitLatency } = graphql(submitQuery, {
      input: {
        strategyId: strategy,
        startDate: '2026-01-01T00:00:00Z',
        endDate: '2026-03-31T23:59:59Z',
        initialCapital: 1000000,
        parameters: {},
      },
    }, token);
    backtestSubmitLatency.add(submitLatency);
    
    sleep(0.5);
    
    // Get backtest results (may return pending)
    const resultsQuery = `
      query BacktestResults($strategyId: ID!) {
        backtestResults(strategyId: $strategyId) {
          jobId
          strategyId
          sharpeRatio
          maxDrawdown
          totalReturn
          trades
        }
      }
    `;
    
    const { latency: resultsLatency } = graphql(resultsQuery, { strategyId: strategy }, token);
    backtestResultsLatency.add(resultsLatency);
    
    sleep(0.2);
  });
  
  group('Alert Rules', () => {
    // Create alert rule
    const createRuleQuery = `
      mutation CreateAlertRule($input: AlertRuleInput!) {
        createAlertRule(input: $input) { ruleId }
      }
    `;
    
    const ruleName = `LoadTest-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
    const { latency } = graphql(createRuleQuery, {
      input: {
        name: ruleName,
        condition: 'breakProb1y > 0.2 AND confidence > 0.7',
        severity: 'high',
        channels: ['webhook'],
        cooldownMinutes: 60,
      },
    }, token);
    alertRuleLatency.add(latency);
    
    sleep(0.1);
    
    // List alert rules via REST
    restGet('/alerts/rules', token);
    
    sleep(0.1);
  });
  
  group('Research Factors', () => {
    // List factors via REST
    restGet('/research/factors', token);
    
    sleep(0.1);
    
    // Get factor via REST
    const categories = ['cryptanalytic', 'market', 'risk'];
    const category = categories[Math.floor(Math.random() * categories.length)];
    
    let factorName, targetCurve, targetSymbol;
    if (category === 'cryptanalytic') {
      factorName = 'break_prob_1y';
      targetCurve = curve;
    } else if (category === 'market') {
      factorName = 'returns';
      targetSymbol = symbol;
    } else {
      factorName = 'crypto_beta';
      targetSymbol = symbol;
      targetCurve = curve;
    }
    
    const params = [`category=${encodeURIComponent(category)}`, `name=${encodeURIComponent(factorName)}`];
    if (targetCurve) params.push(`curve=${encodeURIComponent(targetCurve)}`);
    if (targetSymbol) params.push(`symbol=${encodeURIComponent(targetSymbol)}`);
    const { latency } = restGet(`/research/factors?${params.join('&')}`, token);
    factorLatency.add(latency);
    
    sleep(0.1);
  });
  
  group('Health Check', () => {
    const { latency } = restGet('/health', token);
    healthLatency.add(latency);
  });
  
  // Think time between iterations
  sleep(Math.random() * 1 + 0.5);
}

// Scenario 2: WebSocket Subscriptions (graphql-transport-ws)
export function websocketTest(data) {
  const token = (data && data.token) || JWT_TOKEN;
  const curve = CURVES[Math.floor(Math.random() * CURVES.length)];
  wsConnections.add(1);

  const res = ws.connect(
    WS_URL,
    {
      headers: {
        'Sec-WebSocket-Protocol': 'graphql-transport-ws',
        'Authorization': `Bearer ${token}`,
      },
    },
    (socket) => {
      let subscribed = false;

      socket.on('open', () => {
        socket.send(JSON.stringify({
          type: 'connection_init',
          payload: { Authorization: `Bearer ${token}` },
        }));
      });

      socket.on('message', (raw) => {
        let msg;
        try {
          msg = JSON.parse(raw);
        } catch {
          wsErrors.add(1);
          return;
        }

        if (msg.type === 'connection_ack' && !subscribed) {
          subscribed = true;
          socket.send(JSON.stringify({
            id: '1',
            type: 'subscribe',
            payload: {
              query: `subscription SignalUpdates($curve: String!) {
                signalUpdates(curve: $curve) {
                  signalId
                  breakProb1y
                  timestamp
                }
              }`,
              variables: { curve },
            },
          }));
        } else if (msg.type === 'error') {
          wsErrors.add(1);
        }
      });

      socket.on('error', () => {
        wsErrors.add(1);
      });

      socket.setTimeout(() => {
        socket.close();
      }, 10000);
    }
  );

  const ok = check(res, { 'ws status 101': (r) => r && r.status === 101 });
  if (!ok) {
    wsErrors.add(1);
  }

  sleep(5);
}

// Setup: Run once before all VUs start
export function setup() {
  console.log(`Starting load test against ${BASE_URL}`);
  console.log(`VUs: ${VUS}, Duration: ${DURATION}`);

  // Verify API is reachable
  const res = http.get(`${BASE_URL}/health`);
  if (res.status !== 200) {
    throw new Error(`Health check failed: ${res.status}`);
  }

  const now = Math.floor(Date.now() / 1000);
  const token = JWT_TOKEN || mintHs256Jwt(JWT_SECRET, {
    sub: 'k6-load-test',
    role: 'admin',
    iat: now,
    exp: now + 3600,
  });

  console.log('Health check passed');
  return { baseUrl: BASE_URL, token };
}

// Summary: Run once after all VUs finish
export function handleSummary(data) {
  const gqlCount = data.metrics.graphql_requests_total
    ? data.metrics.graphql_requests_total.values.count
    : 0;
  const restCount = data.metrics.rest_requests_total
    ? data.metrics.rest_requests_total.values.count
    : 0;
  console.log('Load test completed');
  console.log(`Total GraphQL requests: ${gqlCount}`);
  console.log(`Total REST requests: ${restCount}`);
  return {
    stdout: JSON.stringify(data, null, 2),
  };
}