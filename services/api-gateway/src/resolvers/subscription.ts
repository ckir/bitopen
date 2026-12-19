import { GraphQLContext } from '../context';
import { withFilter } from 'graphql-subscriptions';

export const subscriptionResolvers = {
  Subscription: {
    signalUpdates: {
      subscribe: withFilter(
        (_: any, { curve }: { curve: string }, context: GraphQLContext) => {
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
        return context.pubsub.asyncIterator(['ALERT_UPDATE']);
      },
      resolve: (payload: any) => payload.alertUpdates,
    },
  },
};