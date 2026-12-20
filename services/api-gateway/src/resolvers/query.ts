import { GraphQLError } from 'graphql';
import { z } from 'zod';
import { GraphQLContext } from '../context';
import { requireAuth, requireRole } from '../auth/rbac';
import { Curve, curveFromJSON } from '../gen/crypto_risk/v1/common';

function toProtoCurve(curve: string): Curve {
  const clean = curve.replace(/-/g, '').toUpperCase();
  const normalized = clean.startsWith('CURVE_') ? clean : `CURVE_${clean}`;
  return curveFromJSON(normalized);
}

function fromProtoCurve(curve: Curve | string): string {
  if (typeof curve === 'string') return curve;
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

function mapSignal(s: any) {
  return {
    ...s,
    curve: fromProtoCurve(s.curve),
    timestamp: s.timestamp instanceof Date ? s.timestamp.toISOString() : s.timestamp,
  };
}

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

      const res = await context.upstream.signals.getLatestSignal({ curve: toProtoCurve(curve) });
      return res.signal ? mapSignal(res.signal) : null;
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

      const res = await context.upstream.signals.listSignalHistory({
        curve: toProtoCurve(curve),
        startTime: undefined,
        endTime: before ? new Date(before) : undefined,
        pageSize: parsedLimit.data,
        pageToken: '',
      });
      const edges = (res.signals ?? []).map((s, i) => ({
        node: mapSignal(s),
        cursor: Buffer.from(`${i}`).toString('base64'),
      }));
      return {
        edges,
        pageInfo: {
          hasPreviousPage: Boolean(res.nextPageToken),
          startCursor: edges.length > 0 ? edges[0].cursor : null,
        },
      };
    },

    backtestResults: async (
      _: any,
      { strategyId }: { strategyId: string },
      context: GraphQLContext
    ) => {
      requireRole(context, ['researcher', 'admin']);
      const res = await context.upstream.backtest.getBacktestResult({ backtestId: strategyId });
      return {
        jobId: res.backtestId,
        strategyId,
        sharpeRatio: res.metrics?.sharpeRatio ?? null,
        sortinoRatio: null,
        maxDrawdown: res.metrics?.maxDrawdown ?? null,
        totalReturn: res.metrics?.totalReturn ?? null,
        trades: res.metrics?.totalTrades ?? null,
      };
    },

    derivativePrice: async (
      _: any,
      { input }: { input: any },
      context: GraphQLContext
    ) => {
      requireRole(context, ['researcher', 'admin']);
      const hazardRate = -Math.log(1 - Math.min(input.breakProb1y, 0.999999));
      if (input.type === 'DIGITAL_OPTION') {
        const res = await context.upstream.pricing.priceDigitalOption({
          curve: Curve.CURVE_SECP256K1,
          notional: input.notional,
          horizonYears: input.expiry,
          riskFreeRate: input.riskFreeRate,
          hazardRate,
        });
        return { price: res.price, greeks: { delta: res.delta } };
      }
      if (input.type === 'CAT_BOND') {
        const res = await context.upstream.pricing.priceCatBond({
          curve: Curve.CURVE_SECP256K1,
          principal: input.notional,
          couponRate: input.coupon ?? 0,
          maturityYears: input.maturity ?? input.expiry,
          riskFreeRate: input.riskFreeRate,
          hazardRate,
        });
        return { price: res.price, greeks: {} };
      }
      if (input.type === 'VARIANCE_SWAP') {
        const res = await context.upstream.pricing.priceVarianceSwap({
          curve: Curve.CURVE_SECP256K1,
          notional: input.notional,
          strikeVariance: input.strike ?? 0,
          horizonYears: input.expiry,
          realizedVariance: input.theta ?? 0,
        });
        return { price: res.markToMarket, greeks: {} };
      }
      throw new GraphQLError(`Unsupported derivative type: ${input.type}`, {
        extensions: { code: 'BAD_USER_INPUT' },
      });
    },
  },
};
