package main

import (
	"crypto/subtle"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/hyperledger/fabric-gateway/pkg/client"
	"github.com/hyperledger/fabric-gateway/pkg/hash"
	"github.com/hyperledger/fabric-gateway/pkg/identity"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
)

var (
	uuidPattern   = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`)
	digestPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

type proofRequest struct {
	EventID    string `json:"eventId"`
	ConsentID  string `json:"consentId"`
	Action     string `json:"action"`
	Digest     string `json:"digest"`
	OccurredAt string `json:"occurredAt"`
}

type server struct {
	contract *client.Contract
	token    string
}

func main() {
	config, err := loadConfig()
	if err != nil {
		log.Fatal(err)
	}

	connection, err := newGRPCConnection(config)
	if err != nil {
		log.Fatalf("connect to Fabric peer: %v", err)
	}
	defer connection.Close()

	gateway, err := client.Connect(
		newIdentity(config),
		client.WithSign(newSigner(config)),
		client.WithHash(hash.SHA256),
		client.WithClientConnection(connection),
		client.WithEvaluateTimeout(5*time.Second),
		client.WithEndorseTimeout(15*time.Second),
		client.WithSubmitTimeout(15*time.Second),
		client.WithCommitStatusTimeout(30*time.Second),
	)
	if err != nil {
		log.Fatalf("create Fabric Gateway connection: %v", err)
	}
	defer gateway.Close()

	contract := gateway.GetNetwork(config.channel).GetContract(config.chaincode)
	api := &server{contract: contract, token: config.apiToken}
	if _, err := contract.EvaluateTransaction("Ping"); err != nil {
		log.Fatalf("Fabric network or consent chaincode is not ready: %v", err)
	}

	mux := http.NewServeMux()
	mux.Handle("GET /healthz", api.authorize(http.HandlerFunc(api.health)))
	mux.Handle("POST /v1/events", api.authorize(http.HandlerFunc(api.recordEvent)))
	mux.Handle("GET /v1/consents/{id}", api.authorize(http.HandlerFunc(api.readConsent)))
	mux.Handle("GET /v1/consents/{id}/history", api.authorize(http.HandlerFunc(api.readHistory)))

	address := config.listenAddress
	log.Printf("Fabric Gateway API listening on %s", address)
	if err := http.ListenAndServe(address, mux); err != nil {
		log.Fatalf("Fabric Gateway API stopped: %v", err)
	}
}

type configuration struct {
	mspID           string
	channel         string
	chaincode       string
	peerEndpoint    string
	tlsServerName   string
	tlsCertificate  string
	signCertificate string
	privateKeyDir   string
	apiToken        string
	listenAddress   string
}

func loadConfig() (configuration, error) {
	config := configuration{
		mspID:           os.Getenv("FABRIC_MSP_ID"),
		channel:         os.Getenv("FABRIC_CHANNEL_NAME"),
		chaincode:       os.Getenv("FABRIC_CHAINCODE_NAME"),
		peerEndpoint:    os.Getenv("FABRIC_PEER_ENDPOINT"),
		tlsServerName:   os.Getenv("FABRIC_TLS_SERVER_NAME"),
		tlsCertificate:  os.Getenv("FABRIC_TLS_CERTIFICATE"),
		signCertificate: os.Getenv("FABRIC_SIGN_CERTIFICATE"),
		privateKeyDir:   os.Getenv("FABRIC_PRIVATE_KEY_DIR"),
		apiToken:        os.Getenv("CONSENTMED_FABRIC_API_TOKEN"),
		listenAddress:   os.Getenv("LISTEN_ADDRESS"),
	}
	if config.listenAddress == "" {
		config.listenAddress = ":8080"
	}

	required := map[string]string{
		"FABRIC_MSP_ID":               config.mspID,
		"FABRIC_CHANNEL_NAME":         config.channel,
		"FABRIC_CHAINCODE_NAME":       config.chaincode,
		"FABRIC_PEER_ENDPOINT":        config.peerEndpoint,
		"FABRIC_TLS_SERVER_NAME":      config.tlsServerName,
		"FABRIC_TLS_CERTIFICATE":      config.tlsCertificate,
		"FABRIC_SIGN_CERTIFICATE":     config.signCertificate,
		"FABRIC_PRIVATE_KEY_DIR":      config.privateKeyDir,
		"CONSENTMED_FABRIC_API_TOKEN": config.apiToken,
	}
	for name, value := range required {
		if value == "" {
			return configuration{}, fmt.Errorf("required environment variable %s is missing", name)
		}
	}
	return config, nil
}

func newGRPCConnection(config configuration) (*grpc.ClientConn, error) {
	pem, err := os.ReadFile(config.tlsCertificate)
	if err != nil {
		return nil, fmt.Errorf("read Fabric TLS certificate: %w", err)
	}
	certificate, err := identity.CertificateFromPEM(pem)
	if err != nil {
		return nil, fmt.Errorf("parse Fabric TLS certificate: %w", err)
	}
	certPool := x509.NewCertPool()
	certPool.AddCert(certificate)
	return grpc.NewClient(
		config.peerEndpoint,
		grpc.WithTransportCredentials(
			credentials.NewClientTLSFromCert(certPool, config.tlsServerName),
		),
	)
}

func newIdentity(config configuration) *identity.X509Identity {
	pem, err := os.ReadFile(config.signCertificate)
	if err != nil {
		log.Fatalf("read Fabric identity certificate: %v", err)
	}
	certificate, err := identity.CertificateFromPEM(pem)
	if err != nil {
		log.Fatalf("parse Fabric identity certificate: %v", err)
	}
	result, err := identity.NewX509Identity(config.mspID, certificate)
	if err != nil {
		log.Fatalf("create Fabric identity: %v", err)
	}
	return result
}

func newSigner(config configuration) identity.Sign {
	files, err := os.ReadDir(config.privateKeyDir)
	if err != nil {
		log.Fatalf("read Fabric private key directory: %v", err)
	}
	for _, file := range files {
		if file.IsDir() {
			continue
		}
		pem, err := os.ReadFile(filepath.Join(config.privateKeyDir, file.Name()))
		if err != nil {
			log.Fatalf("read Fabric private key: %v", err)
		}
		privateKey, err := identity.PrivateKeyFromPEM(pem)
		if err != nil {
			continue
		}
		signer, err := identity.NewPrivateKeySign(privateKey)
		if err != nil {
			log.Fatalf("create Fabric signer: %v", err)
		}
		return signer
	}
	log.Fatal("no usable Fabric private key was found")
	return nil
}

func (s *server) authorize(next http.Handler) http.Handler {
	return http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		token := strings.TrimPrefix(request.Header.Get("Authorization"), "Bearer ")
		if token == request.Header.Get("Authorization") ||
			subtle.ConstantTimeCompare([]byte(token), []byte(s.token)) != 1 {
			http.Error(writer, "unauthorized", http.StatusUnauthorized)
			return
		}
		next.ServeHTTP(writer, request)
	})
}

func (s *server) health(writer http.ResponseWriter, request *http.Request) {
	_, err := s.contract.EvaluateTransaction("Ping")
	if err != nil {
		log.Printf("Fabric health check failed: %v", err)
		http.Error(writer, "Fabric unavailable", http.StatusServiceUnavailable)
		return
	}
	writeJSON(writer, http.StatusOK, map[string]string{"status": "ready"})
}

func (s *server) recordEvent(writer http.ResponseWriter, request *http.Request) {
	request.Body = http.MaxBytesReader(writer, request.Body, 4096)
	decoder := json.NewDecoder(request.Body)
	decoder.DisallowUnknownFields()
	var proof proofRequest
	if err := decoder.Decode(&proof); err != nil {
		http.Error(writer, "invalid proof event", http.StatusBadRequest)
		return
	}
	if err := decoder.Decode(&struct{}{}); !errors.Is(err, io.EOF) {
		http.Error(writer, "invalid proof event", http.StatusBadRequest)
		return
	}
	proof.OccurredAt = strings.TrimSpace(proof.OccurredAt)
	if !uuidPattern.MatchString(proof.EventID) ||
		!uuidPattern.MatchString(proof.ConsentID) ||
		!digestPattern.MatchString(proof.Digest) ||
		!validAction(proof.Action) {
		http.Error(writer, "invalid proof event", http.StatusBadRequest)
		return
	}
	if _, err := time.Parse(time.RFC3339Nano, proof.OccurredAt); err != nil {
		http.Error(writer, "invalid proof event timestamp", http.StatusBadRequest)
		return
	}

	result, err := s.contract.SubmitTransaction(
		"RecordConsentEvent",
		proof.EventID, proof.ConsentID, proof.Action, proof.Digest, proof.OccurredAt,
	)
	if err != nil {
		log.Printf("Fabric consent proof submission failed: %v", err)
		http.Error(writer, "proof could not be committed", http.StatusBadGateway)
		return
	}
	var transactionID string
	if err := json.Unmarshal(result, &transactionID); err != nil {
		transactionID = strings.Trim(string(result), `"`)
	}
	if transactionID == "" {
		http.Error(writer, "Fabric returned no transaction ID", http.StatusBadGateway)
		return
	}
	writeJSON(writer, http.StatusOK, map[string]string{"transactionId": transactionID})
}

