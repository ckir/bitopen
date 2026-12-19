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
    upstream: {
      signals: {
        getLatestSignal: jest.fn().mockResolvedValue({
          signal: {
            signalId: `sig-${Date.now()}`,
            curve: 'secp256k1',
            breakProb1y: 0.15,
            breakProb5y: 0.45,
            expectedConstant: 1.8,
            confidence: 0.85,
            evidenceIds: ['ev-1', 'ev-2'],
            modelVersion: 'v1.0',
            timestamp: new Date(),
          },
        }),
        listSignalHistory: jest.fn().mockResolvedValue({
          signals: Array.from({ length: 10 }, (_, i) => ({
            signalId: `sig-${Date.now() - i * 86400000}`,
            curve: 1,
            breakProb1y: 0.15,
            breakProb5y: 0.45,
            expectedConstant: 1.8,
            confidence: 0.85,
            evidenceIds: ['ev-1'],
            modelVersion: 'v1.0',
            timestamp: new Date(Date.now() - i * 86400000),
          })),
          nextPageToken: '',
        }),
      },
      backtest: {
        getBacktestResult: jest.fn().mockResolvedValue({
          backtestId: 'job-1',
          status: 'COMPLETED',
          metrics: {
            totalReturn: 0.25,
            annualizedReturn: 0.25,
            sharpeRatio: 1.5,
            maxDrawdown: -0.15,
            totalTrades: 42,
          },
          completedAt: new Date(),
        }),
        runBacktest: jest.fn().mockResolvedValue({ backtestId: `job-${Date.now()}`, status: 'QUEUED' }),
      },
      portfolio: {
        optimize: jest.fn().mockResolvedValue({
          positions: [
            { symbol: 'BTC', weight: 0.33, allocatedUsd: 33000 },
            { symbol: 'ETH', weight: 0.33, allocatedUsd: 33000 },
            { symbol: 'USDC', weight: 0.34, allocatedUsd: 34000 },
          ],
          expectedPortfolioReturn: 0.097,
          expectedPortfolioVolatility: 0.2,
          sharpeRatio: 0.485,
        }),
        estimateBetas: jest.fn(),
        computeHedge: jest.fn(),
      },
      pricing: {
        priceDigitalOption: jest.fn().mockResolvedValue({
          price: 140000,
          delta: 0.95,
          expectedPayoff: 150000,
        }),
        priceCatBond: jest.fn().mockResolvedValue({
          price: 950000,
          yieldToMaturity: 0.06,
          expectedLoss: 0.02,
        }),
        priceVarianceSwap: jest.fn().mockResolvedValue({
          fairStrike: 0.04,
          markToMarket: 0,
        }),
      },
      alertRules: {
        createRule: jest.fn().mockResolvedValue({
          rule: {
            ruleId: `rule-${Date.now()}`,
            name: 'test-rule',
            condition: 'breakProb1y > 0.2',
            severity: 'high',
            channels: ['slack'],
            cooldownMinutes: 60,
            enabled: true,
          },
        }),
        listRules: jest.fn(),
        getRule: jest.fn(),
        deleteRule: jest.fn(),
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