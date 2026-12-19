import express, { Request, Response, NextFunction, Router } from 'express';
import { AppDeps } from '../deps';
import { createAuthMiddleware } from '../auth/jwt';
import { createRateLimitMiddleware } from '../auth/rate-limiter';
import { auditMutation, Role } from '../auth/rbac';
import { Curve, curveFromJSON } from '../gen/crypto_risk/v1/common';
import {
  AlertRuleCreateSchema,
  BacktestRunSchema,
  DerivativePriceSchema,
  PortfolioOptimizeSchema,
  ResearchFactorParamsSchema,
  ResearchFactorQuerySchema,
  ResearchModelCreateSchema,
  SignalsHistoryQuerySchema,
  SignalsLatestQuerySchema,
} from './schemas';

function toProtoCurve(curve: string): Curve {
  const normalized = curve.toUpperCase().startsWith('CURVE_')
    ? curve.toUpperCase()
    : `CURVE_${curve.toUpperCase()}`;
  return curveFromJSON(normalized);
}

function requireRestRole(allowedRoles: Role[]) {
  return (req: Request & { user?: { id: string; roles: string[] } }, res: Response, next: NextFunction) => {
    const user = req.user;
    if (!user) {
      return res.status(401).json({ error: 'Unauthorized', code: 'UNAUTHENTICATED' });
    }
    const hasRole = user.roles.some((role) => allowedRoles.includes(role as Role));
    if (!hasRole) {
      return res.status(403).json({ error: 'Forbidden', code: 'FORBIDDEN' });
    }
    next();
  };
}

function sendValidationError(res: Response, issues: unknown) {
  return res.status(400).json({
    error: 'Validation failed',
    code: 'BAD_USER_INPUT',
    details: issues,
  });
}

async function proxyResearch(
  req: Request,
  res: Response,
  targetPath: string,
  method: 'GET' | 'POST' = 'GET',
  body?: unknown
) {
  const baseUrl = (process.env.RESEARCH_API_URL || 'http://localhost:8000').replace(/\/+$/, '');
  const url = `${baseUrl}${targetPath}`;
  const timeoutMs = Number(process.env.RESEARCH_API_TIMEOUT_MS || 5000);

  try {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    if (req.headers.authorization) {
      headers['Authorization'] = req.headers.authorization;
    }

    const response = await fetch(url, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(timeoutMs),
    });

    const text = await response.text();
    let data: unknown = text;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      // keep raw text if not JSON
    }

    return res.status(response.status).json(data);
  } catch (err: any) {
    if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
      return res.status(504).json({ error: 'Research service timeout', code: 'GATEWAY_TIMEOUT' });
    }
    return res.status(502).json({ error: 'Research service unavailable', code: 'BAD_GATEWAY' });
  }
}

