import { Redis } from 'ioredis';
export declare class RateLimiter {
    private redis;
    private limit;
    private windowMs;
    constructor(redis: Redis, limit: number, windowMs: number);
    check(key: string): Promise<{
        allowed: boolean;
        remaining: number;
        resetMs: number;
    }>;
    getLimitInfo(key: string): Promise<{
        limit: number;
        remaining: number;
        resetMs: number;
    }>;
}
export declare function createRateLimitMiddleware(rateLimiter: RateLimiter): (req: any, res: any, next: any) => Promise<any>;
//# sourceMappingURL=rate-limiter.d.ts.map