package main

import (
	"log"

	"github.com/hyperledger/fabric-contract-api-go/v2/contractapi"
)

func main() {
	chaincode, err := contractapi.NewChaincode(&ConsentContract{})
	if err != nil {
		log.Panicf("create consent chaincode: %v", err)
	}
	if err := chaincode.Start(); err != nil {
		log.Panicf("start consent chaincode: %v", err)
	}
}
