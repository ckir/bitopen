import {
  CallOptions,
  Client,
  ClientUnaryCall,
  Metadata,
  ServiceError,
  credentials,
  status,
} from '@grpc/grpc-js';
import { GraphQLError } from 'graphql';
import {
  AlertRuleServiceClient,
  CreateRuleRequest,
  CreateRuleResponse,
  DeleteRuleRequest,
  DeleteRuleResponse,
  GetRuleRequest,
  GetRuleResponse,
  ListRulesRequest,
  ListRulesResponse,
} from '../gen/crypto_risk/v1/alerting_service';
import {
  BacktestServiceClient,
  GetBacktestResultRequest,
  GetBacktestResultResponse,
  RunBacktestRequest,
  RunBacktestResponse,
} from '../gen/crypto_risk/v1/backtest_service';
import {
  GetLatestTickRequest,
  GetLatestTickResponse,
  GetOHLCVRequest,
  GetOHLCVResponse,
  GetTicksRequest,
  GetTicksResponse,
  ListSymbolsRequest,
  ListSymbolsResponse,
  MarketDataServiceClient,
} from '../gen/crypto_risk/v1/market_data_service';
import {
  ComputeHedgeRequest,
  ComputeHedgeResponse,
  EstimateBetasRequest,
  EstimateBetasResponse,
  OptimizeRequest,
  OptimizeResponse,
  PortfolioServiceClient,
} from '../gen/crypto_risk/v1/portfolio_service';
import {
  PriceCatBondRequest,
  PriceCatBondResponse,
  PriceDigitalOptionRequest,
  PriceDigitalOptionResponse,
  PriceVarianceSwapRequest,
  PriceVarianceSwapResponse,
  PricingServiceClient,
} from '../gen/crypto_risk/v1/pricing_service';
import {
  GetLatestSignalRequest,
  GetLatestSignalResponse,
  ListSignalHistoryRequest,
  ListSignalHistoryResponse,
  SignalQueryServiceClient,
} from '../gen/crypto_risk/v1/signal_service';

export const DEFAULT_DEADLINE_MS = 2000;
export const RUN_BACKTEST_DEADLINE_MS = 30000;
export const CIRCUIT_BREAKER_THRESHOLD = 5;
export const CIRCUIT_BREAKER_RESET_MS = 10000;

export interface CircuitBreakerOptions {
  failureThreshold?: number;
  resetTimeoutMs?: number;
}

export class CircuitBreaker {
  private consecutiveFailures = 0;
  private openUntil = 0;
  private readonly failureThreshold: number;
  private readonly resetTimeoutMs: number;

  constructor(options: CircuitBreakerOptions = {}) {
    this.failureThreshold = options.failureThreshold ?? CIRCUIT_BREAKER_THRESHOLD;
    this.resetTimeoutMs = options.resetTimeoutMs ?? CIRCUIT_BREAKER_RESET_MS;
  }

  isOpen(now = Date.now()): boolean {
    if (this.openUntil === 0) return false;
    if (now >= this.openUntil) {
      // Half-open: allow one probe request
      return false;
    }
    return true;
  }

  recordSuccess(): void {
    this.consecutiveFailures = 0;
    this.openUntil = 0;
  }

  recordFailure(now = Date.now()): void {
    this.consecutiveFailures += 1;
    if (this.consecutiveFailures >= this.failureThreshold) {
      this.openUntil = now + this.resetTimeoutMs;
    }
  }
}

export function mapGrpcErrorToGraphQLError(err: ServiceError): GraphQLError {
  const message = err.details || err.message || 'Upstream gRPC error';
  switch (err.code) {
    case status.INVALID_ARGUMENT:
    case status.FAILED_PRECONDITION:
      return new GraphQLError(message, {
        extensions: { code: 'BAD_USER_INPUT', grpcStatus: err.code },
      });
    case status.NOT_FOUND:
      return new GraphQLError(message, {
        extensions: { code: 'NOT_FOUND', grpcStatus: err.code },
      });
    case status.UNAVAILABLE:
    case status.DEADLINE_EXCEEDED:
      return new GraphQLError(message, {
        extensions: { code: 'SERVICE_UNAVAILABLE', grpcStatus: err.code },
      });
    default:
      return new GraphQLError(message, {
        extensions: { code: 'INTERNAL_SERVER_ERROR', grpcStatus: err.code },
      });
  }
}

type UnaryMethod<Req, Res> = (
  request: Req,
  metadata: Metadata,
  options: Partial<CallOptions>,
  callback: (error: ServiceError | null, response: Res) => void
) => ClientUnaryCall;

