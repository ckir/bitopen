import { RateLimiter, createRateLimitMiddleware } from '../auth/rate-limiter';

function createLuaMockRedis() {
  const store = new Map<string, Array<{ score: number; member: string }>>();

  return {
    store,
    eval: jest.fn(
      async (
        _script: string,
        _numKeys: number,
        key: string,
        nowStr: string,
        windowStartStr: string,
        limitStr: string,
        _ttlStr: string,
        member: string
      ) => {
        const now = Number(nowStr);
        const windowStart = Number(windowStartStr);
        const limit = Number(limitStr);

        const entries = (store.get(key) ?? []).filter((e) => e.score > windowStart);
        const current = entries.length;

        if (current < limit) {
          entries.push({ score: now, member });
          store.set(key, entries);
          return [1, limit - current - 1];
        }
        store.set(key, entries);
        return [0, 0];
      }
    ),
  };
}

describe('RateLimiter', () => {
  it('isolates rate limits per user and does not consume quota on rejected requests', async () => {
    const redis = createLuaMockRedis();
    const limiter = new RateLimiter(redis as any, 2, 60000);
    const middleware = createRateLimitMiddleware(limiter);

    const makeRes = () => {
      const res: any = { statusCode: 200, headers: {} as Record<string, any> };
      res.setHeader = jest.fn((k: string, v: any) => {
        res.headers[k] = v;
      });
      res.status = jest.fn((code: number) => {
        res.statusCode = code;
        return res;
      });
      res.json = jest.fn(() => res);
      return res;
    };

    // User A: 2 allowed, 3rd rejected (429)
    for (let i = 0; i < 2; i++) {
      const next = jest.fn();
      await middleware({ user: { id: 'user-a' }, ip: '1.1.1.1' }, makeRes(), next);
      expect(next).toHaveBeenCalled();
    }

    const rejectedRes = makeRes();
    const rejectedNext = jest.fn();
    await middleware({ user: { id: 'user-a' }, ip: '1.1.1.1' }, rejectedRes, rejectedNext);
    expect(rejectedRes.statusCode).toBe(429);
    expect(rejectedNext).not.toHaveBeenCalled();

    // Rejected request must NOT have added a 3rd entry to user-a's bucket
    expect(redis.store.get('ratelimit:user-a')?.length).toBe(2);

    // User B on same IP still has full quota
    const userBRes = makeRes();
    const userBNext = jest.fn();
    await middleware({ user: { id: 'user-b' }, ip: '1.1.1.1' }, userBRes, userBNext);
    expect(userBNext).toHaveBeenCalled();
    expect(redis.store.get('ratelimit:user-b')?.length).toBe(1);
  });
});
