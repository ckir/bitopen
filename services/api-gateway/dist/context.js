"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.createContext = createContext;
exports.destroyContext = destroyContext;
const ioredis_1 = require("ioredis");
const kafkajs_1 = require("kafkajs");
const graphql_subscriptions_1 = require("graphql-subscriptions");
const rate_limiter_1 = require("./auth/rate-limiter");
const jwt_1 = require("./auth/jwt");
function createContext(req) {
    const redis = new ioredis_1.Redis(process.env.REDIS_URL || 'redis://localhost:6379');
    const kafka = new kafkajs_1.Kafka({
        clientId: 'api-gateway',
        brokers: (process.env.KAFKA_BROKERS || 'localhost:9092').split(','),
    });
    const consumer = kafka.consumer({ groupId: 'api-gateway-subscriptions' });
    const pubsub = new graphql_subscriptions_1.PubSub();
    const rateLimiter = new rate_limiter_1.RateLimiter(redis, 100, 60000); // 100 req/min
    const jwtVerifier = new jwt_1.JWTVerifier(process.env.JWT_SECRET || 'secret');
    // Mock gRPC clients - in production these would connect to actual services
    const grpcClients = {
        signalService: {
            getLatestSignal: async (curve) => {
                // Mock implementation
                return {
                    signalId: `sig-${Date.now()}`,
                    curve,
                    breakProb1y: 0.15,
                    breakProb5y: 0.45,
                    expectedConstant: 1.8,
                    confidence: 0.85,
                    evidenceIds: ['ev-1', 'ev-2'],
                    modelVersion: 'v1.0',
                    timestamp: new Date().toISOString(),
                };
            },
            getSignalHistory: async (curve, limit, before) => {
                const signals = [];
                for (let i = 0; i < limit; i++) {
                    signals.push({
                        signalId: `sig-${Date.now() - i * 86400000}`,
                        curve,
                        breakProb1y: 0.15 + Math.random() * 0.05,
                        breakProb5y: 0.45 + Math.random() * 0.1,
                        expectedConstant: 1.8,
                        confidence: 0.8 + Math.random() * 0.15,
                        evidenceIds: ['ev-1'],
                        modelVersion: 'v1.0',
                        timestamp: new Date(Date.now() - i * 86400000).toISOString(),
                    });
                }
                return {
                    edges: signals.map((s, i) => ({
                        node: s,
                        cursor: Buffer.from(`${i}`).toString('base64'),
                    })),
                    pageInfo: {
                        hasPreviousPage: limit > 10,
                        startCursor: signals.length > 0 ? Buffer.from('0').toString('base64') : null,
                    },
                };
            },
        },
        backtestService: {
            getResults: async (strategyId) => ({
                jobId: `job-${strategyId}`,
                strategyId,
                sharpeRatio: 1.5,
                sortinoRatio: 2.0,
                maxDrawdown: -0.15,
                totalReturn: 0.25,
                trades: 42,
            }),
            runBacktest: async (input) => `job-${Date.now()}`,
        },
        portfolioService: {
            optimize: async (input) => {
                const returns = Object.values(input.expectedReturns);
                const assets = Object.keys(input.expectedReturns);
                return {
                    weights: assets.map(asset => ({
                        asset,
                        weight: 1.0 / assets.length,
                    })),
                    portfolioBeta: 0.25,
                    expectedReturn: returns.reduce((a, b) => a + b, 0) / returns.length,
                };
            },
        },
        derivativeService: {
            price: async (input) => {
                const { type, notional, expiry, breakProb1y, riskFreeRate } = input;
                let price = 0;
                const greeks = {};
                if (type === 'DIGITAL_OPTION') {
                    price = notional * breakProb1y * Math.exp(-riskFreeRate * expiry);
                    greeks.delta = notional * Math.exp(-riskFreeRate * expiry);
                    greeks.theta = -price / expiry;
                    greeks.rho = -notional * breakProb1y * expiry * Math.exp(-riskFreeRate * expiry);
                }
                else if (type === 'CAT_BOND') {
                    const { coupon, maturity, recoveryRate } = input;
                    const lambda = -Math.log(1 - breakProb1y);
                    const survival = Math.exp(-lambda * maturity);
                    const discount = Math.exp(-riskFreeRate * maturity);
                    price = coupon * notional * (1 - Math.exp(-(riskFreeRate + lambda) * maturity)) / (riskFreeRate + lambda)
                        + notional * survival * discount
                        + notional * recoveryRate * (1 - survival) * discount;
                    greeks.dv01 = -price * maturity / 10000;
                    greeks.breakBeta = -notional * coupon * maturity * survival;
                }
                else if (type === 'VARIANCE_SWAP') {
                    price = notional * (0.04 - (input.strike || 0.04));
                }
                return { price, greeks };
            },
        },
        alertingService: {
            createRule: async (input) => ({
                ruleId: `rule-${Date.now()}`,
                ...input,
                enabled: true,
            }),
        },
    };
    // Start Kafka consumer for subscriptions
    startKafkaConsumer(consumer, pubsub);
    return {
        user: req.user,
        redis,
        kafka,
        kafkaConsumer: consumer,
        pubsub,
        rateLimiter,
        jwtVerifier,
        grpcClients,
    };
}
async function startKafkaConsumer(consumer, pubsub) {
    try {
        await consumer.connect();
        await consumer.subscribe({ topic: 'signals.v1', fromBeginning: false });
        await consumer.subscribe({ topic: 'alerts.v1', fromBeginning: false });
        await consumer.run({
            eachMessage: async ({ topic, message }) => {
                if (!message.value)
                    return;
                const data = JSON.parse(message.value.toString());
                if (topic === 'signals.v1') {
                    pubsub.publish('SIGNAL_UPDATE', { signalUpdates: data });
                }
                else if (topic === 'alerts.v1') {
                    pubsub.publish('ALERT_UPDATE', { alertUpdates: data });
                }
            },
        });
    }
    catch (error) {
        console.error('Failed to start Kafka consumer:', error);
    }
}
async function destroyContext(context) {
    await context.redis.quit();
    await context.kafkaConsumer.disconnect();
}
//# sourceMappingURL=context.js.map