import { Server, ServerCredentials, status } from '@grpc/grpc-js';
import { GraphQLError } from 'graphql';
import { Curve } from '../gen/crypto_risk/v1/common';
import { Signal } from '../gen/crypto_risk/v1/events';
import { SignalQueryServiceService } from '../gen/crypto_risk/v1/signal_service';
import { BacktestServiceService } from '../gen/crypto_risk/v1/backtest_service';
import { createUpstreamClients } from '../upstream/clients';

function startTestGrpcServer(
  signalHandlers: Record<string, any>,
  backtestHandlers: Record<string, any> = {}
): Promise<{ server: Server; address: string }> {
  return new Promise((resolve, reject) => {
    const server = new Server();
    server.addService(SignalQueryServiceService, {
      getLatestSignal: signalHandlers.getLatestSignal ?? ((_call: any, cb: any) => cb(null, {})),
      listSignalHistory:
        signalHandlers.listSignalHistory ?? ((_call: any, cb: any) => cb(null, { signals: [], nextCursor: '' })),
    });
    server.addService(BacktestServiceService, {
      runBacktest: backtestHandlers.runBacktest ?? ((_call: any, cb: any) => cb(null, { jobId: 'job-1' })),
      getBacktestResult:
        backtestHandlers.getBacktestResult ?? ((_call: any, cb: any) => cb(null, { jobId: 'job-1' })),
    });

    server.bindAsync('127.0.0.1:0', ServerCredentials.createInsecure(), (err, port) => {
      if (err) {
        reject(err);
      } else {
        resolve({ server, address: `127.0.0.1:${port}` });
      }
    });
  });
}

function stopServer(server: Server): Promise<void> {
  return new Promise((resolve) => {
    server.tryShutdown(() => resolve());
  });
}

describe('UpstreamClients', () => {
  test('real gRPC round-trip returns decoded response', async () => {
    const { server, address } = await startTestGrpcServer({
      getLatestSignal: (call: any, cb: any) => {
        cb(null, {
          signal: {
            signalId: 'sig-real-1',
            curve: call.request.curve,
            breakProb1y: 0.12,
            breakProb5y: 0.42,
            expectedConstant: 1.9,
            confidence: 0.91,
            evidenceIds: ['ev-1'],
            modelVersion: 'v2.0',
            timestamp: new Date('2026-01-01T00:00:00Z'),
          },
        });
      },
    });

    try {
      const clients = createUpstreamClients(process.env, {
        addresses: { signals: address, backtest: address },
      });
      const res = await clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 });
      expect(res.signal?.signalId).toBe('sig-real-1');
      expect(res.signal?.curve).toBe(Curve.CURVE_SECP256K1);
      expect(res.signal?.breakProb1y).toBeCloseTo(0.12);
    } finally {
      await stopServer(server);
    }
  });

  test('deadline overrun maps to SERVICE_UNAVAILABLE', async () => {
    const { server, address } = await startTestGrpcServer({
      getLatestSignal: (_call: any, cb: any) => {
        setTimeout(() => {
          cb(null, { signal: { signalId: 'late' } });
        }, 200);
      },
    });

    try {
      const clients = createUpstreamClients(process.env, {
        addresses: { signals: address },
        defaultDeadlineMs: 50,
      });

      await expect(
        clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 })
      ).rejects.toMatchObject({
        extensions: { code: 'SERVICE_UNAVAILABLE' },
      });
    } finally {
      await stopServer(server);
    }
  });

  test('retries idempotent reads on UNAVAILABLE but does not retry non-idempotent writes', async () => {
    let signalCalls = 0;
    let backtestCalls = 0;

    const { server, address } = await startTestGrpcServer(
      {
        getLatestSignal: (_call: any, cb: any) => {
          signalCalls++;
          if (signalCalls === 1) {
            cb({ code: status.UNAVAILABLE, details: 'transient' });
          } else {
            cb(null, { signal: Signal.fromPartial({ signalId: 'sig-after-retry', curve: Curve.CURVE_SECP256K1 }) });
          }
        },
      },
      {
        runBacktest: (_call: any, cb: any) => {
          backtestCalls++;
          cb({ code: status.UNAVAILABLE, details: 'down' });
        },
      }
    );

    try {
      const clients = createUpstreamClients(process.env, {
        addresses: { signals: address, backtest: address },
        retryDelayMs: 5,
      });

      const res = await clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 });
      expect(res.signal?.signalId).toBe('sig-after-retry');
      expect(signalCalls).toBe(2);

      await expect(
        clients.backtest.runBacktest({
          curve: Curve.CURVE_SECP256K1,
          symbols: ['BTC'],
          startTime: undefined,
          endTime: undefined,
          initialCapital: 1000,
          strategyName: 'strat-1',
          parameters: {},
        })
      ).rejects.toMatchObject({
        extensions: { code: 'SERVICE_UNAVAILABLE' },
      });
      expect(backtestCalls).toBe(1);
    } finally {
      await stopServer(server);
    }
  });

  test('maps gRPC status codes to GraphQLError codes', async () => {
    let nextCode = status.INVALID_ARGUMENT;
    const { server, address } = await startTestGrpcServer({
      getLatestSignal: (_call: any, cb: any) => {
        cb({ code: nextCode, details: `err-${nextCode}` });
      },
    });

    try {
      const clients = createUpstreamClients(process.env, {
        addresses: { signals: address },
        circuitBreaker: { failureThreshold: 100 },
        retryDelayMs: 1,
      });

      nextCode = status.INVALID_ARGUMENT;
      await expect(
        clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 })
      ).rejects.toMatchObject({
        extensions: { code: 'BAD_USER_INPUT' },
      });

      nextCode = status.NOT_FOUND;
      await expect(
        clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 })
      ).rejects.toMatchObject({
        extensions: { code: 'NOT_FOUND' },
      });

      nextCode = status.FAILED_PRECONDITION;
      await expect(
        clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 })
      ).rejects.toMatchObject({
        extensions: { code: 'BAD_USER_INPUT' },
      });
    } finally {
      await stopServer(server);
    }
  });

  test('circuit breaker opens after 5 consecutive failures and recovers after resetTimeoutMs', async () => {
    let shouldFail = true;
    let serverCalls = 0;

    const { server, address } = await startTestGrpcServer({
      getLatestSignal: (_call: any, cb: any) => {
        serverCalls++;
        if (shouldFail) {
          cb({ code: status.INTERNAL, details: 'boom' });
        } else {
          cb(null, { signal: Signal.fromPartial({ signalId: 'recovered', curve: Curve.CURVE_SECP256K1 }) });
        }
      },
    });

    try {
      const clients = createUpstreamClients(process.env, {
        addresses: { signals: address },
        circuitBreaker: { failureThreshold: 5, resetTimeoutMs: 100 },
      });

      for (let i = 0; i < 5; i++) {
        await expect(
          clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 })
        ).rejects.toBeInstanceOf(GraphQLError);
      }
      expect(serverCalls).toBe(5);

      // Circuit is now open: should reject immediately without calling server
      await expect(
        clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 })
      ).rejects.toMatchObject({
        extensions: { code: 'SERVICE_UNAVAILABLE' },
      });
      expect(serverCalls).toBe(5);

      // Wait for resetTimeoutMs and allow server to succeed
      shouldFail = false;
      await new Promise((r) => setTimeout(r, 120));

      const res = await clients.signals.getLatestSignal({ curve: Curve.CURVE_SECP256K1 });
      expect(res.signal?.signalId).toBe('recovered');
      expect(serverCalls).toBe(6);
    } finally {
      await stopServer(server);
    }
  });
});
