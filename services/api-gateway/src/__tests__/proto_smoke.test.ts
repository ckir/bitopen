import { Signal } from "../gen/crypto_risk/v1/events";
import { Curve } from "../gen/crypto_risk/v1/common";

describe("proto Signal round-trip", () => {
  it("encodes and decodes Signal", () => {
    const orig: Signal = {
      signalId: "sig-123",
      timestamp: new Date("2026-01-01T00:00:00Z"),
      curve: Curve.CURVE_SECP256K1,
      breakProb1y: 0.01,
      breakProb5y: 0.05,
      expectedConstant: 2.5,
      confidence: 0.92,
      evidenceIds: ["ev-1", "ev-2"],
      modelVersion: "v1.0.0",
    };

    const encoded = Signal.encode(orig).finish();
    const decoded = Signal.decode(encoded);

    expect(decoded.signalId).toBe(orig.signalId);
    expect(decoded.curve).toBe(orig.curve);
    expect(decoded.expectedConstant).toBe(orig.expectedConstant);
    expect(decoded.evidenceIds).toEqual(orig.evidenceIds);
    expect(decoded.modelVersion).toBe(orig.modelVersion);
  });
});
