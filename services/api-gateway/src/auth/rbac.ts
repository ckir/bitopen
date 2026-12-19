import crypto from 'crypto';
import { GraphQLError } from 'graphql';
import pino from 'pino';
import { GraphQLContext } from '../context';

export type Role = 'admin' | 'researcher' | 'viewer' | 'api-client';

const auditLogger = pino({ level: process.env.LOG_LEVEL || 'info' });

export function requireAuth(context: GraphQLContext): { id: string; roles: string[] } {
  if (!context.user) {
    throw new GraphQLError('Authentication required', {
      extensions: { code: 'UNAUTHENTICATED' },
    });
  }
  return context.user;
}

export function requireRole(
  context: GraphQLContext,
  allowedRoles: Role[]
): { id: string; roles: string[] } {
  const user = requireAuth(context);
  const hasRole = user.roles.some((role) => allowedRoles.includes(role as Role));
  if (!hasRole) {
    throw new GraphQLError('Forbidden', {
      extensions: { code: 'FORBIDDEN' },
    });
  }
  return user;
}

export function auditMutation(userId: string, op: string, input: unknown): void {
  const inputSha256 = crypto
    .createHash('sha256')
    .update(JSON.stringify(input ?? {}))
    .digest('hex');

  auditLogger.info({ userId, op, inputSha256 }, 'mutation_audit');
}
