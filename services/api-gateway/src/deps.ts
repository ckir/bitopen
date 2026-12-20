import { Cluster, Redis } from 'ioredis';
import { Consumer, Kafka } from 'kafkajs';
import { PubSub } from 'graphql-subscriptions';
import { RateLimiter } from './auth/rate-limiter';
import { JWTVerifier } from './auth/jwt';
import { GraphQLContext } from './context';
import { createUpstreamClients, UpstreamClients } from './upstream/clients';
import { Alert, Signal } from './gen/crypto_risk/v1/events';
import { Curve } from './gen/crypto_risk/v1/common';

function fromProtoCurve(curve: Curve): string {
  switch (curve) {
    case Curve.CURVE_SECP256K1:
      return 'secp256k1';
    case Curve.CURVE_P256:
      return 'P-256';
    case Curve.CURVE_P384:
      return 'P-384';
    case Curve.CURVE_P521:
      return 'P-521';
    case Curve.CURVE_ED25519:
      return 'Ed25519';
    case Curve.CURVE_ED448:
      return 'Ed448';
    default:
      return 'unknown';
  }
}

export interface AppDeps {
  redis: Redis | Cluster;
  pubsub: PubSub;
  kafkaConsumer: Consumer;
  rateLimiter: RateLimiter;
  jwtVerifier: JWTVerifier;
  upstream: UpstreamClients;
}

export interface DepsFactories {
  createRedis?: (env: NodeJS.ProcessEnv) => Redis | Cluster;
  createKafkaConsumer?: (env: NodeJS.ProcessEnv) => Consumer;
  createPubSub?: () => PubSub;
  createRateLimiter?: (redis: Redis | Cluster) => RateLimiter;
  createJWTVerifier?: (env: NodeJS.ProcessEnv) => JWTVerifier;
  createUpstreamClients?: (env: NodeJS.ProcessEnv) => UpstreamClients;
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
          pubsub.publish('SIGNAL_UPDATE', {
            signalUpdates: {
              signalId: decoded.signalId,
              curve: fromProtoCurve(decoded.curve),
              breakProb1y: decoded.breakProb1y,
              breakProb5y: decoded.breakProb5y,
              expectedConstant: decoded.expectedConstant,
              confidence: decoded.confidence,
              evidenceIds: decoded.evidenceIds,
              modelVersion: decoded.modelVersion,
              timestamp: decoded.timestamp
                ? decoded.timestamp.toISOString()
                : new Date().toISOString(),
            },
          });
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
  const upstream = (factories.createUpstreamClients ?? createUpstreamClients)(env);

  startKafkaConsumer(kafkaConsumer, pubsub);

  return {
    redis,
    pubsub,
    kafkaConsumer,
    rateLimiter,
    jwtVerifier,
    upstream,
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
    upstream: deps.upstream,
  };
}
