package cryptoriskv1

import (
	"testing"

	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/timestamppb"
)

func TestSignalRoundTrip(t *testing.T) {
	expectedConst := 2.5
	orig := &Signal{
		SignalId:         "sig-123",
		Timestamp:        timestamppb.Now(),
		Curve:            Curve_CURVE_SECP256K1,
		BreakProb_1Y:     0.01,
		BreakProb_5Y:     0.05,
		ExpectedConstant: &expectedConst,
		Confidence:       0.92,
		EvidenceIds:      []string{"ev-1", "ev-2"},
		ModelVersion:     "v1.0.0",
	}

	raw, err := proto.Marshal(orig)
	if err != nil {
		t.Fatalf("Marshal failed: %v", err)
	}

	var decoded Signal
	if err := proto.Unmarshal(raw, &decoded); err != nil {
		t.Fatalf("Unmarshal failed: %v", err)
	}

	if decoded.SignalId != orig.SignalId || decoded.Curve != orig.Curve || decoded.ModelVersion != orig.ModelVersion {
		t.Fatalf("round-trip mismatch: got %+v, want %+v", &decoded, orig)
	}
}
