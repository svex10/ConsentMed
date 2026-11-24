FROM golang:1.25-alpine AS build

WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . ./
RUN CGO_ENABLED=0 go build -trimpath -o /fabric-gateway .

FROM alpine:3.22
RUN addgroup -S app && adduser -S -G app app \
    && apk add --no-cache ca-certificates
COPY --from=build /fabric-gateway /usr/local/bin/fabric-gateway
USER app
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/fabric-gateway"]
