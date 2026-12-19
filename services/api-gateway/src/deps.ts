import { Cluster, Redis } from 'ioredis';
import { Consumer, Kafka } from 'kafkajs';
import { PubSub } from 'graphql-subscriptions';
import { RateLimiter } from './auth/rate-limiter';
import { JWTVerifier } from './auth/jwt';
import { GRPCClients, GraphQLContext } from './context';
import { Alert, Signal } from './gen/crypto_risk/v1/events';

export interface AppDeps {
  redis: Redis | Cluster;
  pubsub: PubSub;
  kafkaConsumer: Consumer;
  rateLimiter: RateLimiter;
  jwtVerifier: JWTVerifier;
  grpcClients: GRPCClients;
}

export interface DepsFactories {
  createRedis?: (env: NodeJS.ProcessEnv) => Redis | Cluster;
  createKafkaConsumer?: (env: NodeJS.ProcessEnv) => Consumer;
  createPubSub?: () => PubSub;
  createRateLimiter?: (redis: Redis | Cluster) => RateLimiter;
  createJWTVerifier?: (env: NodeJS.ProcessEnv) => JWTVerifier;
  createGRPCClients?: () => GRPCClients;
}

function createDefaultRedis(env: NodeJS.ProcessEnv): Redis | Cluster {
  if (env.REDIS_CLUSTER_NODES) {
    return new Cluster(env.REDIS_CLUSTER_NODES.split(',').map((s) => s.trim()));
  }
  return new Redis(env.REDIS_URL || 'redis://localhost:6379');
}

function createDefaultKafkaConsumer(env: NodeJS.ProcessEnv): Consumer {
  const kafka = new Kafka({
    clientId: 'api-gateway',
    brokers: (env.KAFKA_BROKERS || 'localhost:9092').split(','),
  });
  return kafka.consumer({ groupId: 'api-gateway-subscriptions' });
}

export function createDefaultGRPCClients(): GRPCClients {
  // Mock gRPC clients - in production these would connect to actual services
  return {
    signalService: {
      getLatestSignal: async (curve: string) => ({
        signalId: `sig-${Date.now()}`,
        curve,
        breakProb1y: 0.15,
        breakProb5y: 0.45,
        expectedConstant: 1.8,
        confidence: 0.85,
        evidenceIds: ['ev-1', 'ev-2'],
        modelVersion: 'v1.0',
        timestamp: new Date().toISOString(),
      }),
      getSignalHistory: async (curve: string, limit: number, _before?: Date) => {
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
      getResults: async (strategyId: string) => ({
        jobId: `job-${strategyId}`,
        strategyId,
        sharpeRatio: 1.5,
        sortinoRatio: 2.0,
        maxDrawdown: -0.15,
        totalReturn: 0.25,
        trades: 42,
      }),
      runBacktest: async (_input: any) => `job-${Date.now()}`,
    },
    portfolioService: {
      optimize: async (input: any) => {
        const returns = Object.values(input.expectedReturns) as number[];
        const assets = Object.keys(input.expectedReturns);
        return {
          weights: assets.map((asset) => ({
            asset,
            weight: 1.0 / assets.length,
          })),
          portfolioBeta: 0.25,
          expectedReturn: returns.reduce((a, b) => a + b, 0) / returns.length,
        };
      },
    },
    derivativeService: {
      price: async (input: any) => {
        const { type, notional, expiry, breakProb1y, riskFreeRate } = input;
        let price = 0;
        const greeks: any = {};

        if (type === 'DIGITAL_OPTION') {
          price = notional * breakProb1y * Math.exp(-riskFreeRate * expiry);
          greeks.delta = notional * Math.exp(-riskFreeRate * expiry);
          greeks.theta = -price / expiry;
          greeks.rho = -notional * breakProb1y * expiry * Math.exp(-riskFreeRate * expiry);
        } else if (type === 'CAT_BOND') {
          const { coupon, maturity, recoveryRate } = input;
          const lambda = -Math.log(1 - breakProb1y);
          const survival = Math.exp(-lambda * maturity);
          const discount = Math.exp(-riskFreeRate * maturity);
          price =
            (coupon * notional * (1 - Math.exp(-(riskFreeRate + lambda) * maturity))) /
              (riskFreeRate + lambda) +
            notional * survival * discount +
            notional * recoveryRate * (1 - survival) * discount;
          greeks.dv01 = (-price * maturity) / 10000;
          greeks.breakBeta = -notional * coupon * maturity * survival;
        } else if (type === 'VARIANCE_SWAP') {
          price = notional * (0.04 - (input.strike || 0.04));
        }

        return { price, greeks };
      },
    },
    alertingService: {
      createRule: async (input: any) => ({
        ruleId: `rule-${Date.now()}`,
        ...input,
        enabled: true,
      }),
    },
  };
}

export async function startKafkaConsumer(consumer: Consumer, pubsub: PubSub): Promise<void> {
  try {
    await consumer.connect();
    await consumer.subscribe({ topic: 'signals.v1', fromBeginning: false });
    await consumer.subscribe({ topic: 'alerts.v1', fromBeginning: false });

    await consumer.run({
      eachMessage: async ({ topic, message }) => {
        if (!message.value) return;

        if (topic === 'signals.v1') {
          const decoded = Signal.decode(message.value);
          pubsub.publish('SIGNAL_UPDATE', { signalUpdates: decoded });
        } else if (topic === 'alerts.v1') {
          const decoded = Alert.decode(message.value);
          pubsub.publish('ALERT_UPDATE', { alertUpdates: decoded });
        }
      },
    });
  } catch (error) {
    console.error('Failed to start Kafka consumer:', error);
  }
}

export function createDeps(
  env: NodeJS.ProcessEnv = process.env,
  factories: DepsFactories = {}
): AppDeps {
  const redis = (factories.createRedis ?? createDefaultRedis)(env);
  const kafkaConsumer = (factories.createKafkaConsumer ?? createDefaultKafkaConsumer)(env);
  const pubsub = (factories.createPubSub ?? (() => new PubSub()))();
  const rateLimiter = (
    factories.createRateLimiter ?? ((r) => new RateLimiter(r, 100, 60000))
  )(redis);
  const jwtVerifier = (
    factories.createJWTVerifier ??
    ((e) => {
      if (!e.JWT_SECRET) {
        throw new Error('JWT_SECRET environment variable is required');
      }
      return new JWTVerifier(e.JWT_SECRET);
    })
  )(env);
  const grpcClients = (factories.createGRPCClients ?? createDefaultGRPCClients)();

  startKafkaConsumer(kafkaConsumer, pubsub);

  return {
    redis,
    pubsub,
    kafkaConsumer,
    rateLimiter,
    jwtVerifier,
    grpcClients,
  };
}

export async function closeDeps(deps: AppDeps): Promise<void> {
  await Promise.allSettled([deps.redis.quit(), deps.kafkaConsumer.disconnect()]);
}

export function buildContext(
  deps: AppDeps,
  user?: { id: string; roles: string[] }
): GraphQLContext {
  return {
    user,
    redis: deps.redis,
    kafkaConsumer: deps.kafkaConsumer,
    pubsub: deps.pubsub,
    rateLimiter: deps.rateLimiter,
    jwtVerifier: deps.jwtVerifier,
    grpcClients: deps.grpcClients,
  };
}
