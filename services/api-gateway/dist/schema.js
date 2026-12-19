"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.schema = void 0;
const graphql_tag_1 = require("graphql-tag");
exports.schema = (0, graphql_tag_1.gql) `
  scalar DateTime
  scalar JSONObject

  type Signal {
    signalId: ID!
    curve: String!
    breakProb1y: Float!
    breakProb5y: Float!
    expectedConstant: Float
    confidence: Float!
    evidenceIds: [ID!]!
    modelVersion: String!
    timestamp: DateTime!
  }

  type SignalConnection {
    edges: [SignalEdge!]!
    pageInfo: PageInfo!
  }

  type SignalEdge {
    node: Signal!
    cursor: String!
  }

  type PageInfo {
    hasPreviousPage: Boolean!
    startCursor: String
  }

  type PortfolioWeight {
    asset: String!
    weight: Float!
  }

  type PortfolioOutput {
    weights: [PortfolioWeight!]!
    portfolioBeta: Float!
    expectedReturn: Float!
  }

  input PortfolioInput {
    expectedReturns: JSONObject!
    covariance: [[Float!]!]!
    cryptographicBetas: JSONObject!
    maxCryptoBeta: Float!
    maxWeight: Float
    minExpectedReturn: Float
  }

  type DerivativeGreeks {
    delta: Float
    theta: Float
    rho: Float
    vega: Float
    dv01: Float
    breakBeta: Float
    duration: Float
    convexity: Float
  }

  type DerivativePrice {
    price: Float!
    greeks: DerivativeGreeks
  }

  enum DerivativeType {
    DIGITAL_OPTION
    CAT_BOND
    VARIANCE_SWAP
  }

  input DerivativeInput {
    type: DerivativeType!
    notional: Float!
    expiry: Float!
    breakProb1y: Float!
    riskFreeRate: Float!
    coupon: Float
    maturity: Float
    recoveryRate: Float
    strike: Float
    kappa: Float
    theta: Float
    sigma: Float
  }

  type BacktestResult {
    jobId: ID!
    strategyId: String!
    sharpeRatio: Float
    sortinoRatio: Float
    maxDrawdown: Float
    totalReturn: Float
    trades: Int
  }

  type Alert {
    alertId: ID!
    ruleId: String!
    severity: String!
    message: String!
    timestamp: DateTime!
  }

  type AlertRule {
    ruleId: ID!
    name: String!
    condition: String!
    severity: String!
    channels: [String!]!
    cooldownMinutes: Int!
    enabled: Boolean!
  }

  input AlertRuleInput {
    name: String!
    condition: String!
    severity: String!
    channels: [String!]!
    cooldownMinutes: Int!
  }

  type Query {
    health: String!
    latestSignal(curve: String!): Signal
    signalHistory(curve: String!, limit: Int, before: DateTime): SignalConnection!
    backtestResults(strategyId: ID!): BacktestResult
    portfolioOptimization(input: PortfolioInput!): PortfolioOutput!
    derivativePrice(input: DerivativeInput!): DerivativePrice!
  }

  type Mutation {
    createAlertRule(input: AlertRuleInput!): AlertRule!
    runBacktest(input: BacktestInput!): ID!
    optimizePortfolio(input: PortfolioInput!): PortfolioOutput!
  }

  input BacktestInput {
    strategyId: String!
    startDate: DateTime!
    endDate: DateTime!
    initialCapital: Float!
    parameters: JSONObject
  }

  type Subscription {
    signalUpdates(curve: String!): Signal!
    alertUpdates: Alert!
  }
`;
//# sourceMappingURL=schema.js.map