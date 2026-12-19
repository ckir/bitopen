export interface JWTPayload {
    sub: string;
    roles: string[];
    iat: number;
    exp: number;
}
export declare class JWTVerifier {
    private secret;
    constructor(secret: string);
    verify(token: string): JWTPayload | null;
    generate(payload: Omit<JWTPayload, 'iat' | 'exp'>, expiresIn?: string | number): string;
    extractToken(authHeader: string | undefined): string | null;
}
export declare function createAuthMiddleware(jwtVerifier: JWTVerifier): (req: any, res: any, next: any) => Promise<void>;
//# sourceMappingURL=jwt.d.ts.map