interface CallWrapperOptions {
  deadlineMs?: number;
  idempotentRead?: boolean;
  maxRetries?: number;
  retryDelayMs?: number;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function invokeUnary<Req, Res>(
  client: Client,
  method: UnaryMethod<Req, Res>,
  request: Req,
  deadlineMs: number
): Promise<Res> {
  return new Promise((resolve, reject) => {
    const metadata = new Metadata();
    const options: Partial<CallOptions> = {
      deadline: new Date(Date.now() + deadlineMs),
    };
    method.call(client, request, metadata, options, (err, res) => {
      if (err) {
        reject(err);
      } else {
        resolve(res);
      }
    });
  });
}

async function callWithResilience<Req, Res>(
  client: Client,
  method: UnaryMethod<Req, Res>,
  request: Req,
  breaker: CircuitBreaker,
  opts: CallWrapperOptions = {}
): Promise<Res> {
  if (breaker.isOpen()) {
    throw new GraphQLError('Upstream service circuit breaker is open', {
      extensions: { code: 'SERVICE_UNAVAILABLE' },
    });
  }

  const deadlineMs = opts.deadlineMs ?? DEFAULT_DEADLINE_MS;
  const maxRetries = opts.idempotentRead ? (opts.maxRetries ?? 2) : 0;
  const retryDelayMs = opts.retryDelayMs ?? 50;

  let lastError: ServiceError | undefined;

  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    try {
      const response = await invokeUnary(client, method, request, deadlineMs);
      breaker.recordSuccess();
      return response;
    } catch (err) {
      const grpcErr = err as ServiceError;
      lastError = grpcErr;
      if (
        opts.idempotentRead &&
        grpcErr.code === status.UNAVAILABLE &&
        attempt < maxRetries
      ) {
        await sleep(retryDelayMs * (attempt + 1));
        continue;
      }
      break;
    }
  }

  breaker.recordFailure();
  throw mapGrpcErrorToGraphQLError(lastError!);
}

export interface UpstreamClients {
  signals: {
    getLatestSignal: (req: GetLatestSignalRequest) => Promise<GetLatestSignalResponse>;
    listSignalHistory: (req: ListSignalHistoryRequest) => Promise<ListSignalHistoryResponse>;
  };
  portfolio: {
    optimize: (req: OptimizeRequest) => Promise<OptimizeResponse>;
    estimateBetas: (req: EstimateBetasRequest) => Promise<EstimateBetasResponse>;
    computeHedge: (req: ComputeHedgeRequest) => Promise<ComputeHedgeResponse>;
  };
  pricing: {
    priceDigitalOption: (req: PriceDigitalOptionRequest) => Promise<PriceDigitalOptionResponse>;
    priceCatBond: (req: PriceCatBondRequest) => Promise<PriceCatBondResponse>;
    priceVarianceSwap: (req: PriceVarianceSwapRequest) => Promise<PriceVarianceSwapResponse>;
  };
  backtest: {
    runBacktest: (req: RunBacktestRequest) => Promise<RunBacktestResponse>;
    getBacktestResult: (req: GetBacktestResultRequest) => Promise<GetBacktestResultResponse>;
  };
  alertRules: {
    createRule: (req: CreateRuleRequest) => Promise<CreateRuleResponse>;
    listRules: (req: ListRulesRequest) => Promise<ListRulesResponse>;
    getRule: (req: GetRuleRequest) => Promise<GetRuleResponse>;
    deleteRule: (req: DeleteRuleRequest) => Promise<DeleteRuleResponse>;
  };
  marketData: {
    getOhlcv: (req: GetOHLCVRequest) => Promise<GetOHLCVResponse>;
    getTicks: (req: GetTicksRequest) => Promise<GetTicksResponse>;
    getLatestTick: (req: GetLatestTickRequest) => Promise<GetLatestTickResponse>;
    listSymbols: (req: ListSymbolsRequest) => Promise<ListSymbolsResponse>;
  };
}

export interface UpstreamClientsOptions {
  addresses?: Partial<{
    signals: string;
    portfolio: string;
    pricing: string;
    backtest: string;
    alertRules: string;
    marketData: string;
  }>;
  circuitBreaker?: CircuitBreakerOptions;
  defaultDeadlineMs?: number;
  runBacktestDeadlineMs?: number;
  retryDelayMs?: number;
}

