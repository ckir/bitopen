import { GraphQLError } from 'graphql';
import { z } from 'zod';
import { GraphQLContext } from '../context';
import { requireAuth, requireRole } from '../auth/rbac';

const signalHistoryLimitSchema = z.number().int().min(1).max(1000);

export const queryResolvers = {
  Query: {
    health: () => 'ok',

    latestSignal: async (
      _: any,
      { curve }: { curve: string },
      context: GraphQLContext
    ) => {
      const user = requireAuth(context);
      const rateLimit = await context.rateLimiter.check(`ratelimit:signal:${user.id}`);
      if (!rateLimit.allowed) {
        throw new GraphQLError('Rate limit exceeded', {
          extensions: { code: 'RATE_LIMITED' },
        });
      }

      return context.grpcClients.signalService.getLatestSignal(curve);
    },

    signalHistory: async (
      _: any,
      { curve, limit = 50, before }: { curve: string; limit?: number; before?: Date },
      context: GraphQLContext
    ) => {
      const user = requireAuth(context);
      const parsedLimit = signalHistoryLimitSchema.safeParse(limit);
      if (!parsedLimit.success) {
        throw new GraphQLError('limit must be an integer between 1 and 1000', {
          extensions: { code: 'BAD_USER_INPUT' },
        });
      }

      const rateLimit = await context.rateLimiter.check(`ratelimit:signal_history:${user.id}`);
      if (!rateLimit.allowed) {
        throw new GraphQLError('Rate limit exceeded', {
          extensions: { code: 'RATE_LIMITED' },
        });
      }

      return context.grpcClients.signalService.getSignalHistory(curve, parsedLimit.data, before);
    },

    backtestResults: async (
      _: any,
      { strategyId }: { strategyId: string },
      context: GraphQLContext
    ) => {
      requireRole(context, ['researcher', 'admin']);
      return context.grpcClients.backtestService.getResults(strategyId);
    },

    derivativePrice: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      requireRole(context, ['researcher', 'admin']);
      return context.grpcClients.derivativeService.price(input);
    },
  },
};
