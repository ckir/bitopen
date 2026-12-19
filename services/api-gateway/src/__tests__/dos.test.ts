import http from 'http';
import { JWTVerifier } from '../auth/jwt';
import { createApp } from '../index';
import { createTestServer, executeQuery, createMockContext } from './test-utils';

const VALID_SECRET = 'a-very-secure-secret-key-at-least-32-bytes!';

describe('DoS & Security Controls', () => {
  it('rejects signalHistory with limit > 1000 with BAD_USER_INPUT', async () => {
    const server = await createTestServer();
    try {
      const res: any = await executeQuery(
        server,
        'query { signalHistory(curve: "secp256k1", limit: 2147483647) { edges { cursor } } }',
        undefined,
        createMockContext({ id: 'user-1', roles: ['viewer'] })
      );
      expect(res.body.singleResult.errors[0].extensions.code).toBe('BAD_USER_INPUT');
    } finally {
      await server.stop();
    }
  });

  it('rejects queries exceeding depthLimit(7), body > 256kb (413), and sets trust proxy == 1', async () => {
    const verifier = new JWTVerifier(VALID_SECRET);
    const token = verifier.generate({ sub: 'user-1', roles: ['viewer'] });
    const mockCtx = createMockContext({ id: 'user-1', roles: ['viewer'] });
    const deps: any = { ...mockCtx, jwtVerifier: verifier };

    const { app, httpServer, server } = await createApp(deps);
    expect(app.get('trust proxy')).toBe(1);

    await new Promise<void>((resolve) => httpServer.listen(0, resolve));
    const port = (httpServer.address() as any).port;

    const postGraphql = (body: string) =>
      new Promise<{ status: number; data: any }>((resolve, reject) => {
        const req = http.request(
          {
            hostname: '127.0.0.1',
            port,
            path: '/graphql',
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${token}`,
              'Content-Length': Buffer.byteLength(body),
            },
          },
          (res) => {
            let raw = '';
            res.on('data', (chunk) => (raw += chunk));
            res.on('end', () => {
              let parsed: any = raw;
              try {
                parsed = JSON.parse(raw);
              } catch {}
              resolve({ status: res.statusCode || 0, data: parsed });
            });
          }
        );
        req.on('error', reject);
        req.write(body);
        req.end();
      });

    try {
      // Depth > 7 query
      const deepQuery = JSON.stringify({
        query: '{ a { b { c { d { e { f { g { h { i } } } } } } } } }',
      });
      const depthRes = await postGraphql(deepQuery);
      expect(depthRes.status).toBe(400);
      expect(depthRes.data.errors).toBeDefined();

      // Body > 256kb -> 413
      const largeBody = JSON.stringify({ query: '{ health }', pad: 'x'.repeat(300 * 1024) });
      const largeRes = await postGraphql(largeBody);
      expect(largeRes.status).toBe(413);
    } finally {
      await server.stop();
      await new Promise<void>((resolve) => httpServer.close(() => resolve()));
    }
  });
});