export function createUpstreamClients(
  env: NodeJS.ProcessEnv = process.env,
  options: UpstreamClientsOptions = {}
): UpstreamClients {
  const creds = credentials.createInsecure();
  const addrs = options.addresses ?? {};
  const defaultDeadlineMs = options.defaultDeadlineMs ?? DEFAULT_DEADLINE_MS;
  const runBacktestDeadlineMs = options.runBacktestDeadlineMs ?? RUN_BACKTEST_DEADLINE_MS;
  const retryDelayMs = options.retryDelayMs ?? 50;

  const signalsClient = new SignalQueryServiceClient(
    addrs.signals ?? env.SIGNALS_GRPC_ADDR ?? 'localhost:50051',
    creds
  );
  const portfolioClient = new PortfolioServiceClient(
    addrs.portfolio ?? env.PORTFOLIO_GRPC_ADDR ?? 'localhost:50052',
    creds
  );
  const pricingClient = new PricingServiceClient(
    addrs.pricing ?? env.PRICING_GRPC_ADDR ?? 'localhost:50053',
    creds
  );
  const backtestClient = new BacktestServiceClient(
    addrs.backtest ?? env.BACKTEST_GRPC_ADDR ?? 'localhost:50054',
    creds
  );
  const alertRulesClient = new AlertRuleServiceClient(
    addrs.alertRules ?? env.ALERTING_GRPC_ADDR ?? 'localhost:50055',
    creds
  );
  const marketDataClient = new MarketDataServiceClient(
    addrs.marketData ?? env.MARKET_DATA_GRPC_ADDR ?? 'localhost:50056',
    creds
  );

  const signalsBreaker = new CircuitBreaker(options.circuitBreaker);
  const portfolioBreaker = new CircuitBreaker(options.circuitBreaker);
  const pricingBreaker = new CircuitBreaker(options.circuitBreaker);
  const backtestBreaker = new CircuitBreaker(options.circuitBreaker);
  const alertRulesBreaker = new CircuitBreaker(options.circuitBreaker);
  const marketDataBreaker = new CircuitBreaker(options.circuitBreaker);

  return {
    signals: {
      getLatestSignal: (req) =>
        callWithResilience(signalsClient, signalsClient.getLatestSignal, req, signalsBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
      listSignalHistory: (req) =>
        callWithResilience(signalsClient, signalsClient.listSignalHistory, req, signalsBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
    },
    portfolio: {
      optimize: (req) =>
        callWithResilience(portfolioClient, portfolioClient.optimize, req, portfolioBreaker, {
          deadlineMs: defaultDeadlineMs,
        }),
      estimateBetas: (req) =>
        callWithResilience(portfolioClient, portfolioClient.estimateBetas, req, portfolioBreaker, {
          deadlineMs: defaultDeadlineMs,
        }),
      computeHedge: (req) =>
        callWithResilience(portfolioClient, portfolioClient.computeHedge, req, portfolioBreaker, {
          deadlineMs: defaultDeadlineMs,
        }),
    },
    pricing: {
      priceDigitalOption: (req) =>
        callWithResilience(pricingClient, pricingClient.priceDigitalOption, req, pricingBreaker, {
          deadlineMs: defaultDeadlineMs,
        }),
      priceCatBond: (req) =>
        callWithResilience(pricingClient, pricingClient.priceCatBond, req, pricingBreaker, {
          deadlineMs: defaultDeadlineMs,
        }),
      priceVarianceSwap: (req) =>
        callWithResilience(pricingClient, pricingClient.priceVarianceSwap, req, pricingBreaker, {
          deadlineMs: defaultDeadlineMs,
        }),
    },
    backtest: {
      runBacktest: (req) =>
        callWithResilience(backtestClient, backtestClient.runBacktest, req, backtestBreaker, {
          deadlineMs: runBacktestDeadlineMs,
        }),
      getBacktestResult: (req) =>
        callWithResilience(backtestClient, backtestClient.getBacktestResult, req, backtestBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
    },
    alertRules: {
      createRule: (req) =>
        callWithResilience(alertRulesClient, alertRulesClient.createRule, req, alertRulesBreaker, {
          deadlineMs: defaultDeadlineMs,
        }),
      listRules: (req) =>
        callWithResilience(alertRulesClient, alertRulesClient.listRules, req, alertRulesBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
      getRule: (req) =>
        callWithResilience(alertRulesClient, alertRulesClient.getRule, req, alertRulesBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
      deleteRule: (req) =>
        callWithResilience(alertRulesClient, alertRulesClient.deleteRule, req, alertRulesBreaker, {
          deadlineMs: defaultDeadlineMs,
        }),
    },
    marketData: {
      getOhlcv: (req) =>
        callWithResilience(marketDataClient, marketDataClient.getOhlcv, req, marketDataBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
      getTicks: (req) =>
        callWithResilience(marketDataClient, marketDataClient.getTicks, req, marketDataBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
      getLatestTick: (req) =>
        callWithResilience(marketDataClient, marketDataClient.getLatestTick, req, marketDataBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
      listSymbols: (req) =>
        callWithResilience(marketDataClient, marketDataClient.listSymbols, req, marketDataBreaker, {
          deadlineMs: defaultDeadlineMs,
          idempotentRead: true,
          retryDelayMs,
        }),
    },
  };
}
