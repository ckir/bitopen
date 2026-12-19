import { createDeps, closeDeps, buildContext, DepsFactories } from '../deps';
import { createTestServer } from './test-utils';

describe('AppDeps lifecycle', () => {
  test('creates_one_redis_and_one_consumer_for_100_requests', async () => {
    const mockRedis = {
      multi: jest.fn().mockReturnThis(),
      zremrangebyscore: jest.fn().mockReturnThis(),
      zcard: jest.fn().mockReturnThis(),
      zadd: jest.fn().mockReturnThis(),
      expire: jest.fn().mockReturnThis(),
      exec: jest.fn().mockResolvedValue([
        [null, 0],
        [null, 0],
        [null, 'OK'],
        [null, 1],
      ]),
      quit: jest.fn().mockResolvedValue('OK'),
    } as any;

    const mockConsumer = {
      connect: jest.fn().mockResolvedValue(undefined),
      subscribe: jest.fn().mockResolvedValue(undefined),
      run: jest.fn().mockResolvedValue(undefined),
      disconnect: jest.fn().mockResolvedValue(undefined),
    } as any;

    const createRedis = jest.fn().mockReturnValue(mockRedis);
    const createKafkaConsumer = jest.fn().mockReturnValue(mockConsumer);

    const factories: DepsFactories = {
      createRedis,
      createKafkaConsumer,
    };

    const deps = createDeps({ JWT_SECRET: 'a-very-secure-secret-key-at-least-32-bytes!' }, factories);
    const server = await createTestServer();

    try {
      const requests = Array.from({ length: 100 }, (_, i) =>
        server.executeOperation(
          { query: '{ health }' },
          { contextValue: buildContext(deps, { id: `user-${i}`, roles: ['viewer'] }) }
        )
      );
      await Promise.all(requests);

      expect(createRedis).toHaveBeenCalledTimes(1);
      expect(createKafkaConsumer).toHaveBeenCalledTimes(1);
    } finally {
      await server.stop();
      await closeDeps(deps);
    }
  });

  test('sigterm_closes_deps_without_throwing', async () => {
    const mockRedis = {
      quit: jest.fn().mockResolvedValue('OK'),
    } as any;

    const mockConsumer = {
      connect: jest.fn().mockResolvedValue(undefined),
      subscribe: jest.fn().mockResolvedValue(undefined),
      run: jest.fn().mockResolvedValue(undefined),
      disconnect: jest.fn().mockResolvedValue(undefined),
    } as any;

    const deps = createDeps(
      { JWT_SECRET: 'a-very-secure-secret-key-at-least-32-bytes!' },
      {
      createRedis: () => mockRedis,
      createKafkaConsumer: () => mockConsumer,
    });

    await expect(closeDeps(deps)).resolves.toBeUndefined();
    expect(mockRedis.quit).toHaveBeenCalledTimes(1);
    expect(mockConsumer.disconnect).toHaveBeenCalledTimes(1);
  });
});
