import { Cluster, Redis } from 'ioredis';

export class RateLimiter {
  constructor(
    private redis: Redis | Cluster,
    private limit: number,
    private windowMs: number
  ) {}

  async check(key: string): Promise<{ allowed: boolean; remaining: number; resetMs: number }> {
    const now = Date.now();
    const windowStart = now - this.windowMs;

    const multi = this.redis.multi();
    multi.zremrangebyscore(key, 0, windowStart);
    multi.zcard(key);
    multi.zadd(key, now, `${now}-${Math.random()}`);
    multi.expire(key, Math.ceil(this.windowMs / 1000));
    const results = await multi.exec();

    const current = (results?.[1]?.[1] as number) || 0;
    return {
      allowed: current < this.limit,
      remaining: Math.max(0, this.limit - current),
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
    const key = `ratelimit:${req.ip}:${req.path}`;
    const result = await rateLimiter.check(key);

    res.setHeader('X-RateLimit-Limit', rateLimiter['limit']);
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