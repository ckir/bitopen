import { GraphQLContext } from '../context';

export const mutationResolvers = {
  Mutation: {
    createAlertRule: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      // Require authentication
      if (!context.user) {
        throw new Error('Authentication required');
      }

      return context.grpcClients.alertingService.createRule(input);
    },

    runBacktest: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      if (!context.user) {
        throw new Error('Authentication required');
      }

      return context.grpcClients.backtestService.runBacktest(input);
    },

    optimizePortfolio: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      if (!context.user) {
        throw new Error('Authentication required');
      }

      return context.grpcClients.portfolioService.optimize(input);
    },
  },
};