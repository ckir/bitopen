import { Cluster, Redis } from 'ioredis';
import { Kafka, Consumer } from 'kafkajs';
import { PubSub } from 'graphql-subscriptions';
import { RateLimiter } from './auth/rate-limiter';
import { JWTVerifier } from './auth/jwt';
import { UpstreamClients } from './upstream/clients';

export interface GraphQLContext {
  user?: { id: string; roles: string[] };
  redis: Redis | Cluster;
  kafka?: Kafka;
  kafkaConsumer: Consumer;
  pubsub: PubSub;
  rateLimiter: RateLimiter;
  jwtVerifier: JWTVerifier;
  upstream: UpstreamClients;
}

export async function destroyContext(context: GraphQLContext) {
  await Promise.allSettled([
    context.redis?.quit(),
    context.kafkaConsumer?.disconnect(),
  ]);
}
