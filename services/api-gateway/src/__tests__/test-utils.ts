import { ApolloServer } from '@apollo/server';
import { makeExecutableSchema } from '@graphql-tools/schema';
import { schema } from '../schema';
import { createResolvers } from '../resolvers';
import { GraphQLContext } from '../context';
import { BaseContext } from '@apollo/server';

export async function createTestServer(): Promise<ApolloServer<BaseContext>> {
  const executableSchema = makeExecutableSchema({
    typeDefs: schema,
    resolvers: createResolvers(),
  });
  
  const server = new ApolloServer<BaseContext>({
    schema: executableSchema,
  });
  
  // Start the server
  await server.start();
  
  return server;
}

export async function executeQuery(
  server: ApolloServer,
  query: string,
  variables?: Record<string, any>,
  contextValue?: any
) {
  return server.executeOperation({
    query,
    variables,
  }, {
    contextValue: contextValue || createMockContext({ id: 'test-user', roles: ['admin'] }),
  });
}

export function createMockContext(
  user: { id: string; roles: string[] } | null = { id: 'test-user', roles: ['admin'] }
): GraphQLContext {
  return {
    user: user ?? undefined,
    redis: {
      multi: jest.fn().mockReturnThis(),
      zremrangebyscore: jest.fn().mockReturnThis(),
      zcard: jest.fn().mockReturnThis(),
      zadd: jest.fn().mockReturnThis(),
      expire: jest.fn().mockReturnThis(),
      exec: jest.fn().mockResolvedValue([[null, 0], [null, 0], [null, 'OK'], [null, 1]]),
      quit: jest.fn().mockResolvedValue('OK'),
    } as any,
    kafka: {
      consumer: {
        subscribe: jest.fn(),
        run: jest.fn(),
        connect: jest.fn(),
        disconnect: jest.fn(),
      },
    } as any,
    kafkaConsumer: {
      subscribe: jest.fn(),
      run: jest.fn(),
      connect: jest.fn(),
      disconnect: jest.fn(),
    } as any,
    pubsub: {
      asyncIterator: jest.fn(() => ({
        next: jest.fn().mockResolvedValue({ done: false, value: {} }),
        return: jest.fn().mockResolvedValue({ done: true }),
        [Symbol.asyncIterator]: function() { return this; }
      })),
      publish: jest.fn().mockResolvedValue(true),
    } as any,
    rateLimiter: {
      check: jest.fn().mockResolvedValue({ allowed: true, remaining: 99, resetMs: Date.now() + 60000 }),
    } as any,
    jwtVerifier: {
      verify: jest.fn(),
      generate: jest.fn(),
      extractToken: jest.fn(),
    } as any,
    grpcClients: {
      signalService: {
        getLatestSignal: jest.fn().mockResolvedValue({
          signalId: `sig-${Date.now()}`,
          curve: 'secp256k1',
          breakProb1y: 0.15,
          breakProb5y: 0.45,
          expectedConstant: 1.8,
          confidence: 0.85,
          evidenceIds: ['ev-1', 'ev-2'],
          modelVersion: 'v1.0',
          timestamp: new Date().toISOString(),
        }),
        getSignalHistory: jest.fn().mockResolvedValue({
          edges: Array.from({ length: 10 }, (_, i) => ({
            node: {
              signalId: `sig-${Date.now() - i * 86400000}`,
              curve: 'secp256k1',
              breakProb1y: 0.15 + Math.random() * 0.05,
              breakProb5y: 0.45 + Math.random() * 0.1,
              expectedConstant: 1.8,
              confidence: 0.8 + Math.random() * 0.15,
              evidenceIds: ['ev-1'],
              modelVersion: 'v1.0',
              timestamp: new Date(Date.now() - i * 86400000).toISOString(),
            },
            cursor: Buffer.from(`${i}`).toString('base64'),
          })),
          pageInfo: {
            hasPreviousPage: false,
            startCursor: Buffer.from('0').toString('base64'),
          },
        }),
      },
      backtestService: {
        getResults: jest.fn().mockResolvedValue({
          jobId: 'job-1',
          strategyId: 'test-strategy',
          sharpeRatio: 1.5,
          sortinoRatio: 2.0,
          maxDrawdown: -0.15,
          totalReturn: 0.25,
          trades: 42,
        }),
        runBacktest: jest.fn().mockResolvedValue(`job-${Date.now()}`),
      },
      portfolioService: {
        optimize: jest.fn().mockResolvedValue({
          weights: [
            { asset: 'BTC', weight: 0.33 },
            { asset: 'ETH', weight: 0.33 },
            { asset: 'USDC', weight: 0.34 },
          ],
          portfolioBeta: 0.25,
          expectedReturn: 0.097,
        }),
      },
      derivativeService: {
        price: jest.fn().mockResolvedValue({
          price: 140000,
          greeks: {
            delta: 0.95,
            theta: -140000,
            rho: -5000,
            vega: 1000,
          },
        }),
      },
      alertingService: {
        createRule: jest.fn().mockResolvedValue({
          ruleId: `rule-${Date.now()}`,
          name: 'test-rule',
          condition: 'breakProb1y > 0.2',
          severity: 'high',
          channels: ['slack'],
          cooldownMinutes: 60,
          enabled: true,
        }),
      },
    },
  };
}