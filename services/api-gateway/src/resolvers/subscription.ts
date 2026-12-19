import { GraphQLContext } from '../context';
import { withFilter } from 'graphql-subscriptions';
import { requireAuth } from '../auth/rbac';

export const subscriptionResolvers = {
  Subscription: {
    signalUpdates: {
      subscribe: withFilter(
        (_: any, { curve }: { curve: string }, context: GraphQLContext) => {
          requireAuth(context);
          return context.pubsub.asyncIterator(['SIGNAL_UPDATE']);
        },
        (payload: any, { curve }: { curve: string }) => {
          return payload.signalUpdates.curve === curve;
        }
      ),
      resolve: (payload: any) => payload.signalUpdates,
    },

    alertUpdates: {
      subscribe: (_: any, __: any, context: GraphQLContext) => {
        requireAuth(context);
        return context.pubsub.asyncIterator(['ALERT_UPDATE']);
      },
      resolve: (payload: any) => payload.alertUpdates,
    },
  },
};
