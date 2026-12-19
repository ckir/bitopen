import { z } from 'zod';

export const CurveSchema = z.enum(['secp256k1', 'P-256']);

export const SignalsLatestQuerySchema = z.object({
  curve: CurveSchema,
});

export const SignalsHistoryQuerySchema = z.object({
  curve: CurveSchema,
  limit: z.coerce.number().int().min(1).max(1000).default(100),
  before: z.string().datetime().optional(),
});

export const PortfolioOptimizeSchema = z.object({
  expectedReturns: z.record(z.string(), z.number()),
  riskAversion: z.number().positive().optional(),
  maxWeight: z.number().min(0).max(1).optional(),
  minWeight: z.number().min(0).max(1).optional(),
  maxCryptoBeta: z.number().optional(),
  curve: CurveSchema.optional(),
});

export const DerivativePriceSchema = z.object({
  instrumentType: z
    .enum(['digital_option', 'cat_bond', 'variance_swap'])
    .default('digital_option'),
  curve: CurveSchema.default('secp256k1'),
  strike: z.number().optional(),
  notional: z.number().positive().default(1),
  expiryDays: z.number().int().positive().default(30),
});

export const BacktestRunSchema = z.object({
  strategyId: z.string().min(1),
  startDate: z.string().optional(),
  endDate: z.string().optional(),
  initialCapital: z.number().positive(),
  parameters: z.record(z.string(), z.unknown()).optional(),
  curve: CurveSchema.optional(),
  symbols: z.array(z.string()).optional(),
});

export const AlertRuleCreateSchema = z.object({
  name: z.string().min(1),
  curve: CurveSchema.default('secp256k1'),
  threshold1y: z.number().min(0).max(1).default(0),
  threshold5y: z.number().min(0).max(1).default(0),
  severity: z.enum(['low', 'medium', 'high', 'critical']).default('medium'),
  enabled: z.boolean().default(true),
});

export const ResearchFactorParamsSchema = z.object({
  category: z.enum(['cryptanalytic', 'market', 'risk']),
  name: z.string().min(1),
});

export const ResearchFactorQuerySchema = z.object({
  curve: z.string().optional(),
  symbol: z.string().optional(),
  start: z.string().optional(),
  end: z.string().optional(),
});

export const ResearchModelCreateSchema = z.object({
  name: z.string().min(1),
  modelData: z.string().min(1),
  experimentName: z.string().optional(),
});
