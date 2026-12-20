# Build stage (expects repository root as build context)
FROM golang:1.26-alpine AS builder

WORKDIR /repo/services/alerting-service

# Install build dependencies
RUN apk add --no-cache git make

# Copy local proto module and go mod files
COPY gen/go /repo/gen/go
COPY services/alerting-service/go.mod services/alerting-service/go.sum ./

# Download dependencies
RUN go mod download

# Copy source code
COPY services/alerting-service/ .

# Build binary
RUN CGO_ENABLED=0 GOOS=linux go build -a -installsuffix cgo -o /app/alerting-service .

# Runtime stage
FROM alpine:3.20

WORKDIR /app

# Install runtime dependencies
RUN apk add --no-cache ca-certificates tzdata

# Copy binary from builder
COPY --from=builder /app/alerting-service /usr/local/bin/alerting-service

# Create non-root user
RUN adduser -D -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 9090

CMD ["alerting-service"]