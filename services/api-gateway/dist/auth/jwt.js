"use strict";
var __importDefault = (this && this.__importDefault) || function (mod) {
    return (mod && mod.__esModule) ? mod : { "default": mod };
};
Object.defineProperty(exports, "__esModule", { value: true });
exports.JWTVerifier = void 0;
exports.createAuthMiddleware = createAuthMiddleware;
const jsonwebtoken_1 = __importDefault(require("jsonwebtoken"));
class JWTVerifier {
    secret;
    constructor(secret) {
        this.secret = secret;
    }
    verify(token) {
        try {
            return jsonwebtoken_1.default.verify(token, this.secret);
        }
        catch {
            return null;
        }
    }
    generate(payload, expiresIn = '1h') {
        return jsonwebtoken_1.default.sign(payload, this.secret, { expiresIn: expiresIn });
    }
    extractToken(authHeader) {
        if (!authHeader)
            return null;
        const parts = authHeader.split(' ');
        if (parts.length !== 2 || parts[0] !== 'Bearer')
            return null;
        return parts[1];
    }
}
exports.JWTVerifier = JWTVerifier;
function createAuthMiddleware(jwtVerifier) {
    return async (req, res, next) => {
        const token = jwtVerifier.extractToken(req.headers.authorization);
        if (token) {
            const payload = jwtVerifier.verify(token);
            if (payload) {
                req.user = { id: payload.sub, roles: payload.roles };
            }
        }
        next();
    };
}
//# sourceMappingURL=jwt.js.map