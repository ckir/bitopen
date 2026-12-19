"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.RateLimiter = void 0;
exports.createRateLimitMiddleware = createRateLimitMiddleware;
class RateLimiter {
    redis;
    limit;
    windowMs;
    constructor(redis, limit, windowMs) {
        this.redis = redis;
        this.limit = limit;
        this.windowMs = windowMs;
    }
    async check(key) {
        const now = Date.now();
        const windowStart = now - this.windowMs;
        const multi = this.redis.multi();
        multi.zremrangebyscore(key, 0, windowStart);
        multi.zcard(key);
        multi.zadd(key, now, `${now}-${Math.random()}`);
        multi.expire(key, Math.ceil(this.windowMs / 1000));
        const results = await multi.exec();
        const current = results?.[1]?.[1] || 0;
        return {
            allowed: current < this.limit,
            remaining: Math.max(0, this.limit - current),
            resetMs: now + this.windowMs,
        };
    }
    async getLimitInfo(key) {
        const now = Date.now();
        const windowStart = now - this.windowMs;
        const multi = this.redis.multi();
        multi.zremrangebyscore(key, 0, windowStart);
        multi.zcard(key);
        const results = await multi.exec();
        const current = results?.[1]?.[1] || 0;
        return {
            limit: this.limit,
            remaining: Math.max(0, this.limit - current),
            resetMs: now + this.windowMs,
        };
    }
}
exports.RateLimiter = RateLimiter;
function createRateLimitMiddleware(rateLimiter) {
    return async (req, res, next) => {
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
//# sourceMappingURL=rate-limiter.js.map