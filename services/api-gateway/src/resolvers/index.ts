import { mergeResolvers } from '@graphql-tools/merge';
import { DateTimeResolver, JSONObjectResolver } from 'graphql-scalars';
import { queryResolvers } from './query';
import { mutationResolvers } from './mutation';
import { subscriptionResolvers } from './subscription';

const scalarResolvers = {
  DateTime: DateTimeResolver,
  JSONObject: JSONObjectResolver,
};

export const resolvers = mergeResolvers([
  scalarResolvers,
  queryResolvers,
  mutationResolvers,
  subscriptionResolvers,
]);

export function createResolvers() {
  return resolvers;
}