export function createRestRouter(deps: AppDeps): Router {
  const router = express.Router();

  router.use(express.json({ limit: '256kb' }));
  router.use(createAuthMiddleware(deps.jwtVerifier));
  router.use(createRateLimitMiddleware(deps.rateLimiter));

  // GET /signals/latest
  router.get('/signals/latest', async (req: Request, res: Response, next: NextFunction) => {
    try {
      const parsed = SignalsLatestQuerySchema.safeParse(req.query);
      if (!parsed.success) {
        return sendValidationError(res, parsed.error.issues);
      }
      const result = await deps.upstream.signals.getLatestSignal({
        curve: toProtoCurve(parsed.data.curve),
      });
      if (!result.signal) {
        return res.status(404).json({ error: 'Signal not found', code: 'NOT_FOUND' });
      }
      return res.json(result.signal);
    } catch (err) {
      next(err);
    }
  });

  // GET /signals/history
  router.get('/signals/history', async (req: Request, res: Response, next: NextFunction) => {
    try {
      const parsed = SignalsHistoryQuerySchema.safeParse(req.query);
      if (!parsed.success) {
        return sendValidationError(res, parsed.error.issues);
      }
      const result = await deps.upstream.signals.listSignalHistory({
        curve: toProtoCurve(parsed.data.curve),
        startTime: undefined,
        endTime: parsed.data.before ? new Date(parsed.data.before) : undefined,
        pageSize: parsed.data.limit,
        pageToken: '',
      });
      return res.json(result.signals ?? []);
    } catch (err) {
      next(err);
    }
  });

  // POST /portfolio/optimize
  router.post(
    '/portfolio/optimize',
    requireRestRole(['researcher', 'admin']),
    async (req: Request & { user?: { id: string; roles: string[] } }, res: Response, next: NextFunction) => {
      try {
        const parsed = PortfolioOptimizeSchema.safeParse(req.body);
        if (!parsed.success) {
          return sendValidationError(res, parsed.error.issues);
        }
        auditMutation(req.user!.id, 'optimizePortfolio', parsed.data);
        const symbols = Object.keys(parsed.data.expectedReturns);
        const result = await deps.upstream.portfolio.optimize({
          symbols,
          curve: toProtoCurve(parsed.data.curve ?? 'secp256k1'),
          riskAversion: parsed.data.riskAversion ?? 1,
          maxWeight: parsed.data.maxWeight ?? 1,
          minWeight: parsed.data.minWeight ?? 0,
        });
        return res.json({
          weights: (result.positions ?? []).map((p) => ({
            asset: p.symbol,
            weight: p.weight,
          })),
          portfolioBeta: parsed.data.maxCryptoBeta ?? 0,
          expectedReturn: result.expectedPortfolioReturn,
        });
      } catch (err) {
        next(err);
      }
    }
  );

  // POST /derivatives/price
  router.post(
    '/derivatives/price',
    requireRestRole(['researcher', 'admin']),
    async (req: Request, res: Response, next: NextFunction) => {
      try {
        const parsed = DerivativePriceSchema.safeParse(req.body);
        if (!parsed.success) {
          return sendValidationError(res, parsed.error.issues);
        }
        const { instrumentType, curve, strike, notional, expiryDays } = parsed.data;
        const protoCurve = toProtoCurve(curve);
        const horizonYears = expiryDays / 365;

        if (instrumentType === 'cat_bond') {
          const result = await deps.upstream.pricing.priceCatBond({
            curve: protoCurve,
            principal: notional,
            couponRate: 0.05,
            maturityYears: horizonYears,
            riskFreeRate: 0.03,
            hazardRate: 0.05,
          });
          return res.json(result);
        }

        if (instrumentType === 'variance_swap') {
          const result = await deps.upstream.pricing.priceVarianceSwap({
            curve: protoCurve,
            notional,
            strikeVariance: strike ?? 0.04,
            horizonYears,
            realizedVariance: 0.03,
          });
          return res.json(result);
        }

        const result = await deps.upstream.pricing.priceDigitalOption({
          curve: protoCurve,
          notional,
          horizonYears,
          riskFreeRate: 0.03,
          hazardRate: 0.05,
        });
        return res.json(result);
      } catch (err) {
        next(err);
      }
    }
  );

  // POST /backtests/run
  router.post(
    '/backtests/run',
    requireRestRole(['researcher', 'admin']),
    async (req: Request & { user?: { id: string; roles: string[] } }, res: Response, next: NextFunction) => {
      try {
        const parsed = BacktestRunSchema.safeParse(req.body);
        if (!parsed.success) {
          return sendValidationError(res, parsed.error.issues);
        }
        auditMutation(req.user!.id, 'runBacktest', parsed.data);
        const parameters: { [key: string]: string } = {};
        if (parsed.data.parameters) {
          for (const [k, v] of Object.entries(parsed.data.parameters)) {
            parameters[k] = String(v);
          }
        }
        const result = await deps.upstream.backtest.runBacktest({
          curve: toProtoCurve(parsed.data.curve ?? 'secp256k1'),
          symbols: parsed.data.symbols ?? [],
          startTime: parsed.data.startDate ? new Date(parsed.data.startDate) : undefined,
          endTime: parsed.data.endDate ? new Date(parsed.data.endDate) : undefined,
          initialCapital: parsed.data.initialCapital,
          strategyName: parsed.data.strategyId,
          parameters,
        });
        return res.status(202).json({ jobId: result.backtestId });
      } catch (err) {
        next(err);
      }
    }
  );

  // GET /backtests/results/:jobId
  router.get(
    '/backtests/results/:jobId',
    requireRestRole(['researcher', 'admin']),
    async (req: Request, res: Response, next: NextFunction) => {
      try {
        const jobId = String(req.params.jobId);
        const result = await deps.upstream.backtest.getBacktestResult({
          backtestId: jobId,
        });
        if (!result.backtestId) {
          return res.status(404).json({ error: 'Backtest not found', code: 'NOT_FOUND' });
        }
        return res.json({
          jobId: result.backtestId,
          status: result.status,
          sharpeRatio: result.metrics?.sharpeRatio ?? null,
          maxDrawdown: result.metrics?.maxDrawdown ?? null,
          totalReturn: result.metrics?.totalReturn ?? null,
          trades: result.metrics?.totalTrades ?? null,
        });
      } catch (err) {
        next(err);
      }
    }
  );

  // GET /alerts/rules
  router.get('/alerts/rules', async (_req: Request, res: Response, next: NextFunction) => {
    try {
      const result = await deps.upstream.alertRules.listRules({
        curve: Curve.CURVE_UNSPECIFIED,
        enabledOnly: false,
        pageSize: 100,
        pageToken: '',
      });
      return res.json(result.rules ?? []);
    } catch (err) {
      next(err);
    }
  });

  // POST /alerts/rules
  router.post(
    '/alerts/rules',
    requireRestRole(['admin']),
    async (req: Request & { user?: { id: string; roles: string[] } }, res: Response, next: NextFunction) => {
      try {
        const parsed = AlertRuleCreateSchema.safeParse(req.body);
        if (!parsed.success) {
          return sendValidationError(res, parsed.error.issues);
        }
        auditMutation(req.user!.id, 'createAlertRule', parsed.data);
        const result = await deps.upstream.alertRules.createRule({
          name: parsed.data.name,
          curve: toProtoCurve(parsed.data.curve),
          threshold1y: parsed.data.threshold1y,
          threshold5y: parsed.data.threshold5y,
          severity: parsed.data.severity,
          enabled: parsed.data.enabled,
        });
        return res.status(201).json(result.rule);
      } catch (err) {
        next(err);
      }
    }
  );

  // GET /alerts/rules/:ruleId
  router.get('/alerts/rules/:ruleId', async (req: Request, res: Response, next: NextFunction) => {
    try {
      const ruleId = String(req.params.ruleId);
      const result = await deps.upstream.alertRules.getRule({
        ruleId,
      });
      if (!result.rule) {
        return res.status(404).json({ error: 'Alert rule not found', code: 'NOT_FOUND' });
      }
      return res.json(result.rule);
    } catch (err) {
      next(err);
    }
  });

  // DELETE /alerts/rules/:ruleId
  router.delete(
    '/alerts/rules/:ruleId',
    requireRestRole(['admin']),
    async (req: Request & { user?: { id: string; roles: string[] } }, res: Response, next: NextFunction) => {
      try {
        const ruleId = String(req.params.ruleId);
        auditMutation(req.user!.id, 'deleteAlertRule', { ruleId });
        const result = await deps.upstream.alertRules.deleteRule({
          ruleId,
        });
        if (!result.deleted) {
          return res.status(404).json({ error: 'Alert rule not found', code: 'NOT_FOUND' });
        }
        return res.status(204).send();
      } catch (err) {
        next(err);
      }
    }
  );

  // GET /research/factors
  router.get(
    '/research/factors',
    requireRestRole(['researcher', 'admin']),
    async (req: Request, res: Response) => {
      return proxyResearch(req, res, '/factors', 'GET');
    }
  );

  // GET /research/factors/:category/:name
  router.get(
    '/research/factors/:category/:name',
    requireRestRole(['researcher', 'admin']),
    async (req: Request, res: Response) => {
      const paramsParsed = ResearchFactorParamsSchema.safeParse(req.params);
      if (!paramsParsed.success) {
        return sendValidationError(res, paramsParsed.error.issues);
      }
      const queryParsed = ResearchFactorQuerySchema.safeParse(req.query);
      if (!queryParsed.success) {
        return sendValidationError(res, queryParsed.error.issues);
      }
      const qs = new URLSearchParams();
      for (const [k, v] of Object.entries(queryParsed.data)) {
        if (v !== undefined) qs.set(k, v);
      }
      const queryStr = qs.toString() ? `?${qs.toString()}` : '';
      return proxyResearch(
        req,
        res,
        `/factors/${paramsParsed.data.category}/${encodeURIComponent(paramsParsed.data.name)}${queryStr}`,
        'GET'
      );
    }
  );

  // GET /research/models
  router.get(
    '/research/models',
    requireRestRole(['researcher', 'admin']),
    async (req: Request, res: Response) => {
      return proxyResearch(req, res, '/models', 'GET');
    }
  );

  // POST /research/models
  router.post(
    '/research/models',
    requireRestRole(['researcher', 'admin']),
    async (req: Request & { user?: { id: string; roles: string[] } }, res: Response) => {
      const parsed = ResearchModelCreateSchema.safeParse(req.body);
      if (!parsed.success) {
        return sendValidationError(res, parsed.error.issues);
      }
      auditMutation(req.user!.id, 'registerModel', { name: parsed.data.name });
      return proxyResearch(req, res, '/models', 'POST', parsed.data);
    }
  );

  return router;
}
