package main

import (
	"encoding/json"
	"fmt"
	"regexp"
	"strings"
	"time"

	"github.com/hyperledger/fabric-contract-api-go/v2/contractapi"
)

var (
	uuidPattern   = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`)
	digestPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

type ConsentContract struct {
	contractapi.Contract
}

type ConsentLedgerState struct {
	ConsentID         string `json:"consentId"`
	ConsentHash       string `json:"consentHash"`
	Status            string `json:"status"`
	CreatedAt         string `json:"createdAt"`
	UpdatedAt         string `json:"updatedAt"`
	RevocationHash    string `json:"revocationHash"`
	RevokedAt         string `json:"revokedAt"`
	LastEventID       string `json:"lastEventId"`
	LastTransactionID string `json:"lastTransactionId"`
}

type ConsentProofEvent struct {
	EventID       string `json:"eventId"`
	ConsentID     string `json:"consentId"`
	Action        string `json:"action"`
	Digest        string `json:"digest"`
	OccurredAt    string `json:"occurredAt"`
	TransactionID string `json:"transactionId"`
}

type ConsentHistoryEntry struct {
	TransactionID string              `json:"transactionId"`
	Timestamp     string              `json:"timestamp"`
	IsDelete      bool                `json:"isDelete"`
	Record        *ConsentLedgerState `json:"record,omitempty"`
}

func (c *ConsentContract) Ping(context contractapi.TransactionContextInterface) string {
	return "ready"
}

func (c *ConsentContract) RecordConsentEvent(
	context contractapi.TransactionContextInterface,
	eventID string,
	consentID string,
	action string,
	digest string,
	occurredAt string,
) (string, error) {
	if !uuidPattern.MatchString(eventID) || !uuidPattern.MatchString(consentID) {
		return "", fmt.Errorf("event and consent IDs must be lowercase UUIDs")
	}
	if !digestPattern.MatchString(digest) {
		return "", fmt.Errorf("digest must be a lowercase SHA-256 hexadecimal value")
	}
	parsedTime, err := time.Parse(time.RFC3339Nano, occurredAt)
	if err != nil {
		return "", fmt.Errorf("occurredAt must be an RFC3339 timestamp: %w", err)
	}
	occurredAt = parsedTime.UTC().Format(time.RFC3339Nano)
	action = strings.ToUpper(action)
	if action != "CREATED" && action != "UPDATED" && action != "REVOKED" {
		return "", fmt.Errorf("unsupported consent event action")
	}

	stub := context.GetStub()
	eventKey := "proof-event:" + eventID
	existingEvent, err := stub.GetState(eventKey)
	if err != nil {
		return "", fmt.Errorf("read proof event: %w", err)
	}
	if existingEvent != nil {
		var event ConsentProofEvent
		if err := json.Unmarshal(existingEvent, &event); err != nil {
			return "", fmt.Errorf("decode existing proof event: %w", err)
		}
		if event.ConsentID != consentID || event.Action != action ||
			event.Digest != digest || event.OccurredAt != occurredAt {
			return "", fmt.Errorf("event ID was already used with different proof data")
		}
		return event.TransactionID, nil
	}

	consentKey := "consent:" + consentID
	encodedState, err := stub.GetState(consentKey)
	if err != nil {
		return "", fmt.Errorf("read consent proof: %w", err)
	}

	state := &ConsentLedgerState{ConsentID: consentID}
	if encodedState != nil {
		if err := json.Unmarshal(encodedState, state); err != nil {
			return "", fmt.Errorf("decode consent proof: %w", err)
		}
	}
	if err := applyConsentEvent(
		state, encodedState != nil, action, digest, occurredAt,
	); err != nil {
		return "", err
	}

	transactionID := stub.GetTxID()
	state.LastEventID = eventID
	state.LastTransactionID = transactionID
	event := ConsentProofEvent{
		EventID: eventID, ConsentID: consentID, Action: action,
		Digest: digest, OccurredAt: occurredAt, TransactionID: transactionID,
	}
	encodedState, err = json.Marshal(state)
	if err != nil {
		return "", fmt.Errorf("encode consent proof: %w", err)
	}
	encodedEvent, err := json.Marshal(event)
	if err != nil {
		return "", fmt.Errorf("encode proof event: %w", err)
	}
	if err := stub.PutState(consentKey, encodedState); err != nil {
		return "", fmt.Errorf("write consent proof: %w", err)
	}
	if err := stub.PutState(eventKey, encodedEvent); err != nil {
		return "", fmt.Errorf("write proof event: %w", err)
	}
	if err := stub.SetEvent("ConsentProofRecorded", encodedEvent); err != nil {
		return "", fmt.Errorf("emit consent proof event: %w", err)
	}
	return transactionID, nil
}

func applyConsentEvent(
	state *ConsentLedgerState,
	exists bool,
	action string,
	digest string,
	occurredAt string,
) error {
	if !exists {
		if action != "CREATED" {
			return fmt.Errorf("consent must be created before it can be changed")
		}
		state.ConsentHash = digest
		state.Status = "ACTIVE"
		state.CreatedAt = occurredAt
		return nil
	}
	if action == "CREATED" {
		return fmt.Errorf("consent has already been created")
	}
	if state.Status != "ACTIVE" {
		return fmt.Errorf("a revoked consent cannot be changed")
	}
	switch action {
	case "UPDATED":
		state.ConsentHash = digest
		state.UpdatedAt = occurredAt
	case "REVOKED":
		state.Status = "REVOKED"
		state.RevocationHash = digest
		state.RevokedAt = occurredAt
	default:
		return fmt.Errorf("unsupported consent event action")
	}
	return nil
}

func (c *ConsentContract) ReadConsent(
	context contractapi.TransactionContextInterface,
	consentID string,
) (*ConsentLedgerState, error) {
	if !uuidPattern.MatchString(consentID) {
		return nil, fmt.Errorf("consent ID must be a lowercase UUID")
	}
	encodedState, err := context.GetStub().GetState("consent:" + consentID)
	if err != nil {
		return nil, fmt.Errorf("read consent proof: %w", err)
	}
	if encodedState == nil {
		return nil, nil
	}
	var state ConsentLedgerState
	if err := json.Unmarshal(encodedState, &state); err != nil {
		return nil, fmt.Errorf("decode consent proof: %w", err)
	}
	return &state, nil
}

func (c *ConsentContract) ReadConsentHistory(
	context contractapi.TransactionContextInterface,
	consentID string,
) ([]ConsentHistoryEntry, error) {
	state, err := c.ReadConsent(context, consentID)
	if err != nil {
		return nil, err
	}
	if state == nil {
		return []ConsentHistoryEntry{}, nil
	}
	iterator, err := context.GetStub().GetHistoryForKey("consent:" + consentID)
	if err != nil {
		return nil, fmt.Errorf("read consent history: %w", err)
	}
	defer iterator.Close()

	history := make([]ConsentHistoryEntry, 0)
	for iterator.HasNext() {
		modification, err := iterator.Next()
		if err != nil {
			return nil, fmt.Errorf("read consent history entry: %w", err)
		}
		entry := ConsentHistoryEntry{
			TransactionID: modification.TxId,
			Timestamp:     modification.Timestamp.AsTime().UTC().Format(time.RFC3339Nano),
			IsDelete:      modification.IsDelete,
		}
		if !modification.IsDelete {
			var state ConsentLedgerState
			if err := json.Unmarshal(modification.Value, &state); err != nil {
				return nil, fmt.Errorf("decode consent history entry: %w", err)
			}
			entry.Record = &state
		}
		history = append(history, entry)
	}
	return history, nil
}
