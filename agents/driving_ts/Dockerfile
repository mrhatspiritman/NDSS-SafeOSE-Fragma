# Build from the repository root: docker build -f agents/driving_ts/Dockerfile .
FROM node:24-alpine
WORKDIR /app
COPY agents/driving_ts/package.json agents/driving_ts/server.ts ./
COPY data/generated/dmv_records.json data/generated/consent_authority_public.pem /data/
COPY data/generated/pki/ca.pem data/generated/pki/driving-dmv.pem data/generated/pki/driving-dmv-key.pem /data/pki/
ENV PORT=8102 DATA_FILE=/data/dmv_records.json TRACE_DIR=/traces PKI_DIR=/data/pki
EXPOSE 8102
CMD ["node", "server.ts"]
