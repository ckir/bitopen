import { GraphQLContext } from '../context';
import { auditMutation, requireRole } from '../auth/rbac';

export const mutationResolvers = {
  Mutation: {
    createAlertRule: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      const user = requireRole(context, ['admin']);
      auditMutation(user.id, 'createAlertRule', input);
      return context.grpcClients.alertingService.createRule(input);
    },

    runBacktest: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      const user = requireRole(context, ['researcher', 'admin']);
      auditMutation(user.id, 'runBacktest', input);
      return context.grpcClients.backtestService.runBacktest(input);
    },

    optimizePortfolio: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      const user = requireRole(context, ['researcher', 'admin']);
      auditMutation(user.id, 'optimizePortfolio', input);
      return context.grpcClients.portfolioService.optimize(input);
    },
  },
};
