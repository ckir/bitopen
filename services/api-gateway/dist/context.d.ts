import { Redis } from 'ioredis';
import { Kafka, Consumer } from 'kafkajs';
import { PubSub } from 'graphql-subscriptions';
import { RateLimiter } from './auth/rate-limiter';
import { JWTVerifier } from './auth/jwt';
export interface GRPCClients {
    signalService: {
        getLatestSignal: (curve: string) => Promise<any>;
        getSignalHistory: (curve: string, limit: number, before?: Date) => Promise<any>;
    };
    backtestService: {
        getResults: (strategyId: string) => Promise<any>;
        runBacktest: (input: any) => Promise<any>;
    };
    portfolioService: {
        optimize: (input: any) => Promise<any>;
    };
    derivativeService: {
        price: (input: any) => Promise<any>;
    };
    alertingService: {
        createRule: (input: any) => Promise<any>;
    };
}
export interface GraphQLContext {
    user?: {
        id: string;
        roles: string[];
    };
    redis: Redis;
    kafka: Kafka;
    kafkaConsumer: Consumer;
    pubsub: PubSub;
    rateLimiter: RateLimiter;
    jwtVerifier: JWTVerifier;
    grpcClients: GRPCClients;
}
export declare function createContext(req: any): GraphQLContext;
export declare function destroyContext(context: GraphQLContext): Promise<void>;
//# sourceMappingURL=context.d.ts.map