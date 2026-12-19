import { GraphQLContext } from '../context';

export const queryResolvers = {
  Query: {
    health: () => 'ok',

    latestSignal: async (
      _: any,
      { curve }: { curve: string },
      context: GraphQLContext
    ) => {
      // Rate limiting
      const rateLimit = await context.rateLimiter.check(`signal:${curve}`);
      if (!rateLimit.allowed) {
        throw new Error('Rate limit exceeded');
      }

      return context.grpcClients.signalService.getLatestSignal(curve);
    },

    signalHistory: async (
      _: any,
      { curve, limit = 50, before }: { curve: string; limit?: number; before?: Date },
      context: GraphQLContext
    ) => {
      const rateLimit = await context.rateLimiter.check(`signal_history:${curve}`);
      if (!rateLimit.allowed) {
        throw new Error('Rate limit exceeded');
      }

      return context.grpcClients.signalService.getSignalHistory(curve, limit, before);
    },

    backtestResults: async (
      _: any,
      { strategyId }: { strategyId: string },
      context: GraphQLContext
    ) => {
      return context.grpcClients.backtestService.getResults(strategyId);
    },

    portfolioOptimization: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      return context.grpcClients.portfolioService.optimize(input);
    },

    derivativePrice: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      return context.grpcClients.derivativeService.price(input);
    },
  },
};