func (s *server) readConsent(writer http.ResponseWriter, request *http.Request) {
	consentID := request.PathValue("id")
	if !uuidPattern.MatchString(consentID) {
		http.Error(writer, "invalid consent ID", http.StatusBadRequest)
		return
	}
	result, err := s.contract.EvaluateTransaction("ReadConsent", consentID)
	if err != nil {
		log.Printf("Fabric consent proof query failed: %v", err)
		http.Error(writer, "Fabric query failed", http.StatusBadGateway)
		return
	}
	if strings.TrimSpace(string(result)) == "null" {
		http.Error(writer, "consent proof not found", http.StatusNotFound)
		return
	}
	writeRawJSON(writer, result)
}

func (s *server) readHistory(writer http.ResponseWriter, request *http.Request) {
	consentID := request.PathValue("id")
	if !uuidPattern.MatchString(consentID) {
		http.Error(writer, "invalid consent ID", http.StatusBadRequest)
		return
	}
	result, err := s.contract.EvaluateTransaction("ReadConsentHistory", consentID)
	if err != nil {
		log.Printf("Fabric consent history query failed: %v", err)
		http.Error(writer, "Fabric query failed", http.StatusBadGateway)
		return
	}
	writeRawJSON(writer, result)
}

func validAction(action string) bool {
	return action == "CREATED" || action == "UPDATED" || action == "REVOKED"
}

func writeJSON(writer http.ResponseWriter, status int, value any) {
	writer.Header().Set("Content-Type", "application/json")
	writer.WriteHeader(status)
	if err := json.NewEncoder(writer).Encode(value); err != nil {
		log.Printf("write gateway response: %v", err)
	}
}

func writeRawJSON(writer http.ResponseWriter, value []byte) {
	writer.Header().Set("Content-Type", "application/json")
	if _, err := writer.Write(value); err != nil {
		log.Printf("write gateway response: %v", err)
	}
}
