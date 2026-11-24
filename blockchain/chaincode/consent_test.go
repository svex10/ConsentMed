package main

import (
	"encoding/json"
	"testing"
)

func TestConsentLedgerStateIncludesUnsetFields(t *testing.T) {
	encoded, err := json.Marshal(ConsentLedgerState{ConsentID: "consent-uuid"})
	if err != nil {
		t.Fatalf("marshal consent ledger state: %v", err)
	}

	var fields map[string]json.RawMessage
	if err := json.Unmarshal(encoded, &fields); err != nil {
		t.Fatalf("unmarshal consent ledger state: %v", err)
	}
	for _, field := range []string{"updatedAt", "revocationHash", "revokedAt"} {
		if _, ok := fields[field]; !ok {
			t.Errorf("expected %q in consent ledger state", field)
		}
	}
}

func TestConsentProofLifecycle(t *testing.T) {
	state := &ConsentLedgerState{ConsentID: "consent-uuid"}
	createdDigest := "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	updatedDigest := "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
	revocationDigest := "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"

	if err := applyConsentEvent(state, false, "CREATED", createdDigest, "created"); err != nil {
		t.Fatalf("create consent proof: %v", err)
	}
	if state.Status != "ACTIVE" || state.ConsentHash != createdDigest {
		t.Fatalf("unexpected created state: %+v", state)
	}

	if err := applyConsentEvent(state, true, "UPDATED", updatedDigest, "updated"); err != nil {
		t.Fatalf("update consent proof: %v", err)
	}
	if state.ConsentHash != updatedDigest || state.UpdatedAt != "updated" {
		t.Fatalf("unexpected updated state: %+v", state)
	}

	if err := applyConsentEvent(state, true, "REVOKED", revocationDigest, "revoked"); err != nil {
		t.Fatalf("revoke consent proof: %v", err)
	}
	if state.Status != "REVOKED" || state.RevocationHash != revocationDigest {
		t.Fatalf("unexpected revoked state: %+v", state)
	}
}

func TestConsentProofRejectsInvalidTransitions(t *testing.T) {
	tests := []struct {
		name   string
		state  ConsentLedgerState
		exists bool
		action string
	}{
		{
			name:   "update before creation",
			state:  ConsentLedgerState{},
			action: "UPDATED",
		},
		{
			name:   "duplicate creation",
			state:  ConsentLedgerState{Status: "ACTIVE"},
			exists: true,
			action: "CREATED",
		},
		{
			name:   "update after revocation",
			state:  ConsentLedgerState{Status: "REVOKED"},
			exists: true,
			action: "UPDATED",
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			err := applyConsentEvent(
				&test.state, test.exists, test.action,
				"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
				"2026-11-24T00:00:00Z",
			)
			if err == nil {
				t.Fatal("expected invalid transition to be rejected")
			}
		})
	}
}
