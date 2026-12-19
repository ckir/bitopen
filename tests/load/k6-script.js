// k6 Load Test Script for Cryptographic Risk Platform API Gateway
// Run with: k6 run tests/load/k6-script.js -e BASE_URL=https://api.example.com -e JWT_TOKEN=xxx

import http from 'k6/http';
import { check, sleep, group } from 'k6';
import { Rate, Trend, Counter } from 'k6/metrics';
import { SharedArray } from 'k6/data';

// Configuration
const BASE_URL = __ENV.BASE_URL || 'http://localhost:8080';
const JWT_TOKEN = __ENV.JWT_TOKEN || 'test-token';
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

// GraphQL headers
const graphqlHeaders = {
  'Content-Type': 'application/json',
  'Authorization': `Bearer ${JWT_TOKEN}`,
};

// REST headers
const restHeaders = {
  'Authorization': `Bearer ${JWT_TOKEN}`,
};

// Helper: GraphQL request
function graphql(query, variables = {}) {
  const payload = JSON.stringify({ query, variables });
  const start = new Date();
  const res = http.post(`${BASE_URL}/graphql`, payload, { headers: graphqlHeaders });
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
function restGet(path) {
  const start = new Date();
  const res = http.get(`${BASE_URL}${path}`, { headers: restHeaders });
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
    'signal_latency': ['p(95)<200', 'p(99)<500'],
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
export function coreApi() {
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
    const { latency } = graphql(signalQuery, { curve });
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
    graphql(historyQuery, { curve, limit: 20 });
    
    sleep(0.1);
  });
  
  group('Portfolio Optimization', () => {
    const optimizeQuery = `
      mutation OptimizePortfolio($input: PortfolioInput!) {
        optimizePortfolio(input: $input) {
          weights { asset weight }
          portfolioBeta
          expectedReturn
          cvar95
          sharpeRatio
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
    });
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
    
    const { latency } = graphql(derivQuery, { input });
    derivativeLatency.add(latency);
    
    sleep(0.2);
  });
  
  group('Backtest Operations', () => {
    // Submit backtest
    const submitQuery = `
      mutation RunBacktest($input: BacktestInput!) {
        runBacktest(input: $input) { jobId }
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
    });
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
    
    const { latency: resultsLatency } = graphql(resultsQuery, { strategyId: strategy });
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
    });
    alertRuleLatency.add(latency);
    
    sleep(0.1);
    
    // List alert rules
    const listRulesQuery = `
      query { alertRules { ruleId name condition severity enabled } }
    `;
    graphql(listRulesQuery);
    
    sleep(0.1);
  });
  
  group('Research Factors', () => {
    // List factors
    const listFactorsQuery = `
      query { factorList { cryptanalytic market risk } }
    `;
    graphql(listFactorsQuery);
    
    sleep(0.1);
    
    // Get factor
    const factorQuery = `
      query Factor($category: String!, $name: String!, $curve: String, $symbol: String) {
        factor(category: $category, name: $name, curve: $curve, symbol: $symbol) {
          name
          values { timestamp value }
        }
      }
    `;
    
    const categories = ['cryptanalytic', 'market', 'risk'];
    const category = categories[Math.floor(Math.random() * categories.length)];
    
    let factorName, curve, symbol;
    if (category === 'cryptanalytic') {
      factorName = 'break_prob_1y';
      curve = curve;
    } else if (category === 'market') {
      factorName = 'returns';
      symbol = symbol;
    } else {
      factorName = 'crypto_beta';
      symbol = symbol;
      curve = curve;
    }
    
    const { latency } = graphql(factorQuery, { category, name: factorName, curve, symbol });
    factorLatency.add(latency);
    
    sleep(0.1);
  });
  
  group('Health Check', () => {
    const { latency } = restGet('/health');
    healthLatency.add(latency);
  });
  
  // Think time between iterations
  sleep(Math.random() * 1 + 0.5);
}

// Scenario 2: WebSocket Subscriptions
export function websocketTest() {
  // Note: k6 doesn't have native WebSocket support for GraphQL subscriptions
  // This is a placeholder for ws testing
  // Use k6-ws extension or external tool for full WS testing
  
  wsConnections.add(1);
  
  // Simulate subscription by polling (not real WS)
  group('WS Simulation', () => {
    const curve = CURVES[Math.floor(Math.random() * CURVES.length)];
    
    // Poll for signal updates (simulates subscription)
    for (let i = 0; i < 5; i++) {
      const signalQuery = `
        query LatestSignal($curve: String!) {
          latestSignal(curve: $curve) {
            signalId
            breakProb1y
            timestamp
          }
        }
      `;
      graphql(signalQuery, { curve });
      sleep(2); // Poll every 2 seconds
    }
  });
  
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
  
  console.log('Health check passed');
  return { baseUrl: BASE_URL };
}

// Teardown: Run once after all VUs finish
export function teardown(data) {
  console.log('Load test completed');
  console.log(`Total GraphQL requests: ${graphqlRequests.values.count}`);
  console.log(`Total REST requests: ${restRequests.values.count}`);
}