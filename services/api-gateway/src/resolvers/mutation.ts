import { GraphQLContext } from '../context';
import { auditMutation, requireRole } from '../auth/rbac';
import { Curve } from '../gen/crypto_risk/v1/common';

export const mutationResolvers = {
  Mutation: {
    createAlertRule: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      const user = requireRole(context, ['admin']);
      auditMutation(user.id, 'createAlertRule', input);
      const res = await context.upstream.alertRules.createRule({
        name: input.name,
        curve: Curve.CURVE_SECP256K1,
        threshold1y: 0,
        threshold5y: 0,
        severity: input.severity,
        enabled: true,
      });
      return {
        ruleId: res.rule?.ruleId ?? '',
        name: res.rule?.name ?? input.name,
        condition: input.condition ?? '',
        severity: res.rule?.severity ?? input.severity,
        channels: input.channels ?? [],
        cooldownMinutes: input.cooldownMinutes ?? 0,
        enabled: res.rule?.enabled ?? true,
      };
    },

    runBacktest: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      const user = requireRole(context, ['researcher', 'admin']);
      auditMutation(user.id, 'runBacktest', input);
      const parameters: { [key: string]: string } = {};
      if (input.parameters && typeof input.parameters === 'object') {
        for (const [k, v] of Object.entries(input.parameters)) {
          parameters[k] = String(v);
        }
      }
      const res = await context.upstream.backtest.runBacktest({
        curve: Curve.CURVE_SECP256K1,
        symbols: [],
        startTime: input.startDate ? new Date(input.startDate) : undefined,
        endTime: input.endDate ? new Date(input.endDate) : undefined,
        initialCapital: input.initialCapital,
        strategyName: input.strategyId,
        parameters,
      });
      return res.backtestId;
    },

    optimizePortfolio: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      const user = requireRole(context, ['researcher', 'admin']);
      auditMutation(user.id, 'optimizePortfolio', input);
      const symbols = Object.keys(input.expectedReturns ?? {});
      const res = await context.upstream.portfolio.optimize({
        symbols,
        curve: Curve.CURVE_SECP256K1,
        riskAversion: 1,
        maxWeight: input.maxWeight ?? 1,
        minWeight: 0,
      });
      return {
        weights: (res.positions ?? []).map((p) => ({
          asset: p.symbol,
          weight: p.weight,
        })),
        portfolioBeta: input.maxCryptoBeta ?? 0,
        expectedReturn: res.expectedPortfolioReturn,
      };
    },
  },
};
