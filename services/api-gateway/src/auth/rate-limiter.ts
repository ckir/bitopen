import { Cluster, Redis } from 'ioredis';

const RATE_LIMIT_LUA_SCRIPT = `
local key = KEYS[1]
local now = tonumber(ARGV[1])
local windowStart = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local ttlSec = tonumber(ARGV[4])
local member = ARGV[5]

redis.call('ZREMRANGEBYSCORE', key, 0, windowStart)
local current = tonumber(redis.call('ZCARD', key))

if current < limit then
  redis.call('ZADD', key, now, member)
  redis.call('EXPIRE', key, ttlSec)
  return {1, limit - current - 1}
else
  return {0, 0}
end
`;

export class RateLimiter {
  constructor(
    private redis: Redis | Cluster,
    private limit: number,
    private windowMs: number
  ) {}

  async check(key: string): Promise<{ allowed: boolean; remaining: number; resetMs: number }> {
    const now = Date.now();
    const windowStart = now - this.windowMs;
    const ttlSec = Math.ceil(this.windowMs / 1000);
    const member = `${now}-${Math.random()}`;

    const result = (await this.redis.eval(
      RATE_LIMIT_LUA_SCRIPT,
      1,
      key,
      now.toString(),
      windowStart.toString(),
      this.limit.toString(),
      ttlSec.toString(),
      member
    )) as [number, number];

    const allowed = result[0] === 1;
    const remaining = Math.max(0, result[1] ?? 0);

    return {
      allowed,
      remaining,
      resetMs: now + this.windowMs,
    };
  }

  async getLimitInfo(key: string): Promise<{ limit: number; remaining: number; resetMs: number }> {
    const now = Date.now();
    const windowStart = now - this.windowMs;

    const multi = this.redis.multi();
    multi.zremrangebyscore(key, 0, windowStart);
    multi.zcard(key);
    const results = await multi.exec();

    const current = (results?.[1]?.[1] as number) || 0;
    return {
      limit: this.limit,
      remaining: Math.max(0, this.limit - current),
      resetMs: now + this.windowMs,
    };
  }
}

export function createRateLimitMiddleware(rateLimiter: RateLimiter) {
  return async (req: any, res: any, next: any) => {
    const key = `ratelimit:${req.user?.id ?? req.ip}`;
    const result = await rateLimiter.check(key);

    res.setHeader('X-RateLimit-Limit', rateLimiter['limit'] ?? 100);
    res.setHeader('X-RateLimit-Remaining', result.remaining);
    res.setHeader('X-RateLimit-Reset', Math.ceil(result.resetMs / 1000));

    if (!result.allowed) {
      return res.status(429).json({
        error: 'Rate limit exceeded',
        code: 'RATE_LIMITED',
        retryAfter: Math.ceil((result.resetMs - Date.now()) / 1000),
      });
    }

    next();
  };
}
